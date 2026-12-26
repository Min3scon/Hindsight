import faulthandler, gc, os, sys; faulthandler.enable()
WT = os.environ["F899_WT"]; sys.path.insert(0, WT)
import bpy, tests.harness as H, hindsight
from hindsight.bl import datarec, prefs, runtime
C, D = bpy.context, bpy.data
print("RESULT", hindsight.__file__, bpy.app.version_string, flush=True)
P = 'nodes["Value"].outputs[0].default_value'
def done(l):
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); datarec.finish_operation(l); C.view_layer.update()
def mat(n):
    m = D.materials.new(n); m.use_nodes = True; m.node_tree.nodes.new("ShaderNodeValue")
    m.node_tree.keyframe_insert(P, frame=1); m.node_tree.nodes["Value"].outputs[0].default_value = 1; m.node_tree.keyframe_insert(P, frame=20)
    m.node_tree.animation_data.action.use_fake_user = True; return m
def junk():
    gc.collect(); [D.materials.new("J") for i in range(200)]; gc.collect()
def size(): return (runtime.scrub_info(C) or {"len": 0})["len"]
def slide():
    n = size()
    for p in [*range(n, -1, -1), *range(n + 1)]: runtime.goto(C, p); done("Look")
def begin(k=12):
    H.fresh(); C.preferences.edit.use_global_undo = True
    for i in range(k):
        bpy.ops.mesh.primitive_cube_add(size=1, location=(i, 0, 0)); C.object.name = "O%d" % i
        C.object.data.materials.append(mat("M%d" % i))
    a = D.materials["M0"].node_tree.animation_data        # half of them share one slot
    for i in range(1, k // 2):
        b = D.materials["M%d" % i].node_tree.animation_data; b.action = a.action
        if hasattr(a, "action_slot"): b.action_slot = a.action_slot
    prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True; datarec.set_file_tracked(True); done("Start")
def move():
    for i in range(3): D.objects["O%d" % i].location.z += 1; done("Move")
def delete(): [D.materials.remove(D.materials["M%d" % i]) for i in range(1, 12, 2)]
def way(name, fn):
    begin(); fn(); junk(); done(name); move(); slide(); print("RESULT way", name, size(), flush=True)
def undo():
    bpy.ops.ed.undo_push(message="a"); delete(); junk(); done("del"); bpy.ops.ed.undo_push(message="b")
    for op in (bpy.ops.ed.undo, bpy.ops.ed.redo) * 2: op(); gc.collect(); done("Undo")
def purge():
    [D.objects.remove(D.objects["O%d" % i]) for i in range(6, 12)]; done("ob"); bpy.ops.outliner.orphans_purge(do_recursive=True)
def lib():
    f = os.environ["F899_LIB"]; D.libraries.write(f, {D.materials["M3"]})
    with D.libraries.load(f, link=True) as (s, t): t.materials = s.materials
    D.objects["O4"].data.materials.append(t.materials[0]); done("link"); D.libraries[0].reload(); junk(); done("reload")
def scene():
    s = D.scenes.new("S2"); s.keyframe_insert("gravity", frame=1); done("scene"); D.scenes.remove(s)
def single():
    D.objects["O1"].data = D.objects["O0"].data; done("share"); C.view_layer.objects.active = D.objects["O1"]; D.objects["O1"].select_set(True)
    bpy.ops.object.make_single_user(object=True, obdata=True, material=True, animation=True); done("single"); delete()
for n, f in (("delete", delete), ("undo", undo), ("purge", purge), ("lib", lib), ("scene", scene), ("single", single)): way(n, f)
print("RESULT over", flush=True); sys.stdout.flush(); os._exit(0)
