"""r868c_price.py : both trees in turn, five rounds, 5,000 datablocks (half without a user): save and open in ms, the middle one; and the two new functions alone."""
import os, sys, subprocess, statistics, time
E = os.environ
if sys.argv[1] == "all":
    got = {}
    for r in range(5):
        for t in ("W", "BASE"):
            env = dict(E, HS_T=E["HS_" + t], PYTHONPATH=E["HS_" + t] + ":" + E["HS_ENG" if t == "W" else "HS_BASE_ENG"])
            o = subprocess.run([sys.executable, __file__, "one"], env=env, capture_output=True, text=True, errors="replace")
            l = [x for x in o.stdout.splitlines() if x.startswith("ONE")]
            if not l: print("RESULT ERR", t, (o.stdout + o.stderr)[-900:], flush=True); continue
            f = l[0].split(); got.setdefault((t, f[1]), []).append([float(x) for x in f[2:]])
    for k, v in got.items(): print("RESULT", *k, "middle of", len(v), ": save", *[round(statistics.median(x[i] for x in v), 1) for i in (0,)], "open", round(statistics.median(x[1] for x in v), 1), "note", round(statistics.median(x[2] for x in v), 1), "settle", round(statistics.median(x[3] for x in v), 1), flush=True)
    os._exit(0)
import bpy, hindsight, tempfile, tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, look
from hindsight.bl import datarec, persistence, prefs, runtime
D = bpy.data; F = os.path.join(tempfile.mkdtemp(), "a.blend")
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
o = D.objects.new("O", D.meshes.new("M")); bpy.context.scene.collection.objects.link(o)
for i in range(2500): o.data.materials.append(D.materials.new(f"m{i}"))
for i in range(2500): D.materials.new(f"u{i}")
L.track_all(); datarec.finish_operation("s"); bpy.context.scene.hindsight.use_global = True
act(lambda: setattr(o, "location", (1, 0, 0)))
T = {}
def timed(mod, name):
    f = getattr(mod, name, None)
    if f:
        def g(*a, **k):
            s = time.perf_counter()
            try: return f(*a, **k)
            finally: T[name] = T.get(name, 0) + (time.perf_counter() - s) * 1000
        setattr(mod, name, g)
bpy.ops.wm.save_as_mainfile(filepath=F); look()
timed(persistence, "_hold_unused"); timed(runtime, "_settle_unused")
s = time.perf_counter(); bpy.ops.wm.save_mainfile(); a = (time.perf_counter() - s) * 1000
s = time.perf_counter(); bpy.ops.wm.open_mainfile(filepath=F); b = (time.perf_counter() - s) * 1000
print("ONE", os.path.basename(os.path.dirname(os.path.dirname(hindsight.__file__))), a, b, T.get("_hold_unused", 0), T.get("_settle_unused", 0), flush=True); os._exit(0)
