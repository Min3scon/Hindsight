import os, statistics, sys, time
sys.path[:0] = [os.getcwd(), os.getcwd() + "/tests"]
import bpy, hindsight
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; C = bpy.context; C.scene.hindsight.use_global = True; datarec.set_file_tracked(True)
bpy.ops.mesh.primitive_cube_add(); vis = C.object
for k in range(5000):
    o = bpy.data.objects.new("e%d" % k, None); C.scene.collection.objects.link(o); o.hide_viewport = True
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def ms(f): t = time.perf_counter(); f(); return round((time.perf_counter() - t) * 1000, 1)
tick(); datarec.finish_operation("Start"); tick()
def move(): bpy.context.view_layer.objects.active.location.x += 1; bpy.context.view_layer.update()
F = os.path.join(bpy.app.tempdir, "p.blend"); save = lambda: bpy.ops.wm.save_as_mainfile(filepath=F)
save(); out = {}
C.view_layer.objects.active = vis
out["drag"] = statistics.median(ms(move) for _ in range(40)); out["tick"] = ms(tick); datarec.finish_operation("M"); tick()
out["save"] = ms(save); move(); datarec.finish_operation("M"); tick(); bpy.ops.ed.undo_push(message="M")
move(); datarec.finish_operation("M"); tick(); bpy.ops.ed.undo_push(message="M"); out["undo"] = ms(bpy.ops.ed.undo); tick()
n = len(runtime._groups(runtime._visible_uids())); out["jump"] = ms(lambda: runtime.goto(bpy.context, n - 1)); out["jump2"] = ms(lambda: runtime.goto(bpy.context, n))
print("RESULT price", bpy.app.version_string, os.path.dirname(hindsight.__file__)[-30:], out, flush=True); os._exit(0)
