import os, sys, time
import bpy, hindsight
sys.path.insert(0, os.path.dirname(os.path.dirname(hindsight.__file__)))
import tests.harness as H
from tests import t1_gate_lib as L
from tests.t1_real_undo import RealUndo
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, prefs, runtime
print("PRODUCT", hindsight.__file__)
H.fresh()
prefs.FORCE["record_scope"] = "EVERYTHING"
me = H.make_mesh(8, name="O").data
for i in range(500):
    o = bpy.data.objects.new(f"P{i}", me.copy())
    bpy.context.scene.collection.objects.link(o)
L.track_all()
datarec.finish_operation("set up")
look()
u = RealUndo()
def everyone():
    for i in range(500):
        bpy.data.objects[f"P{i}"].location.x += 1
u.op("all", everyone); look()
for k in range(6):
    u.op("one", lambda: setattr(bpy.data.objects["P7"], "location", (0, k + 1, 0))); look()
t = [0]
start, end = (lambda *a: t.__setitem__(0, time.perf_counter())), (lambda *a: ms.append((time.perf_counter() - t[0]) * 1000))
ms = []
bpy.app.handlers.undo_post.insert(0, start); bpy.app.handlers.undo_post.append(end)
for k in range(5):
    bpy.ops.ed.undo(); look()
h = runtime.history_of(bpy.data.objects["P7"])
print("RESULT histories", len(runtime.reg().histories), "marker", h.cursor, "of", len(h.entries), "ms", [round(x, 1) for x in ms], "middle", round(sorted(ms)[len(ms) // 2], 1))
sys.stdout.flush(); os._exit(0)
