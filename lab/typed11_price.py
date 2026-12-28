import os, statistics, sys, time
sys.path[:0] = [os.getcwd(), os.getcwd() + "/tests"]
import bpy, hindsight
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime; globaltl = runtime.globaltl
N, HID, PARTS = int(sys.argv[1]), sys.argv[2] == "hidden", len(sys.argv) > 3
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; C = bpy.context; C.scene.hindsight.use_global = True; datarec.set_file_tracked(True)
bpy.ops.mesh.primitive_cube_add(); vis = C.object
for k in range(N):
    o = bpy.data.objects.new("e%d" % k, None); C.scene.collection.objects.link(o); o.hide_viewport = HID
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def ms(f): t = time.perf_counter(); f(); return round((time.perf_counter() - t) * 1000, 1)
def med(f, n=5): return statistics.median(ms(f) for _ in range(n))
tick(); datarec.finish_operation("Start"); tick()
def move(): bpy.context.view_layer.objects.active.location.x += 1; bpy.context.view_layer.update()
def step(): move(); datarec.finish_operation("M"); tick(); bpy.ops.ed.undo_push(message="M")
F = os.path.join(bpy.app.tempdir, "p.blend"); out = {}
C.view_layer.objects.active = vis
step(); step(); step(); step()
n = len(runtime._groups(runtime._visible_uids())); go = lambda k: runtime.goto(bpy.context, k)
go(n - 1); go(n); out["jump"] = statistics.median([ms(lambda: go(n - 1 - k % 2 * -1)) for k in range(8)]); go(n)
out["update"] = med(move, 40); tick(); datarec.finish_operation("M"); tick(); bpy.ops.ed.undo_push(message="M"); move(); datarec.finish_operation("M"); tick(); bpy.ops.ed.undo_push(message="M")
part = {}
def wrap(m, name):
    f = getattr(m, name)
    def g(*a, **k):
        t = time.perf_counter()
        try: return f(*a, **k)
        finally: part[name] = round(part.get(name, 0) + (time.perf_counter() - t) * 1000, 1)
    setattr(m, name, g)
if PARTS:
    for m, x in ((datarec, "marked"), (datarec, "look"), (datarec, "_on_undo"), (runtime, "_groups"), (runtime, "_visible_uids"), (globaltl, "transition")):
        if hasattr(m, x): wrap(m, x)
out["undo"] = ms(bpy.ops.ed.undo); p1 = dict(part); part.clear(); tick(); part.clear()
out["redo"] = ms(bpy.ops.ed.redo); tick(); part.clear(); go(n); p2 = dict(part)
if not PARTS: move(); out["save"] = ms(lambda: bpy.ops.wm.save_as_mainfile(filepath=F))
print("RESULT price", N, sys.argv[2], os.path.dirname(hindsight.__file__)[-22:], out, p1, p2, flush=True); os._exit(0)
