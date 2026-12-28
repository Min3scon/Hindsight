"""Acts in which the guard must say nothing: each shape comes back to the bit, no word."""
import json, os, sys, tempfile
W = sys.argv[1]; sys.path[:0] = [W]
import numpy as np, bpy, hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
print("RESULT product", hindsight.__file__, bpy.app.version_string)
C = bpy.context
def get(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", a); return a
def look(): runtime._tick_once(); datarec.tick(); C.view_layer.update()
def put(o, a): o.data.vertices.foreach_set("co", a); o.data.update(); o.update_tag(); C.view_layer.update()
def stroke(o, i, k=.01):
    a = get(o); a[i * 30:i * 30 + 60] += k; put(o, a); L.tick_like("stroke"); look()
def case(name, f):
    L.fresh_scene(); [bpy.data.objects.remove(o) for o in list(bpy.data.objects)]
    o = H.make_mesh(400, name="A"); C.view_layer.objects.active = o; o.select_set(True); L.track_all(); L.tick_like("base"); look()
    try: f(o)
    except Exception as e: print("RESULT", name, "ERROR", repr(e)[:200], flush=True); return
    for again in ("", " reopened"):
        o = bpy.data.objects["A"]; h = runtime.history_of(o); n = len(h.entries); seen = {n: get(o)}; ids = [e.seq for e in h.entries]
        for turn in (1, 2):
            for p in [*range(n, -1, -1), *range(n + 1), 0, n]:
                runtime.goto(C, p); look(); g = get(bpy.data.objects["A"]); w = seen.setdefault(p, g)
                if g.tobytes() != w.tobytes(): print("RESULT", name + again, "OTHER at", p, "of", n, flush=True)
        print("RESULT", name + again, "steps", n, "same steps", [e.seq for e in runtime.history_of(bpy.data.objects["A"]).entries] == ids, "wrong", getattr(h, "wrong", None), flush=True)
        if not again:
            p = os.path.join(tempfile.mkdtemp(), "a.blend"); bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); C.view_layer.update(); look()
            stroke(bpy.data.objects["A"], 3)
def script(o):
    stroke(o, 1); stroke(o, 2); runtime.goto(C, 1); a = get(o); a[90:99] += 1; put(o, a); runtime.goto(C, 2); look(); stroke(o, 4)
def thousand(o):
    stroke(o, 1); put(o, get(o) * 1000); L.tick_like("scale"); look(); stroke(o, 2, 5); put(o, get(o) / 1000); L.tick_like("scale"); look(); put(o, get(o) * 1e7); L.tick_like("scale"); look()
def tiny(o):
    put(o, get(o) * 1e-4); L.tick_like("scale"); look(); stroke(o, 1, 1e-6); stroke(o, 2, 1e-6); put(o, get(o) * 1e4); L.tick_like("scale"); look()
def keys(o):
    stroke(o, 1); o.shape_key_add(name="Basis"); k = o.shape_key_add(name="K"); L.tick_like("key"); look(); k.data[3].co.z += 1; L.tick_like("key"); look(); k.value = .5; L.tick_like("v"); look(); stroke(o, 2)
def paused(o):
    stroke(o, 1); u = runtime.obj_uid(o); runtime.reg().paused.add(u) if hasattr(runtime.reg(), "paused") else bpy.ops.hindsight.pause(); stroke(o, 2); runtime.reg().paused.discard(u) if hasattr(runtime.reg(), "paused") else bpy.ops.hindsight.pause(); look(); stroke(o, 3)
def native(o):
    bpy.ops.ed.undo_push(message="s"); stroke(o, 1); bpy.ops.ed.undo_push(message="1"); stroke(o, 2); bpy.ops.ed.undo_push(message="2"); bpy.ops.ed.undo(); C.view_layer.update(); look(); stroke(bpy.data.objects["A"], 5)
def multires(o):
    m = o.modifiers.new("M", "MULTIRES"); bpy.ops.object.multires_subdivide(modifier="M"); L.tick_like("m"); look(); stroke(o, 1); bpy.ops.object.multires_subdivide(modifier="M"); L.tick_like("m"); look(); stroke(o, 2)
def dyntopo(o):
    stroke(o, 1); bpy.ops.object.mode_set(mode="SCULPT"); bpy.ops.sculpt.dynamic_topology_toggle(); bpy.ops.sculpt.dynamic_topology_toggle(); bpy.ops.object.mode_set(mode="OBJECT"); L.tick_like("d"); look(); stroke(o, 2)
def nan(o):
    stroke(o, 1); a = get(o); a[5] = np.nan; put(o, a); L.tick_like("nan"); look(); stroke(o, 2); a = get(o); a[5] = 0; put(o, a); L.tick_like("nan"); look()
def masks(o):
    stroke(o, 1); g = o.vertex_groups.new(name="G"); g.add([1, 2, 3], .5, "REPLACE"); L.tick_like("w"); look(); c = o.data.color_attributes.new("C", "FLOAT_COLOR", "POINT"); c.data[2].color = (1, 0, 0, 1); L.tick_like("c"); look(); g.add([2], .7, "REPLACE"); L.tick_like("w"); look(); stroke(o, 2)
for f in (script, thousand, tiny, keys, paused, native, multires, dyntopo, nan, masks): case(f.__name__, f)
os._exit(0)
