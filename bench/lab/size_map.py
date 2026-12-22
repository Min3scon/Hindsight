"""Size map (lab only): where the bytes of a history of small steps go, and what other layouts would save.
    python bench/lab/size_map.py CAPTURE.pkl OUT.txt N [N ...]      (HS_ROOT = the checkout whose core and engine are used)
CAPTURE.pkl comes from tests/test_bl_size_map_lab.py: real steps recorded in Blender. Histories longer than the capture
continue the real move/rotate/scale/property steps: the same step, old = the value that object last had, new = old + a
random float32 change, made-up gaps (0.5 s + random, mean 5.5 s); written by the product's own step writer."""
import sys, os, json, pickle, time, struct, random, re, collections
sys.path.insert(0, os.environ.get("HS_ROOT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import numpy as np, zstandard as Z
from hindsight.core import step as S, persist as P
from hindsight.core.types import Entry, DataChange
from hindsight.core.registry import Registry
from hindsight.core.history import History

SMALL = ("move", "rotate", "scale", "prop")
NUM = re.compile(r'-?\d+\.\d+(?:e[+-]?\d+)?|-?\d+e[+-]?\d+')
J = lambda o: json.dumps(o, separators=(",", ":"), default=P._json_default).encode()


def c(b, lv=19): return Z.ZstdCompressor(level=lv, write_content_size=True).compress(b)


def varint(x):
    x = (x << 1) ^ (x >> 63); out = bytearray()
    while x > 127: out.append(x & 127 | 128); x >>= 7
    out.append(x); return bytes(out)


def unvar(b, p):
    s = x = 0
    while True:
        v = b[p]; p += 1; x |= (v & 127) << s; s += 7
        if v < 128: return (x >> 1) ^ -(x & 1), p


def bits(t): return struct.unpack("<q", struct.pack("<d", t))[0]


def row(blob, meta):
    """A step as (text with every number taken out, its numbers, seq, time): enough to rebuild its bytes' content."""
    st = S.step_from_bytes(blob)
    if st.kind != "DATA": return None
    m = {k: v for k, v in meta.items() if k not in ("seq", "time", "t")}
    txt = J([st.label, st.mode, st.target, st.extra or {}, m]).decode() + "\n" + S.records_to_bytes(st.records).decode()
    return txt, int(st.seq), float(st.time or 0.0)


def columns(rows, lv=19, elide=True):
    """One block: numbers out of the text, texts once per block, seq and time as differences, an old value that equals
    the last new value at the same place as one flag, the rest as float32 (float64 where that isn't exact) byte planes."""
    texts, ids, seqs, times, f32, f64, flags, last, ps, pt = {}, [], [], [], [], [], [], {}, 0, 0
    for txt, seq, t in rows:
        nums = NUM.findall(txt); tpl = NUM.sub("\x01", txt)
        k = texts.setdefault(tpl, len(texts)); ids.append(varint(k))
        seqs.append(varint(seq - ps)); ps = seq
        b = bits(t); times.append(varint(b - pt)); pt = b
        if elide and last.get(k) is not None and nums[:len(nums) // 2] == last[k][len(nums) // 2:]:
            flags.append(1); use = nums[len(nums) // 2:]
        else:
            flags.append(0); use = nums
        last[k] = nums
        for s in use:
            v = float(s); x = np.float32(v)
            ok = float(x) == v and repr(v) == s
            f64.append(b"" if ok else s.encode() + b"\0"); f32.append(x if ok else np.float32("nan"))
    a = np.array(f32, np.float32).view(np.uint8).reshape(-1, 4).T.tobytes()
    streams = {"texts": "\0".join(texts).encode(), "which text": b"".join(ids), "seq": b"".join(seqs), "time": b"".join(times),
               "flags": np.packbits(flags).tobytes(), "values": a, "odd numbers": b"".join(f64)}
    return {k: (c(v, lv) if len(v) > 12 else v) for k, v in streams.items()}, len(rows)


def uncolumns(st, n):
    d = {k: (Z.ZstdDecompressor().decompress(v) if v[:4] == b"\x28\xb5\x2f\xfd" else v) for k, v in st.items()}
    texts = d["texts"].decode().split("\0"); fl = np.unpackbits(np.frombuffer(d["flags"], np.uint8))[:n]
    vals = np.frombuffer(d["values"], np.uint8).reshape(4, -1).T.copy().view(np.float32).ravel(); odd = iter(d["odd numbers"].split(b"\0"))
    a = b = e = p = 0; ps = pt = 0; last = {}; out = []
    for i in range(n):
        k, a = unvar(d["which text"], a); q, b = unvar(d["seq"], b); ps += q; q, e = unvar(d["time"], e); pt += q
        tpl = texts[k].split("\x01"); m = len(tpl) - 1; need = m - m // 2 if fl[i] else m
        got = [repr(float(x)) if x == x else next(odd).decode() for x in vals[p:p + need]]; p += need
        nums = last[k][m // 2:] + got if fl[i] else got
        last[k] = nums
        out.append(("".join(x + y for x, y in zip(tpl, nums + [""])), ps, struct.unpack("<d", struct.pack("<q", pt))[0]))
    return out


def continued(cap, n, seed=1):
    """n steps: the real small ones first, then continued ones (see the module docstring)."""
    rnd = random.Random(seed); real = [x for x in cap if x["k"] in SMALL]
    st = [(S.step_from_bytes(x["strong"]), x["meta"]) for x in real]; gaps = [0.5 + rnd.expovariate(0.2) for _ in range(997)]
    last = {}; t = max(s.time for s, _ in st); seq = max(s.seq for s, _ in st)
    walk = lambda v: (float(np.float32(v + rnd.gauss(0, 1))) if isinstance(v, float) else
                      type(v)(walk(y) for y in v) if isinstance(v, (tuple, list)) else v)
    for x in real[:n]: yield x["uid"], x["strong"], x["meta"]
    for i in range(max(0, n - len(real))):
        j = rnd.randrange(len(st)); s, m = st[j]; seq += 1; t += gaps[i % 997]; recs = []
        for r in s.records:
            ch = {}
            for p, (o, nw) in r.changes.items():
                o = last.get((r.target, p), o); w = np.asarray(o); q = walk(w.tolist() if isinstance(o, np.ndarray) else o)
                if isinstance(o, np.ndarray): q = np.asarray(q, o.dtype)
                last[(r.target, p)] = q; ch[p] = (o, q)
            recs.append(DataChange(r.adapter, r.target, ch))
        s.records, s.seq, s.time = recs, seq, t
        m = dict(m); m.update({k: v for k, v in (("seq", seq), ("time", t), ("t", t)) if k in m})
        yield real[j]["uid"], S.step_to_bytes(s, "auto", 1, True), m


def main(cap_path, out_path, ns):
    fh = open(out_path, "a", encoding="utf-8")
    def say(*a):
        print(*a, flush=True); print(*a, file=fh, flush=True)
    d = pickle.load(open(cap_path, "rb")); cap = d["steps"]
    say("== one move:", cap[0]["strong"][:260], "\nmeta", J(cap[0]["meta"]).decode(), "\nrecords", S.records_to_bytes(S.step_from_bytes(cap[0]["strong"]).records).decode()[:700])
    say("kind n | blob quick strong | prefix+strings records(raw) other | meta raw | index entry+crc | journal file position after the step, not its bytes")
    for k in dict.fromkeys(x["k"] for x in cap):
        xs = [x for x in cap if x["k"] == k]; av = lambda f: round(sum(map(f, xs)) / len(xs), 1)
        sts = [S.step_from_bytes(x["strong"]) for x in xs]; n = len(xs)
        fixed = sum(4 + S._FIXED.size + len(J([s.label, s.mode, s.target])) for s in sts) / n
        rec = sum(len(S.records_to_bytes(s.records)) if s.records else 0 for s in sts) / n; ex = sum(len(J(s.extra)) if s.extra else 0 for s in sts) / n
        say(k, n, "|", av(lambda x: len(x["quick"])), av(lambda x: len(x["strong"])), "|", round(fixed, 1), round(rec, 1), "extra", round(ex, 1), "|", av(lambda x: len(J(P._meta_for_json(x["meta"])))), "| 8 |", av(lambda x: x["journal"]))
    for n in ns:
        t0 = time.perf_counter(); steps = list(continued(cap, n)); say(f"== {n} small steps, made in {time.perf_counter() - t0:.0f} s")
        rss = lambda: int(open("/proc/self/statm").read().split()[1]) * 4096 if os.path.exists("/proc/self/statm") else 0
        m0 = rss(); reg = Registry(); hs = {}
        for uid, b, m in steps:
            h = hs.get(uid)
            if h is None: h = hs[uid] = reg.histories[uid] = History(uid); reg.by_object[uid] = uid
            h.entries.append(Entry(blob=b, meta=dict(m))); h.cursor = len(h.entries)
        reg.next_seq = 10 ** 9
        m1 = rss(); T = time.perf_counter; t = T(); index, parts = P.registry_to_format5(reg); t1 = T(); allp = [p for v in parts.values() for p in v]
        blobs = sum(len(b) for _, b, _ in steps); pb = sum(map(len, allp)); metas = sum(len(J([P._meta_for_json(e.meta) for e in h.entries])) for h in hs.values())
        say(f"now: file {(pb + 2 * len(index)) / n:.1f} B/step = blobs {blobs / n:.1f} + metas (raw JSON) {metas / n:.1f} + rest of parts {(pb - blobs - metas) / n:.1f} + index twice {2 * len(index) / n:.2f}; {len(allp)} parts; total {(pb + 2 * len(index)) / 1e6:.2f} MB")
        say(f"memory per step {(m1 - m0) / n:.0f} B; full save {t1 - t:.3f} s")
        last = h.entries[-1]; h.entries.append(Entry(blob=last.blob, meta=dict(last.meta))); h.cursor += 1; t = T(); P.registry_to_format5(reg); say(f"save after one more step {T() - t:.3f} s"); h.entries.pop()
        held = {u: [bytes(p) for p in v] for u, v in parts.items()}; t = T(); got = P.registry_from_format5(index, index, lambda u, i: held[u][i] if i < len(held.get(u, ())) else None); say(f"open {T() - t:.3f} s")
        t = T(); [h.entries[i % len(h.entries)].load() for i in range(1000)]; one = T() - t; say(f"one jump of one step (unpack only) {one * 1000:.1f} us"); t = T(); [e.meta.get("label") for h in hs.values() for e in h.entries]; say(f"walk the step list {T() - t:.3f} s")
        del got, held, reg, hs, h
        sample = steps if n <= 100000 else steps[:100000]; k = len(sample); per = lambda tot: f"{tot / k:.2f}"
        rows = [row(b, m) for _, b, m in sample]; full = [J([S.records_to_bytes(S.step_from_bytes(b).records).decode(), m]) for _, b, m in sample]
        say("metas zstd3 per 4096 steps", per(sum(len(c(J([P._meta_for_json(m) for _, _, m in sample[i:i + 4096]]), 3)) for i in range(0, k, 4096))))
        half = full[:k // 2][:20000]; dic = Z.train_dictionary(16384, half); cc = Z.ZstdCompressor(level=19, dict_data=dic); test = full[k // 2:][:20000]
        say("dictionary 16k, each step alone (records+meta, second half)", round(sum(len(cc.compress(x)) for x in test) / len(test), 2))
        for B in (64, 256, 1024):
            say(f"solid rows, block {B}: zstd19", per(sum(len(c(b"\n".join(full[i:i + B]))) + 8 for i in range(0, min(k, 20000), B)) * k / min(k, 20000)))
            for lv, el in ((3, True), (19, True), (19, False)):
                tot = 0; by = collections.Counter(); enc = []; q = rows[:20000]; t = T()
                for i in range(0, len(q), B):
                    st, m = columns(q[i:i + B], lv, el); enc.append((st, m)); tot += 24 + sum(4 + len(v) for v in st.values())
                    for name, v in st.items(): by[name] += len(v)
                te = T() - t; t = T(); back = [r for st, m in enc for r in uncolumns(st, m)]; td = T() - t
                assert back == q, "columns do not read back the same"
                say(f"columns, block {B}, zstd{lv}, old {'as flag' if el else 'stored'}: {tot / len(q):.2f} B/step (reads back the same); write {te / len(q) * 1e6:.0f} us/step, unpack a block {td / len(enc) * 1e6:.0f} us", {a: round(b / len(q), 2) for a, b in by.items()})
        del steps, rows, full


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3:]])
