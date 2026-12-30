# mv_s.py : the time of a save of a file of about 50 MB, the base and ours, three times each, in turn
import os, subprocess, sys, tempfile, time
if len(sys.argv) == 1:
    for _ in range(2):
        for w, e in (("HS_BASE", "HS_BASE_ENG"), ("HS_W", "HS_ENG")):
            t = os.environ[w]
            env = dict(os.environ, PYTHONPATH=t + os.pathsep + os.environ[e], BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
            r = subprocess.run([sys.executable, os.path.abspath(__file__), w], env=env, cwd=t, capture_output=True, text=True)
            print([l for l in r.stdout.splitlines() if l.startswith("ML")] or (r.stdout + r.stderr)[-500:], flush=True)
    sys.exit(0)
sys.path.insert(0, os.getcwd())
import bpy, tests.harness as H
from hindsight.bl import prefs, runtime, datarec
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
bpy.ops.mesh.primitive_grid_add(x_subdivisions=900, y_subdivisions=900); o = bpy.context.object
def tick(): bpy.context.view_layer.update(); runtime._tick_once(); datarec.tick()
tick(); p = tempfile.mkdtemp() + "/a.blend"; bpy.ops.wm.save_as_mainfile(filepath=p); times = []
for i in range(3):
    o.location.x = i + 1.0; tick(); t = time.perf_counter(); bpy.ops.wm.save_mainfile(filepath=p); times.append(round((time.perf_counter() - t) * 1000))
print("ML SAVE", sys.argv[1], bpy.app.version_string[:3], "MB", os.path.getsize(p) // 1000000, "ms", times); sys.stdout.flush(); os._exit(0)
