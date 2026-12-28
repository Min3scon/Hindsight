"""args TREE TEST: at the assertion: every place of the global bar with the steps in it"""
import sys, os
sys.path[:0] = [sys.argv[1]]
import bpy, types
from hindsight.bl import runtime as rt, idmap
p = sys.argv[1] + "/tests/test_bl_t1_outside.py"
s = open(p, encoding="utf-8").read(); s = s[:s.rindex("\nfor fn in (")]
m = types.ModuleType("tests.test_bl_t1_outside"); m.__file__ = p; sys.modules[m.__name__] = m
exec(compile(s, p, "exec"), m.__dict__)
o = rt._back_steps
def bs(h, stood, *a):
    r = o(h, stood, *a); print("RESULT _back_steps", h.members[0][:4], stood, r); return r
rt._back_steps = bs
a = rt._append_outside
def ao(h, st, *k, **kw):
    f = sys._getframe(1); print("RESULT _append_outside", h.members[0][:4], "cursor", h.cursor, "of", len(h.entries), "from", f.f_code.co_name, f.f_lineno); return a(h, st, *k, **kw)
rt._append_outside = ao
try: getattr(m, sys.argv[2])(); print("RESULT PASS")
except AssertionError as e: print("RESULT", str(e)[:120])
for i, g in enumerate(rt._groups(rt._visible_uids()), 1):
    print("RESULT place", i, [(rt._REG.histories[u].members[0][:4], e.meta.get("label"), e.kind, (e.meta.get("extra") or {}).get("back")) for _s, u, j, *_ in g for e in [rt._REG.histories[u].entries[j]]])
sys.stdout.flush(); os._exit(0)
