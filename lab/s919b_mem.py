"""What a pause gives back of a remeshed mesh's baseline: ours|base, VERIFY 1|0. Real timers played for 6 s."""
import os, sys, time, json
tree, verify = sys.argv[-2:]
os.environ["HINDSIGHT_VERIFY"] = "1" if verify == "1" else ""
W, E = ("HS_BASE", "HS_BASE_ENG") if tree == "base" else ("HS_W", "HS_ENG")
W, E = os.environ[W], os.environ[E]
bad = {os.path.abspath(os.environ[k]) for k in ("HS_W", "HS_ENG", "HS_BASE", "HS_BASE_ENG") if os.environ.get(k)}
sys.path[:] = [W, os.path.join(W, "bench", "scenarios"), E] + [p for p in sys.path if os.path.abspath(p or ".") not in bad]
import bpy
import hindsight, tests.harness as H, _common as K
from hindsight.bl import runtime, datarec
from hindsight.core import step, topopack
BL = K.load_bench_module("bench_bl")
rss = lambda: round(int(open("/proc/self/statm").read().split()[1]) * 4096 / 2**20)
mb = lambda n: round(n / 2**20, 1)
print("RESULT tree", tree, hindsight.__file__, bpy.app.version_string, "VERIFY", step.VERIFY, flush=True)
H.fresh()
bpy.ops.mesh.primitive_monkey_add()
ob = bpy.context.active_object
for r in range(5):
    H.enter(ob, "OBJECT")
    ob.data.remesh_voxel_size = 0.0045 + 0.0001 * (r % 2)
    with bpy.context.temp_override(object=ob, active_object=ob):
        bpy.ops.object.voxel_remesh()
    H.enter(ob, "SCULPT")
    BL.Stroker(ob).stroke_commit()
    st = runtime._STATES[runtime.obj_uid(ob)]
    a, worst, end = st.nbytes(), 0.0, time.monotonic() + 6
    while time.monotonic() < end:
        t = time.perf_counter(); runtime.tick(); datarec.tick(); worst = max(worst, time.perf_counter() - t)
        time.sleep(0.02)
    print("RESULT round", r, json.dumps({"verts": len(ob.data.vertices), "baselines": len(runtime._STATES), "before_mb": mb(a),
          "after_pause_mb": mb(st.nbytes()), "packed": st.is_packed(), "worst_tick_ms": round(worst * 1000), "rss_mb": rss()}), flush=True)
arr = st.arrays
for k in topopack.TOPO_KEYS:
    if k in arr:
        t = time.perf_counter(); p = topopack.pack_array(arr[k]); t = time.perf_counter() - t
        print("RESULT array", k, "mb", mb(arr[k].nbytes), "->", mb(len(p[0])), "main thread ms", round(t * 1000), flush=True)
print("RESULT END", flush=True)
H.finish(0)
