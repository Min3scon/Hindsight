"""Multires: one exact step per Sculpt Mode visit on an object with a Multires modifier.

Sculpting a Multires mesh changes its displacement layers (CD_MDISPS), which are not attributes and
which a stroke can't diff. So the step is a snapshot of the whole mesh datablock: bpy.data.libraries
.write puts the mesh (displacements included, and its shape keys) into a .blend file, which is read
back as bytes and compressed with the engine's codec. Going back or forward loads that file again
(libraries.load) and user_remap puts the loaded mesh on the object.

The step is a TOPO step (kind TOPO, extra {"multires": 1}) whose before and after snapshots each hold
one int8 channel "multires:blob|POINT|INT8": the compressed bytes. Nothing else in a history of such
an object is recorded (Multires objects have no per-stroke steps: the pause that was there before
stays for everything but this).

Preference "Record Multires" (off by default until a real-window check). Off: recording pauses on a
Multires object as before.
"""
import contextlib
import functools
import hashlib
import os
import posixpath
import tempfile

import bpy
import numpy as np

from ..core import codec
from ..core.types import TOPO, Snapshot, Step, make_key
from . import idmap
from .prefs import value as _pref

MR_KEY = make_key("multires:blob", "POINT", "INT8")
_PLAIN: set = set()       # uids paused without the modifier: one found on them since was added while paused
_BASE: dict = {}          # object uid -> (raw blob digest, compressed blob array) at the start of the visit
_LEVEL: dict = {}         # object uid -> (levels, sculpt_levels, render_levels) seen while sculpting
_PENDING: dict = {}       # uid -> time the visit began; its baseline is read again at the first tick after SETTLE
                          # seconds: Sculpt Mode adds its own layers to the mesh after its first update, which is
                          # not a change of the sculpt
SETTLE = [0.25]           # (tests set 0: no timer runs there)


def enabled() -> bool:
    return bool(_pref("record_multires", False))


def modifier(obj):
    for m in getattr(obj, "modifiers", ()):
        if m.type == "MULTIRES":
            return m
    return None


def active(obj) -> bool:
    """Multires recording is on and obj has a Multires modifier."""
    return enabled() and getattr(obj, "type", None) == "MESH" and modifier(obj) is not None


def _tmp_path() -> str:
    fd, path = tempfile.mkstemp(suffix=".blend", prefix="hindsight_mr_")
    os.close(fd)
    return path


@contextlib.contextmanager
def guests():
    """What this block loads into the open file goes again at its end, also after an error. (Never Blender's temporary
    data for that: it damages Blender's memory by itself, in 4.2 to 5.3, and Blender ends at some later time.)"""
    from . import runtime
    kinds = [k for k in dir(bpy.data) if isinstance(getattr(bpy.data, k), bpy.types.bpy_prop_collection)]
    ours = {d.as_pointer() for k in kinds for d in getattr(bpy.data, k)}
    fake = [g for g in bpy.data.grease_pencils if g.use_fake_user]     # (in 4.3 to 4.5 any load turns old Grease Pencil data's off)
    with runtime.suspended():
        try:
            yield
        finally:
            bpy.data.batch_remove([d for k in kinds for d in getattr(bpy.data, k) if d.as_pointer() not in ours])
            for g in (g for g in fake if not g.use_fake_user):
                g.use_fake_user = True


def snapshot_bytes(me) -> bytes:
    """The mesh datablock as the bytes of a .blend file."""
    path = _tmp_path()
    try:
        bpy.data.libraries.write(path, {me}, fake_user=False)
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


def _whole(p: str) -> str:
    return os.path.normcase(os.path.normpath(bpy.path.abspath(p.replace("\\", "/")))).replace("\\", "/")


@functools.lru_cache(256)
def _digest_of(folder: str, salt: str) -> str:
    """A folder can't be read from it. Slow and short, as names of folders could be tried out one after another."""
    return salt + hashlib.pbkdf2_hmac("sha256", folder.encode("utf-8", "surrogateescape"), salt.encode(), 100_000, 4).hex()


def folder_mark(folder: str) -> str:
    return _digest_of(_whole(folder), idmap.uid_of(bpy.data.scenes[0]) or "")


def file_mark(idb) -> list:
    """[the digest of a folder / the file's path from there] of a file named relative to the .blend: a save into
    another folder writes that path anew (#1064). Never the folder itself: people give their .blend files away."""
    p = getattr(idb, "filepath", "")
    if not (p.startswith("//") and bpy.data.filepath):
        return []
    tail = posixpath.normpath(p[2:].replace("\\", "/"))
    while tail.startswith("../"):
        tail = tail[3:]
    tail = "/" + os.path.normcase(tail).replace("\\", "/")
    return [folder_mark(_whole(p).removesuffix(tail)) + tail]


def same_file(rec, path: str, idb) -> bool:
    """Is idb's file the recorded one? path: how the record names it; its file_mark is rec's 6th value, if it has one."""
    now = _whole(idb.filepath)
    if len(rec) < 6:
        return path != "" and _whole(path) == now
    mark, _, tail = rec[5].partition("/")
    return now.endswith("/" + tail) and _digest_of(now[:-len(tail) - 1], mark[:-8]) == mark


def read_again(rec, raw: bytes) -> tuple:
    """(the digest of rec's datablock in the snapshot raw once this Blender has read it, but its file's path; that path)."""
    from .adapters.snapdigest import _dna_digest
    path = _tmp_path()
    try:
        with open(path, "wb") as fh:
            fh.write(raw)
        with guests():
            had = set(bpy.data.images)
            with bpy.data.libraries.load(path, link=False) as (_src, dst):
                setattr(dst, rec[0], [rec[3]])
            got = getattr(dst, rec[0])[0]
            key = "filepath_raw" if hasattr(got, "filepath_raw") else "filepath"
            p = getattr(got, key, "")
            if p:
                setattr(got, key, "")
            for i in set(bpy.data.images) - had - {got}:
                i.filepath_raw = ""     # a texture's image: compared by its own record
            w = snapshot_bytes(got)
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)
    return _dna_digest(w, blend_blocks(w))[2], p


def _mesh_bytes(obj) -> bytes:
    """obj's mesh, to be kept or compared. #515: a load clears the mesh's note that its texture space is computed and
    Blender's next evaluation sets it again, so a mesh nobody changed looked changed: reading the value sets it now."""
    tuple(obj.data.texspace_location)
    return snapshot_bytes(obj.data)


def pack(raw: bytes) -> np.ndarray:
    """Compressed snapshot as the int8 array a Snapshot holds."""
    return np.frombuffer(codec.compress(raw, "zstd"), dtype=np.int8).copy()


def unpack(arr) -> bytes:
    return codec.decompress(np.asarray(arr, dtype=np.int8).tobytes())


def _snap(obj, arr) -> Snapshot:
    me = obj.data
    return Snapshot({"POINT": len(me.vertices), "EDGE": len(me.edges), "FACE": len(me.polygons),
                     "CORNER": len(me.loops)}, {MR_KEY: arr})


def restore(obj, arr) -> None:
    """Put the snapshot's mesh on the object: libraries.load, then user_remap. The object keeps its
    mesh's name, its materials (the load brings copies of them: they are put back and dropped) and its
    modifiers. Not in Sculpt Mode (the caller leaves it first)."""
    from . import idmap
    raw = unpack(arr)
    old = obj.data
    name = old.name
    uid = old.get(idmap.UID_PROP)
    mats = list(old.materials)
    before = {c: set(getattr(bpy.data, c)) for c in ("materials", "images", "meshes", "shape_keys")}
    path = _tmp_path()
    try:
        with open(path, "wb") as fh:
            fh.write(raw)
        with bpy.data.libraries.load(path) as (src, dst):
            dst.meshes = list(src.meshes)
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)
    new = dst.meshes[0]
    for i, m in enumerate(mats):                  # the load made copies of the materials: use the originals
        if i < len(new.materials):
            new.materials[i] = m
    old.user_remap(new)
    bpy.data.meshes.remove(old)
    new.name = name
    if uid is not None:     # #104: and its id (one from an older snapshot is another mesh to Record everything)
        new[idmap.UID_PROP] = uid
    for cat in ("materials", "images", "shape_keys"):
        coll = getattr(bpy.data, cat)
        for idb in [x for x in coll if x not in before[cat] and x.users == 0]:
            coll.remove(idb)


_OWN_IDS = (b"ME\x00\x00", b"KE\x00\x00")    # the mesh and its shape keys; DATA blocks follow their owner


def blend_blocks(raw: bytes) -> list:
    """(offset, code, length) of each block of a .blend file written by Blender 4.2 to 5.x: the old
    header ("BLENDER-v402", 12 bytes, 24-byte block heads) or the new one ("BLENDER17-01v0500", 17
    bytes, 32-byte block heads). [] if the bytes aren't read that way."""
    import struct
    try:
        if raw[:7] != b"BLENDER":
            return []
        if raw[7:9] == b"17":
            pos, head = 17, struct.Struct("<4siQqq")            # code, SDNA index, old address, length, count
            length = lambda t: t[3]
        elif raw[7:8] == b"-" and raw[8:9] == b"v":
            pos, head = 12, struct.Struct("<4siQii")            # code, length, old address, SDNA index, count
            length = lambda t: t[1]
        else:
            return []
        out = []
        while pos + head.size <= len(raw):
            t = head.unpack_from(raw, pos)
            n = length(t)
            if n < 0 or pos + head.size + n > len(raw):
                return []
            out.append((pos, t[0], head.size + n))
            if t[0] == b"ENDB":
                return out
            pos += head.size + n
        return []
    except Exception:
        return []


def hash_of(raw: bytes) -> bytes:
    """Digest of the mesh as written: its own blocks only (the mesh and its shape keys, each with the
    DATA blocks that follow it). D150: Blender 5.0 to 5.2 write a material slightly differently each
    time (one byte of its data), so a digest of the whole file made a visit that changed nothing a step
    whenever the mesh had a material. D223: 4.2 writes memory addresses (a block's head, the pointers to it)
    and the ID's depsgraph tags, which change while the mesh doesn't (leaving Sculpt Mode after a jump
    allocates a layer again): the structs are read as snapdigest reads them, the raw data without its
    address (snapdigest's per-block pass over every block is ten times slower: a block per face corner).
    Bytes that aren't read as blocks: a digest of every byte."""
    import hashlib
    from .adapters import snapdigest
    h = hashlib.blake2b(digest_size=16)
    blocks = blend_blocks(raw)
    if not blocks:
        h.update(raw)
        return h.digest()
    own, keep = False, []
    for b in blocks:
        if b[1] != b"DATA":
            own = b[1] in _OWN_IDS
        if own:
            keep.append(b)
    if not keep:
        return h.digest()
    pos = np.fromiter((b[0] for b in keep), np.int64, len(keep))
    end = pos + np.fromiter((b[2] for b in keep), np.int64, len(keep))
    hs, so = snapdigest._heads(raw)
    u8 = np.frombuffer(raw, np.uint8)
    struct = u8[(pos + so)[:, None] + np.arange(4)].any(axis=1)        # SDNA number 0 is raw data
    out = u8.copy()
    out[(pos + 8)[:, None] + np.arange(8)] = 0                          # the blocks' addresses
    # 4.5 writes a material under a new address each time: in raw data the mesh itself points to (its list of them) read by number
    words = lambda b: out[b[0] + hs:b[0] + b[2] - (b[2] - hs) % 8].view(np.uint64)
    held = np.unique(np.concatenate([words(keep[i]) for i in np.flatnonzero(struct) if keep[i][1] in _OWN_IDS]))
    ids = [a for a in (raw[b[0] + 8:b[0] + 16] for b in blocks if b[1] != b"DATA") if any(a)]
    was = u8[(pos + 8)[:, None] + np.arange(8)].view(np.uint64).ravel()
    for i in np.flatnonzero((held[np.searchsorted(held, was) % len(held)] == was) & ~struct):   # np.isin sorts every block: 5 % more
        for k, a in enumerate(ids, 1):
            words(keep[i])[words(keep[i]) == np.frombuffer(a, np.uint64)] = k
    structs = [keep[i] for i in np.flatnonzero(struct)]
    for p, _c, n in structs:
        out[p + hs:p + n] = 0                                           # read below, pointers by block number
    cut = np.flatnonzero(pos[1:] != end[:-1]) + 1                       # the own blocks' runs in the file
    for a, z in zip(pos[np.r_[0, cut]], end[np.r_[cut - 1, len(keep) - 1]]):
        h.update(out[a:z])
    h.update(snapdigest._digest(raw, structs, snapdigest._dna_of(raw, blocks)[2]))
    return h.digest()


def begin_visit(obj) -> None:
    """Sculpt Mode starts on a Multires object: remember the mesh as it is."""
    from . import runtime
    uid = runtime.obj_uid(obj, create=True)
    if (uid in _BASE or uid in _PLAIN) and runtime.is_paused(uid):
        return                         # compared with the mesh as it was when the recording was paused
    raw = _mesh_bytes(obj)
    _BASE[uid] = (hash_of(raw), pack(raw))
    m = modifier(obj)
    _LEVEL[uid] = (m.levels, m.sculpt_levels, m.render_levels)
    _PENDING[uid] = __import__("time").time()


def hold(obj) -> None:
    """The recording is paused: what is changed from here on (or since this visit began) is compared with this."""
    from . import runtime
    uid = runtime.obj_uid(obj, create=True)
    if uid not in _BASE or obj.mode != "SCULPT":
        raw = _mesh_bytes(obj)
        rebase(uid, pack(raw), raw)
    _PENDING.pop(uid, None)


def rebase(uid, arr, raw=None) -> None:
    _PLAIN.discard(uid)
    _BASE[uid] = (hash_of(unpack(arr) if raw is None else raw), arr)


def changed(obj) -> bool:
    from . import runtime
    uid = runtime.obj_uid(obj)
    if uid in _PLAIN and active(obj):
        return True                    # added while paused
    base = _BASE.get(uid)
    return base is not None and hash_of(_mesh_bytes(obj)) != base[0]


_ENDING: set = set()      # uids whose Sculpt Mode just ended: the step is taken at the next flush, when the
                          # mesh has settled (inside the mode change Blender hasn't written sculpt data back)


def leave(obj) -> None:
    from . import runtime
    uid = runtime.obj_uid(obj)
    if uid is not None and uid in _BASE:
        _ENDING.add(uid)


def flush() -> None:
    """Take the step of every visit that ended (timer tick, before a jump, before a save)."""
    if not _ENDING:
        return
    from . import runtime
    for uid in list(_ENDING):
        _ENDING.discard(uid)
        ob = runtime.find_object(uid)
        if ob is not None and ob.mode != "SCULPT" and active(ob):
            end_visit(ob)


def end_visit(obj, label: str = "Multires Sculpt"):
    """The visit ends (Sculpt Mode left, or the level changed): one step if the mesh differs from the
    start of the visit. Returns the Step or None."""
    from . import runtime
    uid = runtime.obj_uid(obj)
    base = _BASE.get(uid)
    st = runtime._STATES.get(uid)
    added = uid in _PLAIN and active(obj) and st is not None and bool(st.counts)
    if uid is None or (base is None and not added) or runtime.is_paused(uid):
        return None
    raw = _mesh_bytes(obj)
    digest = hash_of(raw)
    if not added and digest == base[0]:
        return None
    after = pack(raw)
    before = st.to_snapshot() if added else _snap(obj, base[1])
    if not added and not active(obj) and st is not None and st.counts:      # applied while paused: the mesh had other counts
        before = Snapshot(dict(st.counts), before.arrays)
    step = Step(seq=0, label=label, mode="SCULPT", target=uid, time=__import__("time").time(), kind=TOPO,
                before=before, after=_snap(obj, after), extra={"multires": 1})
    if st is None or not st.counts:
        runtime.ensure_state(obj, refresh=True)
    r = runtime.commit(obj, label=label, mode="SCULPT", _mr_step=step)
    runtime.ensure_state(obj, refresh=True)     # D221: the state is the mesh, not the snapshot alone
    rebase(uid, after, raw)
    if not active(obj):
        _PLAIN.add(uid)            # read only while paused: it can be added again
        del _BASE[uid]             # applied or removed: from here on it is recorded as any mesh
    return r


def tick(obj) -> None:
    """While sculpting: a change of the Multires levels ends the visit's step and starts the next."""
    from . import runtime
    uid = runtime.obj_uid(obj)
    m = modifier(obj)
    if uid is None or m is None or uid not in _LEVEL:
        return
    if uid in _PENDING and uid in runtime._STROKE_SEEN:
        # D143: a stroke came before the re-read: it belongs to the visit, so the baseline read on
        # entering Sculpt Mode stays (Sculpt Mode's own layers are in the step then, which is harmless)
        del _PENDING[uid]
    elif uid in _PENDING and __import__("time").time() - _PENDING[uid] >= SETTLE[0] and not runtime.stroke_running():
        del _PENDING[uid]
        raw = _mesh_bytes(obj)
        _BASE[uid] = (hash_of(raw), pack(raw))
    now = (m.levels, m.sculpt_levels, m.render_levels)
    if now != _LEVEL[uid]:
        end_visit(obj)
        begin_visit(obj)
