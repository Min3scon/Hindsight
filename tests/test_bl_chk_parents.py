"""#295 probes: walk past an object's creation with every kind of parent, and broken drivers. Run with cwd = a worktree."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
from mathutils import Matrix
import tests.harness as H
from tests import oracle as O, t1_gate_lib as L, t1_ops as T
from hindsight.bl import datarec, idmap
C = bpy.context
TMP = tempfile.mkdtemp(prefix="hs_p295_")

def arm(name, loc=(1, 2, 0)):
    d = bpy.data.armatures.new(name); ob = bpy.data.objects.new(name, d)
    C.scene.collection.objects.link(ob); ob.location = loc; ob.rotation_euler = (0.3, 0.2, 0.7)
    T.select(name); bpy.ops.object.mode_set(mode="EDIT")
    a = d.edit_bones.new("Root"); a.head = (0, 0, 0); a.tail = (0, 1, 0.2)
    b = d.edit_bones.new("Off.set"); b.head = (0.3, 1, 0.2); b.tail = (0.5, 2, 1); b.parent = a
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.pose.bones["Off.set"].rotation_mode = "XYZ"
    ob.pose.bones["Off.set"].rotation_euler = (0.4, 0.1, 0.9)
    return ob

def child(name="AAcam"):
    ob = bpy.data.objects.new(name, bpy.data.cameras.new(name)); C.scene.collection.objects.link(ob)
    ob.location = (0.5, 1.5, -2); ob.rotation_euler = (1, 0.5, 0.2)
    return ob

INV = Matrix.LocRotScale((3, -2, 1), Matrix.Rotation(0.6, 3, "X").to_quaternion(), (1, 2, 0.5))

def make(kind, parent_new=True):
    """One operation that makes the child (first) and its parent."""
    def run():
        ch = child()
        if kind in ("BONE", "BONE_REL", "ARMATURE"):
            p = arm("Rig")
            ch.parent = p
            if kind != "ARMATURE":
                ch.parent_type = "BONE"; ch.parent_bone = "Off.set"
                if kind == "BONE_REL": p.data.bones["Off.set"].use_relative_parent = True
            else:
                ch.parent_type = "ARMATURE"
        elif kind in ("LATTICE", "CURVEV"):
            if kind == "LATTICE":
                p = bpy.data.objects.new("Lat", bpy.data.lattices.new("Lat")); C.scene.collection.objects.link(p)
                ch.parent = p; ch.parent_type = "LATTICE"
            else:
                bpy.ops.curve.primitive_bezier_circle_add(location=(1, 1, 1)); p = C.active_object
                ch.parent = p; ch.parent_type = "VERTEX"; ch.parent_vertices = (2, 0, 0)
        elif kind == "EMPTY":
            p = bpy.data.objects.new("Em", None); C.scene.collection.objects.link(p); p.location = (1, 1, 1)
            ch.parent = p
        else:
            bpy.ops.mesh.primitive_cube_add(location=(4, 1, 0), rotation=(0.2, 0.4, 0.6)); p = C.active_object
            ch.parent = p; ch.parent_type = kind
            ch.parent_vertices = (5, 0, 0) if kind == "VERTEX" else (1, 6, 3)
        ch.matrix_parent_inverse = INV
        C.view_layer.update()
        return {"FINISHED"}
    return T.Op("make " + kind, run, [])

def case(name, fn):
    fn.__name__ = name.replace(" ", "_")
    H.run(fn)

def walk(kind):
    r = L.Run([make(kind), T.translate("A", (0, 1, 0)), T.delete(["AAcam"])])
    L.check_global(r, full=False)
    L.check_object_histories(r, full=False)

def walk_kids(kind):
    """The parent deleted, then both; undone by a walk."""
    def rm(*n): return T.delete(list(n))
    pname = {"BONE": "Rig", "BONE_REL": "Rig", "VERTEX": "Cube", "VERTEX_3": "Cube"}[kind]
    r = L.Run([make(kind), rm(pname), T.translate("AAcam", (0, 1, 0)), rm("AAcam")])
    L.check_global(r, full=False)

def reopen(kind):
    """Saved while the walk stands before the creation; opened again and walked forward."""
    r = L.Run([T.translate("A", (0, 1, 0)), make(kind), T.translate("B", (0, 1, 0))])
    C.scene.hindsight.use_global = True
    L.goto_after(r.seqs[1])
    assert bpy.data.objects.get("AAcam") is None
    p = os.path.join(TMP, "mid_%s.blend" % kind)
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p)
    C.scene.hindsight.use_global = True
    for i in (2, 3, 0, 3, 1, 2):
        L.goto_after(r.seqs[i]); got = L.snap()
        assert got == r.states[i], (i, O.diff(r.states[i], got)[:4])

def linked(kind):
    H.fresh(register=False)
    arm("Rig"); bpy.ops.mesh.primitive_cube_add(location=(4, 1, 0)); C.active_object.name = "LibCube"
    coll = bpy.data.collections.new("LibColl"); C.scene.collection.children.link(coll)
    for n in ("Rig", "LibCube"):
        o = bpy.data.objects[n]; C.scene.collection.objects.unlink(o); coll.objects.link(o)
    lib = os.path.join(TMP, "lib_%s.blend" % kind); bpy.ops.wm.save_as_mainfile(filepath=lib)
    def setup():
        L.fresh_scene()
        with bpy.data.libraries.load(lib, link=True) as (_s, d): d.collections = ["LibColl"]
        C.scene.collection.children.link(d.collections[0])
    def mk():
        ch = child()
        rig = next(o for o in bpy.data.objects if o.library and o.name == ("Rig" if kind == "BONE" else "LibCube"))
        ch.parent = rig; ch.parent_type = kind
        if kind == "BONE": ch.parent_bone = "Off.set"
        else: ch.parent_vertices = (1, 6, 3)
        ch.matrix_parent_inverse = INV; C.view_layer.update(); return {"FINISHED"}
    r = L.Run([T.Op("cam on linked", mk, []), T.translate("A", (0, 1, 0)), T.delete(["AAcam"])], setup=setup)
    L.check_global(r, full=False)

def bringback(kind):
    L.fresh_scene(); L.track_all(); L.tick_like("baseline")
    make(kind).run(); L.tick_like("make"); want = O.object_state(bpy.data.objects["AAcam"])
    uid = idmap.uid_of(bpy.data.objects["AAcam"])
    T.delete(["AAcam"]).run(); L.tick_like("del")
    datarec.bring_back(uid); C.view_layer.update()
    got = O.object_state(bpy.data.objects["AAcam"])
    assert got == want, O.diff(want, got)[:4]

# ---- drivers
def drv(owner, prop, how, idx=None):
    fc = owner.driver_add(prop) if idx is None else owner.driver_add(prop, idx)
    v = fc.driver.variables.new()
    v.targets[0].id = bpy.data.objects["A"]
    if how == "broken": v.targets[0].data_path = "camera_shakes[0].influence"
    elif how == "syntax": fc.driver.expression = "no_such_name + 1"
    else: v.targets[0].data_path = "location[0]"
    if how != "syntax": fc.driver.expression = v.name
    if how == "muted": fc.mute = True
    C.view_layer.update()
    return fc

def drv_op(how, what):
    def run():
        ob = bpy.data.objects["B"]
        if what == "constraint":
            c = ob.constraints.new("COPY_LOCATION"); c.target = bpy.data.objects["C"]; c.influence = 0.25
            drv(c, "influence", how); c.influence = 0.25
        elif what == "modifier":
            m = ob.modifiers.new("Arr", "ARRAY"); m.count = 5; drv(m, "count", how); m.count = 5
        elif what == "prop":
            drv(ob, "pass_index", how); ob.pass_index = 7
        elif what == "loc":
            drv(ob, "delta_location", how, 1); ob.delta_location[1] = 0.75
        C.view_layer.update(); return {"FINISHED"}
    return T.Op("driver %s %s" % (how, what), run, [])

def val(what):
    ob = bpy.data.objects["B"]
    return {"constraint": lambda: round(ob.constraints[0].influence, 4), "modifier": lambda: ob.modifiers["Arr"].count,
            "prop": lambda: ob.pass_index, "loc": lambda: round(ob.delta_location[1], 4)}[what]()

def drv_delete(how, what):
    r = L.Run([drv_op(how, what), T.delete(["B"])])
    want = {"constraint": 0.25, "modifier": 5, "prop": 7, "loc": 0.75}[what]
    C.scene.hindsight.use_global = True
    L.goto_after(r.seqs[1]); C.view_layer.update()
    assert val(what) == want, "%s after deleting the object and walking back: %r, was %r" % (what, val(what), want)

def drv_edit(how, what):
    """The value under a driver that sets nothing is changed by the user: a step, and it walks."""
    L.Run([drv_op(how, what)])
    ob = bpy.data.objects["B"]; old = val(what)
    if what == "constraint": ob.constraints[0].influence = 0.6; new = 0.6
    elif what == "modifier": ob.modifiers["Arr"].count = 8; new = 8
    elif what == "prop": ob.pass_index = 9; new = 9
    else: ob.delta_location[1] = 0.2; new = 0.2
    C.view_layer.update(); assert val(what) == new, "Blender itself changed it to %r" % val(what)
    s0 = L.max_seq(); L.tick_like("edit"); s1 = L.max_seq()
    assert s1 > s0, "no step for the change %r -> %r" % (old, new)
    C.scene.hindsight.use_global = True
    L.goto_after(s0); assert val(what) == old, val(what)
    L.goto_after(s1); assert val(what) == new, val(what)

def drv_reopen(how, what):
    L.Run([drv_op(how, what)])
    p = os.path.join(TMP, "drv_%s_%s.blend" % (how, what)); n = L.max_seq(); v0 = val(what)
    bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p)
    C.view_layer.update(); L.tick_like("after reopening")
    assert L.max_seq() == n, "reopening made a step"
    assert val(what) == v0, (val(what), v0)

for k in ("EMPTY", "BONE", "BONE_REL", "ARMATURE", "LATTICE", "VERTEX", "VERTEX_3", "CURVEV"):
    case("walk " + k, lambda: walk(k)); case("reopen " + k, lambda: reopen(k)); case("bring_back " + k, lambda: bringback(k))
for k in ("BONE", "BONE_REL", "VERTEX", "VERTEX_3"):
    case("parent deleted " + k, lambda: walk_kids(k))
for k in ("BONE", "VERTEX_3"):
    case("linked " + k, lambda: linked(k))
for how in ("muted", "broken", "syntax"):
    for what in ("constraint", "modifier", "prop", "loc"):
        case("delete+walk %s %s" % (how, what), lambda: drv_delete(how, what))
        case("edit %s %s" % (how, what), lambda: drv_edit(how, what))
        case("reopen %s %s" % (how, what), lambda: drv_reopen(how, what))
H.finish()
