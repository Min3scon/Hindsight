import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#966: Object > Convert puts data of another kind on the same object. The Global slider goes back over it and
forward again: the object has the kind it had at every place, and the same steps are there."""
import bpy

import tests.harness as H
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime
from tests import t1_gate_lib as L

C, D = bpy.context, bpy.data


def tick():
    C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()


def steps():
    hs = runtime.reg().histories
    return [(x[1], hs[x[1]].entries[x[2]].meta.get("label"), hs[x[1]].entries[x[2]].meta.get("t"))
            for g in runtime._groups(runtime._visible_uids()) for x in g]


def look():
    return {o.name: (o.type, round(o.location.x, 3), o.parent and o.parent.name, o.data and o.data.bl_rna.identifier,
                     getattr(o.data, "body", None), round(getattr(o.data, "size", 0), 3), points_at(o))
            for o in sorted(D.objects, key=lambda o: o.name)}


def points_at(o):
    """What is around it: collections (each once), scenes, constraints, modifiers, drivers, the eye."""
    ad = o.animation_data
    return (sorted(c.name for c in o.users_collection), [c.objects.keys().count(o.name) for c in o.users_collection],
            sorted(s.name for s in o.users_scene), [(c.type, c.target and c.target.name) for c in o.constraints],
            [(m.type, getattr(getattr(m, "object", None), "name", None)) for m in o.modifiers], o.hide_get(),
            [(f.data_path, [t.id and t.id.name for v in f.driver.variables for t in v.targets]) for f in (ad.drivers if ad else ())])


def around():
    """Two scenes, a hidden collection, a parent, a constraint, modifiers, drivers both ways, a linked duplicate."""
    thing = D.objects["Thing"]
    hidden = D.collections.new("Hidden"); C.scene.collection.children.link(hidden); hidden.objects.link(thing)
    hidden.hide_viewport = True
    D.scenes.new("Second").collection.objects.link(thing)
    def new(n, d=None): o = D.objects.new(n, d); C.scene.collection.objects.link(o); return o
    thing.parent = new("Parent")
    new("Looks").constraints.new("TRACK_TO").target = thing
    new("Hooked", D.meshes.new("Hooked")).modifiers.new("Hook", "HOOK").object = thing
    if thing.type in ("CURVE", "FONT"): new("Twin", thing.data)
    for o, path, on in ((new("Driven"), "location", thing), (thing, "scale", D.objects["Parent"])):
        v = o.driver_add(path, 2).driver; v.expression = "var + 1"; x = v.variables.new(); x.type = "TRANSFORMS"; x.targets[0].id = on
    for o in C.scene.objects: o.select_set(o == thing)
    C.view_layer.objects.active = thing


def test_saved_before_it_and_opened():
    """At the start nothing uses the mesh Convert made: Blender would leave it out of the file."""
    import tempfile
    H.fresh()
    L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True)
    tick(); L.tick_like("Start"); tick()
    for label, run in (("Add", bpy.ops.curve.primitive_bezier_circle_add), ("Convert", lambda: bpy.ops.object.convert(target="MESH"))):
        run(); C.object.name = "Thing"; tick(); L.tick_like(label); tick()
    was, n, top = steps(), len(D.objects["Thing"].data.vertices), globaltl.global_length(runtime.reg(), runtime._visible_uids())
    runtime.global_goto(C, top - 1); tick(); assert D.objects["Thing"].type == "CURVE"
    path = os.path.join(tempfile.mkdtemp(), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path); tick(); tick()
    runtime.global_goto(C, top); tick()
    assert D.objects["Thing"].type == "MESH" and len(D.objects["Thing"].data.vertices) == n and steps() == was


def walk(add, target, more=None):
    H.fresh()
    L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True)
    tick(); L.tick_like("Start"); tick()
    seen = {}

    def act(label, run):
        run(); tick(); L.tick_like(label); tick()
        seen[globaltl.global_length(runtime.reg(), runtime._visible_uids())] = look()

    def named():
        add(); C.object.name = "Thing"

    def child():
        bpy.ops.object.empty_add(); C.object.name = "Child"; C.object.parent = D.objects["Thing"]

    def convert():
        for o in C.scene.objects: o.select_set(o.name == "Thing")
        C.view_layer.objects.active = D.objects["Thing"]
        bpy.ops.object.convert(target=target)
        C.object.name = "Thing"         # (a metaball becomes a new object with a name of its own)

    act("Add", named); act("Child", child); kind = D.objects["Thing"].type
    if more: act("Around", more)
    act("Convert", convert); assert D.objects["Thing"].type == target != kind
    act("Move", lambda: setattr(D.objects["Thing"].location, "x", 2.0))
    was, top, chosen, after = steps(), max(seen), more is not None, sorted(seen)[2]; last = top
    for place in [*range(top - 1, min(seen) - 1, -1), *range(min(seen) + 1, top + 1), min(seen), top]:
        runtime.global_goto(C, place); tick()
        datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()
        now = steps(); assert now == was, (place, "steps", "gone", [x for x in was if x not in now], "made", [x for x in now if x not in was])
        if chosen and place == after == last - 1:       # over Convert only: a jump selects the object of the step it lands on
            on = C.view_layer.objects.active; assert on and on.select_get() and on.name in ("Thing", "Twin"), (place, "not selected")
        last = place
        if place in seen:
            assert look() == seen[place], (place, seen[place], look())


def test_a_curve_converted_to_a_mesh():
    walk(bpy.ops.curve.primitive_bezier_circle_add, "MESH")


def test_a_metaball_converted_to_a_mesh():
    walk(bpy.ops.object.metaball_add, "MESH")


def test_a_grease_pencil_converted_to_a_mesh():
    if bpy.app.version >= (5, 0):       # 4.2 has no such conversion; 4.3 to 4.5: with #862
        walk(lambda: bpy.ops.object.grease_pencil_add(type="STROKE"), "MESH")


def test_a_text_converted_to_a_mesh_and_to_a_curve():
    def text(): bpy.ops.object.text_add(); C.object.data.body, C.object.data.size = "Words", 1.5
    walk(text, "MESH"); walk(text, "CURVE")


def test_what_points_at_it_still_does():
    walk(bpy.ops.curve.primitive_bezier_circle_add, "MESH", around)
    walk(bpy.ops.object.text_add, "CURVE", around)
    walk(bpy.ops.mesh.primitive_plane_add, "CURVE", around)


if __name__ == "__main__":
    for t in (test_saved_before_it_and_opened, test_a_text_converted_to_a_mesh_and_to_a_curve, test_what_points_at_it_still_does, test_a_curve_converted_to_a_mesh, test_a_metaball_converted_to_a_mesh, test_a_grease_pencil_converted_to_a_mesh):
        H.run(t)
    H.finish()
