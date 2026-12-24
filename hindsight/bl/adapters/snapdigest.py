"""D154, D156: the digest of a file-level datablock's .blend snapshot: its own blocks, with addresses
replaced by block numbers and what Blender gives again on reading left out (pure byte work, no bpy)."""
from __future__ import annotations

import hashlib
import os
import re

import numpy as np

_DINFO: dict = {}          # DNA id -> _dna_info of that DNA block
# D156: written, but given again when the datablock is read (a file opened, a snapshot loaded); and every
# padding field (`_pad...`, D158: 5.0 writes an action channel bag's as it was in memory). #602: 4.2 calls the undo one
# `recalc_up_to_undo_push` and writes both it and `runtime` (what an append did with the ID) as they are in memory
_ID_RUNTIME = (b"recalc", b"recalc_up_to_undo_push", b"recalc_after_undo_push", b"session_uid", b"runtime")
# the paths Blender itself rewrites when the .blend is saved (relative to it), by the names its DNA has for them
_FILES = (b"filepath[1024]", b"name[1024]", b"icon_filepath[1024]")
_FOLDERS = (b"path[1024]", b"cache_directory[1024]", b"cachepath[1024]")
# a char array of at least this many is a name or path: Blender reads it up to its end (5.0 writes a brush
# asset's catalog name with what is after its end as it was in memory); shorter ones can be small numbers
_TEXT_MIN = 32
# structs left out whole: custom properties (the D151 writer puts them back), and #496: the file a datablock was
# appended from, which nobody can edit and 4.2 writes for one a jump makes again (a temporary file, new each time)
_LEFT_OUT = (b"IDProperty", b"LibraryWeakReference")
_NOT_OWN = (b"REND", b"TEST", b"GLOB", b"DNA1", b"ENDB", b"USER")    # a .blend's file blocks, not the datablock's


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
                if (types[t] == b"ID" and nm in _ID_RUNTIME) or nm.startswith(b"_pad"):
                    run += range(at, at + tlen[ft] * dims)
                elif types[ft] == b"char" and nm.count(b"[") == 1 and dims >= _TEXT_MIN:
                    txt.append((at, dims, 2 if nm in _FILES else int(nm in _FOLDERS)))
                if ft in strc:
                    sub = ptr_offsets(ft)
                    out += [at + e * tlen[ft] + o for e in range(dims) for o in sub[0]]
                    run += [at + e * tlen[ft] + o for e in range(dims) for o in sub[1]]
                    txt += [(at + e * tlen[ft] + o, m, f) for e in range(dims) for o, m, f in sub[2]]
                at += tlen[ft] * dims
            offs[t] = out, run, txt
        return offs[t]
    # struct 0 is the SDNA number of raw data (4.2 names it `Link`, 5.x an empty struct): no layout to read
    ptrs = {k: (tlen[t], *(np.array(x, dtype=np.int64) for x in ptr_offsets(t)))
            for t, (k, _) in strc.items() if k}
    return tuple(k for t, (k, _) in strc.items() if types[t] in _LEFT_OUT), ptrs


def _ptr_words(n: int, info: tuple, sdna: int):
    """The numbers of the 8-byte words that are pointers in n bytes of struct sdna (info: _dna_info)."""
    size, offs = info[1].get(sdna, (0, ()))[:2]
    if not len(offs) or not size:
        return np.zeros(0, dtype=np.int64)
    b = (offs[None, :] + size * np.arange(n // size)[:, None]).ravel()
    return b[(b % 8 == 0) & (b < n - n % 8)] // 8


def _file_behind(path: bytes, folder: str, is_file: bool) -> bytes:
    """The file a path field names, for a .blend in folder; anything else as it is."""
    if is_file and path.startswith(b"//") and not path.strip(b"./\\"):
        return b""          # no file: 4.2 makes a volume's empty path `//../../` when the .blend is saved
    p = os.fsdecode(path)
    p = os.path.join(folder, p[2:].replace("\\", "/")) if p.startswith("//") else p
    return os.fsencode(os.path.normcase(os.path.normpath(p))) if os.path.isabs(p) else path


def _digest(raw: bytes, blocks: list, info: tuple = ((), {}), folder: str = "") -> bytes:
    """The hash of a snapshot's own blocks (not the file's: GLOB holds the .blend's path), with every
    block address (memory addresses, which change when Blender allocates the data again) and every
    pointer to one replaced by the block's number, and every pointer to nothing written by 0 (Blender reads
    it as null; 5.0 writes an image's runtime pointer as an address from the blocks' counter). info
    (_dna_info): the blocks of _LEFT_OUT and the data they point to are left out (an empty group where
    there was none is the same; the D151 writer puts them back; 4.2 leaves a text's byte after its end).
    folder (the .blend's): a path counts as the file it names, not as it is written."""
    if not blocks:
        return hashlib.blake2b(raw, digest_size=16).digest()
    hs, so = _heads(raw)
    left_out = info[0]
    addr = np.array([int.from_bytes(raw[p + 8:p + 16], "little") for p, _, _ in blocks], dtype=np.uint64)
    sdna = [int.from_bytes(raw[p + so:p + so + 4], "little", signed=True) for p, _, _ in blocks]
    held = set()
    for (p, _, n), s in zip(blocks, sdna):
        if s in left_out:
            held.update(np.frombuffer(raw, np.uint64, (n - hs) // 8, p + hs)[_ptr_words(n - hs, info, s)].tolist())
    left = [c in _NOT_OWN or s in left_out or (c == b"DATA" and int(a) in held)
            for (p, c, _), s, a in zip(blocks, sdna, addr)]
    num = np.cumsum([not x for x in left], dtype=np.uint64) * np.array([not x for x in left], dtype=np.uint64)
    order = np.argsort(addr)
    keys = addr[order]
    h = hashlib.blake2b(digest_size=16)
    for (pos, code, n), s, skip in zip(blocks, sdna, left):
        if skip:
            continue
        h.update(raw[pos:pos + 8] + raw[pos + 16:pos + hs])
        k = (n - hs) // 8
        words = np.frombuffer(raw, dtype=np.uint64, count=k, offset=pos + hs).copy()
        at = np.minimum(np.searchsorted(keys, words), len(keys) - 1)
        hit = (keys[at] == words) & (words != 0)
        b = _ptr_words(n - hs, info, s)
        words[b[~hit[b]]] = 0
        words[hit] = num[order[at[hit]]]
        size, _p, run, txt = info[1].get(s, (0, (), (), ()))
        if len(run) and size:
            r = (run[None, :] + size * np.arange((n - hs) // size)[:, None]).ravel()
            words.view(np.uint8)[r[r < 8 * k]] = 0
        for a, m, path in txt if size else ():     # a name or path: what is after its end is left out
            r = (a + size * np.arange((n - hs) // size))[:, None] + np.arange(m)
            r = r[r[:, -1] < 8 * k]
            u8 = words.view(np.uint8)
            u8[r[np.cumsum(u8[r] == 0, axis=1) > 0]] = 0
            for row in r if path and folder else ():
                h.update(_file_behind(u8[row].tobytes().rstrip(b"\0"), folder, path == 2) + b"\0")
                u8[row] = 0
        body = words.tobytes() + raw[pos + hs + 8 * k:pos + n]
        z = raw.find(b"\0", pos + hs, pos + n) if code == b"DATA" and s == 0 else -1
        if z >= pos + n - 4:    # a string: 4.2 rounds its block up to 4 bytes, the rest as it was in memory
            body = body[:z + 1 - pos - hs] + bytes(pos + n - z - 1)
        h.update(body)
    return h.digest()


def _dna_of(raw: bytes, blocks: list) -> tuple:
    """(DNA block, its id, its _dna_info, read once per DNA) of a snapshot written with its DNA."""
    mv = memoryview(raw)
    dna = b"".join(mv[p:p + n] for p, c, n in blocks if c == b"DNA1")
    # without its block's address: 5.x counts the blocks, so each length of snapshot had a DNA of its own (#602)
    did = hashlib.blake2b(dna[:8] + dna[16:], digest_size=8).hexdigest() if blocks else ""
    if did and did not in _DINFO:
        _DINFO[did] = _dna_info(raw, blocks)
    return dna, did, _DINFO.get(did, ((), {}))


def _dna_digest(raw: bytes, blocks: list) -> tuple:
    """(DNA block, its id, _digest) of a snapshot written with its DNA."""
    dna, did, info = _dna_of(raw, blocks)
    return dna, did, _digest(raw, blocks, info)
