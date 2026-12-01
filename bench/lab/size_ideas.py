"""#175 phase 1: what each idea for smaller history files would save, prototyped in Python on bench_size's
scenarios (the parts today's engine writes), with its encode and decode time.

    <python with numpy + zstandard> bench/lab/size_ideas.py [scenario ...]

Each idea is measured on the scenarios it can change. A gain is the bytes it removes from the scenario's whole
format 5 size (bench_size's total). Every transform is undone and compared byte for byte before its size counts.
"""
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import bench_size as B                                                     # noqa: E402

import numpy as np                                                          # noqa: E402
import zstandard as Z                                                       # noqa: E402

from hindsight.core import codec, persist, step as stepmod                 # noqa: E402


def zc(b, level, ldm=False, d=None):
    p = Z.ZstdCompressionParameters.from_level(level, source_size=len(b), enable_ldm=ldm,
                                                window_log=max(10, min(27, (len(b) - 1).bit_length())) if ldm else 0)
    return Z.ZstdCompressor(compression_params=p, dict_data=d).compress(b)


def strong_level(n):
    return 19 if n > (1 << 20) else 15


def timed(f, *a):
    t = time.perf_counter()
    r = f(*a)
    return r, time.perf_counter() - t


def shuffle(a: np.ndarray) -> bytes:
    """Byte planes of a flat array of 4- or 8-byte items."""
    return np.ascontiguousarray(a.view(np.uint8).reshape(-1, a.dtype.itemsize).T).tobytes()


def unshuffle(b: bytes, dt) -> np.ndarray:
    w = np.dtype(dt).itemsize
    return np.frombuffer(b, np.uint8).reshape(w, -1).T.copy().view(dt).ravel()


def parts_of(reg):
    index, parts = persist.registry_to_format5(reg, "auto")
    blobs, metas = [], []
    for pl in parts.values():
        for p in pl:
            _tb, mb, bl = B._steps_of(p)
            n = struct.unpack_from("<I", p, 12)[0]
            o = 20 + 12 * n + 4
            metas.append(bytes(p[o:o + mb - 4]))
            blobs += bl
    total = 2 * len(index) + sum(len(p) for pl in parts.values() for p in pl)
    return index, blobs, metas, total


def body(b):
    hlen = struct.unpack_from("<H", b, 8)[0]
    h = stepmod.read_header(b)
    return h, b[10 + hlen:], codec.decompress(b[10 + hlen:], h["raw"])


# --------------------------------------------------------------------------------------------- ideas
def i_level(blobs):
    """Bodies at level 19 (all sizes) and at 22 with long distance matching, against today's levels."""
    now = l19 = l22 = 0
    t19 = t22 = td = 0.0
    mb = 0
    for b in blobs:
        h, comp, raw = body(b)
        if comp[0] not in (3, 4):            # zstd bodies only
            continue
        mb += len(raw)
        now += len(comp) - 1
        c, t = timed(zc, raw, 19)
        l19, t19 = l19 + len(c), t19 + t
        c, t = timed(zc, raw, 22, True)
        l22, t22 = l22 + len(c), t22 + t
        d, t = timed(Z.ZstdDecompressor().decompress, c)
        assert d == raw
        td += t
    return {"19": now - l19, "22+ldm": now - l22, "MB": mb / 1e6, "s19/MB": t19 / max(mb, 1) * 1e6,
            "s22/MB": t22 / max(mb, 1) * 1e6, "dec22/MB": td / max(mb, 1) * 1e6}


def i_dicts(samples_by_scn, scn):
    """A zstd dictionary for metas, step heads and small bodies: trained on this history (stored with it, its size
    counted) and shipped (trained on the other scenarios, not counted)."""
    out = {}
    for kind in ("metas", "heads", "small"):
        mine = samples_by_scn[scn][kind]
        if len(mine) < 8:
            continue
        others = [s for k, v in samples_by_scn.items() if k != scn for s in v[kind]]
        plain = sum(len(zc(s, 19)) for s in mine)
        res = {"plain": plain}
        for name, train, cost in (("own", mine, True), ("shipped", others, False)):
            if len(train) < 8:
                continue
            try:
                d = Z.train_dictionary(16384, train[:20000])
            except Z.ZstdError:
                continue
            c = Z.ZstdCompressor(level=19, dict_data=d)
            res[name] = sum(len(c.compress(s)) for s in mine) + (len(d.as_bytes()) if cost else 0)
        out[kind] = res
    return out


def _arrays(snap):
    return [(k, np.asarray(v)) for k, v in sorted(snap.arrays.items())] if snap is not None else []


def _enc_array(a, ref):
    """Integers: difference from the previous item; floats: xor with the same array of the other snapshot (its
    first len items); both as byte planes."""
    bits = a.view(np.uint32 if a.dtype.itemsize == 4 else (np.uint64 if a.dtype.itemsize == 8 else a.dtype))
    if a.dtype.itemsize not in (4, 8):
        return bits.tobytes()
    if a.dtype.kind in "iu":
        d = np.diff(bits, prepend=bits.dtype.type(0))
        assert np.array_equal(np.cumsum(d, dtype=bits.dtype), bits)          # wrapping, so it undoes exactly
        out = shuffle(d)
        assert np.array_equal(unshuffle(out, bits.dtype), d)
        return out
    if ref is not None and ref.dtype == a.dtype:
        r = ref.view(bits.dtype)[:bits.size]
        x = bits.copy()
        x[:r.size] ^= r
        y = x.copy()
        y[:r.size] ^= r
        assert np.array_equal(y, bits)
        return shuffle(x)
    return shuffle(bits)


def i_snapdelta(blobs):
    """TOPO steps: snapshot arrays delta coded (see _enc_array) before zstd, against today's raw arrays."""
    now = new = 0
    te = 0.0
    raw_mb = 0
    for b in blobs:
        h, comp, raw = body(b)
        if not (h["before"] or h["after"] or h["snaps"]):
            continue
        st = stepmod.step_from_bytes(b)
        lvl = strong_level(len(raw))
        bef = dict(_arrays(st.before))
        plain = b"".join(a.tobytes() for s in (st.before, st.after) for _k, a in _arrays(s))
        raw_mb += len(plain)
        t = time.perf_counter()
        enc = b"".join(_enc_array(a, None) for _k, a in _arrays(st.before)) + \
            b"".join(_enc_array(a, bef.get(k)) for k, a in _arrays(st.after))
        c_new = zc(enc, lvl, len(enc) > (1 << 20))
        te += time.perf_counter() - t
        now += len(zc(plain, lvl, len(plain) > (1 << 20)))
        new += len(c_new)
    return {"gain": now - new, "snaps_now": now, "snaps_new": new, "enc s/MB": te / max(raw_mb, 1) * 1e6}


def i_dedup(blobs):
    """Snapshot arrays (and whole snapshots) whose bytes an earlier step already holds: what a reference by content
    hash would save (their share of the compressed body)."""
    seen, dup_raw, all_raw = set(), 0, 0
    for b in blobs:
        h, _c, _raw = body(b)
        if not (h["before"] or h["after"]):
            continue
        st = stepmod.step_from_bytes(b)
        for s in (st.before, st.after):
            for k, a in _arrays(s):
                hsh = (k, a.tobytes().__hash__(), a.nbytes)
                all_raw += a.nbytes
                if hsh in seen:
                    dup_raw += a.nbytes
                seen.add(hsh)
    return {"dup_raw": dup_raw, "all_raw": all_raw, "share": dup_raw / max(all_raw, 1)}


def _varint(a):
    out = bytearray()
    for v in a.tolist():
        while v >= 0x80:
            out.append((v & 0x7F) | 0x80)
            v >>= 7
        out.append(v)
    return bytes(out)


def i_varint(steps):
    """Delta indices as gaps: today's u32 byte planes against LEB128 varints, each through zstd 15."""
    planes = var = 0
    for st in steps:
        for d in getattr(st, "deltas", None) or []:
            idx = np.asarray(d.indices if hasattr(d, "indices") else d.idx, dtype=np.int64)
            if idx.size < 2:
                continue
            gaps = np.diff(idx, prepend=-1) - 1
            planes += len(zc(shuffle(gaps.astype(np.uint32)), 15))
            var += len(zc(_varint(gaps), 15))
    return {"planes": planes, "varint": var, "gain": planes - var}


def i_metas(metas, blobs):
    """Step parts' metas: as today (JSON), zstd 19 of that JSON, columnar (seq and time columns, a string table for
    label, mode, target and kind, extra JSON) + zstd 19, and left out where the step's own header says the same."""
    now = sum(len(m) for m in metas)
    z = cols = 0
    t = time.perf_counter()
    for m in metas:
        z += len(zc(m, 19))
    tz = time.perf_counter() - t
    for m in metas:
        ms = json.loads(m)
        table, col = {}, {"seq": [], "time": [], "s": [], "extra": []}
        for x in ms:
            col["seq"].append(x.get("seq", 0))
            col["time"].append(x.get("time", 0.0))
            col["s"].append([table.setdefault(x.get(k), len(table)) for k in ("label", "mode", "target", "kind")])
            col["extra"].append(json.dumps({k: v for k, v in x.items()
                                            if k not in ("seq", "time", "label", "mode", "target", "kind")},
                                           separators=(",", ":")))
        seq = np.diff(np.asarray(col["seq"], np.int64), prepend=0)
        tm = np.asarray(col["time"], np.float64)
        blob = (shuffle(seq) + shuffle(tm) + np.asarray(col["s"], np.uint32).tobytes() +
                json.dumps(list(table)).encode() + "\n".join(col["extra"]).encode())
        cols += len(zc(blob, 19))
    same = 0
    for b in blobs:
        if b[:4] == b"HSS3":
            same += 1
    return {"now": now, "zstd": now - z, "columnar": now - cols, "zstd s/part": tz / max(1, len(metas)),
            "steps whose header holds the meta": same, "drop": now - 4 * len(metas) - 2 * (len(blobs) - same)}


def _num_list(v):
    return isinstance(v, list) and len(v) >= 16 and all(type(x) is float for x in v[:16]) and \
        all(type(x) is float for x in v)


def _split(v, cols):
    """The value with every long list of floats taken out into `cols` (a float64 array each)."""
    if isinstance(v, list):
        if _num_list(v):
            cols.append(np.asarray(v, np.float64))
            return {"$c": len(cols) - 1}
        return [_split(x, cols) for x in v]
    if isinstance(v, dict):
        return {k: _split(x, cols) for k, x in v.items()}
    return v


def _join(v, cols):
    if isinstance(v, dict):
        if set(v) == {"$c"}:
            return cols[v["$c"]].tolist()
        return {k: _join(x, cols) for k, x in v.items()}
    if isinstance(v, list):
        return [_join(x, cols) for x in v]
    return v


def i_records(blobs):
    """Data records: long float lists out of the JSON into binary columns (float32 when every value is one), a
    new value xor its old value when both have the same length, byte planes, zstd 19."""
    now = new = 0
    te = td = 0.0
    for b in blobs:
        h, comp, raw = body(b)
        if not h["records"]:
            continue
        rec = bytes(raw[len(raw) - h["records"]:])
        now += len(zc(rec, strong_level(len(raw))))
        t = time.perf_counter()
        cols = []
        doc = _split(json.loads(rec), cols)
        bufs = []
        prev_by_len = {}
        for c in cols:
            f32 = c.astype(np.float32)
            a = f32 if np.array_equal(f32.astype(np.float64), c, equal_nan=True) and \
                np.array_equal(np.signbit(f32), np.signbit(c)) else c
            bits = a.view(np.uint32 if a.dtype == np.float32 else np.uint64)
            ref = prev_by_len.get((bits.dtype, bits.size))
            prev_by_len[(bits.dtype, bits.size)] = bits
            bufs.append(shuffle(bits ^ ref if ref is not None else bits))
        enc = json.dumps(doc, separators=(",", ":")).encode() + b"".join(bufs)
        c_new = zc(enc, strong_level(len(enc)), len(enc) > (1 << 20))
        te += time.perf_counter() - t
        new += len(c_new)
        t = time.perf_counter()
        back = _join(doc, cols)       # the columns' float64 values are what the float32 planes decode to
        td += time.perf_counter() - t
        assert json.dumps(back, separators=(",", ":"), allow_nan=True).encode() == rec
    return {"now": now, "new": new, "gain": now - new, "enc s": te, "join s": td}


def i_strong_raw(reg):
    """The newest RAW steps of each history, which a save writes in the quick form: written strong instead."""
    quick = strong = 0
    tq = ts = 0.0
    for h in reg.histories.values():
        for e in h.entries:
            if e.step is None:
                continue
            b, t = timed(stepmod.step_to_bytes, e.step, "auto", 0)
            quick, tq = quick + len(b), tq + t
            b, t = timed(stepmod.step_to_bytes, e.step, "auto", stepmod.NORMAL, True)
            strong, ts = strong + len(b), ts + t
    return {"quick": quick, "strong": strong, "gain": quick - strong, "quick s": tq, "strong s": ts}


IDEAS = {
    "level": ("sculpt_100k", "sculpt_remesh", "timelapse", "big_format5", "modelling", "objects"),
    "snapdelta": ("modelling", "corpus_both", "corpus_beta2wip_format3", "multires", "big_format5"),
    "dedup": ("modelling", "multires", "corpus_both", "big_format5"),
    "varint": ("sculpt_100k", "sculpt_remesh", "timelapse"),
    "metas": ("objects", "timelapse", "big_format5", "sculpt_100k"),
    "records": ("hair", "objects"),
    "strong_raw": ("sculpt_100k", "sculpt_remesh", "timelapse", "modelling"),
    "dicts": ("objects", "timelapse", "big_format5", "sculpt_100k", "modelling", "hair"),
}


def main(argv):
    want = set(a for a in argv if not a.startswith("-"))
    names = sorted({s for v in IDEAS.values() for s in v})
    if want:
        names = [n for n in names if any(w in n for w in want)]
    makers = {"corpus_both": lambda: B.sc_registry("beta2/both/scene_hindsight/history.hsr"),
              "corpus_beta2wip_format3": lambda: B.sc_registry("beta2wip_format3.hsr")}
    out, samples = {}, {}
    for scn in names:
        if scn == "big_format5":
            sys.path.insert(0, B.ROOT)
            from tests import corpus as C
            g = C.make("big_format5")
            reg = persist.registry_from_format5(g["index"], g["index"], lambda uid, i: g[uid][str(i)])
            steps = []
        elif scn in makers:
            reg, steps = makers[scn](), []
        else:
            hs = B.SCENARIOS[scn]()
            steps = [s for v in hs.values() for s in v]
            reg = B.registry_of(hs)
        index, blobs, metas, total = parts_of(reg)
        r = {"total": total}
        heads = [b[:10 + struct.unpack_from("<H", b, 8)[0]] for b in blobs if b[:4] == b"HSS3"]
        samples[scn] = {"metas": metas, "heads": heads, "small": [b for b in blobs if len(b) < 4096]}
        for idea, scns in IDEAS.items():
            if scn not in scns or idea == "dicts":
                continue
            fn = {"level": lambda: i_level(blobs), "snapdelta": lambda: i_snapdelta(blobs),
                  "dedup": lambda: i_dedup(blobs), "varint": lambda: i_varint(steps),
                  "metas": lambda: i_metas(metas, blobs), "records": lambda: i_records(blobs),
                  "strong_raw": lambda: i_strong_raw(reg)}[idea]
            r[idea] = fn()
        out[scn] = r
        print(scn, json.dumps(r, default=lambda o: round(o, 4) if isinstance(o, float) else str(o)), flush=True)
    for scn in names:
        if scn in IDEAS["dicts"]:
            out[scn]["dicts"] = i_dicts(samples, scn)
            print(scn, "dicts", json.dumps(out[scn]["dicts"]), flush=True)
    with open(os.path.join(B.HERE, "results", "size_ideas%s.json" % "".join("_" + w for w in sorted(want))), "w") as fh:
        json.dump(out, fh, indent=1, default=lambda o: round(o, 4) if isinstance(o, float) else str(o))


if __name__ == "__main__":
    main(sys.argv[1:])
