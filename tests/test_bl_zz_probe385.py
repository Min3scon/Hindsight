"""Probe for #385 (not for merging): which field of a collection's snapshot differs after save + open."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import re, tempfile

import bpy
import numpy as np
from tests import t1_gate_lib as L
from tests import test_bl_scene_links as S
from tests import test_bl_never_lost as N
from hindsight.bl import prefs, idmap, multires
from hindsight.bl.adapters import loose, snapdigest as SD

D = bpy.data


class _Rec:
    def __init__(self):
        self.parts = []

    def update(self, b):
        self.parts.append(bytes(b))

    def digest(self):
        return b""


class _Hash:
    last = None

    @classmethod
    def blake2b(cls, *a, **k):
        if a:
            import hashlib
            return hashlib.blake2b(*a, **k)
        cls.last = _Rec()
        return cls.last


def layout(raw, blocks):
    hs = SD._heads(raw)[0]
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
    by_k, by_t = {}, {}
    for k in range(int.from_bytes(d[i - 4:i], "little")):
        t = int.from_bytes(d[i:i + 2], "little")
        m = int.from_bytes(d[i + 2:i + 4], "little")
        by_k[k] = by_t[t] = (t, np.frombuffer(d, np.uint16, 2 * m, i + 4).reshape(-1, 2).tolist())
        i += 4 + 4 * m

    def field(t, off):
        at = 0
        for ft, fn in by_t[t][1]:
            nm = names[fn]
            dims = 1
            for x in re.findall(rb"\[(\d+)\]", nm):
                dims *= int(x)
            size = 8 * dims if nm[:1] == b"*" or nm[:2] == b"(*" else tlen[ft] * dims
            if at <= off < at + size:
                sub = ""
                if ft in by_t and nm[:1] != b"*":
                    sub = "." + field(ft, (off - at) % tlen[ft])
                return nm.decode() + sub
            at += size
        return "?"
    return by_k, types, tlen, field


def parts(raw):
    blocks = multires.blend_blocks(raw)
    _dna, did, info = SD._dna_of(raw, blocks)
    keep = SD.hashlib
    SD.hashlib = _Hash
    try:
        SD._digest(raw, blocks, info)
    finally:
        SD.hashlib = keep
    p = _Hash.last.parts
    return list(zip(p[0::2], p[1::2])), layout(raw, blocks), SD._heads(raw)


def test_probe():
    out = []
    S.setup()
    L.track_all()
    L.tick_like("baseline")
    s0 = L.max_seq()
    N.make_all()
    L.tick_like("op 1")
    S.move_y()
    L.tick_like("op 2")
    L.goto_after(s0)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_pr_"), "f.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    before = {}
    for c in loose._ids("collections"):
        before[idmap.uid_of(c)] = (c.name, [o.name for o in c.all_objects], multires.snapshot_bytes(c))
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    now = {idmap.uid_of(c): c for c in loose._ids("collections")}
    out.append(f"collections before {[(v[0], v[1]) for v in before.values()]} now {[(c.name, [o.name for o in c.all_objects]) for c in now.values()]}")
    for u, (name, obs, raw_a) in before.items():
        c = now.get(u)
        if c is None:
            out.append(f"{name}: not found after open")
            continue
        pa, (by_k, types, tlen, field), (hs, so) = parts(raw_a)
        pb = parts(multires.snapshot_bytes(c))[0]
        kind = lambda head: (head[:4], int.from_bytes(head[4:8] if so == 4 else head[8:12], "little", signed=True))
        tn = lambda k: types[by_k[k][0]].decode() if k in by_k else str(k)
        out.append(f"{name}: blocks {len(pa)} -> {len(pb)}")
        if [kind(h) for h, _ in pa] != [kind(h) for h, _ in pb]:
            out.append("  A " + " ".join(tn(kind(h)[1]) for h, _ in pa)[:1500])
            out.append("  B " + " ".join(tn(kind(h)[1]) for h, _ in pb)[:1500])
        for (ha, ba), (hb, bb) in zip(pa, pb):
            if ba == bb and ha == hb:
                continue
            code, k = kind(ha)
            if len(ba) != len(bb) or k not in by_k:
                out.append(f"  {code} {tn(k)}: {len(ba)} -> {len(bb)} bytes, head same {ha == hb}")
                continue
            t = by_k[k][0]
            size = tlen[t] or 1
            seen = {}
            for i in np.flatnonzero(np.frombuffer(ba, np.uint8) != np.frombuffer(bb, np.uint8)).tolist():
                f = field(t, i % size)
                seen.setdefault(f, (i, ba[i - i % 4:i - i % 4 + 4].hex(), bb[i - i % 4:i - i % 4 + 4].hex()))
            out.append(f"  {code} {tn(k)}: " + str(seen)[:1200])
    assert False, "PROBE\n" + "\n".join(out)


if __name__ == "__main__":
    import tests.harness as H
    for _n, _f in list(globals().items()):
        if _n.startswith("test_"):
            H.run(_f)
    H.finish()
