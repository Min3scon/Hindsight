"""#462: moving the slider never makes a step. A jump puts an object back after the settings that point at it, so
each kind of reference is deleted, gone back over and compared: the steps ahead stay and the reference is back."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.core import globaltl
from hindsight.bl import adapters, datarec, idmap, runtime

C = bpy.context
D = bpy.data


def steps():
    return sorted((e.seq, e.load().label) for h in runtime.reg().histories.values() for e in h.entries)


def last():
    """The slider's last position: the steps of one operation are one position."""
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def add(name, data=None, scene=None):
    ob = D.objects.new(name, data)
    (scene or C.scene).collection.objects.link(ob)
    return ob


def mesh(name):
    me = D.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    return add(name, me)


def delete(*names):
    bpy.ops.object.select_all(action="DESELECT")
    for n in names:
        D.objects[n].select_set(True)
    bpy.ops.object.delete()


def node_ref(tree, target):
    """A node that points at an object, as a node's own setting."""
    tree.nodes.new("ShaderNodeTexCoord").name = "Ref"
    tree.nodes["Ref"].object = target


def nodes_of(idb):
    if idb.node_tree is None:
        idb.use_nodes = True
    return idb.node_tree


# Each makes "User" (or a setting of the scene) point at "Target" and returns how to read the reference.
def r_scene_camera():
    C.scene.camera = add("Target", D.cameras.new("Target"))
    return lambda: C.scene.camera


def r_second_scene_camera():
    other = D.scenes.new("Other")
    other.camera = D.objects["Target"] if "Target" in D.objects else add("Target", D.cameras.new("Target"))
    return lambda: D.scenes["Other"].camera


def r_parent():
    mesh("User").parent = add("Target")
    return lambda: D.objects["User"].parent


def r_constraint():
    mesh("User").constraints.new("COPY_LOCATION").target = add("Target")
    return lambda: D.objects["User"].constraints[0].target


def r_modifier():
    mesh("User").modifiers.new("B", "BOOLEAN").object = mesh("Target")
    return lambda: D.objects["User"].modifiers[0].object


def r_field():
    ob = mesh("User")
    C.view_layer.objects.active = ob
    bpy.ops.object.forcefield_toggle()
    ob.field.type = "GUIDE"
    ob.field.type = "FORCE"
    ob.field.source_object = add("Target")
    return lambda: D.objects["User"].field.source_object


def r_focus():
    cam = D.cameras.new("User")
    add("User", cam)
    cam.dof.focus_object = add("Target")
    return lambda: D.objects["User"].data.dof.focus_object


def r_bevel():
    cu = D.curves.new("User", "CURVE")
    add("User", cu)
    cu.bevel_mode = "OBJECT"
    cu.bevel_object = add("Target", D.curves.new("Target", "CURVE"))
    return lambda: D.objects["User"].data.bevel_object


def r_driver():
    fc = mesh("User").driver_add("location", 0)
    var = fc.driver.variables.new()
    var.targets[0].id = add("Target")
    var.targets[0].data_path = "location.x"
    return lambda: D.objects["User"].animation_data.drivers[0].driver.variables[0].targets[0].id


def r_material_node():
    ma = D.materials.new("Mat")
    node_ref(nodes_of(ma), add("Target"))
    mesh("User").data.materials.append(ma)
    return lambda: D.materials["Mat"].node_tree.nodes["Ref"].object


def r_world_node():
    C.scene.world = C.scene.world or D.worlds.new("World")
    node_ref(nodes_of(C.scene.world), add("Target"))
    return lambda: C.scene.world.node_tree.nodes["Ref"].object


def r_light_node():
    li = D.lights.new("User", "POINT")
    node_ref(nodes_of(li), add("Target"))
    add("User", li)
    return lambda: D.objects["User"].data.node_tree.nodes["Ref"].object


def r_geometry_input():
    ng = D.node_groups.new("Geo", "GeometryNodeTree")
    ng.interface.new_socket("Obj", in_out="INPUT", socket_type="NodeSocketObject")
    m = mesh("User").modifiers.new("G", "NODES")
    m.node_group = ng
    key = next(s.identifier for s in ng.interface.items_tree if s.name == "Obj")
    props = getattr(m, "properties", None)
    if props is not None and hasattr(props, "inputs"):      # newer versions
        getattr(props.inputs, key).value = add("Target")
        return lambda: getattr(D.objects["User"].modifiers[0].properties.inputs, key).value
    m[key] = add("Target")
    return lambda: D.objects["User"].modifiers[0][key]


def r_geometry_socket():
    ng = D.node_groups.new("Geo", "GeometryNodeTree")
    ng.nodes.new("GeometryNodeObjectInfo").name = "Ref"
    ng.nodes["Ref"].inputs["Object"].default_value = add("Target")
    mesh("User").modifiers.new("G", "NODES").node_group = ng
    return lambda: D.node_groups["Geo"].nodes["Ref"].inputs["Object"].default_value


def r_custom_property():
    mesh("User")["points_at"] = add("Target")
    return lambda: D.objects["User"].get("points_at")


REFS = [v for k, v in sorted(globals().items()) if k.startswith("r_")]


def start(ref, first="Target"):
    """first: the object a jump makes again before the other (it goes by the order of their ids)."""
    H.fresh()
    C.scene.hindsight.use_global = True
    add("Keep")
    read = ref()
    for ob in D.objects:
        if ob.name in ("Target", "User"):
            ob[idmap.UID_PROP] = ("0" if ob.name == first else "f") * 32
    idmap.forget()
    C.view_layer.update()
    L.track_all()
    for sc in D.scenes:
        datarec.set_tracked(sc, True)
    L.tick_like("baseline")
    assert read() == D.objects["Target"], "the test's own reference isn't set"
    return read


def there_and_back(ref, gone, first):
    read = start(ref, first)
    names = sorted(o.name for o in D.objects)
    delete(*[n for n in gone if n in D.objects])
    L.tick_like("delete")
    bpy.ops.object.empty_add()
    L.tick_like("add")
    made, after = steps(), sorted(o.name for o in D.objects)
    n = last()
    for turn in range(2):
        runtime.global_goto(C, 0)
        L.tick_like("at the start")
        assert steps() == made, f"turn {turn}: a jump to the start made a step: {made} became {steps()}"
        assert sorted(o.name for o in D.objects) == names, f"turn {turn}, start: {sorted(o.name for o in D.objects)}"
        assert read() == D.objects["Target"], f"turn {turn}: the reference isn't back: {read()}"
        # nothing waits any more: no "Bring back" button, no warning, nothing in the saved file
        assert not adapters.MISSING_REFS, f"turn {turn}, start: still waiting {adapters.MISSING_REFS}"
        runtime.global_goto(C, n)
        L.tick_like("at the end")
        assert steps() == made, f"turn {turn}: a jump to the end made a step: {made} became {steps()}"
        assert sorted(o.name for o in D.objects) == after, f"turn {turn}, end: {sorted(o.name for o in D.objects)}"
        assert not adapters.MISSING_REFS, f"turn {turn}, end: still waiting {adapters.MISSING_REFS}"


def changed_after_a_jump(change, read):
    """A user's change right after a jump, to the setting the jump put back late, is recorded."""
    start(r_scene_camera)
    add("Spare", D.cameras.new("Spare"))
    L.track_all()
    L.tick_like("spare")
    delete("Target")
    L.tick_like("delete")
    at = last() - 1
    runtime.global_goto(C, at)
    assert C.scene.camera == D.objects["Target"], C.scene.camera
    before = steps()
    change()
    want = read()
    L.tick_like("mine")
    mine = [s for s in steps() if s not in before]
    assert [label for _seq, label in mine] == ["mine"], f"{before} became {steps()}"
    assert read() == want, read()
    runtime.global_goto(C, at)
    assert C.scene.camera == D.objects["Target"], C.scene.camera


def other_camera():
    C.scene.camera = D.objects["Spare"]


def no_camera():
    C.scene.camera = None


def other_setting():
    C.scene.render.resolution_x = 777


def all_of(cases):
    """Every case, then one line for each that fails (the runner shows only the end of a log)."""
    bad = []
    for name, case in cases:
        try:
            case()
        except Exception as e:
            bad.append(f"{name}: {type(e).__name__} {str(e)[:150]}")
    assert not bad, f"{len(bad)} of {len(cases)}\n" + "\n".join(bad)


def test_every_reference_comes_back_without_a_step():
    all_of([(f"{r.__name__[2:]}, {'+'.join(gone)} deleted, {first} first",
             lambda r=r, gone=gone, first=first: there_and_back(r, gone, first))
            for r in REFS for gone, first in ((("Target",), "Target"), (("Target", "User"), "Target"),
                                              (("Target", "User"), "User"))])


def test_a_change_right_after_a_jump_is_recorded():
    def camera():
        return C.scene.camera
    all_of([("another camera", lambda: changed_after_a_jump(other_camera, camera)),
            ("no camera", lambda: changed_after_a_jump(no_camera, camera)),
            ("another setting", lambda: changed_after_a_jump(other_setting, lambda: C.scene.render.resolution_x))])


if __name__ == "__main__":
    H.run(test_every_reference_comes_back_without_a_step)
    H.run(test_a_change_right_after_a_jump_is_recorded)
    H.finish()
