"""N keyed objects: opening, frame change, a jump over a collection's exclude. HS_T: the tree measured."""
import importlib.util, os, statistics, sys, tempfile, time
sys.path.insert(0, os.environ["HS_T"])
import hindsight, bpy
from hindsight.bl import datarec, runtime
s = importlib.util.spec_from_file_location("kbh", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kbh_tests.py")); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
N = int(sys.argv[1]); C, D = bpy.context, bpy.data; idb, path, hand = m.ready(); me = D.objects["Cube"].data
for i in range(N):
    o = D.objects.new("o%d" % i, me); C.scene.collection.objects.link(o)
    for f in (1, 21): o.location = (i, f, f); o.keyframe_insert("location", frame=f)
col = D.collections.new("Out"); C.scene.collection.children.link(col); ob = D.objects["Cube"]
for c in list(ob.users_collection): c.objects.unlink(ob)
col.objects.link(ob); datarec.set_file_tracked(True); m.timer(); m.frame(3)
def ms(f): a = time.perf_counter(); f(); return (time.perf_counter() - a) * 1000
def out(v): C.view_layer.layer_collection.children["Out"].exclude = v; C.view_layer.update(); bpy.ops.ed.undo_push(message="x"); m.timer(); datarec._RECENT.clear()
fr = [ms(lambda: C.scene.frame_set(f)) for f in range(1, 21)]; m.timer()
n0 = len(m.steps()); out(True); m.frame(3); out(False); n = len(m.steps()); j = []
for _ in range(3):
    for p in (n - 1, n): j.append(ms(lambda: (runtime.goto(C, p), m.timer())))
p = os.path.join(tempfile.mkdtemp(), "x.blend"); bpy.ops.wm.save_as_mainfile(filepath=p)
def ticks():
    for _ in range(3): runtime._tick_once(); datarec.tick()
op = [(ms(lambda: bpy.ops.wm.open_mainfile(filepath=p)), ms(ticks)) for _ in range(3)]
print("RESULT", bpy.app.version_string[:3], hindsight.__file__.replace(chr(92), "/").split("/hindsight/")[0][-8:], N, "steps", n - n0, "frame %.2f jump %.0f open %.0f ticks after %.0f" % (statistics.median(fr), statistics.median(j), statistics.median(x[0] for x in op), statistics.median(x[1] for x in op))); sys.stdout.flush(); os._exit(0)
