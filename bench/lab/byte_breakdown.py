"""Byte breakdown lab (#17): where a QUICK stroke step's bytes go, and what lossless changes to its index, its values or
its codec would save. Replays #16's strokes as plane_blocks_dump.py does, through core.step.record_step at effort NORMAL (the add-on's stroke steps: zstd 3, values differenced 0-3 times along the record).
    PYTHONPATH=<native dir> python bench/lab/byte_breakdown.py NV        (needs numpy, zstandard; HS_STROKE_DATA)
Every size is zstd-compressed bytes per moved vertex over all the steps, unless it says raw. "meta" is the step's own
header and metadata, the actual blob size minus zstd-3 of its record; a variant swaps one part of the record and
compresses the record whole again (zstd 3, as the engine). "floor": see below. ms: median Python (numpy) time per step of the variant's
transform and compression: an upper bound of what the engine would spend, next to record_step's own write time."""
import sys, os, time, struct, importlib.util
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import numpy as np, zstandard as Z
from hindsight.core import step as S, types as T

nv = int(sys.argv[1])
here = os.path.dirname(os.path.abspath(__file__))
a = np.load(os.path.join(os.environ.get("HS_STROKE_DATA") or os.path.join(__import__("tempfile").gettempdir(), "hs_stroke_data"),
                         f"stroke_data_{nv}", "strokes.npz"))
rows = int(np.sqrt(nv / 2)); cols = nv // rows
th = np.repeat(np.linspace(0.05, np.pi - 0.05, rows), cols); ph = np.tile(np.linspace(0, 2 * np.pi, cols, endpoint=False), rows)
co = np.stack([np.sin(th) * np.cos(ph), np.sin(th) * np.sin(ph), np.cos(th)], 1).astype(np.float32)
mask = np.zeros(len(co), np.float32)
spec = importlib.util.spec_from_file_location("sd", os.path.join(here, "..", "stroke_synth.py")); SD = importlib.util.module_from_spec(spec); spec.loader.exec_module(SD)
C = {l: Z.ZstdCompressor(level=l) for l in (1, 3, 9, 19)}
c3 = C[3]


def zz(v):            # zigzag of wrapping u32 differences
    s = v.view(np.int32); return ((s << 1) ^ (s >> 31)).view(np.uint32)


def planes(V):        # (k, w) u32 -> component-major byte planes, low byte first, as the record writes them
    return np.ascontiguousarray(np.ascontiguousarray(V.T).view(np.uint8).reshape(V.shape[1], V.shape[0], 4).transpose(0, 2, 1)).tobytes()


def varint(g):
    g = g.astype(np.uint64); nb = 1 + sum((g >= (1 << (7 * j))).astype(np.int64) for j in range(1, 5))
    st = np.cumsum(nb) - nb; out = np.zeros(int(nb.sum()), np.uint8)
    for j in range(5):
        s = nb > j
        out[st[s] + j] = ((g[s] >> np.uint64(7 * j)) & np.uint64(127)).astype(np.uint8) | np.where(nb[s] > j + 1, 128, 0).astype(np.uint8)
    return out.tobytes()


def idx_variants(ix):
    g = np.diff(ix) - 1
    br = np.flatnonzero(g > 0); st = np.r_[0, br + 1]; en = np.r_[br, len(ix) - 1]
    rl = en - st; rg = g[br] - 0 if len(br) else np.zeros(0, np.int64)
    span = int(ix[-1] - ix[0] + 1); bm = np.zeros(span, np.uint8); bm[ix - ix[0]] = 1
    v = dict(gaps_varint=varint(g), runs_varint=varint(rg) + varint(rl), bitmap=np.packbits(bm, bitorder="little").tobytes())
    v["best_of_3"] = min(v.values(), key=lambda b: len(c3.compress(b)))
    return v


def parse(b):
    p = b.find(b"HE")
    while True:
        flags, isz, w, code = b[p+2:p+6]; klen, k, il = struct.unpack_from("<HII", b, p + 6)
        if isz in (1, 2, 4, 8) and 1 <= w <= 16 and klen < 200 and p + 16 + klen + il + w + k*isz*w <= len(b): break
        p = b.find(b"HE", p + 1)
    s = p + 16 + klen
    return p, b[p:s], b[s:s + il], b[s + il:s + il + w], b[s + il + w:s + il + w + k*isz*w], k, w


tot = {}; ms = {}; moved = 0; nsteps = 0; wr = []; recs = []; typ = []
prev = {"position": np.zeros(len(co) * 3, np.uint32), "mask": np.zeros(len(co), np.uint32)}
def add(key, n, t=None):
    tot[key] = tot.get(key, 0) + n
    if t is not None: ms.setdefault(key, []).append(t)

for i in range(len(a["brush"])):
    kind, idx, val = SD.stroke(a, i)
    if kind == "mask":
        old = mask.copy(); mask[idx] = val; new = mask; ch = [(T.make_key(".sculpt_mask", "POINT", "FLOAT"), old, mask, True, True)]; pk = "mask"
    else:
        old = co.copy(); co[idx] = val; new = co; ch = [(T.make_key("position", "POINT", "FLOAT_VECTOR"), old.reshape(-1), co.reshape(-1), True, True)]; pk = "position"
    t0 = time.perf_counter(); blob = S.record_step("DELTA", i, 0.0, kind, "SCULPT", "Obj", ch, codec="auto", effort=S.NORMAL); wr.append((time.perf_counter() - t0) * 1e3)
    if blob is None: continue
    raw = S.record_step("DELTA", i, 0.0, kind, "SCULPT", "Obj", ch, codec="none", effort=S.NORMAL)
    qk = S.record_step("DELTA", i, 0.0, kind, "SCULPT", "Obj", ch, codec="none", effort=S.QUICK)
    p, hk, ib, tg, vb, k, w = parse(raw); _, _, _, tgQ, vbQ, _, _ = parse(qk)
    ob = old.reshape(len(old), -1).view(np.uint32); nb = new.reshape(len(new), -1).view(np.uint32)
    ix = np.flatnonzero((ob != nb).any(1)); assert len(ix) == k
    A = (nb[ix] - ob[ix]); X = ob[ix] ^ nb[ix]
    assert planes(A) == vbQ, "ADD planes differ from the QUICK record"
    rec = hk + ib + tg + vb; rc = len(c3.compress(rec)); meta = len(blob) - rc
    nsteps += 1; moved += k; recs.append(rec)
    typ.append((k, kind, i, len(blob), p + len(raw) - (p + len(rec)), meta, [(nm, len(x), len(c3.compress(x))) for nm, x in (("rec hdr+key", hk), ("index", ib), ("tags", tg), ("values", vb))], rc))
    add("actual", len(blob)); add("meta", meta); add("meta raw", p + len(raw) - (p + len(rec)))
    for nm, part in (("rec hdr+key", hk), ("index", ib), ("tags", tg), ("values", vb)):
        add(nm + " raw", len(part)); add(nm + " alone", len(c3.compress(part)))
    def var(name, ibx=ib, vbx=vb, tgx=tg, lvl=3, t=None):
        t0 = time.perf_counter(); n = len(C[lvl].compress(hk + ibx + tgx + vbx)); add(name, meta + n, (t or 0) + (time.perf_counter() - t0) * 1e3)
    var("v0 today (zstd3, re-run)")
    for lvl in (1, 9, 19): var(f"z zstd level {lvl}", lvl=lvl)
    t0 = time.perf_counter(); iv = idx_variants(ix); ti = (time.perf_counter() - t0) * 1e3
    for nm, b in iv.items(): var("i " + nm, ibx=b, t=ti)
    # values: each lossless, each decodable in index order from the previous step's state or the values already decoded
    def tv(f):
        t0 = time.perf_counter(); r = f(); return r, (time.perf_counter() - t0) * 1e3
    (vz, t1) = tv(lambda: planes(zz(A))); var("v zigzag ADD", vbx=vz, t=t1)
    (vx, t1) = tv(lambda: planes(X)); var("v XOR of float bits", vbx=vx, t=t1)
    var("v no prediction (QUICK): ADD of float bits", vbx=vbQ, tgx=tgQ)
    def lor():
        D = np.zeros((len(nb), w), np.uint32); D[ix] = A
        Dp = np.vstack([np.zeros((cols + 1, w), np.uint32), D])
        P = Dp[cols + 1 + ix - 1] + Dp[cols + 1 + ix - cols] - Dp[cols + 1 + ix - cols - 1]
        return planes(zz(A - P))
    (vl, t1) = tv(lor); var("v 2D neighbours (left+up-upleft on the grid)", vbx=vl, t=t1)
    (vw, t1) = tv(lambda: planes(zz(A - np.r_[np.zeros((1, w), np.uint32), A[:-1]]))); var("v order 1 along record (left neighbour)", vbx=vw, t=t1)
    pv = prev[pk].reshape(len(nb), w)
    (vp, t1) = tv(lambda: planes(zz(A - pv[ix]))); var("v previous stroke's delta at the vertex", vbx=vp, t=t1)
    pv[:] = 0; pv[ix] = A
    def best(name, cands):
        t0 = time.perf_counter(); n = min(len(c3.compress(hk + ib + tg + x)) for x in cands); add(name, meta + n, (time.perf_counter() - t0) * 1e3)
    best("v per-step best of today / 2D / left", (vb, vl, vw))
    # information in each predictor's residuals: entropy of the bit-length class + the bits under the leading one,
    # the size an ideal adaptive Golomb-like coder would reach (no codec reaches it; a floor for the predictor)
    RN = np.frombuffer(vb, np.uint8).reshape(w, 4, k).transpose(0, 2, 1).copy().view(np.uint32).reshape(w, k).T
    for nm, Rz in (("today (NORMAL)", RN), ("2D", zz(A - (lambda D: D[cols + 1 + ix - 1] + D[cols + 1 + ix - cols] - D[cols + 1 + ix - cols - 1])(np.vstack([np.zeros((cols + 1, w), np.uint32), (lambda D: (D.__setitem__(ix, A), D)[1])(np.zeros((len(nb), w), np.uint32))]))))):
        bl = np.zeros(Rz.shape, np.int64); nz = Rz > 0; bl[nz] = np.floor(np.log2(Rz[nz].astype(np.float64))).astype(np.int64) + 1
        for c in range(w):
            cnt = np.bincount(bl[:, c], minlength=33); pr = cnt[cnt > 0] / k
            add(f"floor {nm} residual bits", (-(cnt[cnt > 0] * np.log2(pr)).sum() + np.maximum(bl[:, c] - 1, 0).sum()) / 8)
    var("combo best-index + zstd 19", ibx=iv["best_of_3"], lvl=19)

# dictionary: trained on the first half of the records, measured on the second half against zstd 3 without one
h = nsteps // 2; dres = {}
for ds in (16384, 65536):
    d = Z.train_dictionary(ds, recs[:h]); cd = Z.ZstdCompressor(level=3, dict_data=d)
    t0 = time.perf_counter(); dres[ds] = sum(len(cd.compress(r)) for r in recs[h:]); dres[f"t{ds}"] = (time.perf_counter() - t0) * 1e3 / (nsteps - h)
base2 = sum(len(c3.compress(r)) for r in recs[h:])
print(f"## {nv} vertices: {nsteps} steps, {moved} moved vertices, record_step NORMAL write median {np.median(wr):.3f} ms")
print(f"{'part / variant':52s} {'B/v':>7s} {'vs today':>9s} {'ms':>7s}")
base = tot["v0 today (zstd3, re-run)"]
for key, v in tot.items():
    rel = "" if (" raw" in key or " alone" in key or key == "meta" or "floor" in key) else f"{(v - base) / base * 100:+.1f}%"
    print(f"{key:52s} {v / moved:7.3f} {rel:>9s} {np.median(ms[key]) if key in ms else float('nan'):7.3f}")
for ds in (16384, 65536):
    print(f"dict {ds // 1024}k (2nd half, records only)              {dres[ds] / base2 * 100 - 100:+.1f}% of record bytes   {dres[f't{ds}']:.3f} ms")
typ.sort(key=lambda r: r[0]); k, kind, i, act, mr, mc, parts, rc = typ[len(typ) // 2]
print(f"typical (median k) step: #{i} {kind}, k={k}, blob {act} B ({act / k:.3f} B/v); meta raw {mr} -> {mc}; record joint {rc}; " + "; ".join(f"{n} raw {r} -> alone {c}" for n, r, c in parts))
