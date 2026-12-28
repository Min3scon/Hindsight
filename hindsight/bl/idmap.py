"""Stable ids for every datablock Hindsight records (custom property `_hindsight_uid`).

Blender copies custom properties with the datablock (duplicate, copy, append), so two datablocks can
carry the same id. The first one Hindsight registered keeps it; any other gets a fresh id the first
time Hindsight looks it up (`claim`). Lookups go through a small cache of (collection, name).
"""
from __future__ import annotations

import contextlib
from collections import Counter

import bpy

from ..core import step
from ..core.registry import new_uid

UID_PROP = "_hindsight_uid"
HELD = ".hindsight-gone"      # name and id of a datablock set aside (adapters/core.py set_aside)

# bpy.data collections searched by find(), in a fixed order (objects first: most lookups)
COLLECTIONS = ("objects", "meshes", "materials", "node_groups", "worlds", "scenes", "collections",
               "cameras", "lights", "curves", "hair_curves", "armatures", "actions", "lattices",
               "metaballs", "grease_pencils", "texts", "images", "shape_keys", "particles", "fonts", "sounds",
               "speakers", "lightprobes",
               # D151: datablocks whose custom properties and add-on data the scene records
               "palettes", "brushes", "linestyles", "masks", "movieclips", "cache_files", "paint_curves",
               "textures", "pointclouds", "volumes",
               "annotations")     # D176: 5.0 on (4.2: grease_pencils)

_cache: dict = {}        # uid -> (collection name, datablock name)
_owner: dict = {}        # uid -> as_pointer() of the datablock that owns it this session
# D42: session_uid -> uid. Blender keeps a datablock's session_uid through its own undo and redo,
# but an id property set after Blender pushed its undo step (Hindsight hands out ids after the
# operator) isn't in that step: restore_after_undo() puts the ids back.
_session: dict = {}
_fresh: dict = {}        # the part of _session given() hasn't looked at yet
_waits: dict = {}        # uid -> the session_uids given() couldn't hand it out for: more than one carries it
_carry: Counter = Counter()      # uid -> how many carry it in _session
_agreed: dict = {}       # a scene's session_uid -> objects.holds_others's last look that agreed, while no object changes its id
_owns: dict = {}         # _owner with the session_uid in place of the pointer
_gone: set = set()       # ids nothing in the file carries, while a jump makes them again (set_gone)


def note(idb, u) -> None:
    """Remember which id this datablock carries in this session."""
    _gone.discard(u)
    with contextlib.suppress(Exception):
        s = idb.session_uid
        if _session.get(s) != u:
            _let_go(s)
            _session[s] = _fresh[s] = u
            _carry[u] += 1
    idx = _IDX[0]
    if idx is not None:
        # an object that got its id inside a frame (a fresh id: no other datablock has it)
        with contextlib.suppress(Exception):
            if u not in idx[1] and isinstance(idb, bpy.types.Object) and idb.library is None:
                idx[1][u] = idb


def _let_go(s) -> None:
    """The datablock doesn't carry its id any more."""
    u = _session.pop(s, None)
    if u is not None:
        _agreed.clear()
        _carry[u] -= 1
        if u in _waits:
            _waits[u].discard(s)
            _again(u)


def _again(u) -> None:
    """Who carries or owns this id changed: given() looks once more at those that wait for it."""
    for s in _waits.pop(u, ()):
        _fresh[s] = u


def _own(u, idb, ptr) -> None:
    _owner[u] = ptr
    if _owns.get(u) != idb.session_uid:
        _owns[u] = idb.session_uid
        _again(u)


def _no_owners() -> None:
    _owner.clear()
    _owns.clear()
    for u in list(_waits):
        _again(u)


def given(everything: bool) -> dict:
    """session_uid -> id, for a crash record that goes by names (#592): all of this session, or those since the last call.
    Of datablocks that carry one id only its owner; the others wait until they have one of their own (#607).
    This runs at every step: it looks at what is new, never through the whole session."""
    if everything:
        _fresh.update(_session)
    out = {}
    for s, u in _fresh.items():
        here = _session.get(s) == u
        if _owns.get(u) == s or here and u not in _owns and _carry[u] < 2:
            out[s] = u
        elif here:
            _waits.setdefault(u, set()).add(s)
    _fresh.clear()
    return out


# ----------------------------------------------------------------------------- frames
# A frame is a stretch of Hindsight's own work (one commit, a file's baselines) in which no object
# is added, removed or renamed. Inside one, find() reads bpy.data.objects once instead of searching
# it by name for every lookup (a name lookup walks the whole list: about 10 us at 500 objects), and
# other modules keep per-frame caches in frame_cache(). Results are exactly those of the plain
# lookups: the index holds what that search would find, ids given out meanwhile are added to it.
_DEPTH = [0]
_IDX = [None]            # (name -> object or _AMBIG, uid -> first local object with it) while in a frame
_FCACHE = [None]         # dict for other modules while in a frame
_AMBIG = object()


class frame:
    """with idmap.frame(): ... (nests; the caches go when the outermost one ends)."""
    __slots__ = ()

    def __enter__(self):
        if _DEPTH[0] == 0:
            _FCACHE[0] = {}
            _LOOKUPS[0] = 0
        _DEPTH[0] += 1
        return self

    def __exit__(self, *_exc):
        _DEPTH[0] -= 1
        if _DEPTH[0] <= 0:
            _DEPTH[0] = 0
            _IDX[0] = None
            _FCACHE[0] = None
        return False


def in_frame() -> bool:
    return _DEPTH[0] > 0


def frame_cache():
    """A dict that lives as long as the current frame, or None outside one."""
    return _FCACHE[0]


_IDX_AFTER = 8           # lookups in a frame before the index is built (a few are cheaper without)
_LOOKUPS = [0]


def _frame_index():
    """The frame's index once this frame has done a few lookups, else None (look up as usual)."""
    if _IDX[0] is None:
        _LOOKUPS[0] += 1
        if _LOOKUPS[0] <= _IDX_AFTER:
            return None
    return _objects_index()


def _objects_index():
    idx = _IDX[0]
    if idx is None:
        names, first = {}, {}
        for ob in bpy.data.objects:
            try:
                n = ob.name
                names[n] = _AMBIG if n in names else ob
                if ob.library is None:
                    u = ob.get(UID_PROP)
                    if u is not None and u not in first:
                        first[u] = ob
            except Exception:
                continue
        idx = _IDX[0] = (names, first)
    return idx


def set_gone(uids) -> None:
    """One walk through the file for all these ids: find() walks it for each one that is gone. Until the next call it
    knows them; note() takes out what is made again."""
    _gone.clear()
    if uids:
        with contextlib.suppress(Exception):      # then find() searches as usual
            _gone.update({*uids}.difference(
                [x.get(UID_PROP) for c in COLLECTIONS for x in getattr(bpy.data, c, ())],
                [t.get(UID_PROP) for t in _own_trees()]))
        for u in _gone:
            _owner.pop(u, None)      # or _claim() walks the file for each to see that its owner is gone


def unnote(idb) -> None:
    with contextlib.suppress(Exception):
        _let_go(idb.session_uid)


def restore_after_undo() -> int:
    """After Blender's own undo or redo: every datablock gets back the id it had in this session
    (an id set after Blender's undo step was pushed is missing, a copy may carry the original's).
    Returns how many were put back."""
    if not _session:
        return 0
    n = 0
    for c in COLLECTIONS:
        col = getattr(bpy.data, c, None)
        if col is None:
            continue
        for idb in col:
            try:
                if idb.library is not None:
                    continue
                u = _session.get(idb.session_uid)
                if u is not None and idb.get(UID_PROP) != u and not idb.name.startswith(HELD) and not u.startswith(HELD):  # aside at the jump, back now
                    idb[UID_PROP] = u
                    n += 1
            except Exception:
                continue
    if n:
        _cache.clear()
        _no_owners()
    return n


def uid_of(idb, create: bool = False) -> str | None:
    """The datablock's id, or None. With create, give it one if it has none."""
    if idb is None:
        return None
    try:
        u = idb.get(UID_PROP)
    except Exception:
        return None
    if u is None:
        if not create:
            return None
        u = new_uid()
        try:
            idb[UID_PROP] = u
        except Exception:
            return None
        _own(u, idb, idb.as_pointer())
        note(idb, u)
        return u
    note(idb, u)
    return u


def claim(idb) -> str | None:
    """The datablock's id after resolving copies: if another datablock that still exists already
    owns this id in this session, this one gets a new id. Call when a datablock is about to be
    recorded. Data linked from another file is read only: it never owns an id, so a linked copy of an
    appended object can never take the local one's id away (D28)."""
    if getattr(idb, "library", None) is not None:
        try:
            return idb.get(UID_PROP)
        except Exception:
            return None
    fc = _FCACHE[0]
    if fc is not None:
        # inside a frame no datablock is added, removed or renamed: once claimed, a datablock keeps
        # what it got (a copy claimed later gets its own id; this one keeps this)
        memo = fc.get("claim")
        if memo is None:
            memo = fc["claim"] = {}
        ptr = idb.as_pointer()
        u = memo.get(ptr)
        if u is not None and idb.get(UID_PROP) == u:
            return u
        u = _claim(idb, ptr)
        if u is not None:
            memo[ptr] = u
        return u
    return _claim(idb, idb.as_pointer())


def _claim(idb, ptr):
    u = uid_of(idb, create=True)
    if u is None:
        return None
    owner = _owner.get(u)
    if owner is None or owner == ptr:
        _own(u, idb, ptr)
        return u
    if any(x.as_pointer() == owner for x in _all_with(u)) or any(
            t.as_pointer() == owner and t.get(UID_PROP) == u for t in _own_trees()):    # (Blender uses an address again)
        nu = new_uid()
        idb[UID_PROP] = nu
        _own(nu, idb, ptr)
        note(idb, nu)
        return nu
    _own(u, idb, ptr)            # the old owner is gone (deleted, or undo rebuilt it)
    return u


LIB_PREFIX = "lib:"
_LIB_SEP = "\x1f"


def _collection_of(idb):
    """The bpy.data collection a datablock lives in (for the ones a recorded value can refer to)."""
    t = type(idb).__name__
    return {"Object": "objects", "Mesh": "meshes", "Material": "materials", "Collection": "collections",
            "Scene": "scenes", "World": "worlds", "Camera": "cameras", "Armature": "armatures",
            "Image": "images", "Text": "texts", "Action": "actions", "Lattice": "lattices",
            "MetaBall": "metaballs"}.get(t) or ("node_groups" if "NodeTree" in t else
                                                  "lights" if t.endswith("Light") else
                                                  "curves" if t in ("Curve", "TextCurve", "SurfaceCurve") else None)


def ref_of(idb):
    """An id to record a reference to idb with: a local datablock's Hindsight id, or for data linked
    from another file (D48) its library, type and name ("lib:<collection>|<library path>|<name>")."""
    if idb is None:
        return None
    lib = getattr(idb, "library", None)
    if lib is not None:
        coll = _collection_of(idb)
        if coll is None:
            return None
        return LIB_PREFIX + _LIB_SEP.join((coll, lib_path(lib), idb.name))
    return claim(idb)


def lib_path(lib) -> str:
    """D109: a library's file as one absolute path. Blender stores it as written, absolute until the
    file is saved and relative ("//lib.blend") after, which made the same reference look changed."""
    try:
        import os
        from . import paths     # (#1067: its token)
        return paths.hide(os.path.normcase(os.path.abspath(bpy.path.abspath(lib.filepath, library=lib.library))))
    except Exception:
        return lib.filepath


def _read_ref(ref: str) -> str:
    from . import paths
    coll, *rest = ref.split(_LIB_SEP, 2)
    return _LIB_SEP.join((coll, paths.hide(rest[0]), rest[1])) if len(rest) == 2 else ref


step.read_ref = _read_ref


def _find_linked(ref: str):
    try:
        coll, path, name = ref[len(LIB_PREFIX):].split(_LIB_SEP, 2)
        col = getattr(bpy.data, coll, None)
        if col is None:
            return None
        hit = col.get((name, path))              # recorded as Blender wrote the path (before D109)
        if hit is not None:
            return hit
        for lib in bpy.data.libraries:
            if lib_path(lib) == path and (hit := col.get((name, lib.filepath))) is not None:
                return hit
        # Blender 5 packs what it takes from its assets into a second library with the same path (Shade Auto Smooth)
        return next((x for x in col if x.name == name and x.library is not None and lib_path(x.library) == path), None)
    except Exception:
        return None


def _all_with(uid: str):
    for c in COLLECTIONS:
        col = getattr(bpy.data, c, None)
        if col is None:
            continue
        for idb in col:
            try:
                if idb.library is None and idb.get(UID_PROP) == uid:
                    yield idb
            except Exception:
                continue


def find(uid: str):
    """The local datablock with this id, or None (searches bpy.data; cached). Data linked from
    another file is never returned: it can't be changed, and a linked copy of an appended object
    carries the same id (D28)."""
    if not uid or uid in _gone:
        return None
    if uid.startswith(LIB_PREFIX):
        return _find_linked(uid)
    idx = _frame_index() if _DEPTH[0] else None
    hit = _cache.get(uid)
    if hit is not None:
        col = getattr(bpy.data, hit[0], None)
        if idx is not None and hit[0] == "objects":
            idb = idx[0].get(hit[1])
            if idb is _AMBIG:
                idb = col.get(hit[1])
        else:
            idb = col.get(hit[1]) if col is not None else None
        try:
            if idb is not None and idb.library is None and idb.get(UID_PROP) == uid:
                return idb
        except ReferenceError:
            pass                    # removed since the frame's index was made
    for c in COLLECTIONS:
        col = getattr(bpy.data, c, None)
        if col is None:
            continue
        if idx is not None and c == "objects":
            idb = idx[1].get(uid)
            if idb is None:
                continue                      # no local object carries it
            try:
                if idb.library is None and idb.get(UID_PROP) == uid:
                    _cache[uid] = (c, idb.name)
                    return idb
            except Exception:
                pass
            # the index is out of date for this one: search as usual
        for idb in col:
            try:
                if idb.library is None and idb.get(UID_PROP) == uid:
                    _cache[uid] = (c, idb.name)
                    return idb
            except Exception:
                continue
    return next((t for t in _own_trees() if t.library is None and t.get(UID_PROP) == uid), None)


def _own_trees():
    """The node trees inside a material, world, light or scene, which bpy.data doesn't list: a driver can read one."""
    return [t for c in ("materials", "worlds", "lights", "scenes") for x in getattr(bpy.data, c)
            if (t := getattr(x, "node_tree", None)) is not None]


def forget(session: bool = False) -> None:
    """Drop caches (file load, undo: datablocks are rebuilt and pointers change). session: also the
    session ids (a new file, or Hindsight's data removed from this one)."""
    _cache.clear()
    _no_owners()
    if session:
        for d in (_session, _fresh, _waits, _carry, _agreed):
            d.clear()
