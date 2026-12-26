"""200 keys on a material's own value (and 200 on its node), 500 objects: ms of an operation, of a tick, of opening."""
import os, statistics, sys, tempfile, time
sys.path.insert(0, os.environ["PYTHONPATH"].split(";")[0])
import bpy, hindsight
import tests.test_bl_driver_back as T
from hindsight.bl import runtime, datarec
C, D = bpy.context, bpy.data
print("hindsight:", hindsight.__file__, bpy.app.version_string)
T.scene(True); me = D.objects["B"].data; p = D.materials["Paint"]; me.materials.append(p)
for i in range(500):
    o = D.objects.new(f"O{i}", me); o.location.x = i; C.scene.collection.objects.link(o)
for f in range(200):
    p.metallic = f / 200; p.keyframe_insert("metallic", frame=f)
T.done("Made"); T.done("Made")
def ms(fn, n=15):
    t = []
    for i in range(n):
        a = time.perf_counter(); fn(i); t.append((time.perf_counter() - a) * 1000)
    return round(statistics.median(t), 2)
def move(i): D.objects["A"].location.z = i + 1; T.done("Move")
def paint(i): p.roughness = (i + 1) / 20; T.done("Paint")
def tick(i): runtime._tick_once(); datarec.tick()
out = {"move": ms(move), "paint": ms(paint), "tick": ms(tick)}
f = os.path.join(tempfile.mkdtemp(), "p.blend"); bpy.ops.wm.save_as_mainfile(filepath=f)
def load(i): bpy.ops.wm.open_mainfile(filepath=f); C.view_layer.update(); runtime._tick_once()
out["open"] = ms(load, 5)
print("RESULT", out); sys.stdout.flush(); os._exit(0)
