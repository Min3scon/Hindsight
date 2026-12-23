import glob, re, statistics as s, sys
v = sys.argv[1]; got = {}; r = {}
for f in glob.glob(f"logs/price-{v}-*.log"):
    side, n = re.search(r"-(base|side)-(\d+)\.log", f).groups()
    for k, x in re.findall(r"(\d+x\d+)=([\d.]+)", next((l for l in open(f, errors="replace") if l.startswith("PRICE")), "")):
        got.setdefault(k, {}).setdefault(side, {})[n] = float(x)
for k, d in got.items():
    b, n = d["base"], d["side"]; both = sorted(set(b) & set(n))
    ch = [100 * (n[i] / b[i] - 1) for i in both]
    r[k] = f"{s.median(b[i] for i in both):.2f}->{s.median(n[i] for i in both):.2f}ms ({s.median(ch):+.1f}%, {min(ch):+.0f}..{max(ch):+.0f}, n={len(both)})"
print("OUTCOMES price", v, "objects x steps, old->new:", " | ".join(f"{k} {x}" for k, x in r.items()))
