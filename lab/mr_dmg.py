"""test_bl_steps_stay: which act came before the red one, and what the unexpected step holds. (The earlier mr_dmg.py is in lab run 52778187328.)"""
import os, sys
sys.path.insert(0, os.environ["HS_W"] + "/tests")
from tests import test_bl_steps_stay as S
from hindsight.bl import runtime
acts, done, go = [], S.K.done, S.K.go
S.K.done = lambda *a: (acts.append(a[0] if a else "-"), done(*a))[1]
S.K.go = lambda p: (acts.append("go %s" % p), go(p))[1]
try:
    S.test_no_act_changes_a_recorded_step()
except AssertionError:
    print("SAY acts", acts[-14:], flush=True)
    for h in runtime.reg().all():
        for i, e in enumerate(h.entries):
            if e.seq >= 36:
                print("SAY", e.seq, e.meta.get("label"), h.cursor, [(r.kind, str(getattr(r, "items", getattr(r, "values", r)))[:260]) for r in h.step(i).records][:3], flush=True)
print("RESULT end", flush=True)
sys.stdout.flush()
os._exit(0)
