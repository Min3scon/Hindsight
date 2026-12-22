"""The block reading of bl/multires.py (24.12, #140), the oracle of native/src/multires.rs: blend_blocks and hash_of
as they were, hash_of as D223 (4e02573) and #406 (4.5's addresses) made it, over tests/reference/snapdigest.py. No bpy."""
import numpy as np

from . import snapdigest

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
    4.5 writes a datablock under another address each time, and the mesh's list of materials is raw data
    that holds them: each is read as that datablock's number.
    Bytes that aren't read as blocks: a digest of every byte."""
    import hashlib
    h = hashlib.blake2b(digest_size=16)
    blocks = blend_blocks(raw)
    if not blocks:
        h.update(raw)
        return h.digest()
    own, keep, ids = False, [], {}
    for b in blocks:
        if b[1] != b"DATA":
            own = b[1] in _OWN_IDS
            ids[int.from_bytes(raw[b[0] + 8:b[0] + 16], "little")] = len(ids) + 1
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
    ids.pop(0, None)
    addr = u8[(pos + 8)[:, None] + np.arange(8)].view(np.uint64).ravel()
    words = lambda b: np.frombuffer(raw, np.uint64, (b[2] - hs) // 8, b[0] + hs)
    held = np.concatenate([words(b) for b in keep if b[1] in _OWN_IDS])
    for i in np.flatnonzero(np.isin(addr, held) & ~struct):             # raw data the mesh itself points to
        w = words(keep[i])
        for k in np.flatnonzero(np.isin(w, np.array(list(ids), np.uint64))):
            at = keep[i][0] + hs + 8 * int(k)
            out[at:at + 8] = np.frombuffer(ids[int(w[k])].to_bytes(8, "little"), np.uint8)
    out[(pos + 8)[:, None] + np.arange(8)] = 0                          # the blocks' addresses
    structs = [keep[i] for i in np.flatnonzero(struct)]
    for p, _c, n in structs:
        out[p + hs:p + n] = 0                                           # read below, pointers by block number
    cut = np.flatnonzero(pos[1:] != end[:-1]) + 1                       # the own blocks' runs in the file
    for a, z in zip(pos[np.r_[0, cut]], end[np.r_[cut - 1, len(keep) - 1]]):
        h.update(out[a:z])
    h.update(snapdigest._digest(raw, structs, snapdigest._dna_of(raw, blocks)[2]))
    return h.digest()
