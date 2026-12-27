"""rb3_ev.py FIRST LAST EVERY: random evenings (hk4_ev.py) with previews; at every EVERY-th jump the narrow look beside the full one;
and which kinds of datablock a jump changed without Blender telling of them"""
import collections, json, os, runpy, sys
W, HERE = os.environ["HS_W"], os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [W]
a, b, every = map(int, sys.argv[1:4])
import bpy, hindsight
from hindsight.bl import datarec, idmap, runtime
real, touched, go = datarec.jump_ended, datarec._touched, datarec.left_behind
told, seen, kinds, n, before = set(), set(), collections.Counter(), [0, 0, 0], {}
def _touched(h):
    told.clear(); seen.clear()
    told.update(datarec._TOLD)
    out = touched(h)
    seen.update(out)
    return out
def left(moves, first=None, gone=()):
    if first is None:
        before.clear()
        before.update({u: dict(datarec._state(u).values or {}) for u in datarec.tracked_uids()})
    return go(moves, first, gone)
def ended(hists=None):
    real(hists)
    if hists is None: return
    n[0] += 1
    for u, was in before.items():
        x = idmap.find(u)
        for k in {k for k, v in (datarec._state(u).values or {}).items() if was.get(k, v) != v} if x is not None else ():
            t = idmap.find(str(k[1]).rpartition(":")[2]) or x
            kinds[type(t).__name__, "told" if {u, idmap.uid_of(t)} & told else "NOT told", "looked at" if u in seen else "NOT LOOKED AT"] += 1
    if n[0] % every: return
    narrow = dict(datarec._JUMPED); n[1] += 1
    real()
    full = dict(datarec._JUMPED)
    miss = [(u, x) for u in {*narrow, *full} for x in {*narrow.get(u, {}), *full.get(u, {})} if narrow.get(u, {}).get(x) != full.get(u, {}).get(x)]
    n[2] += bool(miss)
    for u, x in miss[:3]:
        o, t = idmap.find(u), idmap.find(str(x[1]).rpartition(":")[2])
        print("RESULT MISS jump", n[0], type(o).__name__, getattr(o, "name", None), str(x)[:60], type(t).__name__, getattr(t, "name", None), "looked at", u in seen,
              "| narrow", repr(narrow.get(u, {}).get(x, "-"))[:90], "| full", repr(full.get(u, {}).get(x, "-"))[:90], "| recorded", repr(datarec._state(u).values.get(x, "-"))[:90], flush=True)
    datarec._JUMPED.clear(); datarec._JUMPED.update(narrow)
datarec.jump_ended, datarec._touched, datarec.left_behind = ended, _touched, left
import atexit
def done():
    print("RESULT evenings", a, b, "every", every, "jumps", n[0], "compared", n[1], "with a miss", n[2])
    for k, v in sorted(kinds.items()): print("RESULT kind", *k, v)
    sys.stdout.flush()
atexit.register(done); ex = os._exit
os._exit = lambda c: (done(), ex(c))
sys.argv = [HERE + "/hk4_ev.py", W, "%d-%d" % (a, b)]
runpy.run_path(sys.argv[0], run_name="__main__")
