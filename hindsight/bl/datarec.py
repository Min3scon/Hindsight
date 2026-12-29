"""Data recorder: one step per user operation for everything adapters record (see ADAPTERS.md).

Runs next to the mesh recorder in runtime.py and shares its registry, states (MeshState.values
holds the recorded values) and journal. Nothing is recorded unless the preference Record is set to
Everything and the object was switched on with "Record everything on this object".

A step ends when (1) no modal operator is running and the newest registered operator changed (an
operator finished), or (2) changes have settled for SETTLE seconds (property edits, scripts).
"""
from __future__ import annotations

import contextlib
import marshal
import time
import weakref

import bpy

from ..core import globaltl
from ..core.history import DATA_MARK, MeshState, known
from ..core.native import ENGINE as _ENGINE
from ..core.step import SNAPSHOTS_KEY, has_records
from ..core.types import DATA, MISSING, DataChange, Entry, Step
from .prefs import value as _pref
from . import adapters, guard, idmap, log, rigmark
from .adapters import keyed

SETTLE = 0.3
CONTINUE = 1.5               # a "Change" step is continued, not followed by another, if the next update comes this soon
_CLOCK = {"last": None, "gap": 0.0, "batch": None, "next": None, "guest": {}, "seen": {}, "new": False, "own": False}    # time of the last update that made something dirty, the
                                                      # gap before it, when the changes now waiting began,
                                                      # and the next step's number after the last commit
_RECENT: dict = {}           # uid -> (seq, time) of its newest settle-committed "Change" step


def _now() -> float:
    return time.time()


def _note_update(now: float) -> None:
    """D147: a UI drag (a slider in a panel) sends an update per redraw, slow redraws far apart. The gap
    between the last two updates (only gaps under CONTINUE count) is how long the next one is awaited.
    The first update after a commit has no gap: the update before it belongs to a step already recorded."""
    last = _CLOCK["last"]
    if _CLOCK["batch"] is None:
        _CLOCK.update(batch=now, gap=0.0)
    elif last is not None and now > last:
        _CLOCK["gap"] = now - last if now - last < CONTINUE else 0.0
    _CLOCK["last"] = now


def _settle_time() -> float:
    # beside another add-on's running operator, what changed again and again, or first since it began, may be its drag:
    # it must rest for a second (a slow redraw after the first change is no rest)
    drag = _CLOCK["guest"] and _CLOCK["batch"] is not None and (_CLOCK["new"] or _CLOCK["last"] - _CLOCK["batch"] > 0.05)
    return max(1.0 if drag else SETTLE, 1.5 * _CLOCK["gap"])
# Modal operators that don't change data: navigation and UI. Anything else running means an
# operation is still in progress (transform, knife, a sculpt stroke, ...).
_PASSIVE_PREFIXES = ("VIEW3D_OT_rotate", "VIEW3D_OT_move", "VIEW3D_OT_zoom", "VIEW3D_OT_navigate",
                     "VIEW3D_OT_view", "VIEW3D_OT_fly", "VIEW3D_OT_walk", "VIEW3D_OT_ndof",
                     "SCREEN_OT_", "WM_OT_", "UI_OT_", "IMAGE_OT_view", "NODE_OT_view",
                     "GRAPH_OT_view", "ACTION_OT_view", "ANIM_OT_change_frame")

_LOOSE = (*adapters.keys.LOOSE_PREFIXES, adapters.INV_LOOSE, adapters.INV_GROUPS, adapters.keys.NG_PREFIX, adapters.keys.NGA_PREFIX, "@lx:", adapters.keys.SNAP_PREFIX, adapters.keys.DNA_PREFIX)
_DIRTY: dict = {}            # uid -> time of the last update seen
_BODIES: dict = {}           # object uid -> its latest body, packed (see _body): to bring it back if deleted
_BODY_DIRTY: set = set()     # object uids whose body must be read again
_OPS = {"marker": None}      # (count, pointer of the newest) of window_manager.operators
_JUMPS: list = []            # Hindsight jumps pushed onto Blender's undo stack (see on_undo)
_WAITS: set = set()          # #309: those a lack of memory kept from being recorded (_commit)
_MESH_DIRTY: set = set()     # tracked mesh objects whose mesh got a geometry update in Object Mode
_MESH_USERS: dict = {}       # mesh pointer -> [the tracked object that records it (its owner)]
_MESH_NEW: set = set()       # pointers of meshes that got an update and had no owner yet (#643)
_MESH_OWNER: dict = {}       # mesh pointer -> owner uid (kept while it uses the mesh, D39)
_MESH_OF: dict = {}          # owner uid -> pointer of the mesh its state was read from (D44)
_SWITCHES: dict = {}         # uid -> its mesh state (a Snapshot) before it started recording another mesh (#157)
OBJECT_DEEP_MAX = 1_000_000  # vertices; above this an Object Mode check compares counts and values only


def scope_everything() -> bool:
    return _pref("record_scope", "EVERYTHING") == "EVERYTHING"


def _rt():
    from . import runtime
    return runtime


def is_linked(idb) -> bool:
    """Linked from another file (not a local copy or an override): it can't be changed here, so
    Hindsight could never put recorded values back. Such data is never recorded."""
    return idb is not None and getattr(idb, "library", None) is not None


LINKED_TEXT = "Linked from another file: it can't be changed here, so Hindsight doesn't record it."
RIG_TEXT = "Not recorded: this is Hindsight's own Movie Mode object."


def is_tracked(idb) -> bool:
    """True if this datablock's data is recorded right now."""
    if idb is None or not scope_everything() or not guard.ok("datarec") or is_linked(idb):
        return False
    uid = idmap.uid_of(idb)
    rt = _rt()
    return uid is not None and uid in rt.reg().everything and uid not in rt.reg().disabled


def adapter_ok(aid: str) -> bool:
    return guard.ok("adapter:" + aid)


def _adapter_failed(aid: str, exc, where: str) -> None:
    """An adapter raised: switch off that adapter only (one log line, a message in the sidebar).
    Everything it recorded stays in the history; sculpting and the other adapters carry on."""
    guard.fail("adapter:" + aid, exc, where)


def file_candidates() -> list:
    """What "Everything in this file" records: every local scene and object, except Hindsight's own
    Movie Mode objects."""
    out = [sc for sc in bpy.data.scenes if sc.library is None]
    out += [ob for ob in bpy.data.objects if ob.library is None and not rigmark.is_rig(ob)]
    return out


def file_tracked() -> bool:
    """True when every local scene and object is recorded (stops at the first that isn't)."""
    if not scope_everything():
        return False
    try:
        return all(is_tracked(x) for x in file_candidates())
    except Exception:
        return False


def set_file_tracked(on: bool) -> int:
    """Switch Record everything on (or off) for every local scene and object. Returns how many
    objects that is. Objects added later are recorded while a scene is (D36)."""
    with idmap.frame():
        r, every, fc = _rt().reg(), file_candidates(), idmap.frame_cache()
        todo, old, own = [x for x in every if is_tracked(x) != on], {}, []
        if on:      # who records shared data (not meshes): first worked out from those with a history, then from all
            new, was = {u: x for x in todo if (u := idmap.claim(x)) is not None}, set(r.everything)
            old = {u: x for u, x in new.items() if (h := r.history_for(u)) and h.entries}
            for some in (old, new):
                fc.clear()
                r.everything.update(some)
                for f in (adapters.material_owner_map, adapters.group_owner_map, adapters.action_owner_map,
                          adapters.particle_owner_map):
                    f()
                own.append(dict(fc))
            r.everything.intersection_update(was)
        for x in todo:
            if on:      # one with a history takes in what changed on the data it recorded
                fc.update(own[idmap.uid_of(x) not in old])
            set_tracked(x, on, _refresh=False)
        if on and own[0] != own[1]:
            fc.update(own[1])
            for u, x in old.items():    # another one may record that data now: nothing kept of it
                adapters.value_changed(x)
                _state(u).values = capture(x)
        n = sum(isinstance(x, bpy.types.Object) for x in every)
        refresh_mesh_users()            # once for all (per object it was one walk each)
    _rt()._journal("META_EVERYTHING", {"unnamed": bool(on)})    # #104: also objects a crash loses the id of
    return n


def record_file_default() -> None:
    """#10: "Everything in this file" is on in a file where nobody switched anything on or off (its
    history has nothing switched on and keeps no choice, #61): called when a file is loaded. It is no
    choice of the user's, so it isn't journaled and alone it saves nothing (D29); loading the file
    applies it again, also after a crash that left it on (#621). After a crash that ended the default (#104), it comes back on the objects the
    journal didn't switch off."""
    r = _rt().reg()
    unnamed = getattr(r, "unnamed_on", None)
    if not scope_everything() or unnamed is False or (
            unnamed is None and not r.file_default and (r.everything or r.everything_chosen)):
        return
    r.file_default = unnamed is None
    off = r.named_off if unnamed else ()
    with idmap.frame():
        new = {u: x for x in file_candidates() if (u := idmap.claim(x)) is not None
               and u not in r.disabled and u not in off and u not in r.everything}
        r.everything.update(new)      # all of them before the first is read (see set_file_tracked)
        for uid, x in new.items():
            baseline(x, uid, refresh=True)
        refresh_mesh_users()


def set_tracked(idb, on: bool, _refresh: bool = True) -> None:
    """Switch "Record everything on this object" (also used by tests). Linked data is refused."""
    rt = _rt()
    if on and is_linked(idb):
        log.warn(LINKED_TEXT)
        return
    if on and rigmark.is_rig(idb):
        log.warn(RIG_TEXT)
        return
    uid = idmap.claim(idb)
    if uid is None:
        return
    if rt.reg().file_default:             # #104: a crash brings the default back, then this switch
        rt._journal("META_EVERYTHING", {"unnamed": True})
    rt.reg().file_default = False         # someone chose: no longer the default (#10)
    rt.reg().everything_chosen = True     # and the file keeps that choice (#61)
    if on:
        was_on = uid in rt.reg().everything
        rt.reg().everything.add(uid)
        h = rt.reg().history_for(uid)
        if not was_on and h is not None and h.entries and _state(uid).values:
            # D46: switched on again: what changed while it was off becomes one step, so every
            # position of its history is a state that existed
            catch_up(idb)
        baseline(idb, uid, refresh=True)
    else:
        rt.reg().everything.discard(uid)
    rt._journal("META_EVERYTHING", {"uid": uid, "on": bool(on)})
    if _refresh:
        refresh_mesh_users()


def _journal_new(uid: str) -> None:
    """Nobody chose this: where the default is on, the record says so, and a crash doesn't end it (#621)."""
    rt = _rt()
    rt._journal("META_EVERYTHING", {"uid": uid, "on": True, **({"default": True} if rt.reg().file_default else {})})


def _track_new(uid: str) -> None:
    """D36: an object added or duplicated while the scene is recorded is recorded fully from the
    start. Otherwise its later changes were lost when the global history took it away and brought
    it back (it came back as it was when added)."""
    rt = _rt()
    ob = idmap.find(uid)
    if ob is None or is_linked(ob) or not isinstance(ob, bpy.types.Object):
        return
    if rigmark.is_rig(ob):
        return
    if uid in rt.reg().everything or uid in rt.reg().disabled:
        return
    rt.reg().everything.add(uid)
    baseline(ob, uid, refresh=True)
    _journal_new(uid)
    refresh_mesh_users()


CHANGES_WHILE_OFF = "Changes While Not Recorded"
CHANGES_WHILE_EXCLUDED = "Changes While Excluded"
_EXCLUDED: set = set()       # D54: tracked objects excluded by Collection Filtering at the last check


def check_exclusion() -> None:
    """D54: objects excluded by Collection Filtering record nothing; when one stops being excluded,
    what changed meanwhile becomes one step, so its history stays a line of real states."""
    rt = _rt()
    sh = getattr(getattr(bpy.context, "scene", None), "hindsight", None)
    if not _EXCLUDED and (sh is None or sh.filter_mode == 'NONE'):
        return      # nothing is or was excluded: don't walk every recorded object on every tick
    with idmap.frame():
        _check_exclusion(rt)


def _check_exclusion(rt) -> None:
    for uid in tracked_uids():
        ob = idmap.find(uid)
        if not isinstance(ob, bpy.types.Object):
            continue
        if rt.is_excluded(ob):
            _EXCLUDED.add(uid)
        elif uid in _EXCLUDED:
            _EXCLUDED.discard(uid)
            catch_up(ob, CHANGES_WHILE_EXCLUDED)


def catch_up(idb, label: str = CHANGES_WHILE_OFF) -> list:
    """D46: record what changed on a recorded datablock while its history was paused, as one step
    (values and mesh)."""
    uid = idmap.uid_of(idb)
    if uid is None or not uid_tracked(uid) or not _state(uid).values:
        return []
    d = getattr(idb, "data", None)
    by = adapters._MAT_OWNER_OF.get(d.session_uid) if d is not None else None
    if by not in (None, uid):       # #780: what another object recorded of the data they share is no change
        mine, theirs = _state(uid).values, _state(by).values
        mine.update((k, theirs[k]) for k in mine.keys() & theirs.keys() if adapters.owned_path(*k))
        adapters._EXT_CACHE.pop(idb.session_uid, None)      # read again: from now on this one may record it
    refresh_mesh_users()
    if isinstance(idb, bpy.types.Object) and idb.type == "MESH" and idb.mode == "OBJECT":
        _MESH_DIRTY.add(uid)
    return commit(label=label, uids={uid}, mesh=True)


def tracked_uids() -> set:
    """A new set every call (callers may keep it)."""
    if not scope_everything():
        return set()
    r = _rt().reg()
    return r.everything - r.disabled


def uid_tracked(uid) -> bool:
    """uid in tracked_uids(), without building the set (a jump asks for each of its objects)."""
    if not scope_everything():
        return False
    r = _rt().reg()
    return uid in r.everything and uid not in r.disabled


def any_tracked() -> bool:
    """bool(tracked_uids()), without building the set."""
    if not scope_everything():
        return False
    r = _rt().reg()
    dis = r.disabled
    for u in r.everything:
        if u not in dis:
            return True
    return False


def _state(uid: str) -> MeshState:
    rt = _rt()
    st = rt._STATES.get(uid)
    if st is None:
        st = MeshState({}, {})
        rt._STATES[uid] = st
    return st


def enabled_kinds():
    """Data kinds switched on in the preferences (None: all)."""
    kinds = _pref("record_kinds", None)
    return None if kinds is None else {k.lower() for k in kinds}


def capture(idb, only=()) -> dict:
    """(adapter, path) -> value for every adapter (or only these) that handles this datablock and is switched on."""
    fc = idmap.frame_cache()
    if fc is None:
        adapters.ENABLED_KINDS[0] = enabled_kinds()
        ads = adapters.for_datablock(idb)
    else:
        # in a frame the preferences and the adapters for a type can't change: read them once
        if "kinds" not in fc:
            fc["kinds"] = enabled_kinds()
        adapters.ENABLED_KINDS[0] = fc["kinds"]
        key = ("adapters", getattr(getattr(idb, "bl_rna", None), "identifier", None))
        ads = fc.get(key)
        if ads is None:
            ads = fc[key] = adapters.for_datablock(idb)
    out = {}
    for a in ads:
        if not adapter_ok(a.id) or only and a.id not in only:
            continue
        try:
            vals = a.capture(idb)
        except Exception as e:
            _adapter_failed(a.id, e, "capture")
            continue
        keys = _KEYS.get(a.id)
        if keys is None:
            keys = _KEYS[a.id] = {}
        for path, v in vals.items():
            k = keys.get(path)
            if k is None:
                k = keys[path] = (a.id, path)
            out[k] = v
    if out.get(UVMAPS) == [] and _rt().dyntopo_active(idb) and _rt()._blocking(idb):
        # Blender's undo into a Dyntopo visit empties the list (written back, the mesh has no UV maps until redo leaves
        # the visit): no change of the user's. Lost for good, it goes with the visit's step (take_uvmaps)
        out[UVMAPS] = _state(idmap.uid_of(idb)).values.get(UVMAPS, [])
    elif UVMAPS in out and mesh_owned_elsewhere(idb):       # #918: the mesh's own list, in its owner's steps only
        out[UVMAPS] = _state(idmap.uid_of(idb)).values.get(UVMAPS, out[UVMAPS])
    return out


UVMAPS = ("object", "uvmaps")


def take_uvmaps(obj, st, step) -> None:
    """The UV maps a paused Dyntopo visit changed go with its step, or their list would be a step of its own."""
    old, new = st.values.get(UVMAPS), adapters.group_lists(obj)["uvmaps"]
    if old is not None and old != new and is_tracked(obj):
        step.records.append(DataChange(UVMAPS[0], step.target, {UVMAPS[1]: (old, new)}))
        st.values[UVMAPS] = new


def take_shown(obj, st, step) -> None:
    """#1018: the values Blender's undo changed go with the next step of the mesh: no later one would say they were so."""
    new = capture(obj)
    changes = _data_diff(st.values, new) if is_tracked(obj) else {}
    if changes and ("rna", "data") not in changes:
        for a in dict.fromkeys(k[0] for k in changes):
            step.records.append(DataChange(a, step.target, {p: c for (b, p), c in changes.items() if a == b}))
        st.values = new
        if step.target in _BODIES:              # D149: what brings it back if it's deleted later
            _BODIES[step.target] = _pack_body(adapters.object_body(obj))


# adapter -> path -> the (adapter, path) key: every object's recorded values share the same key
# tuples instead of each holding its own (about a quarter of what an object's values take)
_KEYS: dict = {}


def refresh_mesh_users() -> None:
    """Which tracked object records each mesh (to see Object Mode changes to it). D39: a mesh shared
    by linked duplicates (Alt+D) is recorded once, by its owner: the object that recorded it first
    (kept while it uses the mesh, but given back to one whose steps are before its cursor, D187),
    otherwise the first by name. Any other user of the mesh records
    only its own object data, and an object that becomes the owner starts from its mesh as it is (as
    the owner recorded it when the owner is gone, D189)."""
    with idmap.frame():
        _refresh_mesh_users()


# uid -> [(history, cursor, steps, newest step number), up to its cursor, also after]: _mesh_steps of a history,
# kept until it changes (#156: a walk on every refresh was users x steps; a step merged into the newest keeps
# its number, but only a DATA step into a DATA step)
_WALKS: dict = {}


LEFT = "left"      # #164: extra["mesh"] of a change of mesh whose mesh step is of the mesh it leaves
READ = "read"      # D230: extra["mesh"] of a change of mesh onto a mesh it records (its state read from it)


def _mesh_steps(es, cursor, applied) -> bool:
    for i in range(cursor - 1, -1, -1):
        x = es[i].meta
        m = (x.get("extra") or {}).get("mesh")
        if (x.get("kind") != DATA and m != LEFT) or m == "switched":
            return True             # a step that changes the mesh too is of the new mesh
        if m:
            break                   # D195: not applied, its steps up to the next change of mesh count (D45)
    for i in range(cursor, len(es) if not applied else 0):
        x = es[i].meta
        if (x.get("extra") or {}).get("mesh"):
            return False
        if x.get("kind") != DATA:
            return True
    return False


def _of_another_mesh(h) -> bool:
    """#157: h's steps up to its cursor hold another mesh's than the one its object uses (before a change of mesh).
    D230: not after one that read its state from the mesh it uses (READ): crossing that change of mesh back reads it
    from the mesh before"""
    es = h.entries[:h.cursor]
    if _mesh_steps(es, len(es), True) or not any(e.meta.get("kind") != DATA for e in es):
        return False
    return next(m for m in ((e.meta.get("extra") or {}).get("mesh") for e in reversed(es)) if m) != READ


def _left_now(h, st, ob) -> bool:
    """D231: ob changed mesh in this operation (its values name the mesh it used) and its steps up to its cursor are of
    the mesh it used, so its state is too: reading it from the new one is #157's switch"""
    was = st.values.get(("rna", "data"))
    es = h.entries[:h.cursor]
    return isinstance(was, str) and idmap.find(was) is not ob.data and _mesh_steps(es, len(es), True)


def _switch_of(h, i: int, j: int) -> bool:
    """D231: h's entry i is a switch (#157) recorded by the operation of its entry j"""
    es = h.entries

    def op(x):
        return (x.meta.get("extra") or {}).get("op", x.meta.get("seq"))
    return 0 <= i < len(es) and 0 <= j < len(es) and i != j and is_switch(es[i].meta) and op(es[i]) == op(es[j])


def is_switch(meta) -> bool:
    """#157: a step that switches which mesh an object's mesh state is of. D197: a DATA step with no records (older
    builds cross it as nothing), its state before and after in extra["_snapshots"] ("before", "after")"""
    return (meta.get("extra") or {}).get("mesh") == "switched"


def next_switch(h, uid: str, i: int):
    """#157: the place at or after i of the step that switches uid's mesh state, when uid's next mesh step is one (so
    its mesh steps before i are of the mesh it used before a change of mesh), else None. One that can't be read counts"""
    for i in range(i, len(h.entries)):
        e = h.entries[i]
        x = e.meta
        if e.target == uid and (x.get("kind") != DATA or (x.get("extra") or {}).get("mesh")):
            return i if is_switch(x) else None
    return None


def _refresh_mesh_users(read=None, kept=()) -> None:
    """read: a set that gets the uid of every object whose mesh state this read again. kept: objects whose mesh state
    is of the mesh they use now (D206: Blender's undo of their "left" step), which it doesn't read again."""
    users = {}
    for uid in tracked_uids():
        ob = idmap.find(uid)
        if isinstance(ob, bpy.types.Object) and ob.type == "MESH" and ob.data is not None:
            users.setdefault(ob.data.as_pointer(), []).append((ob.name, uid, ob))
    owners = {}
    in_use = {u for us in users.values() for _n, u, _o in us}
    rt = _rt()

    def records_mesh(u, applied, ptr):
        """u's history holds steps of the mesh it uses: up to its cursor (applied), else up to its next change of
        mesh too (D45). #156: the steps before a change of mesh are of the mesh it used before, and so are all
        of them while its mesh state is of another mesh (a change of mesh not recorded yet)"""
        h = rt.reg().history_for(u)
        if h is None or _MESH_OF.get(u, ptr) != ptr:
            return False
        es = h.entries
        key = (id(h), h.cursor, len(es), es[-1].meta.get("seq") if es else None)
        w = _WALKS.get(u)
        if w is None or w[0] != key:
            w = _WALKS[u] = [key, None, None]
        i = 1 if applied else 2
        if w[i] is None:
            w[i] = _mesh_steps(es, h.cursor, applied)
        return w[i]

    def owner(ptr, us, keep):
        # the object whose history holds this mesh's steps up to its cursor (the owner kept first), then the owner
        # kept (while it uses the mesh), then (D45) the one whose history holds any, then the first by name. So an
        # owner that took over at a delete gives the mesh back when Blender's undo of the delete brings the object
        # that recorded it back (its own steps undone first). Read lazily: each walk is users x steps (#156)
        us = sorted(us, key=lambda t: (t[1] != keep, t[0]))
        for _n, u, _o in us:
            if records_mesh(u, True, ptr):
                return u
        if us[0][1] == keep:
            return keep
        return next((u for _n, u, _o in us if records_mesh(u, False, ptr)), us[0][1])
    for ptr, us in users.items():
        keep = _MESH_OWNER.get(ptr)
        uid = us[0][1] if len(us) == 1 else owner(ptr, us, keep)
        ob = next(o for _n, u, o in us if u == uid)
        mine, h = rt._STATES.get(uid), rt.reg().history_for(uid)
        # a state of another mesh waits until Edit Mode is left: the switch (#157) is a step of the operation then
        waits = ob.mode == "EDIT" and (uid in _MESH_OF or h is not None and _of_another_mesh(h))
        if uid in kept or (ob.mode == "EDIT" and not waits and keep in (None, uid) and mine is not None
                           and mine.counts):
            _MESH_OF[uid] = ptr     # #643: in Edit Mode a baseline isn't read over: what changed since has no step yet
        elif _MESH_OF.get(uid) != ptr and not waits:
            # #643: in Edit Mode too: the operator that leaves it may change the mesh before it is looked at again
            ahead = next_switch(h, uid, h.cursor) if h is not None and read is None else None
            if ahead is None and read is None and mine is not None and mine.counts and h is not None \
                    and (_of_another_mesh(h) or _left_now(h, mine, ob)):
                # #157: its history holds another mesh's steps (before a change of mesh): the switch of its mesh state
                # is a step of this operation (_commit), so going back past it plays them on that mesh's state
                _SWITCHES[uid] = mine.to_snapshot()
                _DIRTY.setdefault(uid, _now())
            old = rt._STATES.get(keep) if keep not in in_use and _MESH_OF.get(keep) == ptr else None
            step = h.step(ahead) if ahead is not None else None
            if step is not None:        # #157: back before its switch, the mesh is as that switch left it
                s = step.extra[SNAPSHOTS_KEY]["after"]
                old = MeshState(s.counts, s.arrays)
            if old is not None and old.counts:
                # D189: the owner is gone (deleted): its successor starts from the mesh as the owner
                # recorded it and compares the mesh at the next commit, so a change no step holds yet
                # (a visit through the successor that the same operation ended) becomes its step
                s = old.to_snapshot()
                rt._STATES[uid] = MeshState(s.counts, s.arrays, mine.values if mine is not None else None)
                _MESH_DIRTY.add(uid)
            else:
                # D44: it records a mesh it didn't before (Make Single User, a duplicate that was never
                # an owner): its state starts from that mesh as it is
                if ob.mode == "EDIT" and not rt.is_paused(uid):
                    rt.refresh_state_any_mode(ob)
                else:
                    rt.ensure_state(ob, refresh=True)
                if read is not None:
                    read.add(uid)
            _MESH_OF[uid] = ptr
        elif ptr in _MESH_NEW and _MESH_OF.get(uid) == ptr and ob.mode == "OBJECT":
            # #643: an object a jump brought back: its mesh was changed before anything looked who records it
            _MESH_DIRTY.add(uid)
            _DIRTY.setdefault(uid, _now())
        owners[ptr] = uid
    owned = set(owners.values())
    # D190: a user whose mesh another object records has a stale state of it, so owning it again (D187) reads it
    # (D44, D189). A deleted or untracked object keeps its entry: D189 and Changes While Off start from its state
    for u in [u for u in _MESH_OF if u in in_use and u not in owned]:
        del _MESH_OF[u]
    _MESH_NEW.clear()
    _MESH_OWNER.clear()
    _MESH_OWNER.update(owners)
    _MESH_USERS.clear()
    _MESH_USERS.update({ptr: [uid] for ptr, uid in owners.items()})


def mesh_owned_elsewhere(ob) -> bool:
    """True for a tracked object whose mesh is recorded by another object (a linked duplicate)."""
    me = getattr(ob, "data", None)
    if getattr(ob, "type", None) != "MESH" or me is None:
        return False
    owner = _MESH_OWNER.get(me.as_pointer())
    return owner is not None and owner != idmap.uid_of(ob)


def linked_meshes() -> set:
    """The meshes that two objects use, there or away, recorded or not. What is held of a deleted one isn't played on then
    (#1060): the copy that stayed can have strokes of its own on it. Asked of the record, then of the file for
    the objects it has no mesh of: the slider takes none of those away, so it's the same at every place."""
    seen: set = set()       # asked once for a whole commit or jump: it goes over every object
    uses = {u: s.values.get(("rna", "data")) for u, s in list(_rt()._STATES.items())}
    rest = [idmap.uid_of(o.data) for o in bpy.data.objects if o.type == "MESH" and not uses.get(idmap.uid_of(o))]
    return {mu for mu in [*uses.values(), *rest] if mu and (mu in seen or seen.add(mu))}


def mesh_owner_name(ob) -> str | None:
    me = getattr(ob, "data", None)
    owner = _MESH_OWNER.get(me.as_pointer()) if me is not None else None
    o = idmap.find(owner) if owner else None
    return o.name if o is not None else None


def _mesh_busy(ob) -> bool:
    """Another object is editing, sculpting or painting this object's mesh right now: its mesh is
    checked when that ends (D39; reading it in the middle of an Edit Mode visit reads edit layers)."""
    me = ob.data
    if getattr(me, "is_editmode", False):
        return True
    try:
        return any(o is not ob and o.data == me and o.mode != "OBJECT" for o in bpy.context.view_layer.objects)
    except Exception:
        return False


def baseline(idb, uid: str | None = None, refresh: bool = False, _mesh_read: bool = False) -> MeshState:
    """The recorded values of a datablock (read from Blender the first time, or on refresh). A mesh
    object also gets a baseline of its mesh (to record Object Mode changes such as Apply).
    _mesh_read: its mesh state was read a moment ago with nothing changed since (prime)."""
    uid = uid or idmap.uid_of(idb, create=True)
    if not _mesh_read and isinstance(idb, bpy.types.Object) and idb.type == "MESH" and idb.mode != "EDIT":
        cur = _rt()._STATES.get(uid)
        if refresh or cur is None or not cur.counts:
            _rt().ensure_state(idb, refresh=True)
    st = _state(uid)
    if refresh or not st.values:
        st.values = capture(idb)
        if isinstance(idb, bpy.types.Scene):
            refresh_bodies(idb)
    return st


# ----------------------------------------------------------------------------- recording
@guard.guarded("datarec")
def on_update(depsgraph) -> None:
    """depsgraph_update_post: remember which tracked datablocks changed."""
    uids = tracked_uids()
    if not uids:
        adapters.forget_materials()
        return
    with contextlib.suppress(Exception):
        if bpy.context.screen is not None and bpy.context.screen.is_animation_playing:
            adapters.forget_materials()
            return            # playback changes animated values every frame; nothing to record
    now = _now()
    scenes = _scene_uids_in(uids)
    mats = (bpy.types.Material, bpy.types.NodeTree, bpy.types.World)
    users = None
    for u in depsgraph.updates:
        idv = u.id
        orig = getattr(idv, "original", idv)
        adapters.value_changed(orig)          # D117: its kept settings are read again
        if orig.session_uid not in adapters.drivers.STOOD and getattr(orig, "animation_data", None) is not None:
            adapters.animated_slots(orig)     # just shown again: what stands now is nobody's change, the next one is (#944)
        if isinstance(orig, bpy.types.Action):      # a key changed without an operator: Blender doesn't say who plays it
            users = users or bpy.data.user_map()    # once: every call reads the whole file
            who, new = set(), {orig}
            while new:                              # up to the objects and scenes, by way of a light, a material, shape keys
                who |= new
                new = {y for x in new if not isinstance(x, (bpy.types.Object, bpy.types.Scene)) for y in users.get(x, ())} - who
            _DIRTY.update((ou, now) for ou in map(idmap.uid_of, who) if ou in uids)
        if isinstance(orig, mats):
            ou = adapters.material_changed(orig)   # D112: its object records it
            if ou in uids:
                _DIRTY[ou] = now
            continue
        uid = idmap.uid_of(orig)
        for ou in (uid, adapters._MAT_OWNER_OF.get(orig.session_uid)):      # #780: or the object that records it
            if ou in uids:
                _DIRTY[ou] = now
        if isinstance(orig, bpy.types.Mesh) and u.is_updated_geometry:
            if orig.as_pointer() not in _MESH_USERS:
                _MESH_NEW.add(orig.as_pointer())
            for ou in _MESH_USERS.get(orig.as_pointer(), ()):
                if ou in uids:
                    _MESH_DIRTY.add(ou)
                    _DIRTY[ou] = now
        if scenes and isinstance(orig, (bpy.types.Object, bpy.types.Collection, bpy.types.Scene)):
            for su in scenes:
                _DIRTY[su] = now
            if isinstance(orig, bpy.types.Object) and uid is not None:
                _BODY_DIRTY.add(uid)
    if _DIRTY and max(_DIRTY.values()) == now:
        _note_update(now)


_SCENE_UIDS: set = set()


def _local_scene_ids() -> set:
    out = set()
    try:
        for sc in bpy.data.scenes:
            if sc.library is None:
                u = sc.get(idmap.UID_PROP)
                if isinstance(u, str):
                    out.add(u)
    except Exception:
        return None
    return out


def _scene_uids_in(uids) -> list:
    """[u for u in uids if _is_scene_uid(u)], reading the scenes once."""
    local = _local_scene_ids()
    if local is None:
        return [u for u in uids if _is_scene_uid(u)]
    return [u for u in uids if u in _SCENE_UIDS or (u in local and _is_scene_uid(u))]


def _is_scene_uid(uid: str) -> bool:
    if uid in _SCENE_UIDS:
        return True
    # find() only returns a local datablock that carries this id: if no local scene does, it can't
    # be a scene (a few scenes to look at instead of a search of every object, mesh, ...)
    with contextlib.suppress(Exception):
        if not any(sc.library is None and sc.get(idmap.UID_PROP) == uid for sc in bpy.data.scenes):
            return False
    idb = idmap.find(uid)
    if isinstance(idb, bpy.types.Scene):
        _SCENE_UIDS.add(uid)
        return True
    return False


def refresh_bodies(scene, only=None) -> None:
    """Keep the bodies of the scene's objects current (all of them, or the given uids)."""
    for ob in scene.objects:
        if rigmark.is_rig(ob):
            continue          # Hindsight's own Movie Mode objects: no id, no body
        u = idmap.claim(ob)
        if u and (only is None or u in only):
            try:
                _BODIES[u] = _pack_body(adapters.object_body(ob))
            except Exception as e:
                log.error_once(("body", str(e)), f"could not read an object's details: {e}", e)


def _pack_body(body):
    """A body is kept as marshal bytes (less than half the memory of the dict; it's read back only
    when its object is deleted or added). Values that marshal can't take keep the dict."""
    try:
        return marshal.dumps(body, 2)
    except Exception:
        return body


def _body(uid):
    """The body kept for uid (a new dict, equal to the one read from Blender), or None."""
    b = _BODIES.get(uid)
    if isinstance(b, bytes):
        return marshal.loads(b)
    return b


def _mesh_snapshot(uid, body, through, by_mesh):
    """(a snapshot of the mesh behind a body, _mesh_rest of it) while the mesh datablock still exists. by_mesh: {} for
    a whole look, filled here once: the uid of a mesh -> the objects that have it."""
    if not isinstance(body, dict) or body.get("type") != "MESH" or not body.get("data"):
        return None
    me = idmap.find(body["data"])
    if me is None:
        # #360: the mesh was deleted, and its objects with it: as the object that records it last read it. Only an
        # owner has a _MESH_OF; of two (one deleted before, and its successor) the one with the newest step of a mesh
        def newest(u):
            h = _rt().reg().history_for(u)
            return next((e.meta.get("seq") or 0 for e in reversed(h.entries[:h.cursor])
                         if e.target == u and e.meta.get("kind") != DATA), -1) if h is not None else -1
        if not by_mesh:
            for u, s in _rt()._STATES.items():
                if s.counts:
                    by_mesh.setdefault(s.values.get(("rna", "data")), []).append(u)
        have = [(u in _MESH_OF, newest(u), u) for u in by_mesh.get(body["data"], ())]
        if not have:
            return None
        s = _state(max(have)[2])        # False: it had more than a snapshot holds, only finish_remade can give it back
        return s.to_snapshot(), False if any(
            v for (_a, p), v in s.values.items() if p == "shapekeys" or p != adapters.DATA_PREFIX + adapters.DATA_VALUES
            and p.startswith((adapters.DATA_PREFIX, adapters.SK_PREFIX))) else None
    from . import meshio
    snap = meshio.read_snapshot(me)
    st = _rt()._STATES.get(uid) if uid not in _MESH_DIRTY and _MESH_OF.get(uid) == me.as_pointer() else None
    return snap, _mesh_rest(me, snap, through, st)


def _extras(ob, me, snap, st) -> dict:
    """The weights and shape key positions of me: the arrays of st, what is recorded of it, when that has them all
    (reading a million vertices' weights takes seconds), else read. Not copied: read-only from now on, so a later
    change of the state takes its own copy (MeshState._ensure)."""
    from . import meshio
    keys = me.shape_keys.key_blocks if me.shape_keys else ()
    want = [meshio.vg_key(g.name) for g in ob.vertex_groups] + [meshio.sk_key(i, k.name) for i, k in enumerate(keys)]
    if st is not None and st.counts == snap.counts and all(k in st.light for k in want):
        for k in want:
            st.light[k].flags.writeable = False
        return {k: st.light[k] for k in want}
    return meshio.read_extras(ob, me)


def _mesh_rest(me, snap, through, st=None) -> list:
    """#163: what a mesh nothing saves has besides geometry: its materials (references), custom properties and shape
    key list (values), D220: how it and its shape keys play their actions (the actions as references, like the
    materials), D222: the Key's id (drivers that read the Key find it by this), #497: its vertex group and UV map
    lists and active colours. The keys' positions and, D211, the weights go into snap (from st if it has them),
    unless snap is None (it has them)."""
    keys = me.shape_keys
    ob = through(me)
    if snap is not None:
        snap.arrays.update(_extras(ob, me, snap, st))
    lists = adapters.group_lists(ob)
    cols = me.color_attributes
    return [[adapters.ref_of_material(m) for m in me.materials], adapters.id_props(me),
            adapters.shape_key_list(keys) if keys else None, adapters.anim_values(me),
            adapters.anim_values(keys) if keys else None, idmap.ref_of(keys),
            {**lists,
             "colours": [cols[i].name if 0 <= i < len(cols) else None
                         for i in (cols.active_color_index, cols.render_color_index)]}]


def _operation_running(own: bool = False) -> bool:
    """Another add-on's operator can run for the whole session: it holds nothing back (_settle_time knows of it).
    own: Hindsight's don't count either."""
    guest, now = {}, _now()
    try:  # runs every timer tick: a try costs nothing, suppress costs a context manager
        for win in bpy.context.window_manager.windows:
            for op in getattr(win, "modal_operators", ()):
                name = op.bl_idname
                if name.startswith(_PASSIVE_PREFIXES):
                    continue
                made = getattr(bpy.types, name, bpy.types.Macro)    # only those made in Python; a macro runs Blender's own
                if issubclass(made, bpy.types.Macro) or not own and name.startswith("HINDSIGHT_OT_"):
                    _CLOCK["own"] = True
                    return True
                guest[name] = now
    except Exception:
        pass
    # one that ends and starts again within a second is the same helper, not a drag that begins
    _CLOCK["new"] |= any(now - _CLOCK["seen"].get(n, 0) > 1 for n in guest.keys() - _CLOCK["guest"].keys())
    _CLOCK["guest"] = guest
    _CLOCK["seen"].update(guest)
    return False


def _ops_marker():
    try:
        ops = bpy.context.window_manager.operators
        n = len(ops)
        return (n, ops[-1].as_pointer() if n else 0)
    except Exception:
        return None


# R048: Blender's own operators that change only which objects or elements are selected (and which is
# active). The recorder doesn't record selection, so when one of these ends, the objects it can have
# touched (selected, active, updated) are read instead of every recorded object, and Edit Mode reads
# no mesh (Blender's Edit Mode mesh is converted for that, 44 ms at 300,000 vertices). Each name is
# a built-in selection operator; one that can also change data (Select Mode changes the tool
# settings, Shortest Path can mark seams) is not here.
_SELECT_ONLY = frozenset({
    "VIEW3D_OT_select", "VIEW3D_OT_select_box", "VIEW3D_OT_select_circle", "VIEW3D_OT_select_lasso",
    "OBJECT_OT_select_all", "OBJECT_OT_select_random", "OBJECT_OT_select_by_type", "OBJECT_OT_select_grouped",
    "OBJECT_OT_select_linked", "OBJECT_OT_select_mirror", "OBJECT_OT_select_more", "OBJECT_OT_select_less",
    "OBJECT_OT_select_pattern", "OBJECT_OT_select_camera", "OBJECT_OT_select_hierarchy",
    "MESH_OT_select_all", "MESH_OT_select_more", "MESH_OT_select_less", "MESH_OT_select_linked",
    "MESH_OT_select_linked_pick", "MESH_OT_select_random", "MESH_OT_loop_select", "MESH_OT_edgering_select",
    "MESH_OT_select_similar", "MESH_OT_select_similar_region", "MESH_OT_select_nth",
    "MESH_OT_select_non_manifold", "MESH_OT_select_loose", "MESH_OT_select_interior_faces",
    "MESH_OT_select_face_by_sides", "MESH_OT_select_axis", "MESH_OT_select_mirror", "MESH_OT_region_to_loop",
    "MESH_OT_loop_to_region", "MESH_OT_select_ungrouped", "MESH_OT_loop_multi_select",
    "MESH_OT_select_by_attribute", "MESH_OT_select_by_pole_count",
})


def _last_op_kind(prev):
    """"select" (R048: one of _SELECT_ONLY), "transform" (R050: a TRANSFORM_OT_ operator: move, rotate,
    scale, slide... They change topology only through Auto Merge, which always changes the element
    counts) or None, when exactly one operator ended since the marker `prev`. Two or more, or a list
    that can't be told apart, are None: everything is read, as for any operator."""
    if prev is None:
        return None
    info = _last_ops_info()
    if info is None:
        return None
    idname, before_last, n = info
    if prev[0] == 0:
        if n != 1:
            return None
    elif not before_last or before_last != prev[1]:
        return None
    if idname in _SELECT_ONLY:
        return "select"
    if isinstance(idname, str) and idname.startswith("TRANSFORM_OT_"):
        return "transform"
    return None


def _selected_uids() -> set:
    """The recorded objects that are selected or active (all recorded ones if that can't be read)."""
    tracked = tracked_uids()
    try:
        vl = bpy.context.view_layer
        obs = [o for o in vl.objects if o.select_get()]
        act = vl.objects.active
        if act is not None:
            obs.append(act)
    except Exception:
        return tracked
    out = set()
    for o in obs:
        u = idmap.uid_of(o)
        if u in tracked:
            out.add(u)
    return out


def _last_ops_info():
    """(idname of the operator that ended last, pointer of the one before it or 0, how many are
    listed), or None."""
    try:
        ops = bpy.context.window_manager.operators
        n = len(ops)
        if not n:
            return None
        return (ops[-1].bl_idname, ops[-2].as_pointer() if n > 1 else 0, n)
    except Exception:
        return None


def _last_label(default: str = "Change") -> str:
    with contextlib.suppress(Exception):
        ops = bpy.context.window_manager.operators
        if len(ops):
            return ops[-1].bl_label or default
    return default


@guard.guarded("datarec")
def tick(flush: bool = False) -> None:
    """Called from the runtime timer: commit when an operation has ended. When an operator finishes,
    every tracked datablock is compared (some operators, such as hiding in the viewport, don't send
    the object an update); otherwise only those that changed, once changes settle. flush (before a
    jump, which runs suspended): changes are recorded without waiting for them to settle."""
    rt = _rt()
    keyed.look()
    if not flush and (rt._SUSPEND[0] or _operation_running()):
        return
    idle = not any_tracked()
    if not idle:
        adapters.objects.note_unheld(_rt()._GEN[0])
        check_exclusion()
        if _OPENED[0]:
            _OPENED[0] = False
            for x in [x for u in tracked_uids() for x in _blocks(idmap.find(u))]:
                adapters.animated_slots(x)
    marker = _ops_marker()
    # an operator ending adds itself to the list; a list that only got emptied is the undo step a UI
    # drag or click pushed (Blender clears the list then): no operation ended, the settle path records it
    finished = (marker is not None and marker != _OPS["marker"] and _OPS["marker"] is not None
                and marker[0] > 0)
    if marker is not None and _OPS["marker"] is None:
        _OPS["marker"] = marker
    if not _DIRTY and not finished:
        return
    settled = bool(_DIRTY) and (flush or _now() - max(_DIRTY.values()) >= _settle_time())
    if finished and not settled and _DIRTY and _CLOCK["guest"] and not _CLOCK["own"]:
        return      # never seen running: the other add-on's operator may call it at every mouse move
    if finished or settled:
        prev = _OPS["marker"]
        _OPS["marker"] = marker
        if idle:
            # nothing is recorded: what finish_operation or commit would leave behind, without
            # reading anything (no evaluation, no walk over the objects)
            _DIRTY.clear()
            _MESH_OWNER.clear()
            _MESH_USERS.clear()
            _MESH_NEW.clear()
            return
        if finished:
            kind = _last_op_kind(prev)
            finish_operation(_last_label(), select_only=kind == "select", topology=kind != "transform")
        else:
            refresh_mesh_users()
            commit(label="Change", uids=None, mesh=True, settled=True)


def finish_operation(label: str, select_only: bool = False, topology: bool = True) -> list:
    """What happens when an operator has finished: everything it changed is recorded as one
    operation (the scene, object data, meshes, every object in Edit Mode: one position on the
    global timeline, D52 and D58). Tests call this for what the timer does.

    select_only (R048): the operator only changed the selection. The selected, active
    and updated datablocks are compared (a setting that doesn't tell the depsgraph is read again on
    the selected and active objects, as for any operator, D117); the rest, and Edit Mode's mesh, wait
    for the next operator, which reads everything.

    topology False (R050, a move, rotate or scale): Edit Mode compares the element counts but doesn't
    read the edges and corners again."""
    rt = _rt()
    check_exclusion()
    refresh_mesh_users()
    adapters.forget_selected_values()     # D117
    adapters.forget_loose_groups()        # D133
    adapters.forget_loose_data()          # D151
    # D32: the timer can run before Blender has evaluated what the operator changed; evaluate now,
    # so its mesh update is seen in this step and not left for a later one
    with contextlib.suppress(Exception):
        bpy.context.view_layer.update()
    rt.OP_GROUP[0] = [None]
    try:
        uids = (_selected_uids() if select_only else tracked_uids()) | set(_DIRTY)
        steps = commit(label=label, uids=uids, mesh=True)
        if not select_only:
            _edit_step(label, deep=topology)
    finally:
        rt.OP_GROUP[0] = None
    return steps


def _edit_step(label: str, deep: bool = True) -> None:
    """Edit Mode step by step: the operation that just finished, on every recorded object in Edit Mode
    (D52: with several objects in Edit Mode, each gets its step, as one operation)."""
    rt = _rt()
    active = rt._active()
    try:
        editing = [o for o in bpy.context.view_layer.objects if o.mode == "EDIT" and o.type == "MESH"]
    except Exception:
        editing = [active] if active is not None else []
    editing.sort(key=lambda o: o != active)          # the active object first
    for obj in editing:
        if rt.edit_steps_on(obj) and adapter_ok("edit_steps"):
            try:
                rt.commit_edit(obj, label, deep=deep)
            except Exception as e:
                _adapter_failed("edit_steps", e, "capture")
                break


_STRICT_SAME = _ENGINE.same_values    # R070: exact types, floats by bits, dicts in the same key order


def _same_values(old: dict, new: dict) -> bool:
    """True only if the two value dicts are identical: same keys, same types, floats bit for bit (marshal writes a float's 8 bytes; version 2 never shares objects). Then
    _diff finds nothing. False says nothing: _diff decides."""
    if len(old) != len(new):
        return False
    try:
        # R070: the engine's strict comparison walks both dicts at once (a value that is the same
        # object on both sides is equal at once). True means marshal would find them equal too;
        # False (another key order, a type it doesn't know, a real change) says nothing, and the
        # marshal compare below decides as before
        if _STRICT_SAME(old, new):
            return True
        if old.keys() != new.keys():
            return False
        # a value that is the same object on both sides (kept records: a material's until the
        # material changes, D112; settings until their datablock changes, D117) is the same value:
        # only the others are compared
        ks = [k for k, v in new.items() if old[k] is not v]
        return marshal.dumps([old[k] for k in ks], 2) == marshal.dumps([new[k] for k in ks], 2)
    except Exception:
        return False


def _fast_diff_ok() -> bool:
    """_same_values may stand in for _diff only while every adapter compares exactly (the base
    Adapter.changed); an adapter with its own comparison always goes through _diff."""
    base = adapters.Adapter.changed
    for a in adapters.ADAPTERS.values():
        fn = getattr(a.changed, "__func__", None)
        if fn is not base and not getattr(fn, "equal_means_unchanged", False):
            return False
    return True


_LEFT: dict = {}     # datablock -> {key: what a driver of it that broke by itself left there}


def _driver_broke(uid: str, st, changes: dict, hidden: dict) -> None:
    """Whose a value is, the record says: ANIMATED the driver's, a number the person's. A driver that breaks by itself or
    runs again is no step, another value than it left is. (A number no driver gave back is of a file from before #715.)"""
    for k, (a, b) in hidden.items():
        left = _LEFT.setdefault(uid, {})
        was, now = (repr(v).count(adapters.ANIMATED) for v in (a, b))
        if k in left and now <= was and adapters.ADAPTERS[k[0]].changed(k[1], left[k], b):
            changes[k], left[k] = (a, b), a
        elif k in left or now < was:
            left[k] = b
            if now > was:
                st.values[k] = b


def _diff(old: dict, new: dict, hidden: dict | None = None) -> dict:
    """(adapter, path) -> (old, new) for every value that differs (MISSING on a side it lacks). An
    adapter that is switched off (after an error) is left out: its values aren't read any more,
    which isn't a removal. hidden: gets the differences that are only a driver's or an animation's."""
    out, hidden = {}, {} if hidden is None else hidden
    failed = set()
    exact = _fast_diff_ok()
    dumps = marshal.dumps
    for k in set(old) | set(new):
        aid = k[0]
        if aid in failed or not adapter_ok(aid):
            continue
        a, b = old.get(k, MISSING), new.get(k, MISSING)
        if a is MISSING and b is MISSING:
            continue
        if k[1].startswith("body:"):
            continue        # stored with creation and deletion steps, never read back from Blender
        if b is MISSING:
            kd = adapters.kind_of(*k)
            if kd is not None and not adapters.kind_on(kd):
                continue    # a kind switched off isn't read; that isn't a removal (a path of no kind is always read: D152)
        if a is b:
            continue        # the same object: unchanged
        if exact and a is not MISSING and b is not MISSING:
            try:
                if dumps(a, 2) == dumps(b, 2):
                    continue    # identical (see _same_values): the adapter would find no change
            except Exception:
                pass
        if (whole := known(a, b, k[1])) is not a:
            a = old[k] = whole      # what a record from an older version doesn't hold: known from now on, no change
        try:
            changed = a is MISSING or b is MISSING or adapters.ADAPTERS[aid].changed(k[1], a, b)
        except Exception as e:
            _adapter_failed(aid, e, "diff")
            failed.add(aid)
            continue
        (out if changed else hidden)[k] = (a, b)
    if any(_plays(k[1]) for k in out.keys() - _moves_only(out)):       # (another object records the action now: no change)
        # #681, #682: a value that a driver or a keyframe takes over or gives back goes with the step that does it
        out.update((k, ch) for k, ch in hidden.items() if not adapters.same(*ch, k[1]))
        hidden.clear()
    if failed:
        out = {k: v for k, v in out.items() if k[0] not in failed}
    return out


_OPENED = [False]     # a file was just opened: what stands in it is nobody's change (#944)
_HELD: dict = {}      # datablock -> {key: the frame it was changed at by hand, over its keyframes (None: played away)}


def _here() -> tuple:
    """The frame, and how often Blender has played one."""
    return bpy.context.scene.frame_current_final, adapters.drivers.PLAYS[0]


def _forget_read() -> None:
    for c in (adapters._VAL_CACHE, adapters._MAT_CACHE, adapters._OBMAT_CACHE, adapters._EXT_CACHE, adapters._BONES_CACHE, adapters._GEOM_CACHE):
        c.clear()


def _blocks(idb) -> list:
    """The datablocks whose values are recorded with this one."""
    out = [idb, getattr(idb, "data", None), getattr(getattr(idb, "data", None), "shape_keys", None), getattr(idb, "node_tree", None)]
    for s in getattr(idb, "material_slots", ()):
        out += [s.material, getattr(s.material, "node_tree", None)]
    return [x for x in out if getattr(x, "animation_data", None) is not None]


def _typed(idb) -> dict:
    """What stands changed by hand over its keyframes: key -> its record if it were played (#944)."""
    if not any(x.session_uid in adapters.drivers.BY_HAND for x in _blocks(idb)):
        return {}
    _forget_read()
    now, adapters.drivers.PLAIN[0] = capture(idb), True
    try:
        _forget_read()
        was = capture(idb)
    finally:
        adapters.drivers.PLAIN[0] = False
        _forget_read()
    return {k: was[k] for k, v in now.items() if k in was and was[k] != v}


def _by_hand(uid, idb, st, new, changes, hidden) -> None:
    """A keyed value changed by hand is a step, once (#944); what the animation plays over it is none, but the next step holds it."""
    now, held, at = _typed(idb), _HELD.get(uid, {}), _here()
    for k in [k for k in now if k in new]:
        if held.get(k) != at or k in hidden:
            changes[k] = (st.values.get(k, now[k]), new[k])
            hidden.pop(k, None)
            _RECENT.pop(uid, None)      # (it goes on with no step before it: that one may have set the key)
    dg = bpy.context.view_layer.depsgraph
    back = at in held.values() and all(x.evaluated_get(dg).is_evaluated for x in _blocks(idb))     # (nothing was played since: a hand set it back to what its curve gives)
    for k in held.keys() & new.keys() - now.keys() - changes.keys():
        if (changes or back and held[k] == at) and st.values.get(k, new[k]) != new[k]:
            changes[k] = (st.values[k], new[k])
            hidden.pop(k, None)
    held = {**({} if changes else dict.fromkeys(held)), **dict.fromkeys(now, at)}
    _HELD.pop(uid, None)
    if held:
        _HELD[uid] = held


def _plays(path: str) -> bool:
    """A recorded value that says what is animated: the drivers and the action played, or an action's keys."""
    return path.startswith((adapters.ACT_PREFIX, adapters.WORLDP_PREFIX)) or adapters.assignment_path(path)


def _data_diff(old: dict, new: dict) -> dict:
    """_diff without the values that only come and go with ownership (see _owner_moves): after
    Blender's undo another object can own a shared mesh than when the history was made."""
    out = _diff(old, new)
    for k in _moves_only(out):
        del out[k]
    return out


def _moves_only(changes: dict) -> list:
    """The keys of changes that only come and go with ownership. An action that appears or goes
    while the object starts or stops playing one (the first keyframe, D120) is a change of its own, and so
    is a material put in or taken out of the slots (D163: made with a slot, it goes back with it; D188)."""
    assigned = any(k[0] == "object" and adapters.assignment_path(k[1]) for k in changes)
    # D163 only for a material put in or taken out of the slots: one in them on both sides that an
    # object starts or stops recording changed owner (a stale owner's values after a jump, say)
    old, new = ({m for row in v[:-1] for m in row[1:] if m} if v is not MISSING else set()
                for v in changes.get(("object", "slots"), (MISSING, MISSING)))
    slotted = old ^ new
    return [k for k, (a, b) in changes.items()
            if (a is MISSING or b is MISSING) and adapters.owned_path(k[0], k[1])
            and not (assigned and k[1].startswith(adapters.ACT_PREFIX))
            and not (k[1].startswith(_MAT_PATHS) and k[1].split(":", 1)[1].split("|", 1)[0] in slotted)]


_MAT_PATHS = (adapters.MAT_PREFIX, adapters.MATP_PREFIX, adapters.MATA_PREFIX)


def _owner_moves(st, changes: dict, uid: str) -> None:
    """Values an object records for data it owns (its mesh's properties, the materials it records)
    come and go with the ownership: another user deleted, a material put in a slot. That isn't a change
    of the data, so it only becomes the new baseline (no step)."""
    for k in _moves_only(changes):
        a, b = changes.pop(k)
        if b is MISSING:
            st.values.pop(k, None)
            if k == _SETTINGS:
                _KEPT.setdefault(uid, [a, a, None])
        else:
            st.values[k] = b


def _mesh_step(ob, uid: str, label: str):
    """What an Object Mode operation (Apply, Shade Smooth, Set Origin, ...) changed on a tracked
    object's mesh, as an unsaved Step, or None."""
    rt = _rt()
    st = rt._STATES.get(uid)
    me = ob.data
    if st is not None and mesh_owned_elsewhere(ob):
        # #164: it left the mesh its state is of for one another object records (#156): the step is of the mesh it
        # leaves (extra["mesh"] LEFT), never of this one compared with that state, which stays of the mesh it leaves
        was = st.values.get(("rna", "data"))
        left = idmap.find(was) if isinstance(was, str) else None
        if left is not me:
            h = rt.reg().history_for(uid)
            if not isinstance(left, bpy.types.Mesh) or left.is_editmode or not st.counts or rt._blocking(ob) \
                    or h is not None and _left_since_mesh_step(h, uid):
                return None     # D203: also when its state is of a mesh an earlier change of mesh left
            me = left
    if st is None or not st.counts or rt.is_excluded(ob) or rt._blocking(ob):
        rt.ensure_state(ob, refresh=True)                 # Multires and Dyntopo pause recording
        return None
    deep = uid in _SHOWN or ("corners" if len(me.vertices) <= OBJECT_DEEP_MAX else False)      # (as _on_undo compared it)
    return rt._observe(ob, st, True, label, "OBJECT", me=me, deep=deep)


_SHOWN: dict = {}     # #1018: uid -> (values, mesh step) as Blender's undo left it, where no step beside the slider is


def as_shown(uid: str, vals: dict, step, seen: bool = True) -> bool:
    """Is it still as Blender's undo left it? Then no step: its next change, or a move of the slider, holds what differs.
    seen: its mesh was compared, so no step means it is as the history holds it, which an act brought back."""
    was, rt = _SHOWN.pop(uid, None), _rt()
    if was and not _data_diff(was[0], vals) and (
            not seen or step is was[1] or step and was[1] and rt._inverse_matches(step, was[1], _state(uid), False)):
        _SHOWN[uid] = was
        return True
    if was and was[1] and step is None:
        rt._DIRTY[uid] = 0.0                # a value changed in a sculpt mode: the mesh's difference is the next step
    return False


def keep_shown() -> None:
    """Before the slider moves: what Blender's undo showed and no step holds becomes one step at the end."""
    rt = _rt()
    uids = [u for u in _SHOWN if (h := rt.reg().history_for(u)) is not None and h.cursor == len(h.entries)]
    _SHOWN.clear()
    if uids:
        rt.OP_GROUP[0] = [None]
        try:
            for u, ob in zip(uids, map(idmap.find, uids)):
                if getattr(ob, "mode", "OBJECT") != "OBJECT" or not uid_tracked(u):      # not tracked: Record "Sculpting only"
                    rt.commit(ob, "Undo in Blender", full=True)
            _MESH_DIRTY.update(uids)
            commit("Undo in Blender", uids)
        finally:
            rt.OP_GROUP[0] = None


@guard.guarded("datarec")
def flush_pending() -> bool | None:
    """#107: an operator that ended since the timer last ran, or a change still waiting to settle, is
    recorded before a jump moves any history. Kept for later, it would count as made at the new
    position and throw away every step after it. #309: True when one still waits for memory: no jump then."""
    _WAITS.clear()
    tick(flush=True)
    if _KEPT and not adapters._movie_playing():
        _after_movie(True)
    return bool(_WAITS)


_SETTINGS = ("scene", "settings")
_KEPT: dict = {}     # scene -> [its settings when Movie Mode went on, what the history holds, those a frame removed it with]


def _after_movie(jump: bool = False) -> None:
    """#989: no frame has a hold on these scenes' settings any more: Movie Mode is off, whichever way, or it is on in another
    scene and everything stands at the end, or the person moves the slider. What they changed meanwhile is one step at the end."""
    rt, changed, now = _rt(), {}, {}
    jump = jump or not any(map(adapters._movie_on, bpy.data.scenes)) or all(h.cursor == len(h.entries) for h in rt.reg().histories.values())
    for uid in [u for u in _KEPT if jump and not adapters._movie_on(idmap.find(u))]:
        (was, _held, gone), sc = _KEPT[uid], idmap.find(uid)
        now[uid] = new = gone if sc is None else adapters.scene_settings(sc)
        if new and all(_diff({_SETTINGS: _own(v, new)}, {_SETTINGS: new}) for v in (was, _state(uid).values.get(_SETTINGS)) if v):
            changed[uid] = new
    try:
        if changed:
            with idmap.frame():
                _commit("Change", None, True)       # what else waits is of the place shown
            for uid in filter(idmap.find, changed):
                _state(uid).values[_SETTINGS] = _KEPT[uid][1]
            rt.goto._movie = True                   # the settings stay as they are on the way
            with rt.suspended():
                rt.global_goto(bpy.context, len(rt._groups(frozenset(rt._visible_uids()))))
    finally:
        rt.goto._movie = False
        held = {uid: _KEPT.pop(uid)[1] for uid in now}
    for uid in filter(idmap.find, now):
        _state(uid).values[_SETTINGS] = _own(held[uid], now[uid]) if uid in changed else now[uid]
    if changed:
        with idmap.frame():
            _commit("Change", list(changed), True)


def kept(uid: str) -> dict:
    """#989: for a file saved with Movie Mode on: the settings from before, so a change made meanwhile is a step after opening."""
    return {_SETTINGS: _KEPT[uid][0]} if uid in _KEPT else {}


def _own(old: dict, now: dict) -> dict:
    """old with what Movie Mode sets itself (camera, frame range, Lock Interface, the action its keys made) as it is now."""
    act = now.get("anim") or {}         # Hindsight's own curves are never read: an action it made for them looks empty
    if not any((old.get("anim") or {}).values()) and any(k.startswith(adapters.ACT_PREFIX) for k in act) \
            and not any(v.get("fcurves") for v in act.values() if v) and not {"nla", "drivers"} & set(act.get(adapters.ANIM_KEY) or ()):
        old = {**old, "anim": act}
    mine = {"scene": ("camera", "frame_start", "frame_end"), "render": ("use_lock_interface",)}
    return {**old, **{s: {**old[s], **{k: now[s][k] for k in ks if k in now[s]}} for s, ks in mine.items()}}


@guard.guarded("datarec")
def commit(label: str = "Change", uids=None, mesh: bool = True, settled: bool = False) -> list:
    """Record what changed on the dirty (or given) datablocks as one step per history. With mesh,
    a tracked mesh object in Object Mode whose mesh got an update is compared too, and what changed
    goes into the same step."""
    if _KEPT and not adapters._movie_playing():
        _after_movie()
    with idmap.frame():
        return _commit(label, uids, mesh, settled)


def _commit(label: str, uids, mesh: bool, settled: bool = False) -> list:
    rt = _rt()
    targets = list(uids) if uids is not None else list(_DIRTY)
    for u in targets:
        _DIRTY.pop(u, None)
    began = _CLOCK["batch"]          # when the changes recorded now began (D147)
    _CLOCK.update(batch=None, new=False, own=False)
    _scenes_made(targets)
    # the scene first: a collection or object it brings back gets the lower step number, so it
    # exists before an object's own step from the same operation is replayed (and is removed last);
    # then the steps that may be continued: what joins a drag shares their place in Global (#731)
    scenes, late = set(_scene_uids_in(targets)), set()
    targets.sort(key=lambda u: (u not in scenes, u not in _RECENT, u))
    steps = []
    for u in targets:
        h = rt.reg().history_for(u)
        if h is not None and h.waits and h.enabled and not h.held():
            n = len(h.entries)
            rt.after_recovered(h, label, force=is_scene_state(u) and idmap.find(u) is None)     # deleted: its steps stay
            steps += [h.step(i) for i in range(n, len(h.entries))]      # the change is recorded there
    group = rt.OP_GROUP[0]   # set while one operator's changes are recorded (shared with Edit Mode steps)
    op_first = group[0] if group else None   # this operation's first step (global timeline: one position)
    if _CLOCK["next"] != rt.reg().next_seq:
        _RECENT.clear()      # #731: a step was recorded elsewhere since (a stroke, ...)
    tracked = tracked_uids()  # read again after _track_new adds objects
    fast = _fast_diff_ok()

    def place(h, step):
        nonlocal op_first
        if op_first is None:
            op_first = step.seq
            _RECENT.clear()  # #731: a new place in Global: no step before it is continued
            if group is not None:
                group[0] = op_first
        else:
            step.extra = dict(step.extra or {}, op=op_first)
        at = h.cursor
        dropped = h.push(step)
        steps.append(step)
        if step.kind != DATA:        # its state follows only a step that is in the history: else it is tried again
            rt._apply_to_state(_state(step.target), step)
        for r in step.records or ():
            _state(step.target).apply_record(r, True)
        if dropped:
            rt._journal("TRUNC", {"hist": h.uid, "keep": at})
            rt.drop_back(dropped)
        rt._journal("STEP", {"hist": h.uid, "at": at}, rt.step_payload(h.entries[-1]))
        rt._enforce(h)

    back = []

    def one(uid):
        nonlocal op_first, tracked, label
        if uid not in tracked:
            return
        idb = idmap.find(uid)
        gone = idb is None and is_scene_state(uid)      # #110: every value of the scene goes with it
        if (idb is None and not gone) or (idb is not None and is_linked(idb)):
            return
        if isinstance(idb, bpy.types.Object) and rt.is_excluded(idb):
            _EXCLUDED.add(uid)       # D54: nothing is recorded for it (caught up when it's back)
            return
        mesh_step, seen = None, getattr(idb, "type", "") != "MESH"
        if uid in _SHOWN:
            _MESH_DIRTY.add(uid)
        if mesh and uid in _MESH_DIRTY and not (isinstance(idb, bpy.types.Object) and idb.type == "MESH"
                                                and idb.mode == "OBJECT" and _mesh_busy(idb)):
            _MESH_DIRTY.discard(uid)
            if isinstance(idb, bpy.types.Object) and idb.type == "MESH" and idb.mode == "OBJECT":
                if adapter_ok("object_mesh"):
                    try:
                        mesh_step = _mesh_step(idb, uid, label)
                        seen = True
                    except Exception as e:
                        _adapter_failed("object_mesh", e, "capture")
        st = _state(uid)
        is_scene = gone or isinstance(idb, bpy.types.Scene)
        if is_scene and _BODY_DIRTY and not gone:
            refresh_bodies(idb, only=set(_BODY_DIRTY))
        made = not st.values and uid in _MADE   # #110: made now: its first values are its making's step
        _MADE.discard(uid)
        if not st.values and not made:
            st.values = capture(idb)          # first sight: just a baseline, but what its mesh changed is a step (#643)
            if is_scene:
                refresh_bodies(idb)
            if mesh_step is None:
                return
        hidden = {}
        if gone:
            changes = {k: (v, MISSING) for k, v in st.values.items() if not k[1].startswith("body:")}
            new = {}
        else:
            if uid in _HELD:
                _forget_read()      # (setting a key on a light's own data tells nobody: its kept values hold what stood by hand)
            new = capture(idb)
            if label == rt.OUTSIDE_LABEL:
                st.values = rt.turned(st.values, new)
            changes = {} if fast and _same_values(st.values, new) else _diff(st.values, new, hidden)
            if (changes or keyed._NOTED) and keyed.take_curves(idb, uid, st.values, new):
                hidden.clear()
                changes = _diff(st.values, new, hidden)
            if uid in _HELD or adapters.drivers.BY_HAND:
                _by_hand(uid, idb, st, new, changes, hidden)
        was = _SHOWN.get(uid)
        if as_shown(uid, new, mesh_step, seen):
            return
        if was and not changes and mesh_step is None:   # an act brought back what is held: what the undo showed is a step first
            back.append(label)
            (new, mesh_step), label = was, "Undo in Blender"
            changes = _diff(st.values, new, hidden)
            if mesh_step is not None:
                mesh_step.label = label
        if (is_scene and (changes or hidden) and settled and not made and uid not in late
                and (_RECENT.keys() - {uid}) & set(targets) and not _brings(changes)):
            late.add(uid)            # #731: nothing another step points at: after the drag it joins,
            targets.append(uid)      # else the drag would get a second step
            return
        _driver_broke(uid, st, changes, hidden)      # (once for each commit: it notes what the driver left)
        if label == rt.OUTSIDE_LABEL and not any(_plays(k[1]) for k in changes):
            # #715: just opened, Blender calls a broken driver valid until it has run it: the value stays as saved
            changes = {k: (a, b if a is MISSING else adapters.drivers.with_current(b, a)) for k, (a, b) in changes.items()}
        if changes and not (made or gone):
            _owner_moves(st, changes, uid)         # (made or deleted: everything comes or goes with it)
        keyed.own_numbers(uid, st.values, changes, new)      # (after it: an action that only came with its owner is no change)
        if changes:
            adapters.drop_changed_refs(uid, changes)
        if changes and uid in _BODIES and isinstance(idb, bpy.types.Object):
            # D149: what changed is also what brings the object back if it's deleted later. Some changes
            # (hiding) send no depsgraph update, so the kept body is read again here, while it exists
            try:
                _BODIES[uid] = _pack_body(adapters.object_body(idb))
            except Exception as e:
                log.error_once(("body", str(e)), f"could not read an object's details: {e}", e)
        sw = _SWITCHES.pop(uid, None)
        h = rt.reg().history_for(uid)
        if sw is None and (changes or mesh_step is not None) and h is not None:
            # D196: back before its switch, only a step of its own cuts the switch ahead, so it is made again
            ahead = next_switch(h, uid, h.cursor)
            step = h.step(ahead) if ahead is not None else None
            if step is not None:
                sw = step.extra[SNAPSHOTS_KEY]["before"]
            elif ahead is not None and not h.held():
                # no memory to read it: recording now would cut it and not make it again, so the change waits
                _DIRTY[uid] = _now()
                if mesh_step is not None:
                    _MESH_DIRTY.add(uid)
                _WAITS.add(uid)
                rt.tell(rt.WAITS_TEXT)
                return
        switch = None
        if sw is not None and h is not None and h.enabled and not h.held():
            # #157: before, its mesh state was of another mesh; after, of this one as it was (a visit D189 compares is
            # the next step). Crossing it writes nothing (runtime._crossings)
            switch = Step(seq=rt.reg().new_seq(), label=label, mode="OBJECT", target=uid, time=_now(), kind=DATA,
                          extra={"mesh": "switched", SNAPSHOTS_KEY: {"before": sw, "after": st.to_snapshot()}})
            if ("rna", "data") not in changes:
                place(h, switch)
                switch = None   # D231: else after this operation's change of mesh (next_switch: its steps are before)
        if not changes and mesh_step is None:
            if is_scene:
                _BODY_DIRTY.clear()
            return
        by_adapter: dict = {}
        for (a, path), ch in changes.items():
            by_adapter.setdefault(a, {})[path] = ch
        extra = {}
        if is_scene and "scene" in by_adapter and "objects" in by_adapter["scene"]:
            old_objs, new_objs = by_adapter["scene"]["objects"]
            old_set = set(old_objs) if old_objs is not MISSING else set()
            new_set = set(new_objs) if new_objs is not MISSING else set()
            if not gone:
                refresh_bodies(idb, only=new_set - old_set)
            for ou in sorted(new_set - old_set):
                _track_new(ou)
            tracked = tracked_uids()
            snaps, read, by_mesh, linked = {}, {}, {}, linked_meshes()
            with _through_object() as through:
                for ou in sorted(old_set ^ new_set):
                    body = _body(ou)
                    if body is None:    # #459: not in the file that was opened: as the step that added it has it
                        body, snap = st.values.get(("scene", f"body:{ou}")), st.snaps.get(ou)
                        if snap is not None:
                            snaps[ou] = snap
                    else:
                        mu = body.get("data") if isinstance(body, dict) else None
                        if mu not in read:                  # once for all objects of one mesh
                            read[mu] = _mesh_snapshot(ou, body, through, by_mesh)
                        if read[mu] is not None:
                            snaps[ou], rest = read[mu]
                            body = dict(body, mesh=rest)    # #497: Blender doesn't save a mesh nothing uses
                        own, has, s = rt.reg().history_for(ou), rt._STATES.get(ou), snaps.get(ou)
                        from numpy import array_equal
                        # #1060: the step of its own this mesh is of; none where the history stands at another mesh (Ctrl+Z, redo).
                        # #503: a new object has no history yet: its mesh is the one from before all its steps
                        if (own is not None or ou in new_set) and isinstance(body, dict) and (s is None or mu not in linked and (has is None or not has.counts or
                                has.counts == s.counts and all(array_equal(has.arrays.get(k), v) for k, v in s.arrays.items()))):
                            body = dict(body, at=own.entries[own.cursor - 1].seq if own is not None and own.cursor else 0)
                    if ou in new_set:
                        by_adapter["scene"][f"body:{ou}"] = (MISSING, body if body is not None else MISSING)
                        if (o := idmap.find(ou)) is not None and o.session_uid in adapters.objects._UNHELD:
                            extra.setdefault("unheld", []).append(ou)
                    else:
                        by_adapter["scene"][f"body:{ou}"] = (body if body is not None else MISSING, MISSING)
            if snaps:
                extra["_snapshots"] = snaps
            _BODY_DIRTY.clear()
        if is_scene and (gone or made) and MISSING in by_adapter.get("scene", {}).get(adapters.SCENE_NAME, ()):
            extra["scene"] = "deleted" if gone else "made"     # runtime: the history of a scene that can be gone
        if "data" in by_adapter.get("rna", ()):
            was = by_adapter["rna"]["data"][0]
            me = idmap.find(was) if isinstance(was, str) else None
            keeps = mesh_owned_elsewhere(idb) and st.counts     # #156: its mesh state stays of the mesh it leaves
            if keeps and mesh_step is None and mesh and idb.mode == "OBJECT" and adapter_ok("object_mesh"):
                # #164: and that mesh may have changed in this operation too: its update comes after the owner check
                # (finish_operation), so nothing marked it in _MESH_DIRTY
                try:
                    mesh_step = _mesh_step(idb, uid, label)
                except Exception as e:
                    _adapter_failed("object_mesh", e, "capture")
            # #156: the owner check reads this without unpacking the step. #164: LEFT, its mesh step is of that mesh
            extra["mesh"] = LEFT if keeps and mesh_step is not None else "changed"
            if not keeps and idb.data is not None and _MESH_OF.get(uid) == idb.data.as_pointer():
                extra["mesh"] = READ        # D230: its state is of the mesh it uses now, the next one leaves it
            if isinstance(me, bpy.types.Mesh) and (keeps or not me.users):
                # #160: that state, for a load (prime), and the mesh for remake_mesh when nothing uses it (Blender
                # won't save it)
                from . import meshio
                snap = st.to_snapshot() if keeps else meshio.read_snapshot(me)
                if keeps and mesh_step is not None:     # #164: as this step leaves it
                    left = MeshState(snap.counts, snap.arrays)
                    rt._apply_to_state(left, mesh_step)
                    snap = left.to_snapshot()
                extra.setdefault("_snapshots", {})[was] = snap
                if not me.users:
                    with _through_object() as through:
                        extra["mesh_left"] = [was, me.name, *_mesh_rest(me, None if keeps else snap, through)]
        records = [DataChange(a, uid, ch) for a, ch in sorted(by_adapter.items())]
        if h is not None and not h.enabled:
            return
        if h is not None:
            rt.keep_ahead(h)
        if h is None:
            h = rt.reg().create(uid)
            rt._journal("META", {"hist": h.uid, "members": list(h.members), "enabled": True,
                                 "morph_target": None})
        if mesh_step is not None:
            step = mesh_step
            step.seq = rt.reg().new_seq()
            step.records = records
            if extra:
                step.extra = dict(step.extra or {}, **extra)
        else:
            mode = getattr(idb, "mode", "OBJECT") or "OBJECT"
            if settled and label == "Change" and not extra and group is None:
                cont = _continue(h, uid, records, began)
                if cont is not None:
                    if op_first is None:     # #731: what else changed now shares its place in Global
                        op_first = (cont.extra or {}).get("op", cont.seq)
                    _apply_continued(h, st, uid, cont, records)
                    steps.append(cont)
                    return
            step = Step(seq=rt.reg().new_seq(), label=label, mode=mode, target=uid, time=_now(),
                        kind=DATA, records=records, extra=extra)
        st.snaps.update(extra.get("_snapshots") or {})
        place(h, step)
        if settled and label == "Change" and not extra and group is None:
            _RECENT[uid] = (step.seq, _now())
        if switch is not None:
            switch.seq = rt.reg().new_seq()
            place(h, switch)
    for uid in targets:
        n, kept = len(steps), ({uid} & _MESH_DIRTY, {uid} & _MADE, {k: v for k, v in _SWITCHES.items() if k == uid})
        try:
            one(uid)
            if back:                 # then the act, at a place of its own
                label, op_first = back.pop(), None
                _MESH_DIRTY.add(uid)
                one(uid)
        except Exception as e:       # #731: the others' changes are recorded; this one is read again at the next tick
            log.error_once(("commit", str(e)), f"could not record a change, it is tried again: {e}", e)
            rt.tell(guard.LOST_TEXT.format(guard.LABELS["datarec"]))
            _DIRTY[uid] = _now()
            for was, k in zip((_MESH_DIRTY, _MADE, _SWITCHES), kept) if len(steps) == n else ():
                was.update(k)
    _CLOCK["next"] = rt.reg().next_seq
    if steps:
        drop_undone_jumps()   # a new step: Blender can no longer redo the jumps it undid
        rt.tag_redraw_all()
    return steps


def _brings(changes: dict) -> bool:
    """Does this step of a scene add something that steps after it may point at: an object, or a collection no scene
    holds (or a text, an unused material)? Or change the collections?"""
    lists = [changes.get(("scene", k), ((), ())) for k in ("objects", adapters.INV_LOOSE)]
    return ("scene", "collections") in changes or any(MISSING in (o, n) or set(n) - set(o) for o, n in lists)


_SCENES_SEEN = [None]   # #110: the ids of the local scenes at the last commit (None: not read yet)
_MADE: set = set()      # scenes made since, recorded from their making


def _scenes_made(targets: list) -> None:
    """#110: a scene made while the file's scenes are recorded is recorded too, from its making (a step that
    makes it). A scene there was when recording began, or that a jump made again, is no making."""
    ev = tracked_uids()
    known = _SCENES_SEEN[0]
    if not (known & ev if known is not None else _scene_uids_in(ev)):
        _SCENES_SEEN[0] = None
        return
    now = {u for sc in bpy.data.scenes if sc.library is None and (u := idmap.claim(sc))}
    _SCENES_SEEN[0] = now
    reg = _rt().reg()
    for u in sorted(now - known) if known is not None else ():
        if u not in reg.everything and u not in reg.disabled:
            reg.everything.add(u)
            _journal_new(u)
            _MADE.add(u)
            targets.append(u)


def is_scene_state(uid: str) -> bool:
    """Is it a recorded scene whose values say it is there? With no such scene in the file it was deleted (a jump that
    removed it leaves no values)."""
    st = _rt()._STATES.get(uid)
    return st is not None and ("scene", adapters.SCENE_NAME) in st.values


def _renders_by_name(idb) -> bool:
    """Blender before 5.0 finds a running render by its scene's name: renamed, it frees that render's drawing context, and dies."""
    return bpy.app.version < (5, 0) and isinstance(idb, bpy.types.Scene) and bpy.app.is_job_running('RENDER')


def scene_here(uid: str, sc, st):
    """#110: a jump went over a scene's making, deletion or renaming: make it again with its id (the writers
    that follow put its values back), remove it, or give it its name back. Returns the scene, or None."""
    name = st.values.get(("scene", adapters.SCENE_NAME))
    if sc is not None and not isinstance(sc, bpy.types.Scene):
        return sc
    if name is None and sc is not None and (("scene", "objects") in st.values or ("scene", "collections") in st.values):
        return sc          # #765: beta 2 didn't note the name. Not known, never "not made yet": that has no values at all
    if name is None and sc is not None and (adapters.scene._movie_playing() or bpy.app.is_job_running('RENDER')):
        # Blender ends the scene's render before it removes it, and waits for ever if that render waits for this jump;
        # and a time lapse can play in the very scene it goes back over. So it stays, shown empty.
        st.values[("scene", "objects")] = []
        return sc
    try:
        if name is None:
            if sc is not None:
                if adapters._movie_playing():
                    now = adapters.scene_settings(sc)
                    _KEPT.setdefault(uid, [now, now, None])[2] = now
                scs = list(bpy.data.scenes)
                for w in bpy.context.window_manager.windows if scs[1:] else ():
                    if w.scene == sc:             # Blender 4.2 looks after the window in use only, and crashes on one left with none
                        w.scene = scs[scs.index(sc) - 1 if scs.index(sc) else 1]   # the one Blender itself would take
                idmap.unnote(sc)
                bpy.data.scenes.remove(sc)        # (what only it held stays)
            return None
        if sc is None:
            sc = bpy.data.scenes.new(name)
            sc[idmap.UID_PROP] = uid
            idmap.note(sc, uid)
            if uid in _KEPT and _KEPT[uid][2]:
                adapters.write_scene_settings(sc, _KEPT[uid][2])
        elif sc.name != name and not _renders_by_name(sc):     # it gets its name after the render: movie.follow_new_steps
            sc.name = name
        adapters.note_name(sc, name)              # D47: another scene may hold the name (#123)
    except Exception as e:
        log.error_once(("scene_here", str(e)), f"could not make or remove the scene {name or sc.name}: {e}", e)
        return sc if name is not None else None
    return sc


def _same_value(a, b) -> bool:
    if a is b:
        return True
    if a is MISSING or b is MISSING:
        return False
    try:
        return marshal.dumps(a, 2) == marshal.dumps(b, 2)
    except Exception:
        return False


def _settings(old, new, at: tuple, out: set, hand: bool = False) -> None:
    """#719: adds to `out` the settings that differ, looked for inside a value that holds several (a constraint stack,
    a material). Three numbers are three axes. A colour, a curve's point and a custom property are one setting: a drag
    on a colour wheel moves now one channel, now another. shortcut: other pairs and fours of numbers are one setting
    too; tell them apart by RNA subtype if two of them typed at once must be two steps. What a driver sets (#715) is
    none of them."""
    if _same_value(old, new) or old == adapters.ANIMATED and not hand or new == adapters.ANIMATED:
        return
    if old == adapters.ANIMATED and isinstance(new, (list, tuple)):
        old = [old] * len(new)
    custom = "idprops" in at or "sysprops" in at
    if custom:       # an add-on's group is stored by the first move of one of its sliders
        old, new = ({} if v is MISSING and isinstance(w, dict) else v for v, w in ((old, new), (new, old)))
    if isinstance(old, dict) and isinstance(new, dict):
        for k in old.keys() | new.keys():
            _settings(old.get(k, MISSING), new.get(k, MISSING), (*at, k), out, hand)
    elif isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)) and len(old) == len(new) and not (
            all(type(x) is float or x == adapters.ANIMATED for x in new)
            and (len(new) != 3 and "rotation" not in str(at[-1]) or "color" in str(at[-1]) or custom)):
        for i, (o, n) in enumerate(zip(old, new)):
            if type(o) is not int or o != n:     # (a million whole numbers, one of them changed)
                _settings(o, n, (*at, i), out, hand)
    else:
        out.add(at)


def _continue(h, uid, records, began=None):
    """D147: the step this change continues, merged with it: a "Change" step committed by the settle
    timer less than CONTINUE seconds ago, still the newest step of the history (a UI drag whose redraws
    were slow enough for the timer to commit in the middle of it). The merged step goes from the older
    step's old values to the new values; None when this change is not a continuation."""
    rec = _RECENT.get(uid)
    if rec is None or (began if began is not None else _now()) - rec[1] > CONTINUE or not h.entries \
            or h.cursor != len(h.entries):
        return None
    if h.entries[-1].seq != rec[0]:
        return None
    prev = h.step(len(h.entries) - 1)
    if prev is None or prev.kind != DATA or prev.label != "Change" or set(prev.extra or ()) - {"op"} \
            or prev.target != uid:
        return None
    by = {}
    for r in prev.records:
        by.setdefault(r.adapter, {}).update(r.changes)
    if any(path not in by.get(r.adapter, ()) for r in records for path in r.changes):
        return None          # it changes something the step before did not: a separate edit, a step of its own
    now, was = set(), set()
    for r in records:
        for path, (old, new) in r.changes.items():
            _settings(old, new, (r.adapter, path), now)
    for a, d in by.items():
        for path, (old, new) in d.items():
            _settings(old, new, (a, path), was, (a, path) in _HELD.get(uid, ()))      # (over its keyframes by hand: the drag goes on, #944)
    if not now & was:        # (one in common is enough: a sun's ball moves x and z, then y and z)
        return None          # #719: another setting of the same list or vector
    for r in records:
        d = by.setdefault(r.adapter, {})
        for path, (old, new) in r.changes.items():
            d[path] = (d[path][0], new) if path in d else (old, new)
    out = []
    for a, d in sorted(by.items()):
        d = {p: (o, n) for p, (o, n) in d.items() if not _same_value(o, n)}
        if d:
            out.append(DataChange(a, uid, d))
    return Step(seq=prev.seq, label="Change", mode=prev.mode, target=uid, time=_now(), kind=DATA, records=out,
                extra=prev.extra)


def _apply_continued(h, st, uid, step, records) -> None:
    """Put the merged step where the step it continues was (or take it away: nothing changed in the end)."""
    rt = _rt()
    at = len(h.entries) - 1
    for r in records:
        st.apply_record(r, True)
    rt._journal("TRUNC", {"hist": h.uid, "keep": at, **({} if step.records else {"alone": True})})
    if step.records:
        h.entries[-1] = Entry(step)
        entry = h.entries[-1]
        rt._journal("STEP", {"hist": h.uid, "at": at}, rt.step_payload(entry))
        _RECENT[uid] = (step.seq, _now())
        rt._enforce(h)
    else:
        h.entries.pop()
        h.cursor = len(h.entries)
        _RECENT.pop(uid, None)
    rt.tag_redraw_all()


def one_step(h, step, data) -> bool:
    """step (the mesh) and data (the values), the last two of h, are one change: one step holds both, as in _commit."""
    if [e.seq for e in h.entries[-2:]] != [step.seq, data.seq] or data.kind != DATA or set(data.extra or ()) - {"op"}:
        return False
    step.records = data.records
    del h.entries[-2:]
    h.entries.append(Entry(step))
    h.cursor = len(h.entries)
    rt = _rt()
    rt._journal("TRUNC", {"hist": h.uid, "keep": h.cursor - 1})
    rt._journal("STEP", {"hist": h.uid, "at": h.cursor - 1}, rt.step_payload(h.entries[-1]))
    return True


# ----------------------------------------------------------------------------- playback
def split_keys(keys) -> tuple:
    """(mesh keys, {adapter: {paths}}) from the changed keys History.goto returns."""
    mesh, data = set(), {}
    for k in keys:
        if isinstance(k, tuple) and k and k[0] == DATA_MARK:
            data.setdefault(k[1], set()).add(k[2])
        else:
            mesh.add(k)
    return mesh, data


NOT_SHOWN_TEXT = "Could not show this step on '{}': it stays as it was. No step is lost."
NOT_ALL_SHOWN_TEXT = "Could not show all of this step on '{}': what is missing stays as it was. No step is lost."


_PLAYED: dict = {}      # datablock whose keyframes or drivers this jump wrote -> its recorded values, did it write a driver?
_AGAIN: set = set()     # those this jump may show again: Blender plays the keyframes over what was changed by hand (#944)


def let_drivers_run() -> None:
    """The end of a jump that wrote keyframes or drivers. A step made before #681 or #715 doesn't hold the value its
    driver took over: what the driver left is no change the person made, so the value goes back to the last one
    recorded. Blender runs a broken driver once before it calls it invalid, and that writes 0 (#715): first let it,
    once for all of them. One that broke by itself runs again where the value is the driver's."""
    again = []
    for uid, left in _LEFT.items():
        st = _rt()._STATES.get(uid)
        if st is not None:
            _PLAYED[uid] = (st, True)
            again += [idmap.find(u) for k in left if adapters.ANIMATED in repr(st.values.get(k))
                      for u in (uid, k[1].rpartition(":")[2])]      # (a material is recorded with the object)
    played = list(_PLAYED.items())
    _PLAYED.clear()
    keyed.arrive()
    trees = [(u, v, j, nt, _rt().reg().history_for(u)) for (uid, k), st in keyed._TOUCHED.items()
             if (nt := keyed.tree_of(k[1])) is not None for u, v, j in keyed.holders(uid, k, st, _rt()._STATES)]
    ran = False
    with _rt().suspended():
        for x in again:
            again += filter(None, (getattr(x, n, None) for n in ("data", "shape_keys", "node_tree", "world")))
            for f in getattr(getattr(x, "animation_data", None), "drivers", ()):
                if not f.driver.is_valid:       # (Blender tries it again only when it is set)
                    f.driver.expression = f.driver.expression
        if trees:       # #912: the keyframes play now, not after the jump
            with contextlib.suppress(Exception):
                bpy.context.view_layer.update()
            for g in [g for g in bpy.data.node_groups if getattr(g.animation_data, "action", None) and g.users <= g.use_fake_user and g.session_uid not in keyed._IDLE]:
                adapters.material_changed(g)    # #1073: played too, and nobody was told: left_behind takes what it is now, or its recorded number is back
                k = ("scene", adapters.keys.NG_PREFIX + (idmap.uid_of(g) or ""))
                trees += [(u, v, k, g, _rt().reg().history_for(u)) for s in bpy.data.scenes if (u := idmap.uid_of(s)) and k in (v := _state(u).values or {})]
        for uid, (st, driver) in played:
            held = {k for k, v in _HELD.get(uid, {}).items() if v is not None} | (st.values.keys() if uid in _AGAIN else set())
            if (driver or held) and not ran:      # (only then: else 4.2 plays the keyframes over them)
                ran = True
                with contextlib.suppress(Exception):
                    bpy.context.view_layer.update()
                _forget_read()       # (write() has read them since #729: 4.2 tells nobody what a broken driver wrote)
            idb = idmap.find(uid)
            if idb is None:
                continue
            back, left = {}, _LEFT.get(uid, {})
            for x in _blocks(idb) if uid in _AGAIN else ():
                adapters.animated_slots(x)
            aids, hidden = {"rna", "object", *(k[0] for k in left), *(k[0] for k in held)}, {}
            new = capture(idb, aids)
            left.update((k, new.get(k) if adapters.ANIMATED in repr(st.values.get(k)) else adapters.ANIMATED) for k in left)
            for (aid, p), (a, b) in [*_diff(st.values, new, hidden).items(), *((k, v) for k, v in hidden.items() if k in held)]:
                if aid in aids and MISSING not in (a, b) and (a != adapters.ANIMATED or uid not in _AGAIN):
                    back.setdefault(aid, {})[p] = a
            for aid, vals in back.items():
                try:
                    adapters.ADAPTERS[aid].write(idb, vals, lambda path, aid=aid: _recorded(st, aid, path))
                except Exception as e:
                    _adapter_failed(aid, e, "apply")
            if back and uid in _AGAIN:
                for x in _blocks(idb):
                    adapters.animated_slots(x)
                _HELD[uid] = {**_HELD.get(uid, {}), **dict.fromkeys(_typed(idb), _here())}
        _AGAIN.clear()
        for tree in trees:
            try:
                keyed.settle_curves(*tree)
            except Exception as e:
                log.error_once(("keyed", str(e)), f"could not put a keyed number back after a jump: {e}", e)
    for d in (keyed._WHOLE, keyed._TOUCHED):
        d.clear()
    keyed._LEFT.pop(None, None)


def write(idb, st: MeshState, data_keys: dict, shape: bool = False) -> None:
    """Write the recorded values of the given paths back to the datablock."""
    rt = _rt()
    uid, blocks = idmap.uid_of(idb), _blocks(idb)
    if any(p in ("collections", adapters.keys.COLL_SETTINGS) for ps in data_keys.values() for p in ps):
        dg = bpy.context.view_layer.depsgraph
        for u in tracked_uids():
            if _state(u).values and any(not x.evaluated_get(dg).is_evaluated for x in _blocks(idmap.find(u))):
                _AGAIN.add(u)
                _PLAYED.setdefault(u, (_state(u), False))
    for x in blocks:
        adapters.animated_slots(x)
    if typed := _typed(idb):        # #944: the keyframes play again; what else stands by hand is written with it
        data_keys = {aid: dict.fromkeys(ps) for aid, ps in data_keys.items()}
        for aid, p in typed:
            data_keys.setdefault(aid, {})[p] = None
        with rt.suspended():
            for x in blocks:
                adapters.drivers.play(x)
    items = list(data_keys.items())
    if "data" in data_keys.get("rna", ()):
        items.sort(key=lambda kv: kv[0] != "rna")   # #163: the data first: the slots, shape keys, ... are of it
    failed = {}         # adapter -> the paths Blender refused (None: not known which), empty: it set the nearest (#653)
    whole = False       # did one fail as a whole?
    adapters.REFUSED.clear()
    drivers = adapters.core.DRIVERS_WRITTEN[0]
    try:
        adapters.keyed.touch(idb, idmap.uid_of(idb), st, data_keys)     # (keyed is another thing below)
    except Exception as e:
        log.error_once(("keyed", str(e)), f"could not note the keyed numbers before a jump: {e}", e)
    with rt.suspended():
        for aid, paths in items:
            a = adapters.ADAPTERS.get(aid)
            if a is None or not adapter_ok(aid):
                continue
            before = len(adapters.REFUSED), adapters.NEAREST[0]
            try:
                a.write(idb, {p: st.values.get((aid, p), MISSING) for p in paths},
                        lambda path, aid=aid: _recorded(st, aid, path))
            except Exception as e:
                _adapter_failed(aid, e, "apply")
                failed[aid], whole = {None}, True
            else:
                if (len(adapters.REFUSED), adapters.NEAREST[0]) != before:
                    failed[aid] = set(adapters.REFUSED[before[0]:])
        for x in _blocks(idb):
            adapters.animated_slots(x)
        typed = _typed(idb)
        held = {k: None for k in _HELD.pop(uid, ()) if k[1] not in data_keys.get(k[0], ())}
        if typed or held:
            _HELD[uid] = {**held, **dict.fromkeys(typed, _here())}
        if any(_plays(p) for ps in data_keys.values() for p in ps):
            _PLAYED[uid] = (st, adapters.core.DRIVERS_WRITTEN[0] != drivers or _PLAYED.get(uid, (0, False))[1])
        if any(not f.driver.is_valid for f in getattr(getattr(idb, "animation_data", None), "drivers", ())):
            keyed = adapters.animated_slots(idb)        # (a keyframe under the broken driver plays: it is not tried again)
            for k in [(aid, p) for aid, ps in data_keys.items() for p in ps if p not in keyed]:     # (4.2: its modifier was gone)
                if adapters.ANIMATED in repr(st.values.get(k)):
                    _LEFT.setdefault(idmap.uid_of(idb), {}).setdefault(k, adapters.ANIMATED)
    with contextlib.suppress(Exception):
        idb.update_tag()
    sync_taken_names()
    sync_missing_refs(idb, st, data_keys)
    if failed or any(type(st.values.get((aid, p))) is dict for aid, ps in data_keys.items() for p in ps):
        now = capture(idb)
        st.values = rt.turned(st.values, now)       # (#901: only what changes was written: a path beside it stays as it is)
        differs = _diff(st.values, now)     # (it also takes in what an older version's record doesn't hold)
    if failed:
        # what it really has is its baseline now: the next look at it doesn't record the difference as a step
        wrote = {(aid, p) for aid in failed for q in data_keys[aid] for p in (q, *adapters.DEPENDENTS.get(q, ()))}
        left = {k: b for k, (_a, b) in differs.items() if k in wrote}
        bad = [k for k in left if failed[k[0]] & {None, k[1]}]
        if bad or whole:
            part = shape or any(isinstance(st.values.get(k), dict) for k in bad) or 0 < len(bad) < sum(map(len, data_keys.values()))
            rt.tell((NOT_ALL_SHOWN_TEXT if part else NOT_SHOWN_TEXT).format(idb.name))
        for k, b in left.items():
            st.values.pop(k, None)
            if b is not MISSING:
                st.values[k] = b
    lacks = [(aid, p) for aid, ps in data_keys.items() for p in ps if (aid, p) not in st.values]
    if any(p in (adapters.IDPROPS_KEY, adapters.SYSPROPS_KEY) for _aid, p in lacks):
        # Only a place from beta 2 (or 4.2, opened in 5) lacks these ({} when there are none). Its steps can't take away what
        # it doesn't hold: what is still there is the baseline, or the next look records it and cuts every step ahead
        # But not what is taken away when the jump is done (flush_loose_removals)
        waits = adapters._LOOSE_GONE
        now = {k: v for k, v in capture(idb).items() if k[1].rpartition(":")[2] not in waits}
        dna = {adapters.keys.DNA_PREFIX + v[1] for k, v in now.items() if k[1].startswith(adapters.keys.SNAP_PREFIX)}
        for k in lacks:
            if k in now and (k[1] in dna or not k[1].startswith(adapters.keys.DNA_PREFIX)):
                inv = k[1] in (adapters.INV_LOOSE, adapters.INV_GROUPS)
                st.values[k] = [u for u in now[k] if u not in waits] if inv else now[k]
    if adapters._movie_playing() and (held := st.values.pop(_SETTINGS, None)):     # #989: a frame leaves them alone
        _KEPT.setdefault(idmap.uid_of(idb), [adapters.scene_settings(idb), held, None])[1] = held
    _DIRTY.pop(idmap.uid_of(idb), None)
    objects = st.values.get(("scene", "objects")) if "objects" in data_keys.get("scene", ()) else None
    if isinstance(objects, (list, tuple, set, frozenset)):
        # #623: an object that wasn't in the file when it was opened (prime): what it is made with is its baseline, or
        # its own steps would leave the rest of its values unknown, and the next look at it would record them all
        new = {u: ob for u in tracked_uids().intersection(objects) if not _state(u).values and (ob := idmap.find(u))}
        if any(ob.type == "ARMATURE" and ob.pose is None for ob in new.values()):
            with rt.suspended():
                bpy.context.view_layer.update()     # an armature object made a moment ago has its pose after this
        for u, ob in new.items():
            baseline(ob, u)


def last_recorded(uid, aid, path):
    """The value a deleted object had last: its state's, or its own newest step's (a file opened after the deletion has no state)."""
    if (aid, path) in _state(uid).values:
        return _state(uid).values[(aid, path)]
    h = _rt().reg().history_for(uid)
    steps = (h.step(i) for i in range(h.cursor - 1, -1, -1) if h.entries[i].target == uid) if h else ()
    return next((r.changes[path][1] for s in steps if s for r in s.records if r.adapter == aid and path in r.changes), None)


def find_deleted(uid):
    """(scene, body, mesh snapshot) of the newest recorded deletion of uid at or before a scene
    history's cursor, or None."""
    rt = _rt()
    key = f"body:{uid}"
    for sc in bpy.data.scenes:
        su = idmap.uid_of(sc)
        h = rt.reg().history_for(su) if su else None
        if h is None:
            continue
        for i in range(h.cursor - 1, -1, -1):
            step = h.step(i)
            if step is None:
                break
            for r in step.records:
                if r.adapter != "scene":
                    continue
                ch = r.changes.get(key)
                if ch and ch[0] is not MISSING and ch[1] is MISSING:
                    snap = ((step.extra or {}).get("_snapshots") or {}).get(uid)
                    return sc, ch[0], snap
    return None


BROUGHT_BACK = "Bring Back"


def bring_back(uid: str):
    """L12: make a deleted object a step's reference waits for exist again, as a new step of the
    scene's history (its own history can't, the global history could only by going back). Returns
    the object, or None."""
    if not uid or idmap.find(uid) is not None:
        return None
    hit = find_deleted(uid)
    if hit is None:
        body = _body(uid)
        if body is None:
            return None
        hit = (bpy.context.scene, body, None)
    sc, body, snap = hit
    ob = adapters._recreate_object(sc, uid, body, snap)
    if ob is None:
        return None
    if isinstance(body, dict) and body.get("parent"):
        par = idmap.find(body["parent"])
        if par is not None:
            ob.parent = par
            ob.matrix_parent_inverse = adapters.to_rna(body["parent_inverse"])
    adapters.finish_remade([ob])
    idmap.forget()
    finish_operation(BROUGHT_BACK)            # the scene records it coming back; references resolve
    resolve_missing_refs()
    return ob


def ref_label(ref) -> str:
    """How the sidebar names a deleted object or collection a reference waits for."""
    if ref in adapters.COLL_NAMES:
        return f"the collection {adapters.COLL_NAMES[ref]}"
    name = (_body(ref) or {}).get("name")
    if name:
        return str(name)
    return adapters.REF_NAMES.get(ref) or "an object"


def _note_lost_groups(idb, st: MeshState, data_keys: dict) -> None:
    """#1073: a node of a material or group this jump wrote, whose own node group isn't in the file (now): it waits for it as D60's references do."""
    kinds = tuple(getattr(adapters.keys, n) for n in ("MAT_PREFIX", "NG_PREFIX", "LMAT_PREFIX", "WORLD_PREFIX", "LWORLD_PREFIX"))
    ou = idmap.uid_of(idb)
    for aid, p in [(aid, p) for aid, ps in data_keys.items() for p in ps if p.startswith(kinds)]:
        for path in [x for x in adapters.MISSING_REFS.get(ou, ()) if x.startswith(p + "|")]:
            adapters.core._note_ref(idb, path, None, None, aid, p)      # (written again: what it waited for is old)
        rec = st.values.get((aid, p))
        for n, node in ((rec.get("tree") or {}).get("node") or {}).items() if isinstance(rec, dict) else ():
            ref = (node.get("props") or {}).get("node_tree")
            if isinstance(ref, dict) and ref.get("ref"):
                adapters.core._note_ref(idb, f"{p}|{n}", ref["ref"], idmap.find(ref["ref"]), aid, p)
                _USED.add(ref["ref"])


def sync_missing_refs(idb, st: MeshState, data_keys: dict) -> None:
    """D60: a reference that couldn't be put back (the object it points to is deleted now): the
    recorded value waits with the note (resolve_missing_refs puts it in when that object is back) and
    the state is what Blender has, so the next operation doesn't record the difference as a change."""
    _note_lost_groups(idb, st, data_keys)
    ou = idmap.uid_of(idb)
    d = adapters.MISSING_REFS.get(ou)
    if not d:
        return
    cap = None
    # D164: once per recorded value; two references it waits for (two slots) would set WANTED to the capture
    for aid, apath in {(aid, apath) for _ref, aid, apath in d.values()}:
        if apath not in data_keys.get(aid, ()) or (aid, apath) not in st.values:
            continue
        if cap is None:
            cap = capture(idb)
        if (aid, apath) in cap:
            adapters.WANTED[(ou, aid, apath)] = st.values[(aid, apath)]
            st.values[(aid, apath)] = cap[(aid, apath)]


def sync_taken_names() -> None:
    """D47: a datablock that couldn't get its recorded name (another one holds it) is recorded as
    the name Blender gave it, so the next operation doesn't record the difference as a change."""
    for u, wanted in list(adapters.NAME_TAKEN.items()):
        idb = idmap.find(u)
        if idb is None:
            continue
        st = _state(u)
        for k in _NAME_KEYS:
            if st.values.get(k) == wanted and idb.name != wanted:
                st.values[k] = idb.name
                _GIVEN[u] = wanted, idb.name
    for u, (wanted, given) in list(_GIVEN.items()):     # made again on the way, and the name was free: it has its own
        idb = idmap.find(u)
        if idb is not None and idb.name == wanted:
            _state(u).values.update({k: wanted for k in _NAME_KEYS if _state(u).values.get(k) == given})
            del _GIVEN[u]


_GIVEN: dict = {}       # datablock -> (its recorded name, the one Blender gave it, recorded instead)
_NAME_KEYS = (("rna", "name"), ("scene", adapters.SCENE_NAME))     # a scene's name is its own key (#110)


def _sync_hidden_keys(renamed: int = 0) -> None:
    """#123: an object's Hidden is keyed by scene name ("Made/ViewLayer"), so while a scene made again can't
    have its recorded name, every object's recorded Hidden is what Blender has (as D47 does for the name)."""
    if not renamed and not any(isinstance(idmap.find(u), bpy.types.Scene) for u in adapters.NAME_TAKEN):
        return
    for u in tracked_uids():
        st, ob = _rt()._STATES.get(u), idmap.find(u)
        if st is not None and isinstance(ob, bpy.types.Object) and ("object", "hide") in st.values:
            st.values[("object", "hide")] = adapters._hidden(ob)


_ID_DATA = {"OBJECT": "objects", "MESH": "meshes", "MATERIAL": "materials", "COLLECTION": "collections",
            "NODETREE": "node_groups", "WORLD": "worlds", "SCENE": "scenes", "CAMERA": "cameras",
            "LIGHT": "lights", "IMAGE": "images", "TEXT": "texts", "ACTION": "actions"}


def resolve_taken_names() -> int:
    """D105: after a jump, a datablock that couldn't get its recorded name because another one held
    it gets it now if that one has moved on (two objects that swapped names, a chain of renames).
    A name another datablock still holds is left alone: renaming a datablock the user didn't scrub is
    never done. Returns how many were renamed."""
    done = 0
    for _ in range(8):                                    # chains: each pass frees names for the next
        moved = 0
        for u, wanted in list(adapters.NAME_TAKEN.items()):
            idb = idmap.find(u)
            if idb is None or not isinstance(wanted, str) or idb.name == wanted:
                adapters.NAME_TAKEN.pop(u, None)
                continue
            col = getattr(bpy.data, _ID_DATA.get(getattr(idb, "id_type", ""), ""), None)
            if col is None:
                continue
            holder = col.get(wanted)
            if holder is not None and holder != idb or _renders_by_name(idb):
                continue
            try:
                idb.name = wanted
            except Exception:
                continue
            adapters.note_name(idb, wanted)
            if idb.name == wanted:
                st = _rt()._STATES.get(u)
                for k in _NAME_KEYS if st is not None else ():
                    if k in st.values:
                        st.values[k] = wanted
                moved += 1
        done += moved
        if not moved:
            break
    return done


def name_scenes() -> None:
    """The timer: a scene whose name waited for the end of a render (_renders_by_name) gets it."""
    if not bpy.app.is_job_running('RENDER') and any(isinstance(idmap.find(u), bpy.types.Scene) for u in adapters.NAME_TAKEN):
        _sync_hidden_keys(resolve_taken_names())


# shortcut: the modifiers of Blender 4.2 to 5.3 with a path in them, a new one goes in here (#901: reading every object again costs a jump 15 %)
WITH_PATH = {"MESH_CACHE", "OCEAN", "FLUID", "NODES", "MULTIRES", "PARTICLE_SYSTEM", "CLOTH", "SOFT_BODY", "DYNAMIC_PAINT"}


def unheld_before() -> set:
    """Ids of the objects that were in the file, in no collection, before a step ahead of the position linked them."""
    hs = [h for s in bpy.data.scenes if (h := _rt().reg().history_for(idmap.uid_of(s))) is not None]
    return {u for h in hs for e in h.entries[h.cursor:] for u in (e.meta.get("extra") or {}).get("unheld", ())}


def jump_written(own: bool = True) -> None:
    """A jump has written every scene: objects no scene holds now go. own: one history moved alone, so an object
    it made again gets the values of its own history's position, not those of the step that made it."""
    sc = bpy.data.scenes if adapters.objects._OWN_PUT and len(bpy.data.scenes) > 1 else ()
    adapters.objects.remove_left([(s, v) for s in sc if type(v := _state(idmap.uid_of(s)).values.get(("scene", "objects"))) in (list, tuple)],
                                 unheld_before() if adapters.objects._LEFT else ())
    made, adapters.objects._MADE = adapters.objects._MADE, set()
    for u in made if own else ():
        if not getattr(_rt().reg().history_for(u), "entries", None):
            continue        # no step of its own: the step that made it is all there is
        ob, st, keys = idmap.find(u), _state(u), {}
        cap = capture(ob) if ob is not None and st.values else {}
        for aid, p in (k for k, v in cap.items() if st.values.get(k, v) != v):
            keys.setdefault(aid, set()).add(p)
        if keys:
            write(ob, st, keys)


_USED: set = set()           # the node groups the materials and groups this jump wrote use
_GROUPS_IN = weakref.WeakKeyDictionary()       # a step -> the node groups' paths in its records: read once, a step never changes


def _groups_in(h, i: int):
    e, K = h.entries[i], adapters.keys
    if (ps := _GROUPS_IN.get(e)) is None and (s := h.step(i) if has_records(e) else ()) is not None:
        ps = _GROUPS_IN[e] = {p for r in getattr(s, "records", None) or () for p in r.changes if p.startswith((K.NG_PREFIX, K.NGA_PREFIX, K.META_PREFIX))}
    return ps or ()


def group_steps(ahead: bool = False) -> dict:
    """#871: a node group's path -> (number, history, index) of the newest step up to here (ahead: of all) that records it."""
    out = {}
    for h in _rt().reg().histories.values():
        for i in range(len(h.entries) if ahead else h.cursor):
            for p in _groups_in(h, i):
                out[p] = max(out.get(p, (-1,)), (h.entries[i].seq, h, i), key=lambda x: x[0])
    return out


def _group_record(gu: str, steps: dict) -> dict:
    """A node group's record, animation and details there; where the step gave it to another owner, what it had."""
    out, K = {}, adapters.keys
    for p in (K.NG_PREFIX + gu, K.NGA_PREFIX + gu, K.META_PREFIX + gu):
        if p in steps:
            _seq, h, i = steps[p]
            ch = [r.changes[p] for r in h.step(i).records if p in r.changes]
            out[p] = next((new for _old, new in ch if new is not MISSING), ch[0][0])
    return out


def _make_waited_groups() -> None:
    """#871: a jump over the step that made a node group and the one that used it: no state holds it. It is missing, or as it was where the jump began."""
    ng = adapters.keys.NG_PREFIX
    held = {k[1][len(ng):] for s in _rt()._STATES.values() if s is not None and s.values for k in s.values if k[1].startswith(ng)}
    todo = sorted({ref for d in adapters.MISSING_REFS.values() for ref, _aid, _p in d.values() if idmap.find(ref) is None} | _USED - held)
    _USED.clear()
    steps, got = todo and group_steps(), {}
    for gu in todo:         # (grows: a group in a group)
        if (gu not in held or idmap.find(gu) is None) and (v := _group_record(gu, steps)):
            adapters._make_loose_again(v)
            got[gu] = v
            for n in (((v.get(ng + gu) or {}).get("tree") or {}).get("node") or {}).values():
                if isinstance(t := (n.get("props") or {}).get("node_tree"), dict) and t.get("ref") and t["ref"] not in todo:
                    todo.append(t["ref"])
    for gu, v in reversed(got.items()):       # the inner ones first
        if isinstance(g := idmap.find(gu), bpy.types.NodeTree):
            adapters.materials.write_group(gu, v.get(ng + gu))
            if isinstance(a := v.get(adapters.keys.NGA_PREFIX + gu), dict):
                adapters.write_anim_of(g, a)


def resolve_missing_refs() -> None:
    """D37: an object a restore couldn't refer to is back (the global history brought it back): put
    the recorded references in now, so Blender matches the history again. D55: then collections
    Hindsight made again that the jump took out and left empty are removed."""
    jump_written(False)
    let_drivers_run()
    resolve_taken_names()
    _sync_hidden_keys()
    adapters.objects._REMADE.clear()    # not after each scene: one may hold the object that records the data
    while adapters.objects.AGAIN:       # #901: made again with its paths as recorded, not as Blender turned them at the opening
        u = adapters.objects.AGAIN.pop()
        ob, st = idmap.find(u), _rt()._STATES.get(u)
        if ob is not None and st is not None and st.values and any(m.type in WITH_PATH for m in ob.modifiers):
            st.values = _rt().turned(st.values, {("object", k): v for k, v in adapters.modifier_values(ob).items()})
    if adapters.flush_loose_removals():       # D152: datablocks the jump went back over the making of
        # #116: one that stays (something unrecorded uses it) is the position's own, or the next operation
        # counts it as made there: a step at the jump's position that throws every later step away
        for sc in bpy.data.scenes:
            st = _rt()._STATES.get(idmap.uid_of(sc) or "")
            if st is not None and st.values:
                with contextlib.suppress(Exception):      # (as capture's _upd: a failed read changes nothing)
                    st.values.update({("scene", p): v for p, v in adapters.scene_loose(sc).items()})
    if _USED or adapters.MISSING_REFS:
        _make_waited_groups()
    if not adapters.MISSING_REFS:
        adapters.drop_recreated_orphans()
        return
    for ou, d in list(adapters.MISSING_REFS.items()):
        todo = {}
        for _path, (ref, aid, apath) in list(d.items()):
            if idmap.find(ref) is not None:
                todo.setdefault(aid, set()).add(apath)
        owner = idmap.find(ou)
        if todo and owner is not None:
            st = _state(ou)
            for aid, paths in todo.items():
                for p in paths:
                    w = adapters.WANTED.pop((ou, aid, p), MISSING)
                    if w is not MISSING:
                        st.values[(aid, p)] = w
            write(owner, st, todo)
        elif owner is None:
            adapters.MISSING_REFS.pop(ou, None)
    let_drivers_run()
    adapters.drop_recreated_orphans()


def _numbers(step) -> bool:
    """Only numbers of an object change in it (a move): they name no datablock, so a jump over it leaves none behind (#793)."""
    return step is None or all(r.adapter == "rna" and not {*repr([*r.changes.values()])} & {"'", '"', "{"} for r in step.records)


def crossed(moves) -> list:
    """The histories in which a jump of these (history, position) crosses more than plain numbers."""
    scenes = _local_scene_ids()
    return [h for h, p in moves if any(h.entries[i].meta.get("kind") == DATA and (not scenes.isdisjoint(h.members) or not _numbers(h.entries[i].step or h.step(i)))
                                       for i in range(len(h.entries))[min(h.cursor, p):max(h.cursor, p)])]


_UNUSED: set = set()           # #838: ids of the loose data (node groups too) our own jumps left unused


def left_changed() -> set:
    """#838: the scenes whose record gives something our jumps left unused another name or Fake User than it has now: Blender tells nobody."""
    return {u for u in (_local_scene_ids() & tracked_uids() if _UNUSED else ()) for x in _UNUSED
            if (m := _state(u).values.get(("scene", adapters.keys.META_PREFIX + x))) and (d := idmap.find(x)) and [d.name, bool(d.use_fake_user)] != m[1:3]}


def reach(moved) -> set | None:
    """The ids left_behind compares after a jump of these histories; None: all."""
    scenes, ids = _local_scene_ids(), {m for h in moved for m in h.members}
    return ids | scenes if scenes.isdisjoint(ids) else None


def left_behind(moves, first=None, gone=()):
    """#793: call it before a jump of these (history, position) and its answer after: loose data (node groups too, #875) that came or went, and collections
    and hiding of the objects moved (of all if a scene's history moves), that differ from the record only then are the state now: the jump left them,
    no step cuts what is ahead. gone: ids somebody else took away since. No id is given (uid_of): a jump takes away what has one and no step."""
    moved = crossed(moves)
    if not moved and first is None:
        return lambda: None
    only, mine = first or (reach(moved), None)
    mine is None and adapters.loose.forget_kept()
    objs = ("scene", "objects")
    found, uid, invs, A = set(), idmap.uid_of, [("scene", i) for i in (adapters.INV_LOOSE, adapters.INV_GROUPS)], adapters.objects
    with idmap.frame():
        refs = {c: uid(c) or "" for c in bpy.data.collections} | {s.collection: f"scene:{uid(s)}" for s in bpy.data.scenes}
        for u in tracked_uids() if only is None else tracked_uids() & only:
            idb, was = idmap.find(u), _state(u).values
            if idb is None or not was or is_linked(idb):
                continue
            if thing := isinstance(idb, bpy.types.Object):
                now = {("object", "hide"): A._hidden(idb), ("object", "collections"): sorted(refs[c] for c in A.users_collection(idb))}
                keys = {k for k in now if was.get(k, now[k]) != now[k]}
            else:
                now = {("scene", p): v for f in (adapters.scene_loose, adapters.scene_groups) for p, v in f(idb, uid).items() if p != adapters.keys.COMP_TREE}
                keys = now.keys() ^ {k for k in was if k[1].startswith(_LOOSE)}
                # an object's own history, or another scene's, can take it in or out here: one out and one in too
                if len(bpy.data.scenes) > 1 and A.holds_others(idb, was.get(objs, ())):
                    now[objs] = [x for o in idb.objects if o.library is None and not rigmark.is_rig(o) and (x := uid(o))]
                keys |= {(i, x) for i in (*invs, objs) if i in now and i in was for x in {*now[i]} ^ {*was[i]}}
                # #1073: a group's keys count as its own or not by who else plays them: only that they came or went, how it plays them is the same
                keys |= {k for k, v in now.items() if k[1].startswith(adapters.keys.NGA_PREFIX) and v and (a := was.get(k)) and a.keys() != v.keys()
                         and all(a[x] == v[x] for x in a.keys() & v.keys())}
            if mine is None and not thing:       # a held drag goes there and back before it settles
                adapters.loose._KEPT.update({k[1][len(adapters.keys.META_PREFIX):]: True for k, v in was.items() if k[1].startswith(adapters.keys.META_PREFIX) and v[0] == "lm" and v[2]})
            keys = {k for k in keys if k[1].rpartition(":")[2] not in gone}
            found |= {(thing and u, k) for k in keys}
            rest = {k for k in keys if (thing and u, k) not in mine} if mine is not None else set()
            for i, x in [k for k in rest if k[0] in invs and k[1] not in now[k[0]] and idmap.find(k[1])]:      # in use again, not gone
                m = was.get(("scene", adapters.keys.META_PREFIX + x))      # (none for an action: no jump takes its Fake User off)
                adapters.loose._KEPT[x] = bool(m and m[2])
            for k in rest - now.keys():
                was.pop(k, None)        # (an id of the inventory is no key)
            for i, x in [k for k in rest if k[0] in (*invs, objs)]:
                was[i] = sorted({*was[i]} ^ {x})
                i == objs or (_UNUSED.add if x in now[i] else _UNUSED.discard)(x)
            was.update({k: now[k] for k in rest & now.keys()})
    adapters.forget_loose_data()        # what was read here is kept: a rename right after would be two steps, its name and its record
    return lambda only=only, gone=(): left_behind((), (only, found), gone)


def _recorded(st: MeshState, aid: str, path: str):
    if path.startswith("snapshot:"):
        return st.snaps.get(path[9:])
    return st.values.get((aid, path), MISSING)


PUSH_IN_BACKGROUND = [False]   # tests: act as if each jump went onto Blender's undo stack
LOADING = [False]              # a load handler moves a mesh: with a file from the command line there is no undo stack yet, a push ends Blender
JUMPS_MAX = 512                # jumps remembered (Blender keeps at most 256 undo steps)


def can_push() -> bool:
    return not LOADING[0] and (not bpy.app.background or PUSH_IN_BACKGROUND[0])


def push_undo(message: str = "Hindsight jump") -> bool:
    """Put the state after a jump on Blender's undo stack (Object Mode only)."""
    if bpy.app.background or LOADING[0]:
        return can_push()
    try:
        wm = bpy.context.window_manager
        win = wm.windows[0]
        with bpy.context.temp_override(window=win):
            bpy.ops.ed.undo_push(message=message)
        return True
    except Exception as e:
        log.error_once(("undo_push", str(e)), f"could not add the jump to Blender's undo: {e}", e)
        return False


def mark_changed() -> None:
    """Blender takes the file as changed and asks before it closes. A jump in Object Mode does that with its entry on
    Blender's undo, one in another mode has none. With no undo steps allowed a push marks the file and adds nothing."""
    if bpy.data.is_dirty:
        return
    prefs = bpy.context.preferences
    steps, unsaved = prefs.edit.undo_steps, prefs.is_dirty
    try:
        prefs.edit.undo_steps = 0
        bpy.ops.ed.undo_push(message="Hindsight")
    except Exception as e:
        log.error_once(("mark_changed", str(e)), f"could not mark the file as changed: {e}", e)
    finally:
        prefs.edit.undo_steps = steps
        prefs.is_dirty = unsaved


def note_jump(hists: dict, values_before: dict, values_after: dict, meshes: dict | None = None, movie=None) -> None:
    """Remember a jump that was pushed onto Blender's undo stack (see on_undo). hists: history uid
    -> [cursor before, cursor after, length] for every history the jump moved; meshes: object uid ->
    [mesh fingerprint before, after] for every recorded mesh it wrote. Jumps undone in Blender and
    not redone are dropped: a new jump starts a new line of redo. movie: of Create time lapse, whose frames move the
    cursors on without a jump of their own (they needn't be where it left them): movie.lapse_mark before and after."""
    drop_undone_jumps()
    of = _rt().reg().histories
    _JUMPS.append({"hists": {k: [*v[:2], _steps(of.get(k))] for k, v in hists.items()}, "vb": values_before,
                   "va": values_after, "meshes": dict(meshes or {}), "undone": False, "movie": movie})
    del _JUMPS[:-_jumps_max()]


def _steps(h):
    """Which steps h has: one cut and another made leave their number as it was (#1018)."""
    return h and (len(h.entries), h.entries[-1].seq if h.entries else 0)


def _jumps_max() -> int:
    """Jumps worth remembering: each one is a Blender undo step, and Blender keeps only its own
    number of those (Preferences > System > Undo Steps; 0 means no limit there)."""
    try:
        n = int(bpy.context.preferences.edit.undo_steps)
    except Exception:
        n = 0
    return n if n > 0 else JUMPS_MAX


def recorded_values() -> dict:
    """uid -> recorded values of every tracked datablock that exists now (a global jump notes them
    before and after, see _jump_matches)."""
    out = {}
    for uid in tracked_uids():
        if idmap.find(uid) is not None:
            out[uid] = dict(_state(uid).values)
    return out


def drop_undone_jumps() -> None:
    """A new step or jump: Blender can no longer redo the jumps it undid."""
    _JUMPS[:] = [j for j in _JUMPS if not j["undone"]]


def _jump_candidate(direction: str):
    """The jump Blender's undo (the newest not undone) or redo (the oldest undone) would reach."""
    if direction == "redo":
        return next((j for j in _JUMPS if j["undone"]), None)
    return next((j for j in reversed(_JUMPS) if not j["undone"]), None)


def _jump_matches(j, seen: dict) -> bool:
    """Blender's data is exactly the state on the other side of jump j: every history it moved is
    where j left it, the recorded values and every mesh it wrote match."""
    rt = _rt()
    back = not j["undone"]
    for hid, (cb, ca, n) in j["hists"].items():
        h = rt.reg().histories.get(hid)
        if h is None or _steps(h) != n or h.cursor != (ca if back else cb) and not j.get("movie"):
            return False
    if j.get("movie"):
        from . import movie
        if movie.lapse_mark(bpy.context.scene) != j["movie"][0 if back else 1]:
            return False            # the undo of a frame, or of a change after it (strokes change no recorded value)
    want = j["vb"] if back else j["va"]
    if not want and not j["meshes"]:
        return False
    if not all(uid in seen and not _data_diff(vals, seen[uid]) for uid, vals in want.items()):
        return False
    # a datablock that exists on the other side of the jump only (brought back or removed by it)
    # must not exist now (a gone scene is in seen as {}, #110)
    if any(seen.get(uid) for uid in set(j["va"] if back else j["vb"]) - set(want)):
        return False
    for uid, (fb, fa, *written) in j["meshes"].items():
        ob = rt.find_object(uid)
        if ob is None and uid not in want:
            continue                    # #1061: the jump wrote its mesh and took it away
        if ob is None or ob.type != "MESH" or rt.mesh_fingerprint(ob, me=_written(ob, written)) != (fb if back else fa):
            return False
    return True


def _written(ob, written):
    """D205: the mesh a jump wrote for ob (by name, which Blender's undo keeps), when ob doesn't use it now (a jump
    across a change of mesh), else ob's mesh"""
    me = bpy.data.meshes.get(written[0]) if written else None
    return me if me is not None else ob.data


@guard.guarded("datarec")
def on_undo(direction: str = "undo") -> None:
    """After Blender's undo or redo: re-read tracked datablocks. If they now match the state before
    (undo) or after (redo) a Hindsight jump, the cursor follows; if they match a neighbouring step,
    the cursor moves one step; anything else becomes the new baseline (nothing is recorded)."""
    idmap.forget()
    adapters.forget_materials()
    with idmap.frame():
        return _on_undo(direction)


def _on_undo(direction: str):
    rt = _rt()
    _SHOWN.clear()
    # #1018: with Global Undo off Blender's undo reads every mesh again, at another address: it is the mesh its state is of
    was, at = dict(*rt._IN_UNDO[1:]), {me.session_uid: me.as_pointer() for me in bpy.data.meshes}
    _MESH_OF.update({u: at.get(was.get(p), p) for u, p in _MESH_OF.items()})
    _MESH_OWNER.update({at[was[p]]: u for p, u in list(_MESH_OWNER.items()) if was.get(p) in at})
    left, queued = _left_crossed(direction), set(_SWITCHES)
    _refresh_mesh_users(kept={u for u, me in left.items() if me == getattr(idmap.find(u), "data", None)})
    seen = {}
    for uid in tracked_uids():
        idb = idmap.find(uid)
        if idb is not None:
            seen[uid] = capture(idb)
        elif is_scene_state(uid):
            seen[uid] = {}        # #110: Blender's undo took a scene away (its making, or a jump's)
    if not seen:
        return set()
    moved, unknown = set(), []
    # Blender's undo reaches the newest jump not undone yet, its redo the oldest undone one; it
    # counts only while the histories are where that jump left them and the data (values and
    # meshes) is exactly the state on its other side.
    j = _jump_candidate(direction)
    if j is not None and _jump_matches(j, seen):
        from . import joinsep
        for hid, (cb, ca, _n) in j["hists"].items():
            h = rt.reg().histories[hid]
            # #1018: what isn't in the file now (deleted before the jump) is read from nowhere below: its state walks there
            h.goto(ca if j["undone"] else cb, {m: rt._STATES[m] for m in h.members if m in rt._STATES and m not in seen}, joinsep.join_states)
            moved.add(hid)
            for m in h.members:                     # Blender put the meshes back too
                ob = rt.find_object(m)
                if ob is None:
                    continue
                me = _written(ob, j["meshes"][m][2:]) if m in j["meshes"] else None
                if me is not None and me != ob.data:
                    # D205: its state is of the mesh the jump wrote, which it doesn't use now (#156)
                    from . import meshio
                    snap = meshio.read_snapshot(me, ob=ob, extras=rt.extras_on(ob))
                    rt._STATES[m] = MeshState(snap.counts, snap.arrays, _state(m).values)
                else:
                    rt.refresh_state_any_mode(ob)
                ou = _MESH_OWNER.get(me.as_pointer()) if me is not None else None
                owner = rt.find_object(ou) if ou and ou != m else None
                if owner is not None:
                    rt.refresh_state_any_mode(owner)    # D204: the jump wrote into its state too
        j["undone"] = not j["undone"]
    from . import movie
    sh, walked = bpy.context.scene.hindsight, set()
    framed = movie.undone_frame(sh.id_data) and sh.movie_mode and sh.use_global and not moved
    if framed:
        # the scene says which step the frame shows (two steps can look the same). The states walk there, so the compare
        # below finds a step made just after the scene's word: Blender keeps its undo before the timer moves the Step value
        vis = frozenset(rt._visible_uids())
        for hid, cur in globaltl.plan_global_goto(rt.reg(), sh.movie_step, vis, rt._groups(vis)).items():
            h = rt.reg().histories[hid]
            cur = min(cur, h.reach()[1])
            if any(is_switch(e.meta) for e in h.entries[min(cur, h.cursor):max(cur, h.cursor)]):
                h.cursor = cur          # across a change of mesh: the scene's state
                moved.add(hid)
            else:
                h.goto(cur, {m: rt._STATES[m] for m in h.members if m in rt._STATES})
                walked.add(hid)
    # Movie Mode keeps a scene it goes back over the making of: what Blender's undo brings there is beside no step
    # (unless it brings back a frame that shows a later step: then the cursors go there)
    kept = (framed or not (sh.movie_mode and sh.movie_step)) and any(("scene", adapters.SCENE_NAME) in (seen[u] if framed else _state(u).values) and (h := rt.reg().history_for(u)) is not None
               and h.cursor < len(h.entries) and (h.entries[h.cursor].meta.get("extra") or {}).get("scene") == "made" for u in seen)
    for uid, vals in seen.items():
        st = _state(uid)
        h = rt.reg().history_for(uid)
        idb = idmap.find(uid)
        mesh_step = None
        me = left.get(uid)
        # Edit Mode's undo of a frame brings the scene from before the last edit: its mesh says whether that edit is there
        edit = framed and me is None and getattr(idb, "mode", "") == "EDIT" and rt.edit_steps_on(idb) and idb.update_from_editmode()
        if edit:
            me = idb.data.copy()
        if isinstance(idb, bpy.types.Object) and idb.type == "MESH" and (edit or idb.mode == "OBJECT") and st.counts \
                and (me is not None or not mesh_owned_elsewhere(idb)):
            # deep: an undone Edit Mode step can change the edges alone (Sort Mesh Elements)
            mesh_step = rt._observe(idb, st, True, "Undo", "OBJECT", me=me, deep=True)
            rt._NATIVE_PENDING.discard(uid)
        if edit:
            bpy.data.meshes.remove(me)
        key = ("scene", adapters.SCENE_NAME)
        # a scene that came or went: everything comes or goes with it (no ownership moves, see _commit)
        diff = _diff(st.values, vals) if (key in st.values) != (key in vals) else _data_diff(st.values, vals)
        if (diff or mesh_step is not None) and h is not None and h.uid not in moved and not kept:
            # the direction Blender went first: after a step that returned to an earlier state,
            # both neighbours can match
            order = ((h.cursor, False), (h.cursor - 1, True)) if direction == "redo" or framed else \
                ((h.cursor - 1, True), (h.cursor, False))
            for idx, inverse in order:
                d = -1 if inverse else 1
                if _switch_of(h, idx, idx + d):
                    idx += d            # D231: the switch its operation recorded with it is crossed with it
                near = h.step(idx)
                if near is not None and _step_matches(near, uid, diff, mesh_step, st, inverse):
                    h.cursor = idx if inverse else idx + 1
                    if _switch_of(h, h.cursor - inverse, idx):
                        h.cursor += d
                    moved.add(h.uid)
                    break
            else:
                if h.cursor < len(h.entries):
                    unknown.append((h, st, vals, mesh_step, uid))
                if h.entries:
                    _SHOWN[uid] = vals, mesh_step
                    continue            # #1018: the state stays the slider's place's, the next change holds what differs
        st.values = vals
        if mesh_step is not None:
            rt._apply_to_state(st, mesh_step)
    ended = {h.uid for h in {x[0].uid: x[0] for x in unknown}.values() if h.uid not in moved and rt.to_end(h)}
    moved |= walked
    for h, st, vals, mesh_step, uid in unknown:
        if h.uid in ended:
            ob = idmap.find(uid)                # its state is the end's now
            _SHOWN[uid] = vals, _mesh_step(ob, uid, "") if getattr(ob, "type", "") == "MESH" and ob.mode == "OBJECT" else None
        else:
            _SHOWN.pop(uid, None)
            st.values = vals
            if mesh_step is not None:
                rt._apply_to_state(st, mesh_step)
            if h.uid not in moved:
                h.cursor = len(h.entries)       # across a change of mesh: the scene's state, as before
    for uid in set(_SWITCHES) - queued:
        h = rt.reg().history_for(uid)
        if h is not None and h.uid in moved and not _of_another_mesh(h):
            del _SWITCHES[uid]      # D207: queued from its cursor before the undo moved it (back before its change of mesh)
    if moved:
        rt.UNDO_MOVES[0] += 1
    _DIRTY.clear()
    _MESH_DIRTY.clear()
    rt.tag_redraw_all()
    return moved


def _left_crossed(direction: str) -> dict:
    """D206: object uid -> the mesh its #164 "left" step next to its cursor (the one Blender's undo or redo crosses) is
    of. Its mesh state is of that mesh (#156), whichever it uses now and whoever records it, so the undo compares the
    two (back on it, it owned it again and read its state from it: the step's change of it was lost to the compare)"""
    out = {}
    for h in _rt().reg().histories.values():
        i = h.cursor - 1 if direction == "undo" else h.cursor
        if not 0 <= i < len(h.entries) or (h.entries[i].meta.get("extra") or {}).get("mesh") != LEFT:
            continue
        e, step = h.entries[i], h.step(i)
        if step is None:
            continue
        was = next((r.changes["data"][0] for r in step.records if r.adapter == "rna" and "data" in r.changes), None)
        me = idmap.find(was) if isinstance(was, str) else None
        if isinstance(me, bpy.types.Mesh) and not me.is_editmode:
            out[e.target] = me
    return out


def _step_matches(step, uid, diff: dict, mesh_step, st, inverse: bool) -> bool:
    """True if what Blender's undo or redo changed is exactly this recorded step (or its undoing):
    the data records and, for a step with a mesh part, the mesh."""
    has_mesh = step.kind != DATA and step.target == uid
    if has_mesh != (mesh_step is not None):
        return False
    if has_mesh and not _rt()._inverse_matches(mesh_step, step, st, inverse):
        return False
    return _records_match(step, uid, diff, inverse)


def _records_match(step, uid, diff: dict, inverse: bool) -> bool:
    want = {}
    for r in step.records:
        if r.target != uid:
            continue
        for p, (o, n) in r.changes.items():
            if p.startswith("body:"):
                continue        # stored with the step, never read back from Blender (see _diff)
            want[(r.adapter, p)] = (n, o) if inverse else (o, n)
    if set(want) != set(diff):
        return False
    for k, (o, n) in want.items():
        do, dn = diff[k]
        for x, y in ((o, do), (n, dn)):
            if (x is MISSING) != (y is MISSING) or (x is not MISSING and not adapters.same(x, y, k[1])):
                return False
    return True


def rebaseline() -> None:
    """Re-read every tracked datablock without recording (after the data kinds change)."""
    for uid in tracked_uids():
        idb = idmap.find(uid)
        if idb is not None:
            st = _state(uid)
            st.values.update(capture(idb))
    _DIRTY.clear()


def prime() -> None:
    """Read baselines for every tracked datablock (after a file is loaded)."""
    with idmap.frame():
        read = set()
        _refresh_mesh_users(read)     # reads the mesh state of each mesh's owner
        for uid in tracked_uids():
            idb = idmap.find(uid)
            if idb is not None:
                # nothing changes in between: an owner's mesh state just read isn't read twice
                baseline(idb, uid, refresh=True, _mesh_read=uid in read)
            h = _rt().reg().history_for(uid)
            e = left_at(h) if h is not None and mesh_owned_elsewhere(idb) else None
            step = h.step(h.entries.index(e)) if e is not None else None
            if step is not None:
                # #160: its steps up to its cursor are of the mesh it used before a change of mesh (#156): its mesh
                # state is of that one, as in the session that saved it (it was read from the mesh it uses now)
                was = next((r.changes["data"][0] for r in step.records
                            if r.adapter == "rna" and "data" in r.changes), None)
                snap = ((step.extra or {}).get("_snapshots") or {}).get(was)
                me = idmap.find(was) if snap is None and isinstance(was, str) else None
                if me is not None:      # a file saved before #160: that mesh as it is now
                    from . import meshio
                    snap = meshio.read_snapshot(me)
                if snap is not None:
                    _rt()._STATES[uid] = MeshState(snap.counts, snap.arrays, _state(uid).values)


def left_at(h):
    """#160: the entry whose change of mesh left the mesh h's object's mesh state is of, when its steps up to its
    cursor are of another mesh than the one it uses now (the first change of mesh after its last mesh step), else
    None"""
    found = None
    for e in reversed(h.entries[:h.cursor]):
        if (e.meta.get("extra") or {}).get("mesh") == LEFT:
            return e                # #164: its mesh step is the last one, of the mesh it leaves
        if e.meta.get("kind") != DATA or is_switch(e.meta):
            return found
        if (e.meta.get("extra") or {}).get("mesh"):
            found = e
    return None


def _left_since_mesh_step(h, uid: str) -> bool:
    """D203: h holds a change of mesh of uid after its last mesh step (up to its cursor), so its mesh state
    may be of a mesh it used before the one it uses now (#156). D230: not when that change of mesh read the state
    again (READ; a step from before D230 is taken to have kept it)"""
    for e in reversed(h.entries[:h.cursor]):
        if e.target != uid:
            continue
        m = (e.meta.get("extra") or {}).get("mesh")
        if m and m not in ("switched", READ):
            return True
        if m or e.meta.get("kind") != DATA:
            return False
    return False


@contextlib.contextmanager
def _through_object():
    """Gives through(me): an object that uses mesh me, for its vertex groups, which Blender's API gives and makes
    through an object only (it keeps them on the mesh). One object for all: removing one looks through the file."""
    made = []

    def through(me):
        if made:
            made[0].data = me
        else:
            made.append(bpy.data.objects.new(me.name, me))
        return made[0]
    try:
        yield through
    finally:
        for ob in made:
            bpy.data.objects.remove(ob)


def remake_mesh(h, mu: str, back: bool):
    """#160: mesh mu, which a change of mesh in h left with no users (so Blender didn't save it), made again from the
    snapshot that step kept, with its name and uid. D198: going back, the step just crossed (the first at or after the
    cursor); going forward, the last one before it. #163: with its materials, custom properties and shape keys (a step
    from before #163 has none of them), D211: and vertex group weights, D220: and the actions it and its shape keys
    play (references, looked up now: one deleted since plays nothing). Returns it, or None."""
    for i in (range(h.cursor, len(h.entries)) if back else range(h.cursor - 1, -1, -1)):
        e = h.entries[i]
        left = (e.meta.get("extra") or {}).get("mesh_left")
        if left and left[0] == mu:
            step = h.step(i)
            snap = ((step.extra or {}).get("_snapshots") or {}).get(mu) if step is not None else None
            if snap is None:
                return None
            return make_mesh(left[1], mu, snap, left[2:])
    return None


def make_mesh(name: str, mu, snap, rest, me=None):
    """A mesh made again from its snapshot and _mesh_rest (a step from before a part was kept has less of it).
    me: this one, with the snapshot written to it already, gets the rest."""
    from . import meshio
    if me is None:
        me = bpy.data.meshes.new(name)
        meshio.write_snapshot(me, snap)
    mats, props, keys, anim, keys_anim, keys_uid, lists = (list(rest or ()) + [None] * 7)[:7]
    for ref in (mats or ())[len(me.materials):]:
        me.materials.append(idmap.find(ref) if ref else None)    # deleted since: an empty slot
    if props:
        adapters.write_id_props(me, props)
    # D210: the shape keys and vertex group weights only: the state it kept also has texture baselines
    extras = {k: a for k, a in snap.arrays.items() if k.startswith((meshio.SK_PREFIX, meshio.VG_PREFIX))}
    groups = [meshio.split_key(k)[0][len(meshio.VG_PREFIX):] for k in extras if k.startswith(meshio.VG_PREFIX)]
    if keys or groups or lists:
        with _through_object() as through:
            ob = through(me)
            adapters.write_mesh_lists(ob, lists or {})
            if keys:
                adapters._write_shapekeys(ob, keys)
            for g in groups:                        # D211
                if ob.vertex_groups.get(g) is None:
                    ob.vertex_groups.new(name=g)
            meshio.write_extras(ob, me, extras)
            adapters.after_mesh_write(ob)
    cols = me.color_attributes
    for field, layer in zip(("active_color_index", "render_color_index"), (lists or {}).get("colours") or ()):
        i = cols.find(layer) if layer else -1       # by name: the layers can come back in another order
        if i >= 0:
            setattr(cols, field, i)
    # D222: the uids before the actions, so drivers that read the mesh or its Key find them
    if mu:
        me[idmap.UID_PROP] = mu
        idmap.note(me, mu)
    if keys_uid and me.shape_keys is not None:
        me.shape_keys[idmap.UID_PROP] = keys_uid
        idmap.note(me.shape_keys, keys_uid)
    if anim:
        adapters.write_anim(me, anim)
    if keys_anim and me.shape_keys is not None:
        adapters.write_anim(me.shape_keys, keys_anim)
    return me


def forget() -> None:
    _DIRTY.clear()
    _WALKS.clear()
    _SWITCHES.clear()
    _RECENT.clear()
    _LEFT.clear()
    _HELD.clear()
    _OPENED[0] = True
    adapters.drivers.BY_HAND.clear()
    adapters.drivers.STOOD.clear()
    _KEPT.clear()
    for d in (keyed._NOTED, keyed._WHOLE, keyed._TOUCHED, keyed._LEFT, keyed._END, keyed._OWN, keyed._SEEN, keyed._TYPED):
        d.clear()
    _UNUSED.clear()
    adapters.loose._KEPT.clear()
    _CLOCK.update(last=None, gap=0.0, batch=None)
    adapters.forget_materials()
    adapters.loose.forget_snapshots()
    _BODIES.clear()
    _BODY_DIRTY.clear()
    _SCENE_UIDS.clear()
    _SCENES_SEEN[0] = None
    _MADE.clear()
    _JUMPS.clear()
    _MESH_DIRTY.clear()
    _MESH_USERS.clear()
    _MESH_NEW.clear()
    _MESH_OWNER.clear()
    _MESH_OF.clear()
    _EXCLUDED.clear()
    adapters.MISSING_REFS.clear()
    adapters.WANTED.clear()
    adapters.REF_NAMES.clear()
    adapters.NAME_TAKEN.clear()
    _GIVEN.clear()
    adapters.COLL_NAMES.clear()
    adapters._RECREATED.clear()
    _OPS["marker"] = None
