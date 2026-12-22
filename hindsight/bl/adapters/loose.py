"""Data adapters: loose data: texts, library materials and worlds (see ADAPTERS.md)."""
from __future__ import annotations

import contextlib

import bpy
from ...core.types import MISSING
from .. import idmap, log
from . import core, materials
from .core import note_name
from .idprops import _ID_EMPTY4, _ID_EMPTY5, id_props, write_id_props
from .keys import (
    COLL_NAMES, IDPROPS_KEY, INV_GROUPS, INV_LOOSE, LMAT_PREFIX, LOOSE_PREFIXES, LPROPS_PREFIX, LWORLD_PREFIX,
    META_PREFIX, NG_PREFIX, SYSPROPS_KEY, TEXT_PREFIX, _MAT_CACHE)
from .materials import _MAT_GROUPS, group_owner_map, material_owner_map, write_material
from .snapdigest import _DINFO, _digest, _dna_digest, _dna_info, _heads  # noqa: F401 (tests)
from .snapshots import _DATA_COLLS, _LEFT, _LOOSE_GONE, _SNAP_COLLS, _WHEN_UNUSED, _file_snapshots, _ids, _load_snapshot, _remove, _snapshots_back, _take, _unused


LOOSE_READ_MAX = 32        # unused materials and worlds read again per operation, in turn (see forget_loose_data)
_TEXT_PROPS = ("filepath", "use_module", "indentation")
# D174/D175: of these only _ids' are recorded here; with no user at all they are left alone (dropped at save)
_OFF_SCENE = _DATA_COLLS + ("collections",)
_PROP_COLLS = _SNAP_COLLS + ("texts",)
_LOOSE_TURN = [0]


def _loose_mats():
    """D151's materials and worlds: only those a fake user keeps. One without even that isn't kept: a save
    leaves it out (#104: a reopen then counted it as deleted). (#116: not in _unused, which a jump uses to
    take away what it went back over the making of, kept or not.)"""
    kept = lambda i: i.use_fake_user and _unused(i)
    return [m for m in bpy.data.materials if kept(m)] + [w for w in bpy.data.worlds if kept(w)]


def scene_loose(sc) -> dict:
    """D151: datablocks no recorded object and no scene uses, recorded with the first recorded scene by
    name: texts, materials and worlds nothing uses, and every other datablock's custom properties and
    add-on data (where any are set). They aren't in the depsgraph: texts and properties are read
    again at each operation, unused materials and worlds in turn (forget_loose_data)."""
    from .. import datarec, runtime
    from ..persistence import TEXT_NAME
    scenes = sorted(x.name for x in bpy.data.scenes if x.library is None and datarec.is_tracked(x))
    if scenes and scenes[0] != sc.name:
        return {}
    out = {}
    suid = idmap.uid_of(sc)
    inv = []
    for t in bpy.data.texts:
        if t.library is not None or t.name == TEXT_NAME:
            continue
        tu = idmap.claim(t)
        if tu:
            out[TEXT_PREFIX + tu] = {"body": t.as_string(),
                                     "props": {k: core.normalise(getattr(t, k)) for k in _TEXT_PROPS}}
            out[META_PREFIX + tu] = ["tx", t.name, bool(t.use_fake_user), ""]
            inv.append(tu)
    for m in _loose_mats():
        mu = idmap.claim(m)
        if mu:
            world = isinstance(m, bpy.types.World)
            out[(LWORLD_PREFIX if world else LMAT_PREFIX) + mu] = materials.material_record(m, suid)
            out[META_PREFIX + mu] = ["lw" if world else "lm", m.name, bool(m.use_fake_user), ""]
            inv.append(mu)
            p = id_props(m)
            if p is not _ID_EMPTY4 and p is not _ID_EMPTY5:
                out[LPROPS_PREFIX + mu] = p
    for name in _PROP_COLLS:
        for idb in _ids(name) if name in _OFF_SCENE else getattr(bpy.data, name, ()):
            if idb.library is not None or (name == "texts" and idb.name == TEXT_NAME):
                continue
            p = id_props(idb)
            if p is _ID_EMPTY4 or p is _ID_EMPTY5:
                continue
            u = idmap.claim(idb)
            if u:
                out[LPROPS_PREFIX + u] = p
    st = runtime._STATES.get(suid)
    _file_snapshots(out, inv, (lambda k: st.values.get(("scene", k))) if st is not None else None)
    out[INV_LOOSE] = sorted(inv)
    return out


def write_loose(path: str, v) -> None:
    """Put back one D151 record. A datablock made or deleted since is left as it is; properties that
    weren't set then (no record) are taken off."""
    for pre in LOOSE_PREFIXES:
        if path.startswith(pre):
            uid = path[len(pre):]
            break
    else:
        return
    idb = idmap.find(uid)
    if idb is None:
        return
    try:
        if pre == LPROPS_PREFIX:
            write_id_props(idb, v if isinstance(v, dict) else {IDPROPS_KEY: {}, SYSPROPS_KEY: {}}, whole=True)
        elif not isinstance(v, dict):
            return
        elif pre == TEXT_PREFIX:
            if idb.as_string() != v.get("body", ""):
                idb.from_string(v.get("body", ""))
            for k, x in (v.get("props") or {}).items():
                if k in _TEXT_PROPS and getattr(idb, k) != x:
                    setattr(idb, k, x)
        else:
            write_material(uid, v)
    except Exception as e:
        log.error_once(("loose", path, str(e)), f"could not put back {getattr(idb, 'name', uid)}: {e}", e)


_LOOSE_COLL = {"tx": "texts", "lm": "materials", "lw": "worlds", "ng": "node_groups"}
_LOOSE_REC = {"tx": TEXT_PREFIX, "lm": LMAT_PREFIX, "lw": LWORLD_PREFIX, "ng": NG_PREFIX}


def _loose_meta(uid, values, recorded):
    m = values.get(META_PREFIX + uid, MISSING)
    if m is MISSING and recorded is not None:
        m = recorded(META_PREFIX + uid)
    return m if isinstance(m, (list, tuple)) and len(m) >= 4 else None


def _make_loose_again(values: dict, recorded=None, kinds=None) -> None:
    """D152: a text, unused material or world, or node group that was deleted since (its record is in the
    values and nothing has its id) is made again with its name, fake user and id; the record is written
    into it by the writers that follow. A name another datablock holds gets Blender's .001.
    #253: kinds {"ng": NG_PREFIX} for the node groups an object's materials or modifiers use (object.write)."""
    for path, m in values.items():          # one that is still there: its recorded name and fake user
        idb = idmap.find(path[len(META_PREFIX):]) if path.startswith(META_PREFIX) and isinstance(m, (list, tuple)) else None
        if idb is not None:
            if idb.name != m[1]:
                idb.name = m[1]
                note_name(idb, m[1])
            if idb.use_fake_user != m[2]:
                idb.use_fake_user = m[2]
    for kind, pre in (kinds or _LOOSE_REC).items():
        for path, v in values.items():
            if not path.startswith(pre) or not isinstance(v, dict):
                continue
            uid = path[len(pre):]
            if idmap.find(uid) is not None:
                _LOOSE_GONE.pop(uid, None)
                continue
            meta = _loose_meta(uid, values, recorded)
            if meta is None or meta[0] != kind:
                log.warn(f"a {kind} datablock can't be made again: its details weren't recorded")
                continue
            try:
                coll = getattr(bpy.data, _LOOSE_COLL[kind])
                idb = coll.new(meta[1], meta[3]) if kind == "ng" else coll.new(meta[1])
                idb[idmap.UID_PROP] = uid
                idmap.note(idb, uid)
                note_name(idb, meta[1])
                if meta[2]:
                    idb.use_fake_user = True
            except Exception as e:
                log.error_once(("loose_new", kind, str(e)), f"could not make {meta[1]} again: {e}", e)
    if kinds is None:
        _snapshots_back(values, recorded)


def _loose_owner(sc) -> bool:
    from .. import datarec
    scenes = sorted(x.name for x in bpy.data.scenes if x.library is None and datarec.is_tracked(x))
    return not scenes or scenes[0] == sc.name


def _queue_loose_removals(sc, values: dict) -> None:
    """D152: a text, unused material or world, or node group that exists but isn't in the inventory the
    jump went to was made after that position: it is removed when the jump is done (flush_loose_removals),
    and only if nothing uses it then (objects a later step of the same jump brings back may)."""
    todo = []
    if isinstance(values.get(INV_LOOSE), list):
        inv = values[INV_LOOSE]
        todo.append((inv, ("tx", "lm", "lw") + tuple(k for k in _SNAP_COLLS if "@" + k in inv)))
    if isinstance(values.get(INV_GROUPS), list):
        todo.append((values[INV_GROUPS], ("ng",)))
    if not todo or not _loose_owner(sc):
        return
    from ..persistence import TEXT_NAME
    for want, kinds in todo:
        want = set(want)
        for kind in kinds:
            for idb in list(getattr(bpy.data, _LOOSE_COLL.get(kind, kind), ())):   # (4.2: no annotations)
                if idb.library is not None or (kind == "tx" and idb.name == TEXT_NAME):
                    continue
                u = idmap.uid_of(idb)
                if u and u not in want:
                    _LOOSE_GONE[u] = "lw" if isinstance(idb, bpy.types.World) else kind


def _queue_left_action(ob, recorded) -> None:
    """D155: an object a jump takes out leaves its action unused (a duplicate's copy of it): it goes after the
    jump too, unless the position the jump went to had it as data nothing uses."""
    a = getattr(ob.animation_data, "action", None)
    inv = recorded(INV_LOOSE) if a is not None else None
    if isinstance(inv, list) and (u := idmap.claim(a)) and u not in inv:
        _LOOSE_GONE[u] = "actions"


def queue_left(idb, kind: str) -> None:
    """D162/D163: a jump back over the keying that made an action, or the slot that made a material, leaves
    it unused: it goes after the jump too, as with Blender's undo (its record makes it again going forward)."""
    if (u := idmap.uid_of(idb)) and not idb.use_fake_user:
        _LOOSE_GONE.setdefault(u, kind)


def _recorded_loose():
    """The loose inventory the scene that records it is at (None when none is recorded)."""
    from .. import datarec, runtime
    scenes = sorted((x for x in bpy.data.scenes if x.library is None and datarec.is_tracked(x)), key=lambda x: x.name)
    st = runtime._STATES.get(idmap.uid_of(scenes[0])) if scenes else None
    inv = st.values.get(("scene", INV_LOOSE)) if st is not None else None
    return inv if isinstance(inv, list) else None


def _kept_by_record(idb, kind) -> bool:
    """Used by something Hindsight records (an object, a scene): not a datablock to say anything about,
    its own history has it."""
    with contextlib.suppress(Exception):
        if kind == "lm":
            return idb.as_pointer() in material_owner_map()
        if kind == "ng":
            return idb.as_pointer() in group_owner_map() or any(
                getattr(sc, "compositing_node_group", None) == idb or getattr(sc, "node_tree", None) == idb
                for sc in bpy.data.scenes)
        if kind == "lw":
            return any(sc.world == idb for sc in bpy.data.scenes)
        if kind in _WHEN_UNUSED or kind == "collections":
            return True               # an object (a scene) uses it: that records it
    return False


def made_again(uid: str):
    """An action a jump took away (D162, D155), made again intact from its snapshot: with the F-Curve
    modifiers, pose markers and frame range no action record holds. None when there is none."""
    rec = _LEFT.pop(uid, None)
    return _load_snapshot(uid, rec, {}, None) if rec else None


def flush_loose_removals() -> bool:
    """D152: end of a jump: remove the datablocks it went back (or forward) over the making of, unless
    something uses them now (never a datablock an object or scene uses: it is said in a note).
    True when one stays that nothing Hindsight records uses (#116: the caller makes it the position's own)."""
    stays = False
    if not _LOOSE_GONE:
        return stays
    todo = dict(_LOOSE_GONE)
    _LOOSE_GONE.clear()
    while (used := _remove_unused(todo)) and len(used) < len(todo):
        todo = used               # removing a node group frees the groups inside it: look at those again
    for uid, kind in used.items():
        idb = idmap.find(uid)
        if not _kept_by_record(idb, kind):
            log.warn(f"{idb.name} was made after this point but can't be taken away: something uses it now")
            stays = True
    return stays


def _remove_unused(todo: dict) -> dict:
    """Remove the datablocks in todo (uid -> kind) that nothing uses; returns those something uses."""
    used = {}
    for uid, kind in todo.items():
        idb = idmap.find(uid)
        if idb is None:
            continue
        try:
            if not _unused(idb):
                used[uid] = kind
                continue
            if kind in _OFF_SCENE and not idb.use_fake_user and (kind != "collections" or uid in COLL_NAMES):
                continue          # D174: object data with no user isn't recorded (Blender drops it at save);
                                  # D175: nor a collection a scene held (the tree writer unlinks, never removes)
            if kind in ("actions", "lm") and ((inv := _recorded_loose()) is None or uid in inv):
                continue          # D162: data nothing uses where the jump went (or no inventory recorded)
            if kind == "actions":
                with contextlib.suppress(Exception):
                    _LEFT[uid] = _take(kind, idb, None, False)[1]
            idmap.unnote(idb)
            _remove(_LOOSE_COLL.get(kind, kind), idb)
            if kind == "ng":
                _MAT_GROUPS.clear()       # it holds the groups themselves: a removed one can't be read
        except Exception as e:
            log.error_once(("loose_rm", uid, str(e)), f"could not take away {getattr(idb, 'name', uid)}: {e}", e)
    return used


def forget_loose_data() -> None:
    """D151: an operation ended: unused materials and worlds are read again, at most LOOSE_READ_MAX of
    them each time, in turn (a file with hundreds of them, an asset library, would otherwise read every
    node tree at every operation); a change is found within a few operations."""
    with contextlib.suppress(Exception):
        if not len(bpy.data.materials) and not len(bpy.data.worlds):
            return
        loose = _loose_mats()
        n = len(loose)
        if n <= LOOSE_READ_MAX:
            pick = loose
        else:
            k = _LOOSE_TURN[0] % n
            pick = (loose[k:] + loose[:k])[:LOOSE_READ_MAX]
            _LOOSE_TURN[0] = k + LOOSE_READ_MAX
        for m in pick:
            _MAT_CACHE.pop(m.session_uid, None)
