import os, subprocess, sys, time
if sys.argv[1:2] != ["one"]:
    for i in range(5):
        for w, e in (("HS_W", "HS_ENG"), ("HS_BASE", "HS_BASE_ENG")):
            for c in ("1000 10", "1000 1", "2000 1", "4000 1") if i < 3 else ("1000 10",):
                r = subprocess.run([sys.executable, __file__, "one", *c.split()], env=dict(os.environ, PYTHONPATH=os.environ[w] + os.pathsep + os.environ[e]), cwd=os.environ[w], capture_output=True, text=True)
                print("RESULT", i, w, c, [l for l in r.stdout.splitlines() if l.startswith("T ")] or r.stderr[-300:], flush=True)
    sys.exit()
import bpy, tests.harness as H, statistics as st
from hindsight.bl import datarec, idmap, prefs, runtime
N, K = int(sys.argv[2]), int(sys.argv[3]); C = bpy.context; H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
L = [bpy.data.lights.new("L", "POINT") for _ in range(K)]; O = [bpy.data.objects.new("o", L[i % K]) for i in range(N)]
for o in O:
    C.scene.collection.objects.link(o)
    if N == 4000: o["hindsight_uid"] = "made-up"
def ms(f):
    t = time.perf_counter(); f(); return round((time.perf_counter() - t) * 1000, 1)
C.view_layer.update(); a = ms(lambda: datarec.set_file_tracked(True)); runtime._tick_once(); datarec.tick(); E = []
for i in range(9):
    L[0].energy = 20 + i; C.view_layer.update(); E.append(ms(lambda: datarec.finish_operation("Set"))); runtime._tick_once(); datarec.tick()
off = ms(lambda: datarec.set_tracked(O[0], False)); on = ms(lambda: datarec.set_tracked(O[0], True)); runtime.set_global(C, True)
print("T on", a, "end", st.median(E), "off/on", off, on, "back", ms(lambda: runtime.global_goto(C, 1)), "energy", L[0].energy, flush=True); os._exit(0)
