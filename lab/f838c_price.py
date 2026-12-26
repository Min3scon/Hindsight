"""f838c_price.py STEPS OBJECTS OTHERS: both trees in turn, five times, each in its own process."""
import os, sys, subprocess, re
if len(sys.argv) == 4:
    for r in range(5):
        for k in ("HS_BASE", "HS_W"):
            e = {**os.environ, "F838_T": os.environ[k], "PYTHONPATH": os.environ[k] + os.pathsep + os.environ[k + "_ENG" if k == "HS_BASE" else "HS_ENG"]}
            p = subprocess.run([sys.executable, os.path.abspath(__file__), *sys.argv[1:], k], env=e, capture_output=True, text=True, errors="replace")
            print("\n".join(l for l in (p.stdout + p.stderr).splitlines() if "RESULT" in l or "Error" in l), "exit", p.returncode, flush=True)
    sys.exit(0)
steps, objs, others, tree = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
W = os.environ["F838_T"]; sys.path.insert(0, W); sys.argv = sys.argv[:1]
import time, gc, importlib.util, bpy, hindsight
import tests.harness as H
sp = importlib.util.spec_from_file_location("T817", W + "/tests/test_bl_kinds_saved.py")
T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import persistence as ps, runtime, idmap
from hindsight.core.types import Entry
D, C = bpy.data, bpy.context
def out(*a): print("RESULT", tree, *a, flush=True)
T.begin("armature"); sc = C.scene.collection.objects
for i in range(objs): sc.link(D.objects.new(f"o{i}", D.lights.new(f"l{i}", "POINT") if i % 2 else None))
T.tick(); T.L.tick_like("All"); T.tick()
for n in range(60):
    if n % 2: D.objects.remove(D.objects[f"x{n - 1}"])
    else: sc.link(D.objects.new(f"x{n}", None))
    runtime._tick_once(); T.datarec.tick(); T.L.tick_like("s")
T.tick(); ps._drain_packer(); T.go(0)
h = max(runtime.reg().all(), key=lambda h: len(h.entries))
src = [e for e in h.entries if e.kind == runtime.DATA][-20:]
for e in h.entries:
    if e.step is not None: e.pack(ps._codec())
while len(h.entries) < steps:
    e = src[len(h.entries) % len(src)]; h.entries.append(Entry(blob=bytes(bytearray(e.blob)), meta=dict(e.meta)))
real, inner = ps._hold_unused, [0.0]
def timed(text): t = time.perf_counter(); real(text); inner[0] = time.perf_counter() - t
ps._hold_unused = timed
p = os.path.join(T.FOLDER, "m.blend")
def saves(what, n=3):
    ts, ins = [], []; gc.collect()
    for _ in range(n):
        t = time.perf_counter(); bpy.ops.wm.save_as_mainfile(filepath=p); ts.append(round(1000 * (time.perf_counter() - t))); ins.append(round(1000 * inner[0]))
    out(what, "| save ms first", ts[0], "median", sorted(ts)[n // 2], "| in the function first", ins[0], "median", sorted(ins)[n // 2], "| KB", os.path.getsize(p) >> 10)
out(os.path.dirname(hindsight.__file__), "steps", len(h.entries))
saves("slider at 0")
for i in range(others):
    d = [lambda: D.materials.new("u"), lambda: D.node_groups.new("u", "ShaderNodeTree"), lambda: D.images.new("u", 4, 4), lambda: D.textures.new("u", "CLOUDS")][i % 4]()
    idmap.uid_of(d, create=True)
saves(f"and {others} others unused")
out("steps", len(h.entries), "materials", len(D.materials))
os._exit(0)
