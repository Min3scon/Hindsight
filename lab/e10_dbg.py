"""e10_dbg.py MODES TEST:FUNC,FUNC ... : run test functions with parts of the rule off, all in one process"""
import os, sys, importlib, traceback
wt = os.getcwd(); sys.path.insert(0, wt)
import bpy
from hindsight.bl import datarec as d, adapters, runtime
import tests.harness as H
T, S, U = d.touched, d.settle_jump, d.unrecorded
def S2(f, p, b):
    x = U(f, p)
    for n, y in (("BEFORE", b), ("AFTER", x)):
        print(n, "full", len(f), p, {u: {k[1]: v for k, v in z.items()} for u, z in y.items() if z}, flush=True)
    S(f, p, b)
def names(*a):
    print("VG", [(o.name, [g.name for g in o.vertex_groups], o.mode) for o in bpy.data.objects if o.type == "MESH"], flush=True)
def T2(m):
    names(); r = T(m); names(); return r
MODES = {"on": {}, "off": {"touched": lambda m: None}, "noset": {"settle_jump": lambda *a: None},
    "upd": {"settle_jump": lambda *a: bpy.context.view_layer.update()},
    "capture": {"settle_jump": lambda f, p, b: (U(f, p), None)[1]},
    "forget": {"settle_jump": lambda *a: (adapters.forget_loose_groups(), adapters.forget_loose_data(), None)[2]},
    "show": {"settle_jump": S2, "touched": T2}}
for mode in sys.argv[1].split(","):
    d.touched, d.settle_jump = T, S
    for k, v in MODES[mode].items(): setattr(d, k, v)
    for a in sys.argv[2:]:
        t, _, fs = a.partition(":")
        m = importlib.import_module("tests." + t)
        for f in fs.split(",") if fs else [n for n in dir(m) if n.startswith("test_")]:
            try: getattr(m, f)(); print("RESULT", mode, "ok", f, flush=True)
            except BaseException as e: print("RESULT", mode, "RED", f, repr(e)[:260], "at", traceback.extract_tb(e.__traceback__)[-1][:2], flush=True)
