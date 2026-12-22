"""Plane-block lab (R098, #17), step 2: zstd-3 size of each step's record (header, index, tags, planes) as written today, with the planes
byte-major (every component's low byte, then the next byte), and byte-major with zstd block ends (ZSTD_e_flush) between plane groups.
    <python with zstandard> bench/lab/plane_blocks.py DUMP"""
import sys, pickle, struct
import numpy as np, zstandard as Z
blobs = pickle.load(open(sys.argv[1], "rb"))
c3 = Z.ZstdCompressor(level=3)
t = dict(today=0, lo_sep=0, BM=0, BM_f1=0, BM_f2=0, BM_f3=0, BM_f12=0, moved=0)
def fl(parts):
    o = c3.compressobj(); r = b"".join(o.compress(x) + o.flush(Z.COMPRESSOBJ_FLUSH_BLOCK) for x in parts[:-1]) + o.compress(parts[-1]) + o.flush(); return len(r)
for b in blobs:
    p = b.find(b"HE")
    while True:
        flags, isz, w, code = b[p+2:p+6]; klen, k, il = struct.unpack_from("<HII", b, p + 6)
        if isz in (1, 2, 4, 8) and 1 <= w <= 16 and klen < 200 and p + 16 + klen + il + w + k*isz*w <= len(b): break
        p = b.find(b"HE", p + 1)
    s = p + 16 + klen + il + w; vt = b[s:s + k*isz*w]; pre = b[p:s]
    pl = np.frombuffer(vt, np.uint8).reshape(w, isz, k)
    t["today"] += len(c3.compress(pre + vt)); t["moved"] += k
    lo = pl[:, 0].tobytes(); hi = pl[:, 1:].tobytes()
    t["lo_sep"] += len(c3.compress(lo)) + len(c3.compress(pre + hi))
    by = [pl[:, j].tobytes() for j in range(isz)]
    t["BM"] += len(c3.compress(pre + b"".join(by)))
    t["BM_f1"] += fl([pre + by[0], b"".join(by[1:])])
    t["BM_f2"] += fl([pre, by[0], b"".join(by[1:])])
    t["BM_f3"] += fl([pre + by[0], by[1], b"".join(by[2:])])
    t["BM_f12"] += fl([pre, by[0], by[1], b"".join(by[2:])])
m = t.pop("moved"); print(" ".join(f"{k}={v/m:.3f}" for k, v in t.items()))
