"""ev12_price.py N : ms at the end of ONE final jump with N objects: global over a move, own of an object, own of the scene. Median of 21."""
import json, os, statistics, sys, time
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime
N = int(sys.argv[1]); H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; S = bpy.context.scene
me = H.make_mesh(8, name="O") or bpy.data.objects["O"].data; me = bpy.data.objects["O"].data
for i in range(N - 1): S.collection.objects.link(bpy.data.objects.new(f"X{i}", me if i % 2 else bpy.data.meshes.new(f"M{i}")))
for i in range(50): m = bpy.data.materials.new(f"K{i}"); m.use_fake_user = True; bpy.data.texts.new(f"T{i}").write("x" * 200)
bpy.context.view_layer.update(); L.track_all(); datarec.finish_operation("set up"); O = bpy.data.objects["O"]
def act(f, n): f(); O.update_tag(); S.update_tag(); bpy.context.view_layer.update(); datarec.tick(flush=True); datarec.finish_operation(n)
for i in range(4):
    act(lambda: setattr(O, "location", (i + 1, 0, 0)), "move"); act(lambda: setattr(S.render, "resolution_x", 500 + i), "res")
S.hindsight.use_global = True
def ms(f, a, b):
    r = []
    for k in range(21): t = time.perf_counter(); f(a if k % 2 else b); r.append((time.perf_counter() - t) * 1000); bpy.context.view_layer.update()
    return round(statistics.median(r), 1), round(max(r), 1)
g = len(runtime._groups(runtime._visible_uids())); H_ = lambda x: next(h for h in runtime.reg().histories.values() if h.members and idmap.find(h.members[0]) == x)
out = {"n": N, "global": ms(lambda p: runtime.global_goto(bpy.context, p), g, g - 2), "drag": ms(lambda p: runtime.global_goto(bpy.context, p, final=False), g, g - 2)}
S.hindsight.use_global = False
for name, x in (("object", O), ("scene", S)): h = H_(x); e = len(h.entries); out[name] = ms(lambda p: runtime._goto_history(h, p, True), e, e - 1)
print("RESULT", json.dumps(out), flush=True); os._exit(0)
