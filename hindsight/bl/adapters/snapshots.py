"""Data adapters: snapshots of datablocks no other record holds (see ADAPTERS.md)."""
from __future__ import annotations
import base64
import contextlib
import os
import bpy
import numpy as np
from ...core import codec
from .. import idmap, log
from .core import note_name
from .idprops import _MARKED, _only_marked, asset_as_recorded
from .keys import DNA_PREFIX, SNAP_PREFIX
from .snapdigest import _DINFO, _digest, _dna_digest  # noqa: F401


# Datablocks whose custom properties and add-on data no object records: their own, file-level data.
# (Object data, particle settings and materials an object uses are recorded with the object; node
# groups with D133.)
# object data: recorded with its object; snapshotted when it has none (kept with a fake user)
_DATA_COLLS = ("meshes", "curves", "metaballs", "lattices", "armatures", "cameras", "lights", "lightprobes",
               "speakers", "volumes", "pointclouds", "hair_curves")
_SNAP_COLLS = ("images", "actions", "palettes", "brushes", "linestyles", "masks", "movieclips", "sounds",
               "fonts", "cache_files", "paint_curves", "textures", "particles", "grease_pencils",
               "collections", "annotations") + _DATA_COLLS


# recorded with what uses them; snapshotted when nothing does (grease_pencils: 4.2 annotations, 5.0 on objects' data;
# annotations: 5.0 on, D176)
_WHEN_UNUSED = ("actions", "particles", "grease_pencils", "annotations") + _DATA_COLLS


SNAP_READ_MAX = 2          # D154: datablocks there were at the first read, snapshotted again per operation, in turn
_SNAPS: dict = {}          # uid -> [session_uid, record, digest of its blocks, made after the first read]
_DNA: dict = {}            # DNA id -> the record of that DNA block (DNA_PREFIX)
_SNAP_TURN = [0]
_UNMATCHED: set = set()    # D156: uids snapshotted since the file was opened, not yet compared with their record
_SNAP_READ = [False]
_LEFT: dict = {}           # uid -> snapshot record of an action a jump took away (D162, D155)


def _unused(idb) -> bool:
    """No user but its fake user (a library kept for later, data an add-on keeps)."""
    if idb.library is not None:
        return False
    return idb.users - int(bool(idb.use_fake_user)) <= 0 or (idb.use_fake_user and _only_marked(idb))



def _remove(coll: str, idb) -> None:
    """Remove a datablock from the file (cache files and paint curves have no remove(): batch_remove)."""
    c = getattr(bpy.data, coll)
    c.remove(idb) if hasattr(c, "remove") else bpy.data.batch_remove([idb])


def _ids(name: str):
    """bpy.data.<name>; of a kind recorded with what uses it, only those nothing uses (object data: but a fake
    user), found without a Python loop over the rest (foreach_get: a file has a mesh per object)."""
    coll = getattr(bpy.data, name, ())
    if name == "collections":       # D175: those no scene holds, kept by a fake user or a collection instance
        held = {c.as_pointer() for sc in bpy.data.scenes for c in sc.collection.children_recursive}
        held.update(c.as_pointer() for sc in bpy.data.scenes if (rb := sc.rigidbody_world) is not None
                    for c in (rb.collection, rb.constraints) if c is not None)
        # D179: one holding a scene's object too (light linking makes those): made again after the scene's objects
        # shortcut: its snapshot holds that object and its data, written again when the object changes; record
        # the collection's own blocks only if that gets slow
        return [c for c in coll if c.users and c.as_pointer() not in held]
    if name not in _WHEN_UNUSED or not len(coll):
        return coll
    users, fake = np.empty(len(coll), np.int32), np.empty(len(coll), bool)
    coll.foreach_get("users", users)
    coll.foreach_get("use_fake_user", fake)
    unused = users <= fake
    if name not in _DATA_COLLS:
        for i in np.flatnonzero(fake & ~unused):      # D224 (marking an asset sets its fake user: a few at most)
            unused[i] = _only_marked(coll[int(i)])
    # D174: object data with no user at all is what deleting its object leaves (Blender drops it at save)
    return [coll[int(i)] for i in np.flatnonzero(unused & fake if name in _DATA_COLLS else unused)]


def _snappable(name, idb) -> bool:
    """A file-level datablock D154 snapshots: local; not Blender's render and viewer images; not an action
    particle settings or Grease Pencil data something uses (what uses it records it)."""
    if idb.library is not None or getattr(idb, "type", "") in ("RENDER_RESULT", "COMPOSITING"):
        return False
    return name not in _WHEN_UNUSED or _unused(idb)


def _b64(raw: bytes) -> str:
    return base64.b64encode(codec.compress(raw, "zstd")).decode("ascii")


def _unb64(s: str) -> bytes:
    return codec.decompress(base64.b64decode(s))


def _take(name, idb, prev, new) -> list:
    """D154: snapshot the datablock (multires.snapshot_bytes: it and what it uses, as a .blend). Its DNA
    block, most of the bytes and the same for every snapshot this Blender writes, is kept once in _DNA.
    An unchanged snapshot (its own blocks, not the file's, hash the same) keeps its record."""
    from .. import multires
    raw = multires.snapshot_bytes(idb)
    blocks = multires.blend_blocks(raw)
    mv = memoryview(raw)
    dna, did, digest = _dna_digest(raw, blocks)
    if prev is not None and prev[2] == digest:
        return [idb.session_uid, prev[1], digest, new]
    if blocks:                 # (did is "" when the bytes aren't read as blocks: the record is the whole file)
        if did not in _DNA:
            _DNA[did] = _b64(dna)
        raw = raw[:blocks[0][0]] + b"".join(mv[p:p + n] for p, c, n in blocks if c not in (b"DNA1", b"REND", b"TEST"))
    return [idb.session_uid, [name, did, _b64(raw), idb.name, bool(idb.use_fake_user)], digest, new]


def _file_snapshots(out: dict, inv: list, recorded=None) -> None:
    """D154: a record of every file-level datablock, to make it again when going back over its deletion
    (nothing lighter is exact). New datablocks are snapshotted at once and at every operation after;
    those there were at the first read SNAP_READ_MAX per operation, in turn.
    shortcut: a change of one of those is found within len/SNAP_READ_MAX operations (as D151's materials;
    on 4.2 dozens, for its local default brushes), so deleting it right after a change makes the older
    state again; a cheap per-type check would find it at once."""
    seen, old, failed = {}, [], []
    # every id first: a snapshot holds the ids of what its datablock uses (a brush's paint curve made with it)
    todo = [(name, idb, u) for name in _SNAP_COLLS for idb in _ids(name)
            if _snappable(name, idb) and (u := idmap.claim(idb))]
    for name, idb, _u in todo:
        if name == "collections":   # D175: made again, its objects and child collections map back to the file's
            for x in (*idb.all_objects, *idb.children_recursive):
                idmap.claim(x)
    for name, idb, u in todo:
        c = _SNAPS.get(u)
        if c is None or c[0] != idb.session_uid or c[3]:
            try:
                if c is None:
                    _UNMATCHED.add(u)
                c = _take(name, idb, c, c[3] if c is not None else _SNAP_READ[0])
            except Exception as e:
                log.error_once(("snap", name, str(e)), f"could not record {idb.name}: {e}", e)
                if c is None:
                    failed.append(u)        # in the inventory all the same: no jump takes it away
                    continue
        else:
            old.append((u, name, idb))
        seen[u] = c
    if old:
        k = _SNAP_TURN[0] % len(old)
        for u, name, idb in (old[k:] + old[:k])[:SNAP_READ_MAX]:
            with contextlib.suppress(Exception):
                seen[u] = _take(name, idb, seen[u], False)
        _SNAP_TURN[0] = k + SNAP_READ_MAX
    for u in list(_UNMATCHED.intersection(seen)) if recorded is not None else ():
        rec = recorded(SNAP_PREFIX + u)
        if isinstance(rec, list):
            _UNMATCHED.discard(u)
            if len(rec) >= 5 and rec != seen[u][1] and _same_as_recorded(u, seen[u], rec, recorded):
                seen[u][1] = rec
    _SNAP_READ[0] = True
    _SNAPS.clear()
    _SNAPS.update(seen)
    for u, c in seen.items():
        out[SNAP_PREFIX + u] = c[1]
        did = c[1][1]
        # the record as it was written (D156: by another Blender, or a compressor that wrote other bytes for the same
        # DNA, whose hash the id is), not the DNA compressed again here, which would read as a change
        if did and recorded is not None and isinstance(dna := recorded(DNA_PREFIX + did), str):
            _DNA[did] = dna
        if did in _DNA:
            out[DNA_PREFIX + did] = _DNA[did]
        inv.append(u)
    # the kinds this inventory holds: a jump to one recorded before a kind was snapshotted removes none of it
    inv += failed + ["@" + k for k in _SNAP_COLLS]


def forget_snapshots() -> None:
    _SNAPS.clear()
    _MARKED.clear()
    _LEFT.clear()
    _UNMATCHED.clear()
    _SNAP_READ[0] = False


def _with_dna(rec, values, recorded):
    """The recorded snapshot as a .blend (its DNA block put back), or None when that DNA wasn't recorded."""
    from .. import multires
    raw = _unb64(rec[2])
    if rec[1]:
        dna = _DNA.get(rec[1]) or values.get(DNA_PREFIX + rec[1])
        if dna is None and recorded is not None:
            dna = recorded(DNA_PREFIX + rec[1])
        if not isinstance(dna, str):
            return None
        _DNA.setdefault(rec[1], dna)
        end = multires.blend_blocks(raw)[-1][0]
        raw = raw[:end] + _unb64(dna) + raw[end:]
    return raw


def _same_as_recorded(uid, c, rec, recorded) -> bool:
    """D156: after a file is opened, a datablock is unchanged when its digest is its recorded snapshot's, or
    that snapshot's once Blender reads it (4.2 gives a brush with no cavity curve one; another Blender's
    snapshot is read with its own DNA): loaded into a separate main and written again from there."""
    from .. import multires
    raw = _unb64(rec[2])
    if _digest(raw, multires.blend_blocks(raw), _DINFO.get(rec[1], (-1, {}))) == c[2]:
        return True
    raw = _with_dna(rec, {}, recorded)
    if raw is None or not hasattr(bpy.data, "temp_data"):
        return False
    src_path, out = multires._tmp_path(), multires._tmp_path()
    try:
        with open(src_path, "wb") as fh:
            fh.write(raw)
        with bpy.data.temp_data() as td:
            with td.libraries.load(src_path, link=False) as (src, dst):
                setattr(dst, rec[0], list(getattr(src, rec[0])))
            x = next((i for i in getattr(td, rec[0]) if i.get(idmap.UID_PROP) == uid), None)
            if x is None:
                return False
            td.libraries.write(out, {x}, fake_user=False)
        # the temporary main is freed: let go of its Python objects now, before anything allocates (5.0 to 5.2 crash
        # when they are let go later, at the return, once the engine's digest has reused that memory)
        del td, x, src, dst
        with open(out, "rb") as fh:
            w = fh.read()
    except Exception as e:      # then it reads as changed: a step, never a lost change
        log.error_once(("snap_reread", str(e)), f"could not compare {rec[3]} with its snapshot: {e}", e)
        return False
    finally:
        for f in (src_path, out):
            with contextlib.suppress(OSError):
                os.remove(f)
    return _dna_digest(w, multires.blend_blocks(w))[2] == c[2]


def _load_snapshot(uid, rec, values, recorded):
    """D154: load a recorded snapshot (libraries.load). What it brought along that is in the file already
    (by id) is replaced by that; what nothing uses is removed. Returns the loaded datablock or None."""
    from .. import multires
    name = rec[0]
    raw = _with_dna(rec, values, recorded)
    if raw is None:
        log.warn(f"{rec[3]} can't be made again: the snapshot's DNA wasn't recorded")
        return None
    colls = _SNAP_COLLS + ("materials", "node_groups", "texts", "worlds", "objects", "collections", "meshes",
                           "curves", "metaballs", "lattices", "armatures", "cameras", "lights", "lightprobes",
                           "speakers", "volumes", "pointclouds", "hair_curves", "grease_pencils")
    colls = tuple(dict.fromkeys(c for c in colls if hasattr(bpy.data, c)))
    before = {c: set(getattr(bpy.data, c)) for c in colls}
    path = multires._tmp_path()
    try:
        with open(path, "wb") as fh:
            fh.write(raw)
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            setattr(dst, name, list(getattr(src, name)))
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)
    got = None
    new = [(c, x) for c in colls for x in getattr(bpy.data, c) if x not in before[c]]
    for c, x in new:
        xu = x.get(idmap.UID_PROP)
        if xu == uid and c == name and got is None:
            got = x
            continue
        have = idmap.find(xu) if xu else None
        if have is not None and have != x:
            x.user_remap(have)
    while True:         # an object copy goes first, then its data
        left = {i for i, (c, x) in enumerate(new) if x != got and x.users == 0}
        if not left:
            break
        for i in left:
            _remove(*new[i])
        new = [p for i, p in enumerate(new) if i not in left]
    return got


def _keep_paint(old, new) -> None:
    """A snapshot holds no pixels of an image painted and not saved: its copy gets them."""
    if isinstance(old, bpy.types.Image) and old.is_dirty and len(old.pixels) == len(new.pixels) > 0:
        px = np.empty(len(old.pixels), np.float32)
        old.pixels.foreach_get(px)
        new.pixels.foreach_set(px)


def _snapshots_back(values: dict, recorded=None, replace: bool = False, colls: bool = False) -> None:
    """D154: a file-level datablock deleted since is made again from its snapshot, with its id (before the
    other writers). replace: after them, one that still differs from its snapshot is replaced by it (what
    uses it uses the loaded one); a change the other writers put back (custom properties) keeps it.
    colls: collections only, both ways, after the scene's objects (D179: a snapshot brought along an object
    not made again yet as a copy); without it, no collection."""
    from .. import multires
    for path, rec in values.items():
        if (not path.startswith(SNAP_PREFIX) or not isinstance(rec, list) or len(rec) < 5
                or (rec[0] == "collections") != colls):
            continue
        uid = path[len(SNAP_PREFIX):]
        old = idmap.find(uid)
        c = _SNAPS.get(uid)
        if (not colls and (old is not None) != replace) or (old is not None and c is not None and c[1] == rec):
            continue
        _LOOSE_GONE.pop(uid, None)
        try:
            if old is not None:
                now = _take(rec[0], old, None, bool(c is not None and c[3]))
                raw = _unb64(rec[2])
                if now[2] == _digest(raw, multires.blend_blocks(raw), _DINFO.get(rec[1], (-1, {}))):
                    now[1] = rec
                    _SNAPS[uid] = now
                    continue
            new = _load_snapshot(uid, rec, values, recorded)
            if new is None:
                continue
            if old is not None:
                _keep_paint(old, new)
                old.user_remap(new)
                idmap.unnote(old)
                _remove(rec[0], old)
            new[idmap.UID_PROP] = uid
            idmap.note(new, uid)
            if new.name != rec[3]:
                new.name = rec[3]
            note_name(new, rec[3])
            if new.use_fake_user != rec[4]:          # loading clears it
                new.use_fake_user = rec[4]
            asset_as_recorded(new, uid, values, recorded)
            # the record it was read with, so the next read finds no change; its digest as it is now
            _SNAPS[uid] = _take(rec[0], new, None, bool(c is not None and c[3]))
            _SNAPS[uid][1] = rec
        except Exception as e:
            log.error_once(("snap_load", uid, str(e)), f"could not make {rec[3]} again: {e}", e)


_LOOSE_GONE: dict = {}      # uid -> kind: made after the position a jump went to; removed when the jump is done
