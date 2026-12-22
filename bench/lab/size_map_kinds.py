"""Per kind: blob now against columns alone (lab, #17). python size_map_kinds.py CAPTURE.pkl"""
import sys, pickle, random, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import size_map as M
cap = pickle.load(open(sys.argv[1], "rb"))["steps"]
print("engine", M.S._N.__file__[-60:])
rnd = random.Random(3)
for k in dict.fromkeys(x["k"] for x in cap):
    xs = [x for x in cap if x["k"] == k]; js = [x["journal"] for x in xs]; d = sorted(b - a for a, b in zip(js, js[1:]))
    blob = sum(len(M.S.step_to_bytes(M.S.step_from_bytes(x["strong"]), "auto", 1, True)) for x in xs) / len(xs)
    t = 1.79e9; rows = []
    for x in xs:
        r = M.row(x["strong"], x["meta"])
        if r is None: break
        t += 0.5 + rnd.expovariate(0.2); rows.append((r[0], r[1], t))
    if len(rows) < len(xs): print(k, len(xs), "blob", round(blob, 1), "not a DATA step"); continue
    tot = 0
    for i in range(0, len(rows), 256):
        st, n = M.columns(rows[i:i + 256]); assert M.uncolumns(st, n) == rows[i:i + 256]; tot += 24 + sum(4 + len(v) for v in st.values())
    print(k, len(xs), "blob", round(blob, 1), "journal position step", d[len(d) // 2], "columns alone, human gaps", round(tot / len(xs), 1))
