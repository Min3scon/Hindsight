"""LeB / LfB: the steps, then every write of the jumps 3->0->k"""
import os, sys; sys.path.insert(0, os.getcwd())
import bpy
import tests.test_bl_shared_jump as T
from tests import t1_gate_lib as L
from hindsight.bl import runtime, datarec
R = runtime
P = lambda *a: print("@@", *a, flush=True)
D = bpy.data
def who(u):
    ob = R.find_object(u); return ob.name if ob else u[:6]
def mesh(m): return m.name + "=" + ",".join(f"{v.co.x:.2f}" for v in list(m.vertices)[:4]) if m else None
def now(): return " | ".join(f"{o}:{mesh(D.objects[o].data)}" for o in "EF")
on = [False]
def wrap(mod, name, show):
    f = getattr(mod, name)
    def g(*a, **k):
        if not on[0]: return f(*a, **k)
        b = now(); r = f(*a, **k); P("   ", name, show(*a, **k), "|| was", b, "|| now", now()); return r
    setattr(mod, name, g)
wrap(R, "_write_state", lambda ob, st, keys, final=True, *a, **k: (ob.name, sorted(map(str, keys))[:4]))
wrap(datarec, "write", lambda ob, st, keys, *a, **k: (getattr(ob, "name", ob), str(keys)[:80], str(st.values.get(("rna", "data")))[:40]))
wrap(datarec, "remake_mesh", lambda *a, **k: "")
f0 = R._goto_history
def gh(h, pos, final, acc=None):
    if on[0]: P("  goto", [who(m) for m in h.members], h.cursor, "->", pos)
    return f0(h, pos, final, acc)
R._goto_history = gh
for s in ("LeB", "LfB"):
    T.build(s)
    P("=====", s, now())
    for h in R.reg().histories.values():
        for i, e in enumerate(h.entries):
            P(" step", i, "seq", e.seq, "hist", [who(m) for m in h.members], "target", who(e.target), e.meta.get("kind"), "mesh", (e.meta.get("extra") or {}).get("mesh"), e.meta.get("label"))
    P(" owners", {o: who(datarec._MESH_OWNER.get(D.objects[o].data.as_pointer(), "-")) for o in "EF"})
    for p in (0, 1, 2, 3, 0, 2, 0, 3):
        P("JUMP", p); on[0] = True
        try: R.global_goto(bpy.context, p)
        finally: on[0] = False
        L.tick_like("tick"); P(" after", p, now(), "len", T.length())
