"""60 frames of a drag, 1,000 objects, Global and own; both trees in turn, 3 rounds. RESULT ms: slowest, median, press, release"""
import os, sys, subprocess
if len(sys.argv) < 2:
    for r in range(3):
        for w, e in ((os.environ["HS_W"], os.environ["HS_ENG"]), (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
            print("\n".join(l for l in subprocess.run([sys.executable, __file__, w], env=dict(os.environ, PYTHONPATH=w + os.pathsep + e), capture_output=True, text=True).stdout.splitlines() if "RESULT" in l), flush=True)
    os._exit(0)
sys.path.insert(0, sys.argv[1])
import time, statistics, importlib.util, bpy, hindsight, tests.harness, tests.t1_gate_lib
sp = importlib.util.spec_from_file_location("er", os.path.join(os.environ["HS_W"], "tests", "test_bl_evening_rest.py")); T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import datarec, runtime
print("RESULT", hindsight.__file__); datarec._now = lambda: T.CLOCK[0]
D, C = bpy.data, bpy.context
T.seeded(1); T.H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"
o = T.H.make_mesh(500, name="O")
for i in range(999): x = D.objects.new(f"e{i}", o.data if i % 2 else None); C.scene.collection.objects.link(x)
C.view_layer.update(); T.L.track_all(); datarec.finish_operation("s"); T.look(); C.view_layer.objects.active = o
def mv(): D.objects["O"].location.x += 1
def many():
    for i in range(0, 999, 9): D.objects[f"e{i}"].location.z += 1
for i in range(60): T.act(many if i % 6 == 0 else mv)
def ms(f): t = time.perf_counter(); f(); C.view_layer.update(); return 1000 * (time.perf_counter() - t)
for g in (True, False):
    C.scene.hindsight.use_global = g; T.look(); n = int(runtime.scrub_info(C)["len"]); d = T.scrubber._Drag(None, runtime.scrub_info(C)); T.scrubber.pos_from_x = lambda x, lay, k: x
    clk = [0.0]; T.scrubber._clock = lambda: clk[0]
    press = ms(lambda: d.begin(C, n - 1)); fr = []
    for i in range(60): clk[0] += 1; k = round((n - 1) * abs(1 - i / 30)); fr.append(ms(lambda: d.move(C, k)))
    rel = ms(lambda: d.end(C)); T.look(); runtime.goto(C, n); T.look()
    print("RESULT ms", "Global" if g else "own", "steps", n, "slowest", round(max(fr), 1), "median", round(statistics.median(fr), 1), "press", round(press, 1), "release", round(rel, 1), flush=True)
os._exit(0)
