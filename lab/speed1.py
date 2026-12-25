"""speed1.py SCENE: plain (1,000 objects + 200 materials with nodes) or drivers (that + 1,000 drivers). RESULT name ms (median)"""
import os, sys, time, statistics as st, tempfile
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
C, D = bpy.context, bpy.data
DRV = sys.argv[1] == "drivers"
def tick(): runtime._tick_once(); datarec.tick()
def timer(n=3):
    for _ in range(n): C.view_layer.update(); tick()
def ms(f):
    t = time.perf_counter(); f(); return (time.perf_counter() - t) * 1000
def out(n, ts): print("RESULT", n, f"{st.median(ts):.3f}", flush=True)
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
bpy.ops.mesh.primitive_cube_add(); C.object.name = "E"
mats = []
for i in range(200):
    m = D.materials.new(f"M{i}"); m.use_nodes = m.use_nodes or True
    for n in ("Value", "Math", "RGB", "VectorMath", "SeparateXYZ"): m.node_tree.nodes.new("ShaderNode" + n)
    mats.append(m)
obs = []
for i in range(1000):
    me = D.meshes.new(f"O{i}"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)]); me.materials.append(mats[i % 200])
    o = D.objects.new(f"O{i}", me); o.location = (i % 40, i // 40, 0); C.scene.collection.objects.link(o)
    o.modifiers.new("Bevel", "BEVEL"); obs.append(o)
C.view_layer.update(); datarec.set_file_tracked(True); timer(); datarec.finish_operation("Start"); timer()
def drive(i, p, k=-1):
    f = i.driver_add(p, k); v = f.driver.variables.new(); v.name = "far"; v.type = "TRANSFORMS"; v.targets[0].id = D.objects["E"]; f.driver.expression = "far+0.5"
if DRV:
    for i in range(400): drive(obs[i], "location", 0)
    for i in range(400): drive(obs[i], 'modifiers["Bevel"].width')
    for m in mats: drive(m.node_tree, 'nodes["Value"].outputs[0].default_value')
    C.view_layer.update(); datarec.finish_operation("Drive"); timer()
timer(5)
def steps(): return sum(len(h.entries) for h in runtime.reg().all())
def pos():
    vis = runtime._visible_uids(); return runtime._gpos(vis, runtime._groups(vis))
out("rest", [ms(tick) for _ in range(60)])
def change(fn, n, name):
    ts = []
    for i in range(n):
        s = steps(); fn(i); C.view_layer.update()
        ts.append(ms(lambda: datarec.finish_operation("Move"))); timer(2)
        assert steps() > s, (name, i)
    out(name, ts)
D.materials["M7"].node_tree.nodes["Math"].inputs[0].default_value = 9; C.view_layer.update(); datarec.finish_operation("First"); timer()
change(lambda i: setattr(D.objects["O5"].location, "y", D.objects["O5"].location.y + 1), 20, "change")
change(lambda i: setattr(D.materials["M7"].node_tree.nodes["Math"].inputs[0], "default_value", i + 1.), 10, "node")
change(lambda i: setattr(D.objects["E"].location, "z", i + 1.), 10, "target")
C.view_layer.objects.active = D.objects["O5"]
h = runtime.history_of(D.objects["O5"]); n = len(h.entries); s0 = steps(); ts = []
for i in range(10):
    ts.append(ms(lambda: (runtime.goto(C, n - 1 - i % 2), C.view_layer.update()))); timer(1)
runtime.goto(C, n); timer(); assert steps() == s0
out("slider", ts)
f = os.path.join(tempfile.mkdtemp(), "x.blend"); bpy.ops.wm.save_as_mainfile(filepath=f)
ts = []
for _ in range(4):
    def load(): bpy.ops.wm.open_mainfile(filepath=f); timer(2)
    ts.append(ms(load))
out("open", ts[1:])
bpy.ops.object.select_all(action="DESELECT")
for o in D.objects: o.select_set(True)
bpy.ops.object.duplicate(); C.view_layer.update(); out("copy1000", [ms(lambda: datarec.finish_operation("Duplicate"))])
print("RESULT steps", steps(), flush=True); os._exit(0)
