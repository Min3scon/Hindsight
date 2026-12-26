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
begin(False, True)
for l, g in CASES["drag, frame, drag again"]:
    say[0] = l != "type 0.7" or C.scene.frame_current != 1 or len(all_steps()) > 1
    a = size(); g(); done(l.split()[0].title()); done(); print("RESULT ACT", l, "steps", size() - a)
say[0] = False
begin(False, True)
for l, g in CASES["action swapped"]:
    g(); done(l.split()[0].title()); done()
b = all_steps()
print("RESULT swapped steps", [(v[0], rec(runtime.reg().history_for(k[0]) or next(h for h in runtime.reg().histories.values() if h.uid == k[0]), v[1])) for k, v in b.items()])
say[0] = True
for p in (0, len(b), 1, len(b)):
    runtime.goto(C, p); done(); done(); n = all_steps()
    print("RESULT to", p, "out %.3g" % out().default_value, "action", T().animation_data.action.name, "cut", [b[k][0] for k in b if k not in n],
          "made", [(n[k][0], rec(next(h for h in runtime.reg().histories.values() if h.uid == k[0]), n[k][1])) for k in n if k not in b])
    if n.keys() != b.keys(): break
sys.stdout.flush(); os._exit(0)
