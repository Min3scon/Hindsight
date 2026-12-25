"""#462: moving the slider back over a deletion puts back what pointed at the deleted object (scene.camera, a
constraint's target, ...), and never makes or cuts a step. One row per kind of pointer: the target deleted alone,
together with its user, and one after the other; the object's own and the global history; there and back twice."""
import itertools, os, sys, types; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, runtime
from hindsight.core import globaltl, registry
from tests import t1_gate_lib as L

C, D = bpy.context, bpy.data


def add(name, data=None):
    ob = D.objects.new(name, data)
    C.scene.collection.objects.link(ob)
    return ob


def cube(name):
    me = D.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], [], [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)])
    return add(name, me)


def curve(name):
    cu = D.curves.new(name, "CURVE")
    cu.splines.new("POLY").points.add(2)
    return add(name, cu)


def u():
    return D.objects.get("User")


# ---- the kinds: each makes Target, and User unless the scene points at it, and returns the way to read the pointer
def scene_camera():
    C.scene.camera = add("Target", D.cameras.new("Target"))
    return lambda: C.scene.camera


def marker_camera():
    m = C.scene.timeline_markers.new("M", frame=5)
    m.camera = add("Target", D.cameras.new("Target"))
    return lambda: C.scene.timeline_markers["M"].camera


def camera_and_marker():
    scene_camera()
    m = C.scene.timeline_markers.new("M", frame=5)
    m.camera = D.objects["Target"]
    return lambda: C.scene.timeline_markers["M"].camera and C.scene.camera


def constraint(kind="COPY_LOCATION"):
    cube("User").constraints.new(kind).target = cube("Target")
    return lambda: u().constraints[0].target


def track_to():
    return constraint("TRACK_TO")


def follow_path():
    cube("User").constraints.new("FOLLOW_PATH").target = curve("Target")
    return lambda: u().constraints[0].target


def modifier(kind, attr="object"):
    def make():
        setattr(cube("User").modifiers.new("M", kind), attr, cube("Target"))
        return lambda: getattr(u().modifiers["M"], attr)
    make.__name__ = kind.lower() + "_" + attr
    return make


def parent():
    cube("User").parent = cube("Target")
    return lambda: u().parent


def driver():
    v = cube("User").driver_add("location", 0).driver.variables.new()
    v.name, v.type, v.targets[0].id = "v", "TRANSFORMS", cube("Target")
    return lambda: u().animation_data.drivers[0].driver.variables[0].targets[0].id


def instance():
    co = D.collections.new("K")
    co.objects.link(D.objects.new("Inside", None))
    e = add("User")
    e.instance_type, e.instance_collection = "COLLECTION", co
    add("Target")
    co.objects.link(D.objects["Target"])
    return lambda: u().instance_collection and u().instance_collection.objects.get("Target")


def focus():
    add("User", D.cameras.new("User")).data.dof.focus_object = cube("Target")
    return lambda: u().data.dof.focus_object


def bevel():
    curve("User").data.bevel_mode = "OBJECT"
    u().data.bevel_object = curve("Target")
    return lambda: u().data.bevel_object


def custom_property():
    cube("User")["who"] = cube("Target")
    return lambda: u().get("who")


def node_input():
    ng = D.node_groups.new("G", "GeometryNodeTree")
    ng.interface.new_socket("Object", in_out="INPUT", socket_type="NodeSocketObject")
    m = cube("User").modifiers.new("G", "NODES")
    m.node_group = ng
    key = ng.interface.items_tree[0].identifier
    if hasattr(m, "properties"):         # 5.3
        getattr(m.properties.inputs, key).value = cube("Target")
        return lambda: getattr(u().modifiers["G"].properties.inputs, key).value
    m[key] = cube("Target")
    return lambda: u().modifiers["G"].get(key)


def material_node():
    ma = D.materials.new("Ma")
    ma.use_nodes = True
    ma.node_tree.nodes.new("ShaderNodeTexCoord").name = "TC"
    ma.node_tree.nodes["TC"].object = cube("Target")
    cube("User").data.materials.append(ma)
    return lambda: u().data.materials[0].node_tree.nodes["TC"].object


KINDS = [scene_camera, marker_camera, camera_and_marker, constraint, track_to, follow_path,
         modifier("MIRROR", "mirror_object"), modifier("BOOLEAN"), modifier("HOOK"), modifier("ARRAY", "offset_object"),
         modifier("SHRINKWRAP", "target"), parent, driver, instance, focus, bevel, custom_property, node_input,
         material_node]
SCENE = (scene_camera, marker_camera, camera_and_marker)


def steps():
    return sorted((e.seq, e.load().label) for h in runtime.reg().histories.values() for e in h.entries)


def delete(*names):
    for o in C.scene.objects:
        o.select_set(o.name in names)
    C.view_layer.objects.active = D.objects[names[0]]
    bpy.ops.object.delete()
    L.tick_like("Delete")


def look(read):
    """What is in the scene, and what the pointer points at: an object out of the scene is not there for the person"""
    there = sorted(o.name for o in C.scene.objects)
    at = read() if read.of_scene or u() is not None and u().name in there else None
    return there, at.name if at is not None and at.name in there else None


def places(glob):
    """Where the slider is; in each object's own history: where each of them is"""
    if glob:
        return globaltl.global_length(runtime.reg(), runtime._visible_uids())
    return {k: len(h.entries) for k, h in runtime.reg().histories.items() if h.entries}


def go(pos, glob, turn):
    """As the slider does it; in the objects' own histories one after the other, in both orders"""
    if glob:
        runtime.goto(C, pos)
        return L.tick_like("Change")          # what the timer and the next operator look for
    for k, h in sorted(runtime.reg().histories.items(), key=lambda kh: kh[0], reverse=bool(turn)):
        ob = next((o for o in C.view_layer.objects if runtime.history_of(o) is h), None)
        if ob is not None:
            C.view_layer.objects.active = ob
            runtime.goto(C, pos.get(k, 0))
        else:                                 # the scene's, or of one that is deleted now: as after a crash
            datarec.TOUCHED[0] = set()
            try:
                runtime._goto_history(h, pos.get(k, 0), True)
            finally:
                datarec.jump_ended({})
        L.tick_like("Change")


def row(kind, dels, glob, down):
    """What is wrong: with the steps, with the pointers (each the first time). down: later ids sort before earlier ones,
    and Hindsight goes through objects by their ids"""
    ids = itertools.count()
    registry.uuid = types.SimpleNamespace(uuid4=lambda: types.SimpleNamespace(
        hex=f"{99999 - next(ids) if down else next(ids):016x}"))
    H.fresh()
    C.scene.hindsight.use_global = glob
    read = kind()
    read.of_scene = kind in SCENE
    C.view_layer.update()
    L.track_all()
    L.tick_like("baseline")
    runtime.reg().histories.clear() if steps() else None
    seen = [(places(glob), look(read))]
    assert seen[0][1][1] == "Target", seen
    for names in dels:
        delete(*names)
        seen.append((places(glob), look(read)))
    add("Later")
    L.tick_like("Add")
    seen.append((places(glob), look(read)))
    made, n, wrong = steps(), len(seen), ""
    assert len(made) >= n - 1, made
    for turn in range(2):
        for i in [0, n - 1, *range(n - 1, -1, -1), *range(n)]:
            go(seen[i][0], glob, turn)
            if steps() != made:
                return f"turn {turn} at {i}: steps {made} became {steps()}", wrong
            if look(read) != seen[i][1]:
                wrong = wrong or f"turn {turn} at {i}: {look(read)} not {seen[i][1]}"
            elif adapters.MISSING_REFS and i == 0:
                wrong = wrong or f"turn {turn} at {i}: still waits for {dict(adapters.MISSING_REFS)}"
    return "", wrong


T, U = ("Target",), ("User",)
WAYS = {"alone": [T], "together": [T + U], "target first": [T, U], "user first": [U, T]}
# rows whose pointer isn't right yet: only their steps count here. Markers aren't recorded; a camera's or curve's own
# data stays in the file when its object goes, and what it pointed at isn't written again
NOT_YET = ("marker_camera", "camera_and_marker", "bevel, together", "bevel, user first", "focus, together", "focus, user first")


def test_the_slider_puts_every_pointer_back_and_makes_no_step():
    only, red, n, steps_red, pointers_red = os.environ.get("HS_ROW", ""), [], 0, 0, 0
    for kind in KINDS:
        for way, dels in WAYS.items():
            if only not in kind.__name__ or kind in SCENE and way != "alone":
                continue
            for glob in (False, True):
                n += 1
                name = f"{kind.__name__}, {way}, {'global' if glob else 'own'}"
                bad = []
                for down in (False, True):
                    try:
                        bad.append(row(kind, dels, glob, down))
                    except Exception as e:
                        bad.append((f"{type(e).__name__}: {e}", ""))
                cut, wrong = (next(filter(None, x), "") for x in zip(*bad))
                if cut or wrong:
                    print("FAILED ROW", name, "|", (cut or wrong)[:300])
                steps_red += bool(cut)
                pointers_red += bool(cut or wrong)
                if cut or wrong and not name.startswith(NOT_YET):
                    red.append(name)
    print(f"ROWS {n - pointers_red} of {n}, steps lost or made in {steps_red}")
    assert not red, f"{len(red)} of {n} rows: {red[:6]}"


if __name__ == "__main__":
    H.run(test_the_slider_puts_every_pointer_back_and_makes_no_step)
    H.finish()
