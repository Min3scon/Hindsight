"""which value differs in the "fake user" attack, before and after an operator that changes nothing"""
import os, sys
sys.path[:0] = [os.environ["HS_W"]]
import tests.test_bl_slider_rule as S
from hindsight.bl import datarec, idmap
S.played("fake user")
n, was = S.count(), S.which()
def leaves(a, b, p=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in [*a, *(k for k in b if k not in a)]:
            yield from leaves(a.get(k, "-"), b.get(k, "-"), p + "/" + str(k))
    elif a != b:
        yield p[:150], repr(a)[:260], repr(b)[:260]
print("RESULT diag n", n, [(h.uid[:6], e.seq, e.meta.get("label")) for h in S.runtime.reg().histories.values() for e in h.entries])
for k in (*range(n, -1, -1), *range(n + 1), 0, n, 0, n):
    S.go(k); S.look()
    a = {u: dict(datarec._state(u).values or {}) for u in datarec.tracked_uids()}
    S.act(lambda: None)
    if S.which() != was:
        for u in a:
            for x in leaves(a[u], dict(datarec._state(u).values or {})): print("RESULT diag at", k, getattr(idmap.find(u), "name", u), *x); print("RESULT diag waits", datarec.adapters.MISSING_REFS)
        break
g = S.D.node_groups
print("RESULT diag users", [(x.name, x.users, x.use_fake_user, x.animation_data and x.animation_data.action.name) for x in g], flush=True)
os._exit(0)
