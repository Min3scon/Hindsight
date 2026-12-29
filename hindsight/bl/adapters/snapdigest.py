"""D154, D156: the digest of a file-level datablock's .blend snapshot: its own blocks, with addresses
replaced by block numbers and what Blender gives again on reading left out (pure byte work, no bpy)."""
from __future__ import annotations

import hashlib
import re

import bpy
import numpy as np

from .. import idmap
from .core import set_aside, take_again

_DINFO: dict = {}          # DNA id -> _dna_info of that DNA block
_LAST = [None, ""]         # the last DNA block and its id: nearly every snapshot has the same one
# D156: written, but given again when the datablock is read (a file opened, a snapshot loaded); and every
# padding field (`_pad...`, D158: 5.0 writes an action channel bag's as it was in memory)
_ID_RUNTIME = (b"recalc", b"recalc_up_to_undo_push", b"recalc_after_undo_push", b"session_uid", b"runtime")
# an image's, set by Blender when it draws the image or plays a film; with bit 9 of its flag (IMA_USED_FOR_RENDER)
_IMAGE_DRAWN = (b"lastframe", b"gpuframenr", b"gpu_pass", b"gpu_layer")
# a char array of at least this many is a name or path: Blender reads it up to its end (5.0 writes a brush
# asset's catalog name with what is after its end as it was in memory); shorter ones can be small numbers
_TEXT_MIN = 32
# structs left out whole: custom properties (the D151 writer puts them back), and #496: the file a datablock was
# appended from, which nobody can edit and 4.2 writes for one a jump makes again (a temporary file, new each time)
_LEFT_OUT = (b"IDProperty", b"LibraryWeakReference")
REL: set = set()       # tokens (bl/paths.py) of files that stand as "//" in the file
_NOT_OWN = (b"REND", b"TEST", b"GLOB", b"DNA1", b"ENDB", b"USER")    # a .blend's file blocks, not the datablock's


class Digest(tuple):
    """(the hash of all but the paths, the paths with how each is spelled: paths.spelled)."""
    def __eq__(self, o):
        from .. import paths
        return tuple.__eq__(self, o) is True or self[0] == o[0] and len(self[1]) == len(o[1]) and all(map(paths.same, self[1], o[1]))
    __ne__ = lambda self, o: not self == o         # (tuple's own compares letter for letter)
    __hash__ = tuple.__hash__


def _heads(raw: bytes):
    """(block head size, offset of the SDNA number in a head) of a .blend written by 4.2 to 5.x."""
    return (32, 4) if raw[7:9] == b"17" else (24, 16)


def _dna_info(raw: bytes, blocks: list) -> tuple:
    """From the snapshot's DNA block: (the SDNA numbers of _LEFT_OUT; {SDNA number:
    (struct size, byte offsets of its pointers, byte offsets of its IDs' _ID_RUNTIME fields and padding)});
    ((), {}) when it isn't read."""
    try:
        hs = _heads(raw)[0]
        pos, n = next((p, n) for p, c, n in blocks if c == b"DNA1")
        d = raw[pos + hs:pos + n]

        def strings(tag, i):
            i = d.index(tag, i) + 8
            out = []
            for _ in range(int.from_bytes(d[i - 4:i], "little")):
                j = d.index(b"\0", i)
                out.append(d[i:j])
                i = j + 1
            return out, i
        names, i = strings(b"NAME", 0)
        types, i = strings(b"TYPE", i)
        i = d.index(b"TLEN", i) + 4
        tlen = np.frombuffer(d, np.uint16, len(types), i).tolist()
        i = d.index(b"STRC", i + 2 * len(types)) + 8
        strc = {}
        for k in range(int.from_bytes(d[i - 4:i], "little")):
            m = int.from_bytes(d[i + 2:i + 4], "little")
            fields = np.frombuffer(d, np.uint16, 2 * m, i + 4).reshape(-1, 2).tolist()
            strc[int.from_bytes(d[i:i + 2], "little")] = (k, fields)
            i += 4 + 4 * m
    except (StopIteration, ValueError):
        return (), {}
    offs: dict = {}

    def ptr_offsets(t):             # byte offsets of the pointers in struct type t, its embedded structs' too
        if t not in offs:
            out, run, txt, at = [], [], [], 0
            for ft, fn in strc[t][1]:
                nm = names[fn]
                dims = 1
                for x in re.findall(rb"\[(\d+)\]", nm):
                    dims *= int(x)
                if nm[:1] == b"*" or nm[:2] == b"(*":
                    out += range(at, at + 8 * dims, 8)
                    at += 8 * dims
                    continue
                if types[t] == b"Image" and nm == b"flag":
                    offs["used"] = at + 1
                if (types[t] == b"ID" and nm in _ID_RUNTIME) or (types[t] == b"Image" and nm in _IMAGE_DRAWN) or nm.startswith(b"_pad"):
                    run += range(at, at + tlen[ft] * dims)
                elif types[ft] == b"char" and nm.count(b"[") == 1 and dims >= _TEXT_MIN:
                    own = {b"bNodeSocketValueString": 1, b"ImagePackedFile": 2}.get(types[t], 0)
                    run += range(at + dims - own, at + dims)     # (4.5, 5.0: memory after its end there too)
                    txt.append((at, dims - own))      # (1023: a person's text, 1022: Blender's own note)
                if ft in strc:
                    sub = ptr_offsets(ft)
                    out += [at + e * tlen[ft] + o for e in range(dims) for o in sub[0]]
                    run += [at + e * tlen[ft] + o for e in range(dims) for o in sub[1]]
                    txt += [(at + e * tlen[ft] + o, m) for e in range(dims) for o, m in sub[2]]
                at += tlen[ft] * dims
            offs[t] = out, run, txt
        return offs[t]
    # struct 0 is the SDNA number of raw data (4.2 names it `Link`, 5.x an empty struct): no layout to read
    ptrs = {k: (tlen[t], *(np.array(x, dtype=np.int64) for x in ptr_offsets(t)))
            for t, (k, _) in strc.items() if k}
    ptrs["preview"] = next((k for t, (k, _) in strc.items() if types[t] == b"PreviewImage"), None)
    ptrs["used"] = offs.get("used")
    return tuple(k for t, (k, _) in strc.items() if types[t] in _LEFT_OUT), ptrs


def _ptr_words(n: int, info: tuple, sdna: int):
    """The numbers of the 8-byte words that are pointers in n bytes of struct sdna (info: _dna_info)."""
    size, offs = info[1].get(sdna, (0, ()))[:2]
    if not len(offs) or not size:
        return np.zeros(0, dtype=np.int64)
    b = (offs[None, :] + size * np.arange(n // size)[:, None]).ravel()
    return b[(b % 8 == 0) & (b < n - n % 8)] // 8


def _digest(raw: bytes, blocks: list, info: tuple = ((), {})) -> Digest:
    """The hash of a snapshot's own blocks (not the file's: GLOB holds the .blend's path), with every
    block address (memory addresses, which change when Blender allocates the data again) and every
    pointer to one replaced by the block's number, and every pointer to nothing written by 0 (Blender reads
    it as null; 5.0 writes an image's runtime pointer as an address from the blocks' counter). info
    (_dna_info): the blocks of _LEFT_OUT and the data they point to are left out (an empty group where
    there was none is the same; the D151 writer puts them back; 4.2 leaves a text's byte after its end)."""
    from .. import paths
    if not blocks:
        return Digest((hashlib.blake2b(raw, digest_size=16).digest(), ()))
    hs, so = _heads(raw)
    left_out = info[0]
    addr = np.array([int.from_bytes(raw[p + 8:p + 16], "little") for p, _, _ in blocks], dtype=np.uint64)
    sdna = [int.from_bytes(raw[p + so:p + so + 4], "little", signed=True) for p, _, _ in blocks]
    # a preview is Blender's own, made while something is looked at; not one a person chose (flag[2], byte 16: PRV_USER_EDITED)
    sdna_out = [s in left_out or s == info[1].get("preview") and not (raw[p + hs + 16] | raw[p + hs + 18]) & 2 for (p, _, _), s in zip(blocks, sdna)]
    held = set()
    for (p, _, n), s, out in zip(blocks, sdna, sdna_out):
        if out:
            held.update(np.frombuffer(raw, np.uint64, (n - hs) // 8, p + hs)[_ptr_words(n - hs, info, s)].tolist())
    left = [c in _NOT_OWN or out or (c == b"DATA" and int(a) in held)
            for (p, c, _), out, a in zip(blocks, sdna_out, addr)]
    num = np.cumsum([not x for x in left], dtype=np.uint64) * np.array([not x for x in left], dtype=np.uint64)
    order = np.argsort(addr)
    keys = addr[order]
    h, named = hashlib.blake2b(digest_size=16), []
    for (pos, code, n), s, skip in zip(blocks, sdna, left):
        if skip:
            continue
        h.update(raw[pos:pos + 8] + raw[pos + 16:pos + hs])
        k = (n - hs) // 8
        words = np.frombuffer(raw, dtype=np.uint64, count=k, offset=pos + hs).copy()
        at = np.minimum(np.searchsorted(keys, words), len(keys) - 1)
        hit = (keys[at] == words) & (words != 0)
        b = _ptr_words(n - hs, info, s)
        if s in info[1]:            # only a pointer holds an address: memory after the end of an empty name can look like one
            was, hit = hit, np.zeros(k, bool)
            hit[b] = was[b]
        words[b[~hit[b]]] = 0
        words[hit] = num[order[at[hit]]]
        size, _p, run, txt = info[1].get(s, (0, (), (), ()))
        if len(run) and size:
            r = (run[None, :] + size * np.arange((n - hs) // size)[:, None]).ravel()
            words.view(np.uint8)[r[r < 8 * k]] = 0
        if code == b"IM\0\0" and info[1].get("used"):
            words.view(np.uint8)[info[1]["used"]] &= 0xFD
        for a, m in txt if size else ():     # a name or path: what is after its end is left out
            r = (a + size * np.arange((n - hs) // size))[:, None] + np.arange(m)
            r = r[r[:, -1] < 8 * k]
            u8 = words.view(np.uint8)
            u8[r[np.cumsum(u8[r] == 0, axis=1) > 0]] = 0
            for x in r if m >= 1022 else ():
                if (q := u8[x].tobytes().rstrip(b"\0").decode("utf-8", "surrogateescape")).lstrip("/").startswith("hs:") or m != 1023 and q[:2] == "//":
                    named.append("//" + paths._plain(q.lstrip("/")) if m == 1022 and "hs:" in q[:5] else q)      # (nobody spells a packed file's)
                    u8[x] = 0
        body = words.tobytes() + raw[pos + hs + 8 * k:pos + n]
        z = raw.find(b"\0", pos + hs, pos + n) if code == b"DATA" and s == 0 else -1
        if z >= pos + n - 4:    # a string: 4.2 rounds its block up to 4 bytes, the rest as it was in memory
            body = body[:z + 1 - pos - hs] + bytes(pos + n - z - 1)
        h.update(body)
    return Digest((h.digest(), tuple(named)))


def _dna_of(raw: bytes, blocks: list) -> tuple:
    """(DNA block, its id, its _dna_info, read once per DNA) of a snapshot written with its DNA."""
    mv = memoryview(raw)
    dna = b"".join(mv[p:p + n] for p, c, n in blocks if c == b"DNA1")
    if dna != _LAST[0]:             # (comparing takes a tenth of hashing)
        _LAST[:] = dna, hashlib.blake2b(dna, digest_size=8).hexdigest()
    dna, did = _LAST[0], _LAST[1] if blocks else ""
    if did and did not in _DINFO:
        _DINFO[did] = _dna_info(raw, blocks)
    return dna, did, _DINFO.get(did, ((), {}))


def _dna_digest(raw: bytes, blocks: list) -> tuple:
    """(DNA block, its id, _digest) of a snapshot written with its DNA."""
    dna, did, info = _dna_of(raw, blocks)
    return dna, did, _digest(raw, blocks, info)


# which recorded state a datablock is set aside in (a material's or world's: "", its record is written into it)
state_of = lambda rec: str(hash(rec[2])) if rec else ""


def take_state(uid: str, rec, old, same):
    """The copy set aside in the state rec of what is old now, or None: also when it isn't as recorded (same) any more."""
    new = take_again(uid, rec[3], state_of(rec))
    if new is not None:
        was, new.use_fake_user = old and old.name, rec[4]
        if old is not None:
            old.name = "?"          # (the name counts in the digest)
        new.name = rec[3]
        if not same(new):
            set_aside(rec[0], new, "?")
            new = None
            if old is not None:
                old.name = was
    return new


LAST: list = [set()]        # what used_by_others found last
# #1132: what can hold a material and is no part of any scene: a tool (a brush, its curve), a linked file, and the program's own windows and
# their editors (only an add-on's property there holds one: Blender's own pointers don't count as users)
_NO_SCENE = (bpy.types.Brush, bpy.types.PaintCurve, bpy.types.Library, bpy.types.WindowManager, bpy.types.Screen, bpy.types.WorkSpace)


def used_by_others() -> set:
    """#1132: pointers of the materials that something else than a slot uses (a node, a modifier's input): no object records
    them. Not one that an object that isn't recorded, a custom property of an object, or _NO_SCENE uses. Kept for one recorder frame."""
    fc = idmap.frame_cache()
    if fc is not None and "mat_else" in fc:
        return fc["mat_else"]
    from .. import datarec
    from .materials import material_owner_map
    owned, tracked = material_owner_map(), datarec.tracked_uids()
    by = {m for m in bpy.data.materials if m.library is None and m.users > m.use_fake_user and m.as_pointer() not in owned}
    by = bpy.data.user_map(subset=by) if by else {}
    other = lambda x, m: idmap.uid_of(x) in tracked and m not in x.values() if isinstance(x, bpy.types.Object) else not (hasattr(x, "materials") or isinstance(x, _NO_SCENE))
    out = {m.as_pointer() for m, us in by.items() if any(other(x, m) for x in us)}
    LAST[0] = out
    if fc is not None:
        fc["mat_else"] = out
    return out
