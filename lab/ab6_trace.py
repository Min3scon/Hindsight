"""who cuts a step in Movie Mode, a group used twice"""
import os, sys, traceback
os.environ["HS_MOVIE"] = "1"
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ab3_say.py")).read().split("\nfor glob in (True, False):")[0]
exec(src)
from hindsight.bl import movie
from hindsight.core import history as HI
def stack(): return " < ".join("%s:%d" % (f.name, f.lineno) for f in reversed(traceback.extract_stack()[:-2]) if "hindsight" in f.filename)[:300]
def lab(h, i): s = h.step(i); return "%s#%s" % (s.label, getattr(s, "seq", None))
real = HI.History.truncate_future
def tf(self):
    d = [lab(self, i) for i in range(self.cursor, len(self.entries))]
    if d: print("RESULT   CUTS", d, "of", list(self.members)[:1], "by", stack())
    return real(self)
HI.History.truncate_future = tf
ra = movie._apply
def ap(context, value):
    if movie._BUSY[0]: return ra(context, value)
    v = frozenset(runtime._visible_uids()); g = runtime._groups(v); p = runtime._position(v, g) if g else 0
    rs = movie._recorded_since(int(round(value)))
    r = ra(context, value)
    p2 = runtime._position(v, g) if g else 0
    if p != p2 or r: print("RESULT   MOVIE value", value, "groups", len(g), "pos", p, "->", p2, "recorded since", rs, "by", stack())
    return r
movie._apply = ap
def state(l):
    hs = [("%s" % h.uid[:6], h.cursor, [lab(h, i) for i in range(len(h.entries))]) for h in runtime.reg().histories.values() if h.entries]
    print("RESULT ", l, "| movie_step", C.scene.hindsight.movie_step, "frame", C.scene.frame_current, "out %.3g" % out().default_value, hs, flush=True)
V = {"as it is": (True, CASES["group used twice"]), "no old number": (True, [typ(0.7), fr(20), mv]), "no numbers": (True, [mv, fr(20), mv]),
     "one move first": (True, [mv, mv, fr(20), mv, mv]), "no group": (False, CASES["group used twice"]), "no keys heard": (True, [typ(0.7), typ(0.0), fr(1), mv])}
for n, (grp, acts) in V.items():
    begin(grp, True); print("RESULT ==", n); state("start")
    for l, g in acts:
        g(); state(l + " (act)"); done(l.split()[0].title()); state(l + " 1 tick"); done(); state(l + " 2 ticks")
sys.stdout.flush(); os._exit(0)
