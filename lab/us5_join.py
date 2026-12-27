"""us5_join.py BASEFILE OURSFILE: the DATA lines of two trees, every place by its steps"""
import json, sys
def read(f):
    return {(d["seed"], d["version"]): d for x in open(f, encoding="utf-8", errors="replace") if x.startswith("DATA ") for d in [json.loads(x[5:])]}
b, o = read(sys.argv[1]), read(sys.argv[2])
tb = to = 0
for k in sorted(o):
    if k not in b: print("RESULT", k, "no base"); continue
    B, O = {}, {}
    for d, m in ((b[k], B), (o[k], O)):
        for n, act, pl, how in d["seen"]: m.setdefault(pl, []).append((n, how))
    bad = lambda m, pl: [x for x in m.get(pl, []) if x[1].startswith("WRONG")]
    common = B.keys() & O.keys()
    wb, wo = [x for x in common if bad(B, x)], [x for x in common if bad(O, x)]
    tb += len(wb); to += len(wo)
    print("RESULT", k, "steps at the end base/ours", len(b[k]["steps"]), len(o[k]["steps"]), "cut", sum(len(c[2]) for c in b[k]["cut"]), sum(len(c[2]) for c in o[k]["cut"]),
          "common places", len(common), "wrong there", len(wb), len(wo))
    for pl in sorted(x for x in O if bad(O, x)):
        gone = [s for s in pl.split(" + ") if s != "start" and s not in b[k]["steps"]]
        print("   OURS WRONG", pl, bad(O, pl)[0], "| base:", [h[1][:60] for h in B[pl]][:3] if pl in B else "never there", "| steps the base hasn't at its end:", gone)
print("RESULT TOTAL wrong at common places: base", tb, "ours", to)
