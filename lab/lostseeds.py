"""lost.py SEED...: steps that are other ones after the slider or undo: contents nowhere any more (LOST), or only a new number"""
import os, sys, hashlib, linecache
sys.path.insert(0, os.environ["HS_W"])
import bpy, numpy as np
import tests.harness as H
from tests import test_bl_jump_adds_nothing as T
from hindsight.bl import runtime as R
def flat(x, d=0):
    if isinstance(x, np.ndarray): return hashlib.md5(x.tobytes()).hexdigest()
    if isinstance(x, dict): return sorted((str(k), flat(v, d + 1)) for k, v in x.items() if k not in ("seq", "time", "_time", "group"))
    if isinstance(x, (list, tuple, set, frozenset)): return [flat(v, d + 1) for v in x]
    if d < 9 and (hasattr(x, "__dict__") or hasattr(x, "__slots__")):
        return flat({k: getattr(x, k, None) for k in [*getattr(x, "__dict__", {}), *getattr(type(x), "__slots__", ())]}, d + 1)
    return repr(x)
def now(): return {e.seq: (h.uid[:4], e.meta.get("kind"), hashlib.md5(repr(flat(h.step(i))).encode()).hexdigest()[:8]) for h in R._REG.histories.values() for i, e in enumerate(h.entries)}
o, base, told = T.steps, [None], [0]
def steps():
    r, n, f = o(), now(), sys._getframe(1)
    if "was = steps()" in linecache.getline(f.f_code.co_filename, f.f_lineno): base[0] = n
    elif f.f_code.co_name == "play_several" and base[0] and not told[0] and set(n) != set(base[0]):
        told[0] = 1; gone = [v for k, v in base[0].items() if k not in n]; new = [v for k, v in n.items() if k not in base[0]]
        print("  after", f.f_locals["done"][-1], "gone", gone, "new", new, "LOST", [v for v in gone if v[2] not in {w[2] for w in new}], flush=True)
    return r
T.steps = steps
def run():
    for s in range(int(sys.argv[1]), 80, int(sys.argv[2])): told[0] = 0; print("SEED", s, str(T.play_several(s))[-260:], flush=True)
H.run(run); sys.stdout.flush(); os._exit(0)
