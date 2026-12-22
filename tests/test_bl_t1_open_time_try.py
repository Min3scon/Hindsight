"""How long opening takes after a change outside, 5,000 objects: this branch and the one below it, in turns."""
import os, subprocess, sys
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
import bpy

if not os.environ.get("HS_TIME_ROOT"):
    import shutil, tempfile
    old = os.path.join(tempfile.mkdtemp(prefix="hs_time_"), "old")
    shutil.copytree(ROOT, old, ignore=shutil.ignore_patterns(".git", ".tmp", "unity", "docs"))
    for n in ("runtime", "datarec", "adapters/scene"):
        shutil.copyfile(os.path.join(ROOT, "tests", f"below_{os.path.basename(n)}.py.txt"), os.path.join(old, "hindsight", "bl", f"{n}.py"))
    found = {}
    for turn in range(3):
        for name, root in (("this", ROOT), ("below", old)):
            exe = bpy.app.binary_path or sys.executable
            cmd = [exe, "-b", "--factory-startup", "--python", __file__] if bpy.app.binary_path else [exe, __file__]
            r = subprocess.run(cmd, env={**os.environ, "HS_TIME_ROOT": root}, capture_output=True, text=True, timeout=400)
            lines = [x for x in r.stdout.splitlines() if x.startswith("TIME")]
            print(name, turn, lines or (r.stdout[-1500:], r.stderr[-1500:]), flush=True)
            found.setdefault(name, []).extend(float(x) for ln in lines for x in ln.split()[1:4])
    print("OPENING", {k: f"{min(v):.2f}" for k, v in found.items() if v}, found, flush=True)
    print("PASS timing" if len(found) == 2 and all(found.values()) else "FAIL timing", flush=True)
    os._exit(0 if len(found) == 2 and all(found.values()) else 1)

sys.path.insert(0, os.environ["HS_TIME_ROOT"])
import tempfile, time
import hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from hindsight.bl import runtime
from hindsight.core.types import SETTINGS
assert os.path.abspath(hindsight.__file__).startswith(os.path.abspath(os.environ["HS_TIME_ROOT"])), hindsight.__file__
C = bpy.context
L.fresh_scene()
me = bpy.data.meshes["Cube"]
for i in range(5000):
    C.scene.collection.objects.link(bpy.data.objects.new(f"many{i}", me.copy()))
L.track_all()
runtime.reg().preserve_modes = False
SETTINGS.crash_recovery = 'LAST_SAVED'
runtime.set_global(C, True)
for _ in range(2):
    o = T.translate("A", (1, 0, 0)); o.run(); L.tick_like(o.label)
n = len(runtime._groups(runtime._visible_uids()))
runtime.global_goto(C, n - 1)
path = os.path.join(tempfile.mkdtemp(prefix="hs_time_"), "many.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
hindsight.unregister(); H._registered[0] = False
bpy.ops.wm.open_mainfile(filepath=path)
bpy.data.objects["A"].location.x += 7
bpy.ops.wm.save_as_mainfile(filepath=path)
hindsight.register(); H._registered[0] = True
took = []
for _ in range(3):
    t = time.perf_counter()
    bpy.ops.wm.open_mainfile(filepath=path)
    took.append(time.perf_counter() - t)
vis = runtime._visible_uids(); g = runtime._groups(vis)
print("TIME", *(f"{x:.2f}" for x in took), "at", runtime._gpos(vis, g), "of", len(g), flush=True)
os._exit(0)
