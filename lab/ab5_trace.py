"""two rows, traced: what take_curves saw at the last typed number, and what the slider cut and made after a swapped action"""
import os, re
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ab3_say.py")).read().split("\nfor glob in (True, False):")[0]
exec(src)
from hindsight.bl.adapters import keyed
real, say = keyed.take_curves, [False]
def tc(idb, vals, new):
    ks = [k for k in new if keyed.tree_of(k[1])]
    was = {k: vals.get(k) for k in ks}
    noted = dict(keyed._NOTED)
    r = real(idb, vals, new)
    if say[0]:
        for k in ks:
            nt = keyed.tree_of(k[1]); a, b = was[k], new[k]
            print("RESULT tc", idb.name, "same object", a is b, "rec", a and keyed._number(a, "Value"), "new", keyed._number(b, "Value"),
                  "live", keyed._live_numbers(nt, {"Value": 0}), "curve", keyed._curves(nt), "noted", [x[:2] + x[4:] for x in noted.values()], "FRAMES", keyed.FRAMES[0], "took", r)
    return r
keyed.take_curves = tc
def all_steps(): return {(h.uid, h.step(i).seq): (h.step(i).label, i) for h in runtime.reg().histories.values() for i in range(len(h.entries))}
def rec(h, i):
    s = h.step(i)
    return [(r.adapter, p[-60:], [str(keyed._number(x, "Value")) if isinstance(x, dict) else repr(x)[:60] for x in v]) for r in s.records or () for p, v in r.changes.items()][:4]
def dif(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [y for k in {**a, **b} for y in dif(a.get(k, "-"), b.get(k, "-"), at + "/" + str(k)[-40:])]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b):
        return [y for i, (p, q) in enumerate(zip(a, b)) for y in dif(p, q, at + "/%d" % i)]
    return [] if a == b else [at + ": " + repr(a)[:90] + " -> " + repr(b)[:90]]
def rec2(h, i):
    s = h.step(i)
    return [(r.adapter, p[-50:], dif(*v)[:6]) for r in s.records or () for p, v in r.changes.items()][:4]
begin(False, True)
for l, g in CASES["action swapped"]:
    g(); done(l.split()[0].title()); done()
b = all_steps(); H1 = {h.uid: h for h in runtime.reg().histories.values()}
for k, v in b.items(): print("RESULT step", v[0], rec2(H1[k[0]], v[1]))
real_c = datarec.commit if hasattr(datarec, "commit") else None
def acts(): return [(a.name, a.users, [[tuple(round(c, 3) for c in p.co) for p in f.keyframe_points] for f in (a.fcurves if hasattr(a, "fcurves") else a.layers[0].strips[0].channelbags[0].fcurves)]) for a in D.actions]
for p in (0, len(b), 1, len(b)):
    runtime.goto(C, p); print("RESULT at", p, "acts", acts(), "plays", T().animation_data.action.name)
    done(); print("RESULT after 1 tick", acts()); done(); n = all_steps()
    print("RESULT to", p, "out %.3g" % out().default_value, "cut", [b[k][0] for k in b if k not in n], "made", [(n[k][0], rec2(H1[k[0]], n[k][1])) for k in n if k not in b])
    if n.keys() != b.keys(): break
sys.stdout.flush(); os._exit(0)
