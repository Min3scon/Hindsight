# mv_p.py ours|main LEVEL... : the time of a slider move into Sculpt Mode on a heavy Multires mesh, and how often begin_visit runs in a drag
import os, subprocess, sys, tempfile
if sys.argv[1] != "in":
    t, eng = (os.environ["HS_W"], os.environ["HS_ENG"]) if sys.argv[1] == "ours" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
    e = dict(os.environ, PYTHONPATH=t + os.pathsep + eng, BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "in", *sys.argv[2:]], env=e, cwd=t, capture_output=True, text=True, errors="replace", timeout=1500)
    print("\n".join(l[:420] for l in r.stdout.splitlines() if l.startswith("ML")) or "ML NOTHING " + (r.stdout + r.stderr)[-500:].replace("\n", " / "), "|", sys.argv[1], flush=True); sys.exit(0)
sys.path.insert(0, os.getcwd())
import tests.harness as H
H.run, H.finish = (lambda *a, **k: None), (lambda *a, **k: None)
import bpy, time
from tests import test_bl_multires as M
from hindsight.bl import multires, prefs, runtime
C = bpy.context; real, spent = multires.begin_visit, []


def timed(ob):
    t = time.perf_counter(); real(ob); spent.append(time.perf_counter() - t)


multires.begin_visit = timed
for lv in map(int, sys.argv[2:]):
    H.fresh(); prefs.FORCE["record_multires"] = True; multires.SETTLE[0] = 0.0
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=17); ob = C.active_object; ob.modifiers.new("Multires", "MULTIRES")
    for _ in range(lv): bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    C.scene.hindsight.use_global = True
    H.enter(ob, "SCULPT"); runtime._tick_once(); H.enter(ob, "OBJECT"); runtime._tick_once()
    for s in (1, 2, 3): M.visit(ob, s)
    out = []
    for mode in ("OBJECT", "SCULPT"):
        for final in (True, False):
            for p in (1, 2, 1, 2):
                H.enter(ob, mode); runtime._tick_once(); spent.clear()
                t = time.perf_counter(); runtime.goto(C, p, final=final); t = time.perf_counter() - t
                out.append((mode, "end" if final else "drag", ob.mode, round(t * 1000), "begin_visit", len(spent), round(sum(spent) * 1000)))
    n = len(ob.evaluated_get(C.evaluated_depsgraph_get()).data.vertices)
    print("ML level", lv, "points", n, "list", runtime.scrub_info(C)["len"], "ms per move:", *[out[i] for i in (1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15)], flush=True)
