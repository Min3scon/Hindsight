"""python h817_a.py TREE name ... : one line per scenario"""
import sys, os, importlib.util, contextlib, io, traceback
tree = sys.argv[1]; names = sys.argv[2:]
sys.path.insert(0, tree); sys.argv = [sys.argv[0]]
import bpy
import tests.harness as H
sp = importlib.util.spec_from_file_location("T817", os.environ["HS_W"] + "/tests/test_bl_kinds_saved.py")
T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
import hindsight
from hindsight.bl import persistence as ps, runtime, datarec, idmap
from hindsight.core import persist
D, C = bpy.data, bpy.context
F = T.FOLDER
def P(n): return os.path.join(F, n + ".blend")
def save(n, **k): bpy.ops.wm.save_as_mainfile(filepath=P(n), **k)
def opn(n):
    bpy.ops.wm.open_mainfile(filepath=P(n)); T.tick(); T.tick()
def txt(): return D.texts.get(ps.TEXT_NAME)
def arm(): return [(a.name, a.users) for a in D.armatures]
def held(): return T.KEPT in (txt() or ())
def same(top, was):
    n0 = T.length(); T.go(top); g = T.look()
    return f"steps {n0}->{T.length()} (top {top}) " + ("SAME" if g == was else "GONE" if not g else "DIFFERS")

def size20():
    low, top, was = T.begin("armature"); r = []
    for at in (0, top):
        T.go(at)
        for i in range(20):
            save("size")
            if i in (0, 19): r.append(os.path.getsize(P("size")))
        r.append(arm())
    return r
def nested():
    low, top, was = T.begin("armature"); T.go(0); save("n0")
    def other(*a):
        if not other.on: return
        other.on = False; save("backup", copy=True)
    other.on = True
    bpy.app.handlers.save_pre.append(other)
    save("n1"); bpy.app.handlers.save_pre.remove(other)
    a = (held(), arm()); opn("n1"); r1 = (arm(), same(top, was)); opn("backup"); return a, r1, "backup", arm(), same(top, was)
def nested_first():
    low, top, was = T.begin("armature"); T.go(0)
    def other(*a):
        if other.on: other.on = False; save("backup2", copy=True)
    other.on = True
    bpy.app.handlers.save_post.insert(0, other)
    save("n2"); bpy.app.handlers.save_post.remove(other)
    a = (held(), arm()); opn("backup2"); r = arm(), same(top, was); opn("n2"); return a, r, arm(), same(top, was)
def failed():
    low, top, was = T.begin("armature"); T.go(0); save("f0"); e = ""
    try: bpy.ops.wm.save_as_mainfile(filepath=os.path.join(F, "no", "such", "x.blend"))
    except Exception as x: e = type(x).__name__
    return e, held(), arm(), same(top, was)
def failbuild():
    low, top, was = T.begin("armature"); T.go(0); save("b0")
    real = persist.registry_to_format5
    def bad(*a, **k): raise RuntimeError("made up")
    persist.registry_to_format5 = bad
    try: save("b0")
    finally: persist.registry_to_format5 = real
    a = held(), arm(), [idmap.uid_of(x) for x in D.armatures]
    r = same(top, was); T.go(0); save("b0"); b = arm(); opn("b0"); return a, r, b, arm(), same(top, was)
def off():
    low, top, was = T.begin("armature"); T.go(0); save("o0")
    hindsight.unregister(); a = "off: held", held(), arm()
    D.orphans_purge(); a += ("purged", arm())
    save("o1"); bpy.ops.wm.open_mainfile(filepath=P("o1")); a += ("reopened off", held(), arm())
    hindsight.register(); T.tick(); T.tick(); return a, "on", held(), arm(), same(top, was)
def purge():
    low, top, was = T.begin("armature"); T.go(0); save("p0"); D.orphans_purge(); a = arm(); save("p0"); opn("p0")
    b = arm(); return a, b, same(top, was)
def twins():
    low, top, was = T.begin("armature"); T.go(0); a = D.armatures[0]; c = a.copy(); c.name = "Zz"; c.display_type = "WIRE"
    r = [idmap.uid_of(x) for x in D.armatures]; save("t"); opn("t"); return r, arm(), same(top, was)
def refs():
    out = []
    def mk_image():
        i = D.images.new("Pic", 8, 8); i.pack(); o = D.objects.new("E", None); o.empty_display_type = "IMAGE"; o.data = i
        C.scene.collection.objects.link(o); C.view_layer.objects.active = o
    def mk_inst():
        c = D.collections.new("Kit"); m = D.objects.new("In", D.lights.new("L", "POINT")); c.objects.link(m)
        o = D.objects.new("I", None); o.instance_type = "COLLECTION"; o.instance_collection = c
        C.scene.collection.objects.link(o); C.view_layer.objects.active = o
    def mk_mats(kind):
        def f():
            (bpy.ops.mesh.primitive_cube_add if kind == "mesh" else bpy.ops.curve.primitive_bezier_circle_add)()
            for i in range(20):
                m = D.materials.new(f"M{i}"); m.diffuse_color = (i / 20, 0, 0, 1); C.object.data.materials.append(m)
        return f
    def mk_gn():
        bpy.ops.curve.primitive_bezier_circle_add(); m = C.object.modifiers.new("GN", "NODES"); m.node_group = D.node_groups.new("G", "GeometryNodeTree")
    def mk_latt():
        a = D.objects.new("LatOb", D.lattices.new("La")); C.scene.collection.objects.link(a)
        bpy.ops.mesh.primitive_cube_add(); C.object.modifiers.new("L", "LATTICE").object = a
    loc = lambda ob: setattr(ob, "location", (1, 2, 3))
    def full():
        return {o.name: ([s.material.name if s.material else None for s in o.material_slots], tuple(s.material.diffuse_color) if (s := next(iter(o.material_slots), None)) and s.material else None,
                 getattr(o.data, "name", None), getattr(o.instance_collection, "name", None), len(getattr(o.instance_collection, "objects", ())),
                 [(m.type, getattr(getattr(m, "node_group", None), "name", None), getattr(getattr(m, "object", None), "name", None)) for m in o.modifiers]) for o in C.scene.objects}
    for n, mk in (("image", mk_image), ("inst", mk_inst), ("mesh20", mk_mats("mesh")), ("curve20", mk_mats("curve")), ("gn", mk_gn), ("latt", mk_latt)):
        for how in ("before", "deleted"):
            T.KINDS["x"] = (mk, loc)
            low, top, was = T.begin("x"); w = full()
            if how == "before": T.go(low)
            else: D.objects.remove(C.object); T.tick(); T.L.tick_like("Delete"); T.tick()
            save("r"); opn("r"); n0 = T.length(); T.go(top); g = full()
            out.append(f"{n}/{how}: " + ("SAME" if g == w else "DIFF " + str([(k, g.get(k), w[k]) for k in w if g.get(k) != w[k]])[:230]) + f" steps {n0}->{T.length()}")
    return "\n   " + "\n   ".join(out)
for n in names:
    b = io.StringIO()
    try:
        r = globals()[n]()
    except Exception as e:
        r = "RAISED " + "".join(traceback.format_exc()[-500:])
    print("RESULT", bpy.app.version_string[:4], os.path.basename(tree), n, "|", r, flush=True)
os._exit(0)
