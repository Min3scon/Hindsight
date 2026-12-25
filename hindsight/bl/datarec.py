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

import bpy

from ..core.history import DATA_MARK, MeshState, WrongBase, known
from ..core.native import ENGINE as _ENGINE
from ..core.step import SNAPSHOTS_KEY
from ..core.types import DATA, DELTA, MISSING, DataChange, Entry, Snapshot, Step
from .prefs import value as _pref
from . import adapters, addresses, guard, idmap, log, rigmark

SETTLE = 0.3
CONTINUE = 1.5               # a "Change" step is continued, not followed by another, if the next update comes this soon
_CLOCK = {"last": None, "gap": 0.0, "batch": None, "next": None}    # time of the last update that made something dirty, the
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
    return max(SETTLE, 1.5 * _CLOCK["gap"])
# Modal operators that don't change data: navigation and UI. Anything else running means an
# operation is still in progress (transform, knife, a sculpt stroke, ...).
_PASSIVE_PREFIXES = ("VIEW3D_OT_rotate", "VIEW3D_OT_move", "VIEW3D_OT_zoom", "VIEW3D_OT_navigate",
                     "VIEW3D_OT_view", "VIEW3D_OT_fly", "VIEW3D_OT_walk", "VIEW3D_OT_ndof",
                     "SCREEN_OT_", "WM_OT_", "UI_OT_", "IMAGE_OT_view", "NODE_OT_view",
                     "GRAPH_OT_view", "ACTION_OT_view", "ANIM_OT_change_frame")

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
UNDOING = [False]            # on_undo is at work: the cursors aren't where the scene is yet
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
    n = 0
    with idmap.frame():
        for x in file_candidates():
            if is_tracked(x) != on:
                set_tracked(x, on, _refresh=False)
            n += isinstance(x, bpy.types.Object)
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
        for x in file_candidates():
            uid = idmap.claim(x)
            if uid is not None and uid not in r.disabled and uid not in off and uid not in r.everything:
                r.everything.add(uid)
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
        if not was_on and h is not None and h.entries:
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
    rt = _rt()
    h = rt.reg().history_for(uid)
    if h is not None and h.enabled and h.future_count() and rt.find_object(uid) and rt._changed_while_paused(idb, uid):
        n = rt.commit_paused(h, label, True)     # after the later steps
        if n:
            return h.entries[len(h.entries) - n:]
    refresh_mesh_users()
    in_mode = False
    if isinstance(idb, bpy.types.Object) and idb.type == "MESH":
        in_mode = idb.mode != "OBJECT" and _state(uid).counts and reads_mesh(idb)
        if in_mode or idb.mode == "OBJECT":
            _MESH_DIRTY.add(uid)
    made = commit(label=label, uids={uid}, mesh=IN_MODE if in_mode else True)
    if made and in_mode and idb.mode == "EDIT":
        _MESH_OF[uid] = idb.data.as_pointer()   # compared already: refresh_mesh_users made a second step after Edit Mode
    return made


IN_MODE = "in its mode"      # _commit's mesh: compared in the mode the object is in, not only in Object Mode


def reads_mesh(ob) -> bool:
    """Does catch_up compare ob's mesh too? In another mode than Object Mode when ob got another mesh, which it records:
    a step of its own would put the new mesh's shape on the old mesh, before the change of mesh."""
    rt = _rt()
    was = _state(idmap.uid_of(ob)).values.get(("rna", "data"))
    return ob.mode == "OBJECT" or not (
        isinstance(was, str) and idmap.find(was) == ob.data or rt._blocking(ob)     # (a copy still has its original's id)
        or mesh_owned_elsewhere(ob) or rt.dyntopo_active(ob) and rt.stroke_running())


def mesh_unrecorded(uid: str) -> bool:
    """Did the object get another mesh while Record everything is off for it? Sculpting is still recorded then, but
    not on a mesh its history doesn't know."""
    rt = _rt()
    st = rt._STATES.get(uid)
    if st is None or uid in rt.reg().everything or not scope_everything():
        return False
    return other_mesh(idmap.find(uid), st)


def other_mesh(ob, st) -> bool:
    """Does ob use another mesh than its state names? (a copy still has its original's id)"""
    was = st.values.get(("rna", "data"))
    return isinstance(was, str) and isinstance(ob, bpy.types.Object) and ob.type == "MESH" and idmap.find(was) != ob.data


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


def capture(idb) -> dict:
    """(adapter, path) -> value for every adapter that handles this datablock and is switched on."""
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
        if not adapter_ok(a.id):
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
    return out


UVMAPS = ("object", "uvmaps")


def take_uvmaps(obj, st, step) -> None:
    """The UV maps a paused Dyntopo visit changed go with its step, or their list would be a step of its own."""
    old, new = st.values.get(UVMAPS), adapters.group_lists(obj)["uvmaps"]
    if old is not None and old != new and is_tracked(obj):
        step.records.append(DataChange(UVMAPS[0], step.target, {UVMAPS[1]: (old, new)}))
        st.values[UVMAPS] = new


# adapter -> path -> the (adapter, path) key: every object's recorded values share the same key
# tuples instead of each holding its own (about a quarter of what an object's values take)
_KEYS: dict = {}


def refresh_mesh_users(jumped: bool = False) -> None:
    """Which tracked object records each mesh (to see Object Mode changes to it). D39: a mesh shared
    by linked duplicates (Alt+D) is recorded once, by its owner: the object that recorded it first
    (kept while it uses the mesh, but given back to one whose steps are before its cursor, D187),
    otherwise the first by name. Any other user of the mesh records
    only its own object data, and an object that becomes the owner starts from its mesh as it is (as
    the owner recorded it when the owner is gone, D189)."""
    with idmap.frame():
        # jumped: only where the jump left an object with a mesh nobody records (a change of mesh crossed). An owner
        # that is gone keeps its mesh: it comes back with the slider, and its steps go on from its state (D44). Not while
        # a mesh waits for its timer (Movie Mode): the one on screen is of the place before, the timer asks again
        rt = _rt()
        if jumped and any(rt._STATES.get(u) is st for u, (st, _t) in rt._WAITS.items()):
            return
        # (only what the jump touched can have got another mesh)
        if jumped and not any(isinstance(ob := idmap.find(u), bpy.types.Object) and ob.type == "MESH" and ob.data is not None
                              and ob.data.as_pointer() not in _MESH_OWNER
                              for u in (tracked_uids() if TOUCHED[0] is None else tracked_uids() & TOUCHED[0])):
            return
        _refresh_mesh_users()


def settle_strayed() -> None:
    """After a jump: an object that is back at its cursor's place, values and mesh, is no longer marked (#632)"""
    for u, at in list(_STRAYED.items()):
        h = _rt().reg().history_for(u)
        if h is not None and at == h._id(h.cursor) and idmap.find(u) is not None:
            del _STRAYED[u]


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
            if not UNDOING[0] and (hu := rt.reg().history_for(uid)) is not None:
                if mine is not None and mine.counts and uid in _MESH_OF and uid not in hu.loose and uid not in _STRAYED:
                    hu.note(uid, mine)
                hu.note(uid, rt._STATES[uid])       # at this place its state can be of either mesh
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


def mesh_shared(uid: str) -> bool:
    """Does another recorded object use the mesh uid's state is of? uid's own object can be gone (deleted)."""
    ob = idmap.find(uid)
    if ob is not None and (getattr(ob, "type", None) != "MESH" or ob.data.users < 2):
        return False
    ptr = _MESH_OF.get(uid) if ob is None else ob.data.as_pointer()
    return ptr is not None and any(
        o is not None and getattr(o, "type", None) == "MESH" and o.data.as_pointer() == ptr
        for o in (idmap.find(u) for u in tracked_uids() if u != uid))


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
    for u in depsgraph.updates:
        idv = u.id
        orig = getattr(idv, "original", idv)
        adapters.value_changed(orig)          # D117: its kept settings are read again
        if isinstance(orig, mats):
            ou = adapters.material_changed(orig)   # D112: its object records it
            if ou in uids:
                _DIRTY[ou] = now
            continue
        uid = idmap.uid_seen(orig)
        if uid in uids:
            _DIRTY[uid] = now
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


def _mesh_snapshot(uid, body, through):
    """(a snapshot of the mesh behind a body, _mesh_rest of it) while the mesh datablock still exists."""
    if not isinstance(body, dict) or body.get("type") != "MESH" or not body.get("data"):
        return None
    me = idmap.find(body["data"])
    if me is None:
        return None
    from . import meshio
    if me.is_editmode:      # its attributes are the edit-mode layers now: read a plain copy
        with _rt().suspended():
            tmp = me.copy()
            try:
                snap = meshio.read_snapshot(tmp)
                with _through_object() as own:       # its own: removing tmp removes the object that uses it too
                    return snap, _mesh_rest(tmp, snap, own)
            finally:
                bpy.data.meshes.remove(tmp)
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


def _keep_meshes(ob, uid: str, was, now, extra: dict, st=None, mesh_step=None, came=None) -> None:
    """Keeps the two meshes of a change of mesh in its step's extra. st: the state, when it stays of the mesh ob leaves
    (mesh_step: its last step there). came: the mesh as it came, when it was changed since."""
    me = idmap.find(was) if isinstance(was, str) else None
    if isinstance(me, bpy.types.Mesh) and (st is not None or not me.users):
        # #160: that state, for a load (prime), and the mesh for remake_mesh when nothing uses it (Blender
        # won't save it)
        from . import meshio
        snap = st.to_snapshot() if st is not None else meshio.read_snapshot(me)
        if st is not None and mesh_step is not None:     # #164: as this step leaves it
            left = MeshState(snap.counts, snap.arrays)
            _rt()._apply_to_state(left, mesh_step)
            snap = left.to_snapshot()
        extra.setdefault("_snapshots", {})[was] = snap
        if not me.users:
            with _through_object() as through:
                extra["mesh_left"] = [was, me.name, *_mesh_rest(me, None if st is not None else snap, through)]
    if isinstance(now, str) and isinstance(ob.data, bpy.types.Mesh) and ob.data.library is None:
        kept = None
        try:            # #632: and the mesh it came to: Blender's undo can take it away
            with _through_object() as through:
                kept = _mesh_snapshot(uid, {"type": "MESH", "data": now}, through)
        except Exception as e:                  # an extra: the step is recorded without it
            log.error_once(("mesh_now", str(e)), f"could not keep the mesh an object changed to: {e}", e)
        if kept is not None:
            if came is not None:        # what was painted on it since is the next step's
                same = kept[0].arrays if kept[0].counts == came.counts else {}
                kept = Snapshot(came.counts, {**same, **came.arrays}), kept[1]
            extra.setdefault("_snapshots", {})[now] = kept[0]
            extra["mesh_now"] = [now, ob.data.name, *kept[1]]


def _operation_running(own: bool = False) -> bool:
    """own: only Blender's own operators count; an add-on's can run for the whole session."""
    try:  # runs every timer tick: a try costs nothing, suppress costs a context manager
        for win in bpy.context.window_manager.windows:
            for op in getattr(win, "modal_operators", ()):
                if not op.bl_idname.startswith(_PASSIVE_PREFIXES) and not (
                        own and hasattr(bpy.types, op.bl_idname)):      # bpy.types has only those made in Python
                    return True
    except Exception:
        pass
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
    if not flush and (rt._SUSPEND[0] or _operation_running()):
        return
    idle = not any_tracked()
    if not idle:
        check_exclusion()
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


def _diff(old: dict, new: dict) -> dict:
    """(adapter, path) -> (old, new) for every value that differs (MISSING on a side it lacks). An
    adapter that is switched off (after an error) is left out: its values aren't read any more,
    which isn't a removal."""
    out, hidden = {}, {}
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
        out.update((k, ch) for k, ch in hidden.items() if not adapters.same(*ch))
    if failed:
        out = {k: v for k, v in out.items() if k[0] not in failed}
    return out


def _plays(path: str) -> bool:
    """A recorded value that says what is animated: the drivers and the action played, or an action's keys."""
    return path.startswith(adapters.ACT_PREFIX) or adapters.assignment_path(path)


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


def _owner_moves(st, changes: dict) -> None:
    """Values an object records for data it owns (its mesh's properties, the materials it records)
    come and go with the ownership: another user deleted, a material put in a slot. That isn't a change
    of the data, so it only becomes the new baseline (no step)."""
    for k in _moves_only(changes):
        _a, b = changes.pop(k)
        if b is MISSING:
            st.values.pop(k, None)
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
    if ob.mode != "OBJECT":
        return _step_in_mode(ob, uid, st, label)
    deep = "corners" if len(me.vertices) <= OBJECT_DEEP_MAX else False
    step = rt._observe(ob, st, True, label, "OBJECT", me=me, deep=deep)
    h = rt.reg().history_for(uid) if step is not None and uid in _JUMP_MESH else None
    if h is not None and me is ob.data and _JUMP_MESH[uid] == (h._id(h.cursor), rt.mesh_fingerprint(ob)):
        leave_loose(h, uid, st, step, ob)       # #500: as the jump left it
        return None
    return step


def _step_in_mode(ob, uid: str, st, label: str):
    """_mesh_step in another mode than Object Mode (catch_up): read as runtime.commit reads it there."""
    rt = _rt()
    dyn, was = rt.dyntopo_active(ob), bool(rt._DYN_LAST.get(uid))
    if dyn:
        rt._flush_dyntopo(ob)
    mode = "OBJECT" if ob.mode == "TEXTURE_PAINT" and not rt.texture_on() else ob.mode
    tmp = None
    if mode == "EDIT":
        with rt.suspended():
            ob.update_from_editmode()
            tmp = ob.data.copy()
    try:
        step = rt._observe(ob, st, True, label, mode, me=tmp, deep=True)
    finally:
        if tmp is not None:
            with rt.suspended():
                bpy.data.meshes.remove(tmp)
    if step is not None and (dyn or was):
        step.extra = dict(step.extra or {}, dyn=[int(was), int(dyn)])     # D145
        rt._DYN_LAST[uid] = dyn
    return step


@guard.guarded("datarec")
def flush_pending() -> bool | None:
    """#107: an operator that ended since the timer last ran, or a change still waiting to settle, is
    recorded before a jump moves any history. Kept for later, it would count as made at the new
    position and throw away every step after it. #309: True when one still waits for memory: no jump then."""
    _WAITS.clear()
    tick(flush=True)
    return bool(_WAITS)


@guard.guarded("datarec")
def commit(label: str = "Change", uids=None, mesh: bool = True, settled: bool = False) -> list:
    """Record what changed on the dirty (or given) datablocks as one step per history. With mesh,
    a tracked mesh object in Object Mode whose mesh got an update is compared too, and what changed
    goes into the same step."""
    with idmap.frame():
        return _commit(label, uids, mesh, settled)


def _commit(label: str, uids, mesh: bool, settled: bool = False) -> list:
    rt = _rt()
    targets = list(uids) if uids is not None else list(_DIRTY)
    for u in targets:
        _DIRTY.pop(u, None)
    began = _CLOCK["batch"]          # when the changes recorded now began (D147)
    _CLOCK["batch"] = None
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

    def one(uid):
        nonlocal op_first, tracked
        if uid not in tracked:
            return
        idb = idmap.find(uid)
        gone = idb is None and is_scene_state(uid)      # #110: every value of the scene goes with it
        if (idb is None and not gone) or (idb is not None and is_linked(idb)):
            return
        if isinstance(idb, bpy.types.Object) and rt.is_excluded(idb):
            _EXCLUDED.add(uid)       # D54: nothing is recorded for it (caught up when it's back)
            return
        hist = rt.reg().history_for(uid)
        if hist is not None and hist.away() and hist.enabled and (
                idb is not None and _still_left(hist, uid, idb) or not rt.keep_later(hist)):
            return                # nothing but what Blender's undo left, or the user is asked first
        mesh_step = None
        if mesh and uid in _MESH_DIRTY and not (isinstance(idb, bpy.types.Object) and idb.type == "MESH"
                                                and idb.mode == "OBJECT" and _mesh_busy(idb)):
            _MESH_DIRTY.discard(uid)
            if isinstance(idb, bpy.types.Object) and idb.type == "MESH" and (idb.mode == "OBJECT" or mesh == IN_MODE):
                if adapter_ok("object_mesh"):
                    try:
                        mesh_step = _mesh_step(idb, uid, label)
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
        if gone:
            changes = {k: (v, MISSING) for k, v in st.values.items() if not k[1].startswith("body:")}
            new = {}
        else:
            new = capture(idb)
            changes = {} if fast and _same_values(st.values, new) else _diff(st.values, new)
            new = _without_left(uid, changes, new)
        if (is_scene and changes and settled and not made and uid not in late
                and (_RECENT.keys() - {uid}) & set(targets) and not _brings(changes)):
            late.add(uid)            # #731: nothing another step points at: after the drag it joins,
            targets.append(uid)      # else the drag would get a second step
            return
        if changes and not (made or gone):
            _owner_moves(st, changes)         # (made or deleted: everything comes or goes with it)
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
            snaps, read = {}, {}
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
                            read[mu] = _mesh_snapshot(ou, body, through)
                        if read[mu] is not None:
                            snaps[ou], rest = read[mu]
                            body = dict(body, mesh=rest)    # #497: Blender doesn't save a mesh nothing uses
                    if ou in new_set:
                        by_adapter["scene"][f"body:{ou}"] = (MISSING, body if body is not None else MISSING)
                    else:
                        by_adapter["scene"][f"body:{ou}"] = (body if body is not None else MISSING, MISSING)
            if snaps:
                extra["_snapshots"] = snaps
            _BODY_DIRTY.clear()
        if is_scene and (gone or made) and MISSING in by_adapter.get("scene", {}).get(adapters.SCENE_NAME, ()):
            extra["scene"] = "deleted" if gone else "made"     # runtime: the history of a scene that can be gone
        if "data" in by_adapter.get("rna", ()):
            was = by_adapter["rna"]["data"][0]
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
            _keep_meshes(idb, uid, was, by_adapter["rna"]["data"][1], extra, st if keeps else None, mesh_step)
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
            if extra.get("mesh") != LEFT:
                step.on = idmap.claim(idb.data) or ""       # #500: the mesh it is of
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
        if mesh_step is not None and uid not in h.sums:
            h.note(uid, st)
        st.snaps.update(extra.get("_snapshots") or {})
        knew = st.at == (h.uid, h._id(h.cursor))
        place(h, step)
        if mesh_step is not None:
            h.note(uid, st)
        elif knew:
            st.at = (h.uid, step.seq)       # its mesh is as it was
        if settled and label == "Change" and not extra and group is None:
            _RECENT[uid] = (step.seq, _now())
        if switch is not None:
            switch.seq = rt.reg().new_seq()
            place(h, switch)
    for uid in targets:
        n, kept = len(steps), ({uid} & _MESH_DIRTY, {uid} & _MADE, {k: v for k, v in _SWITCHES.items() if k == uid})
        try:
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


def scene_here(uid: str, sc, st):
    """#110: a jump went over a scene's making, deletion or renaming: make it again with its id (the writers
    that follow put its values back), remove it, or give it its name back. Returns the scene, or None."""
    name = st.values.get(("scene", adapters.SCENE_NAME))
    if sc is not None and not isinstance(sc, bpy.types.Scene):
        return sc
    if name is None and sc is not None and (("scene", "objects") in st.values or ("scene", "collections") in st.values):
        return sc          # #765: beta 2 didn't note the name. Not known, never "not made yet": that has no values at all
    try:
        if name is None:
            if sc is not None:
                bpy.data.scenes.remove(sc)        # (its id stays noted, see idmap.unnote; the window shows another scene; what only it held stays)
            return None
        if sc is None:
            sc = bpy.data.scenes.new(name)
            sc[idmap.UID_PROP] = uid
            idmap.note(sc, uid)
        elif sc.name != name:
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


def _settings(old, new, at: tuple, out: set) -> None:
    """#719: adds to `out` the settings that differ, looked for inside a value that holds several (a constraint stack,
    a material). Three numbers are three axes. A colour, a curve's point and a custom property are one setting: a drag
    on a colour wheel moves now one channel, now another. shortcut: other pairs and fours of numbers are one setting
    too; tell them apart by RNA subtype if two of them typed at once must be two steps."""
    if _same_value(old, new):
        return
    custom = "idprops" in at or "sysprops" in at
    if custom:       # an add-on's group is stored by the first move of one of its sliders
        old, new = ({} if v is MISSING and isinstance(w, dict) else v for v, w in ((old, new), (new, old)))
    if isinstance(old, dict) and isinstance(new, dict):
        for k in old.keys() | new.keys():
            _settings(old.get(k, MISSING), new.get(k, MISSING), (*at, k), out)
    elif isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)) and len(old) == len(new) and not (
            all(type(x) is float for x in new)
            and (len(new) != 3 and "rotation" not in str(at[-1]) or "color" in str(at[-1]) or custom)):
        for i, (o, n) in enumerate(zip(old, new)):
            if type(o) is not int or o != n:     # (a million whole numbers, one of them changed)
                _settings(o, n, (*at, i), out)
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
            _settings(old, new, (a, path), was)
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
    rt._journal("TRUNC", {"hist": h.uid, "keep": at})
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


def write(idb, st: MeshState, data_keys: dict, shape: bool = False) -> None:
    """Write the recorded values of the given paths back to the datablock."""
    rt = _rt()
    want = st.values.get(("scene", "objects"), MISSING) if "objects" in data_keys.get("scene", ()) else MISSING
    away = [u for u in want if idmap.find(u) is None] if want is not MISSING else ()
    items = list(data_keys.items())
    if "data" in data_keys.get("rna", ()):
        items.sort(key=lambda kv: kv[0] != "rna")   # #163: the data first: the slots, shape keys, ... are of it
    failed = {}         # adapter -> the paths Blender refused (None: not known which), empty: it set the nearest (#653)
    whole = False       # did one fail as a whole?
    driven = adapters.animated_slots(idb) if any(_plays(p) for ps in data_keys.values() for p in ps) else {}
    adapters.REFUSED.clear()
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
        if driven and adapter_ok("rna"):
            # A step made before #681 doesn't hold the value its driver took over: what the driver left is no change
            # the person made, so the value goes back to the last one recorded
            now = adapters.animated_slots(idb)
            back = {p: st.values[("rna", p)] for p, i in driven.items() if i != now.get(p) and ("rna", p) in st.values}
            try:
                adapters.ADAPTERS["rna"].write(idb, back)
            except Exception as e:
                _adapter_failed("rna", e, "apply")
    with contextlib.suppress(Exception):
        idb.update_tag()
    sync_taken_names()
    sync_missing_refs(idb, st, data_keys)
    if failed or any(type(st.values.get((aid, p))) is dict for aid, ps in data_keys.items() for p in ps):
        differs = _diff(st.values, capture(idb))        # (it also takes in what an older version's record doesn't hold)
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
    _DIRTY.pop(idmap.uid_of(idb), None)
    objects = st.values.get(("scene", "objects")) if "objects" in data_keys.get("scene", ()) else None
    if isinstance(objects, (list, tuple, set, frozenset)):
        # #623: an object that wasn't in the file when it was opened (prime): what it is made with is its baseline, or
        # its own steps would leave the rest of its values unknown, and the next look at it would record them all
        for u in tracked_uids().intersection(objects):
            ob = idmap.find(u) if not _state(u).values else None
            if ob is not None:
                baseline(ob, u)
    if TOUCHED[0] is not None:
        TOUCHED[0].update((idmap.uid_of(idb), *away))
    CAME.extend(away)
    _at_their_steps(away)


CAME: list = []      # uids of the objects this move of a jump has brought back (runtime.global_goto empties it)


def _at_their_steps(uids) -> None:
    """#467: objects a jump has just brought back. The step that has them back has the values of when it was made, and
    their own history can stand at another step by now (deleted at step 1, step 2 back by Blender's undo): they get
    that step's values. Left as they came, the difference would be recorded as the user's and drop the undone steps."""
    rt = _rt()
    for uid in uids:
        idb, st, h = idmap.find(uid), rt._STATES.get(uid), rt.reg().history_for(uid)
        if idb is None or st is None or not st.values or is_linked(idb):
            continue
        stray = h is not None and uid in _STRAYED
        if stray:                       # #632: its state stayed at another place while it was deleted (follow)
            vals = _values_here(h, uid, _STRAYED[uid], st.values)
            if vals is None:
                continue                # a step between can't be read
            st.values, _STRAYED[uid] = vals, h._id(h.cursor)    # still marked: its mesh state isn't there yet
        # not where the values on screen may be the user's own: not recorded, or left by Blender's undo
        if h is None or not h.enabled or (uid in h.off if stray else h.away()) or rt.is_excluded(idb):
            continue
        if uid in _EXCLUDED:
            h.off[uid] = st.values      # changed while left out, then deleted: that stays, and is recorded after the last step
            continue
        _write_off(idb, st)


def _write_off(idb, st: MeshState) -> None:
    """Write the recorded values that aren't on screen."""
    keys = {}
    for a, path in _off(st, capture(idb)):
        keys.setdefault(a, set()).add(path)
    write(idb, st, keys)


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


def sync_missing_refs(idb, st: MeshState, data_keys: dict) -> None:
    """D60: a reference that couldn't be put back (the object it points to is deleted now): the
    recorded value waits with the note (resolve_missing_refs puts it in when that object is back) and
    the state is what Blender has, so the next operation doesn't record the difference as a change."""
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


_NAME_KEYS = (("rna", "name"), ("scene", adapters.SCENE_NAME))     # a scene's name is its own key (#110)


def _sync_hidden_keys() -> None:
    """#123: an object's Hidden is keyed by scene name ("Made/ViewLayer"), so while a scene made again can't
    have its recorded name, every object's recorded Hidden is what Blender has (as D47 does for the name)."""
    if not any(isinstance(idmap.find(u), bpy.types.Scene) for u in adapters.NAME_TAKEN):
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
            if holder is not None and holder != idb:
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


def resolve_missing_refs() -> bool:
    """D37: an object a restore couldn't refer to is back (the global history brought it back): put
    the recorded references in now, so Blender matches the history again. D55: then collections
    Hindsight made again that the jump took out and left empty are removed. True if it wrote anything."""
    wrote = resolve_taken_names() > 0
    _sync_hidden_keys()
    if adapters.flush_loose_removals():       # D152: datablocks the jump went back over the making of
        # #116: one that stays (something unrecorded uses it) is the position's own, or the next operation
        # counts it as made there: a step at the jump's position that throws every later step away
        for sc in bpy.data.scenes:
            st = _rt()._STATES.get(idmap.uid_of(sc) or "")
            if st is not None and st.values:
                with contextlib.suppress(Exception):      # (as capture's _upd: a failed read changes nothing)
                    st.values.update({("scene", p): v for p, v in adapters.scene_loose(sc).items()})
    if not adapters.MISSING_REFS:
        adapters.drop_recreated_orphans()
        return wrote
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
            wrote = True
        elif owner is None:
            adapters.MISSING_REFS.pop(ou, None)
    adapters.drop_recreated_orphans()
    return wrote


def _recorded(st: MeshState, aid: str, path: str):
    if path.startswith("snapshot:"):
        return st.snaps.get(path[9:])
    return st.values.get((aid, path), MISSING)


PUSH_IN_BACKGROUND = [False]   # tests: act as if each jump went onto Blender's undo stack
JUMPS_MAX = 512                # jumps remembered (Blender keeps at most 256 undo steps)


def can_push() -> bool:
    return not bpy.app.background or PUSH_IN_BACKGROUND[0]


def push_undo(message: str = "Hindsight jump") -> bool:
    """Put the state after a jump on Blender's undo stack, whatever the mode (see _push_jump)."""
    if bpy.app.background:
        return PUSH_IN_BACKGROUND[0]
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
    """Blender takes the file as changed and asks before it closes. A jump does that with its entry on
    Blender's undo, unless it got none. With no undo steps allowed a push marks the file and adds nothing."""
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


def note_jump(hists: dict, values_before: dict, values_after: dict, meshes: dict | None = None) -> None:
    """Remember a jump that was pushed onto Blender's undo stack (see on_undo). hists: history uid
    -> [cursor before, cursor after, the ids of those positions] for every history the jump moved; meshes: object uid ->
    [mesh fingerprint before, after] for every recorded mesh it wrote. Jumps undone in Blender and
    not redone are dropped: a new jump starts a new line of redo."""
    drop_undone_jumps()
    _JUMPS.append({"hists": {k: list(v) for k, v in hists.items()}, "vb": values_before,
                   "va": values_after, "meshes": dict(meshes or {}), "undone": False})
    del _JUMPS[:-_jumps_max()]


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
    for hid, (cb, ca, *ids) in j["hists"].items():
        h = rt.reg().histories.get(hid)
        if h is None or h.cursor != (ca if back else cb):
            return False
        if max(cb, ca) > len(h.entries) or [h._id(cb), h._id(ca)] != ids:
            return False                # cut since: another step has that number now
    want = j["vb"] if back else j["va"]
    if not want and not j["meshes"]:
        return False
    if not all(uid in seen and not _data_diff(vals, seen[uid]) for uid, vals in want.items()):
        return False
    # a datablock that exists on the other side of the jump only (brought back or removed by it)
    # must not exist now (a gone scene is in seen as {}, #110)
    other_side_only = set(j["va"] if back else j["vb"]) - set(want)
    if any(seen.get(uid) for uid in other_side_only):
        return False
    for uid, (fb, fa, *written) in j["meshes"].items():
        ob = rt.find_object(uid)
        if ob is None and uid in other_side_only and all(rt._plays_alone(rt.reg().histories[i], min(c[:2]), max(c[:2]))
                                                         for i, c in j["hists"].items() if uid in rt.reg().histories[i].members):
            continue                    # deleted or joined on this side: no mesh to compare, its history goes along
        if ob is not None and not _written(ob, written).users:
            continue                    # the jump went on to another mesh and nobody uses this one: undo may leave it as it is
        if ob is None or ob.type != "MESH" or rt.mesh_fingerprint(ob, me=_written(ob, written)) != (fb if back else fa):
            return False
    return True


def _written(ob, written):
    """D205: the mesh a jump wrote for ob (its session_uid, which Blender's undo and a rename keep), when ob doesn't use
    it now (a jump across a change of mesh), else ob's mesh"""
    if not written or ob.data.session_uid == written[0]:
        return ob.data
    return next((me for me in bpy.data.meshes if me.session_uid == written[0]), ob.data)


@guard.guarded("datarec")
def on_undo(direction: str = "undo") -> None:
    """After Blender's undo or redo: re-read tracked datablocks. If they now match the state before
    (undo) or after (redo) a Hindsight jump, the cursor follows; if they match a neighbouring step,
    the cursor moves to the nearest step that has what is on screen; if none has, state and cursor stay
    and the panel says so (nothing is recorded). A paused object follows a jump only."""
    idmap.forget()
    adapters.forget_materials()
    with idmap.frame():
        try:
            return _on_undo(direction)
        finally:
            addresses.settle()           # no push of ours follows here


def _on_undo(direction: str):
    rt = _rt()
    left, queued = _left_crossed(direction), set(_SWITCHES)
    _JUMP_LEFT.clear()                      # another place: what is there is looked at below
    was = dict(rt._STATES)
    UNDOING[0] = True
    try:
        _refresh_mesh_users(kept={u for u, me in left.items() if me == getattr(idmap.find(u), "data", None)})
    finally:
        UNDOING[0] = False
    reread = {u for u, s in rt._STATES.items() if u in was and was[u] is not s}
    for uid in set(_SWITCHES) - queued:
        del _SWITCHES[uid]      # D207, #500: Blender's undo changed this mesh, not the user: no step, wherever the cursor goes
    moved = _across_change_of_mesh(direction)
    seen = {}
    for uid in tracked_uids():
        idb = idmap.find(uid)
        if idb is not None:
            seen[uid] = capture(idb)
        elif is_scene_state(uid):
            seen[uid] = {}        # #110: Blender's undo took a scene away (its making, or a jump's)
    # Blender's undo reaches the newest jump not undone yet, its redo the oldest undone one; it
    # counts only while the histories are where that jump left them and the data (values and
    # meshes) is exactly the state on its other side. Also when nothing is tracked: that jump is on Blender's undo too (#500).
    j = _jump_candidate(direction)
    if j is not None and _jump_matches(j, seen):
        for hid, (cb, ca, *_ids) in j["hists"].items():
            h, was = rt.reg().histories[hid], cb if j["undone"] else ca
            h.cursor = cb if not j["undone"] else ca
            follow(h, was, h.members)
            moved.add(hid)
            for m in h.members:                     # Blender put the meshes back too
                ob = rt.find_object(m)
                if ob is None:
                    continue
                me = _written(ob, j["meshes"][m][2:]) if m in j["meshes"] else None
                if me is not None and me != ob.data and mesh_owned_elsewhere(ob):
                    # D205: the mesh it uses now is another object's to record: its state is of the one the jump wrote
                    from . import meshio
                    snap = meshio.read_snapshot(me, ob=ob, extras=rt.extras_on(ob))
                    rt._STATES[m] = MeshState(snap.counts, snap.arrays, _state(m).values)
                else:
                    _read_again(h, m, ob)
                ou = _MESH_OWNER.get(me.as_pointer()) if me is not None else None
                owner = rt.find_object(ou) if ou and ou != m else None
                if owner is not None:
                    rt.refresh_state_any_mode(owner)    # D204: the jump wrote into its state too
                if m not in seen and rt._STATES[m].values:      # not tracked: nobody reads its values below
                    rt._STATES[m].values = _values_here(h, m, h._id(was), rt._STATES[m].values) or rt._STATES[m].values
        j["undone"] = not j["undone"]
    jumped, todo, stray = set(moved), {}, {}
    for uid, vals in seen.items():
        st = _state(uid)
        h = rt.reg().history_for(uid)
        if h is not None and h.uid in jumped:
            _STRAYED.pop(uid, None)
            st.values = vals                # its mesh state was read again above
            h.off.pop(uid, None)
            continue
        if rt.is_paused(uid):
            continue        # #510: what was changed while paused has no step yet, so the state it starts from stays
        idb = idmap.find(uid)
        mesh_step, read = None, False
        me = left.get(uid)
        if isinstance(idb, bpy.types.Object) and idb.type == "MESH" and idb.mode in ("OBJECT", "EDIT") and st.counts \
                and (me is not None or not mesh_owned_elsewhere(idb)):
            # deep: an undone Edit Mode step can change the edges alone (Sort Mesh Elements)
            mesh_step = _observe_undone(idb, st, me)
            read = True
            rt._NATIVE_PENDING.discard(uid)
        at = _STRAYED.pop(uid, None) if h is not None else None
        if at is not None:
            # #630: back, but its state is of the place `at`: its values are taken to the cursor, its mesh is known by its sums
            st.values = _values_here(h, uid, at, st.values) or vals
            stray[uid] = st if mesh_step is None else _after(st, mesh_step)
        elif uid in reread and h is not None:       # read from the mesh on screen: that says nothing about the place
            stray[uid] = st if mesh_step is None else _after(st, mesh_step)
        if h is not None:
            if not st.values and not rt._scene_history(h):
                st.values = vals                # never read: nothing to compare with yet (a scene: it wasn't there)
            todo.setdefault(h.uid, (h, {}))[1][uid] = (st, vals, mesh_step, read, me)
            continue
        st.values = vals
        if mesh_step is not None:
            rt._apply_to_state(st, mesh_step)
    for h, found in todo.values():
        p = position_of(h, {u: f[:3] for u, f in found.items()}, direction, stray)
        if p is not None and p != h.cursor:
            h.cursor = p
            moved.add(h.uid)
        for uid, (st, vals, mesh_step, read, me) in found.items():
            # the state is always the cursor's: it takes over what is on screen only with a position that fits
            if p is None and uid in reread and me is None and was[uid].counts:      # no step has this mesh (#500)
                rt._STATES[uid] = was[uid]
                h.loose.add(uid)
                h.off[uid] = vals
                continue
            off = _off(st, vals) if p is None else None
            if off and not (direction == "redo" and set(off) == {("rna", "data")}):   # redone: the person's other mesh stays (#500)
                h.off[uid] = vals
            else:
                h.off.pop(uid, None)
                st.values = vals
            if mesh_step is not None:
                if p is None and me is None:
                    leave_loose(h, uid, st, mesh_step, idmap.find(uid))
                else:
                    rt._apply_to_state(st, mesh_step)
                    h.note(uid, st)
            elif p is None and uid in stray and not _mesh_of(h, uid, h.cursor, st):
                h.loose.add(uid)
            elif read:
                h.settle(uid, st)
                if h.uid in moved:
                    h.note(uid, st)         # a step of values alone: its mesh is the recorded one there too
    if moved:
        rt.UNDO_MOVES[0] += 1
    _DIRTY.clear()
    _MESH_DIRTY.clear()
    rt.tag_redraw_all()
    return moved


def _across_change_of_mesh(direction: str) -> set:
    """Record everything is off: Blender's undo or redo that gives an object the mesh of the other side of a recorded
    change of mesh takes the cursor and the state there too (histories moved), or the next stroke made it a new change."""
    rt, moved, undo = _rt(), set(), direction == "undo"
    for uid in [u for u in rt._STATES if mesh_unrecorded(u)]:
        h, ob = rt.reg().history_for(uid), idmap.find(uid)
        if h is None or not h.enabled or ob.mode == "EDIT" or mesh_owned_elsewhere(ob):
            continue
        from . import meshio
        snap = meshio.read_snapshot(ob.data, ob=ob, extras=rt.extras_on(ob))
        here, now, link = MeshState(snap.counts, snap.arrays), idmap.uid_of(ob.data), None
        lo, hi = h.reach()
        for i in range(h.cursor - 1, lo - 1, -1) if undo else range(h.cursor, hi):
            step = h.step(i)
            if step is None or h.entries[i].target != uid:
                break                           # another object's step: its own undo takes the cursor over it first
            link = next((r.changes["data"][not undo] for r in step.records if r.target == uid and r.adapter == "rna"
                         and "data" in r.changes), link)
            p = i if undo else i + 1
            if link != now or not h.fits(uid, p, here) or _switch_of(h, p + (-1 if undo else 1), p):
                continue
            at, was = h._id(h.cursor), h.cursor
            h.cursor = p
            here.values = _values_here(h, uid, at, rt._STATES[uid].values)
            if here.values is None:
                h.cursor = was
                break
            rt._STATES[uid] = here              # the mesh on screen is the recorded one of p
            h.loose.discard(uid)
            moved.add(h.uid)
            break
    return moved


def _observe_undone(ob, st, me):
    """What Blender's undo or redo changed on ob's mesh, or on me. An open mesh is read from a copy: also when it is
    open through a linked duplicate, whose undo would otherwise be judged by the mesh as it was before the edit."""
    rt = _rt()
    tmp = None
    if me is None and rt._in_edit(ob):
        with rt.suspended():
            ob.update_from_editmode()
            tmp = ob.data.copy()
    try:
        return rt._observe(ob, st, True, "Undo", "OBJECT", me=tmp or me, deep=True)
    finally:
        if tmp is not None:
            with rt.suspended():
                bpy.data.meshes.remove(tmp)


def _read_again(h, uid: str, ob) -> None:
    """ob's mesh state after Blender crossed a jump. A mesh that isn't the recorded one never becomes the state, or no
    step could be made again from it: then the state stays, and the next jump writes the mesh whole."""
    rt = _rt()
    old = rt._STATES.get(uid)
    new = rt.refresh_state_any_mode(ob)
    h.loose.discard(uid)
    if old is not None and old.counts and h.seen(uid) and not h.fits(uid, h.cursor, new):
        rt._STATES[uid] = old               # h.check brings it to the cursor before anything is added to it
        h.loose.add(uid)
        _LEFT.pop(uid, None)


# object uid -> checksums of the mesh Blender's undo left that no step has (while it is in its history's `loose`)
_LEFT: dict = {}


def _after(st, step):
    new = st.copy()
    _rt()._apply_to_state(new, step)
    return new


# uid of a deleted object -> id of the position its state is of, while the cursor is at another (follow couldn't cross)
_STRAYED: dict = {}


def leave_loose(h, uid: str, st, step, ob) -> None:
    """Blender's undo left ob with a mesh no step has: its state stays the recorded one, the next jump writes it whole."""
    h.loose.add(uid)
    _LEFT.pop(uid, None)
    if not _rt()._in_edit(ob):              # in Edit Mode it can be the user's own edit, recorded on leaving
        _LEFT[uid] = _after(st, step).checksums()


def _still_left(h, uid: str, idb) -> bool:
    """Is uid's data on screen what Blender's undo left there, with no change since?"""
    st = _state(uid)
    if _data_diff(h.off.get(uid, st.values), capture(idb)):
        return False
    if uid not in _MESH_DIRTY or getattr(idb, "type", "") != "MESH" or idb.mode != "OBJECT" or mesh_owned_elsewhere(idb):
        return True
    step = _rt()._observe(idb, st, True, "Undo", "OBJECT")
    return step is None or only_left(h, uid, st, step)


def forget_left(uid: str) -> None:
    _LEFT.pop(uid, None)


def mark(uid: str, mesh: bool) -> None:
    """Look at uid at the next commit, at its mesh too"""
    _DIRTY[uid] = _now()
    if mesh:
        _MESH_DIRTY.add(uid)


def put_back(h) -> None:
    """Before a jump: the recorded values of the cursor, where Blender's undo or the last jump left others."""
    for uid in h.members:
        idb = idmap.find(uid) if _JUMP_LEFT.pop(uid, None) else None
        if idb is not None:
            _write_off(idb, _state(uid))
    for uid in list(h.off):
        if h.off[uid] is _state(uid).values:
            continue                    # _at_their_steps left them: not Blender's undo
        idb = idmap.find(uid)
        if idb is not None:
            _write_off(idb, _state(uid))
        h.off.pop(uid)


_JUMP_MESH: dict = {}         # object uid -> (id of the position, fingerprint) of the mesh a jump wrote for it
_JUMP_LEFT: dict = {}         # uid -> {(adapter, path): value} on screen where the last jump ended, that no step has


TOUCHED: list = [None]        # the uids a jump (all of a drag) has written, or Blender changed with it; None: none under way


def touched(depsgraph) -> None:
    """An update while a jump writes: Blender changed these with it (the children of what it removed)"""
    if TOUCHED[0] is not None:
        TOUCHED[0].update(idmap.uid_seen(getattr(u.id, "original", u.id)) for u in depsgraph.updates)


def hidden_otherwise() -> set:
    """The objects not hidden as recorded. Nothing tells: neither hiding with a click nor a scene that comes or goes,
    whose view layers count for every object"""
    states, key = _rt()._STATES, ("object", "hide")
    with idmap.frame():
        return {uid for uid in tracked_uids() if (st := states.get(uid)) is not None and key in st.values
                and isinstance(ob := idmap.find(uid), bpy.types.Object) and st.values[key] != adapters._hidden(ob)}


@guard.guarded("datarec")
def jump_ended(meshes: dict) -> None:
    """#500: what is on screen where a jump or drag ends and no step has is nobody's change: the next comparison starts
    from it. Only what it touched is read. meshes: as in note_jump."""
    rt = _rt()
    if not rt.IN_HANDLER[0] and any_tracked():      # Blender is evaluating the frame then: 4.2 crashes (see _remove_object, too)
        with rt.suspended():
            bpy.context.view_layer.update()     # names what else changed (see touched)
    uids, TOUCHED[0] = tracked_uids() & (TOUCHED[0] | set(_DIRTY)) | hidden_otherwise(), None
    played = any(adapters.GIVEN)
    adapters.GIVEN.clear()
    for uid in uids:
        _JUMP_LEFT.pop(uid, None)
        idb, h, st = idmap.find(uid), rt.reg().history_for(uid), rt._STATES.get(uid)
        if idb is None or st is None or not st.values or is_linked(idb) or rt.is_excluded(idb) \
                or h is not None and (not h.enabled or h.off.get(uid) is st.values):    # (see _at_their_steps)
            continue
        # an action given back was played over them just now: as in write_anim, a modifier's or node's recorded value stays
        if played and (keys := [p for a, p in st.values if a == "object" and (
                p.startswith("mod:") and st.values.get((a, "anim")) or p.startswith("@mat:") and st.values.get((a, f"@mata:{p[5:]}|anim")))]):
            write(idb, st, {"object": keys})
        left = {k: now for k, (_was, now) in _off(st, capture(idb)).items()}
        if left:
            _JUMP_LEFT[uid] = left
        if uid in meshes and h is not None:
            _JUMP_MESH[uid] = (h._id(h.cursor), meshes[uid][1])


def _without_left(uid: str, changes: dict, new: dict) -> dict:
    """Takes out of changes what the last jump left and nobody has changed since; new with the recorded values there."""
    left = {k: v for k, v in _JUMP_LEFT.pop(uid, {}).items() if k in changes and (
        changes[k][1] is v or v is not MISSING and changes[k][1] is not MISSING and not _diff({k: v}, {k: changes[k][1]}))}
    if left:
        _JUMP_LEFT[uid], new = left, dict(new)
        for k in left:
            was = changes.pop(k)[0]
            new.pop(k, None)
            if was is not MISSING:
                new[k] = was
    return new


def only_left(h, uid: str, st, step) -> bool:
    """Is step nothing but what Blender's undo left there, with no edit since? Recorded, it would drop the undone steps."""
    return uid in h.loose and uid in _LEFT and _after(st, step).checksums() == _LEFT[uid]


def follow(h, was: int, members) -> None:
    """The cursor went from was to where it is: so do the states of the members that aren't in Blender now (deleted),
    or the undo that brings one back finds the state of another position. Values and mesh, nothing is written."""
    rt, at = _rt(), h.cursor
    # a state without values was never read (deleted before the file was opened): it is read whole when it comes back
    gone = {m: st for m in members if (st := rt._STATES.get(m)) is not None and st.values and rt._find_any(m) is None}
    for m in [m for m in gone if m in _STRAYED]:
        if _STRAYED[m] == h._id(at):
            del _STRAYED[m]             # the cursor is back where its state stayed
        del gone[m]
    if was == at:
        return
    if any(e.meta.get("kind") != DATA or (e.meta.get("extra") or {}).get("mesh") for e in h.entries[min(was, at):max(was, at)]):
        # the other object's steps are in its mesh too (D204), so it isn't of `was`: it stays as it is (#499)
        gone = {m: st for m, st in gone.items() if not mesh_shared(m)}
    behind = {m for m in gone if m in h.loose or not rt._plays_alone(h, min(was, at), max(was, at))}
    along, loose = {m: st for m, st in gone.items() if m not in behind}, set(h.loose)
    stay = dict.fromkeys(behind, h._id(was))
    if along:
        h.cursor = was
        try:
            h.goto(at, along, final=False)
        except WrongBase:
            pass
        finally:                            # after any other error too: what is in Blender is at `at`
            got, h.cursor, h.loose = h.cursor, at, loose
        if got != at:                       # a wrong base, or a step on the way can't be read: their states stay here
            stay.update(dict.fromkeys(along, h._id(got)))
    _STRAYED.update(stay)


def _off(st, vals: dict) -> dict:
    """What differs between the recorded values and those on screen"""
    key = ("scene", adapters.SCENE_NAME)
    # a scene that came or went: everything comes or goes with it (no ownership moves, see _commit)
    return _diff(st.values, vals) if (key in st.values) != (key in vals) else _data_diff(st.values, vals)


def _values_here(h, uid: str, at: int, vals: dict) -> dict | None:
    """The values of a state of the place with the id `at`, taken to the cursor over the records between"""
    p = next((n for n in range(len(h.entries) + 1) if h._id(n) == at), None)
    if p is None:
        return None
    out, on = dict(vals), p < h.cursor
    for i in range(p, h.cursor) if on else range(p - 1, h.cursor - 1, -1):
        if h.entries[i].target != uid:
            continue
        if (step := h.step(i)) is None:
            return None
        out.update({(r.adapter, k): c[on] for r in step.records if r.target == uid for k, c in r.changes.items()})
    return {k: v for k, v in out.items() if v is not MISSING}


def _mesh_of(h, uid: str, p: int, st) -> bool:
    """Is st's mesh the one of place p? What it was last seen like counts, over steps that leave it alone. Never seen: yes"""
    while not h.sums.get(uid, {}).get(h._id(p)):
        if not p or h.entries[p - 1].target == uid and h.entries[p - 1].meta.get("kind", DELTA) != DATA:
            return True
        p -= 1
    return h.fits(uid, p, st)


def position_of(h, found: dict, direction: str, stray: dict = {}) -> int | None:
    """The position nearest the cursor that has what is on screen of every member, or None. found: uid -> (its state, the
    values on screen, the step from its state's mesh to the one on screen). Of two as near, the way Blender went: after a
    step that returned to an earlier state both can fit."""
    off = {u: _off(st, vals) for u, (st, vals, _m) in found.items()}
    # whose mesh isn't the one on screen at the cursor. stray: uid -> the state on screen, where the recorded one is of another place
    away = {u for u, (_s, _v, m) in found.items() if (not _mesh_of(h, u, h.cursor, stray[u]) if u in stray else m is not None)}
    if not any(off.values()) and not away:
        return h.cursor
    sums = {u: (st if m is None else _after(st, m)).checksums().items() for u, (st, _v, m) in found.items()}
    ways = [_walk(h, found, {u: dict(d) for u, d in off.items()}, sums, way, set(away), stray)
            for way in ((1, -1) if direction == "redo" else (-1, 1))]
    while ways:
        for w in list(ways):
            p = next(w, None)
            if p is None:
                ways.remove(w)
            elif p >= 0:
                return p
    return None


def _walk(h, found: dict, off: dict, sums: dict, way: int, away: set, stray: dict):
    """Position by position from the cursor, the way given: the position if it fits, else -1. off: uid -> the values that
    differ from the screen there, kept up to date from the records of each step crossed."""
    first, p, (lo, hi) = set(found) - set(stray), h.cursor, h.reach()
    while lo <= (i := p if way > 0 else p - 1) < hi:
        e, p = h.entries[i], p + way
        u, kind = e.target, e.meta.get("kind", DELTA)
        if u in found:
            st, vals, mesh_step = found[u]
            step = h.step(i)
            if step is None:
                return                      # it can't be read: what lies behind it isn't known
            for r in step.records:
                if r.target == u:
                    here = {(r.adapter, k): c[way > 0] for k, c in r.changes.items()}
                    for k in here:
                        off[u].pop(k, None)
                    off[u].update(_diff({k: v for k, v in here.items() if v is not MISSING},
                                        {k: vals[k] for k in here if k in vals}))
            if kind != DATA or u in away:
                fits = any(s.items() <= sums[u] for s in h.sums.get(u, {}).get(h._id(p), ()))
                if u in stray:
                    fits = _mesh_of(h, u, p, stray[u])
                elif not fits and kind != DATA and u in first and mesh_step is not None:
                    fits = _rt()._inverse_matches(mesh_step, step, st, way < 0)     # a position not seen this session
                (away.discard if fits else away.add)(u)
                if kind != DATA:
                    first.discard(u)
        if away or any(len(_moves_only(d)) != len(d) for d in off.values() if d):
            yield -1
            continue
        if _switch_of(h, i + way, i):
            p += way                        # D231: the switch its operation recorded with it is crossed with it
        yield p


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
    kept = _kept_mesh(h, mu, h.cursor, back)
    return make_mesh(kept[0][1], mu, kept[1], kept[0][2:]) if kept else None


def _kept_mesh(h, mu: str, at: int, back: bool):
    """(mesh_left or, #632, mesh_now, snapshot) of mesh mu in the step remake_mesh takes with the cursor at `at`, or
    None. mesh_now is the mesh as the change of mesh came to it: only going forward, and only of the last one."""
    came = not back
    for i in (range(at, len(h.entries)) if back else range(at - 1, -1, -1)):
        x = h.entries[i].meta.get("extra") or {}
        kept = next((m for m in (came and x.get("mesh_now"), x.get("mesh_left")) if m and m[0] == mu), None)
        if kept:
            step = h.step(i)
            snap = ((step.extra or {}).get("_snapshots") or {}).get(mu) if step is not None else None
            return None if snap is None else (kept, snap)
        came = came and x.get("mesh") in (None, "switched")
    return None


def meshes_reach(h, pos: int) -> int:
    """#632: how far towards pos the meshes go. A change of mesh isn't crossed when the mesh on its other side is gone
    (Blender's undo takes a new one out of the file) and no step can make it again: the next steps are of that mesh."""
    on = pos > h.cursor
    for i in range(h.cursor, pos) if on else range(h.cursor - 1, pos - 1, -1):
        e = h.entries[i]
        if not (e.meta.get("extra") or {}).get("mesh") or _rt().find_object(e.target) is None:
            continue
        step = h.step(i)
        for r in step.records if step is not None else ():
            mu = r.changes["data"][on] if r.adapter == "rna" and r.target == e.target and "data" in r.changes else None
            if isinstance(mu, str) and idmap.find(mu) is None and _kept_mesh(h, mu, i + on, not on) is None:
                return i + (not on)
    return pos


def make_mesh(name: str, mu, snap, rest):
    """A mesh made again from its snapshot and _mesh_rest (a step from before a part was kept has less of it)."""
    from . import meshio
    me = bpy.data.meshes.new(name)
    meshio.write_snapshot(me, snap)
    ptr = me.as_pointer()           # can be the address of a mesh that is gone: what was recorded there isn't of this one
    _MESH_OWNER.pop(ptr, None)
    _MESH_OF.update({u: 0 for u, p in _MESH_OF.items() if p == ptr})
    mats, props, keys, anim, keys_anim, keys_uid, lists = (list(rest or ()) + [None] * 7)[:7]
    for ref in mats or ():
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
    TOUCHED[0] = None
    _JUMP_MESH.clear()
    _JUMP_LEFT.clear()
    _WALKS.clear()
    _SWITCHES.clear()
    _RECENT.clear()
    _CLOCK.update(last=None, gap=0.0, batch=None)
    adapters.forget_materials()
    _STRAYED.clear()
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
    adapters.COLL_NAMES.clear()
    adapters._RECREATED.clear()
    _OPS["marker"] = None
