import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#966: Object > Convert puts data of another kind on the same object. The Global slider goes back over it and
forward again: the object has the kind it had at every place, and the same steps are there."""
import itertools, tempfile

import bpy

import tests.harness as H
from hindsight.core import globaltl, registry
from hindsight.bl import datarec, dupsep, idmap, runtime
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


def record(*acts):
    """The acts one after the other, each its own step. Returns the steps and the places before the first and after the last."""
    H.fresh(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True)
    tick(); L.tick_like("Start"); tick(); low = globaltl.global_length(runtime.reg(), runtime._visible_uids())
    for label, run in acts:
        run(); tick(); L.tick_like(label); tick()
    return steps(), low, globaltl.global_length(runtime.reg(), runtime._visible_uids())


def named(add, name="Thing"):
    add(); C.object.name = name


def convert(target):
    for o in C.scene.objects: o.select_set(o.name == "Thing")
    C.view_layer.objects.active = D.objects["Thing"]; bpy.ops.object.convert(target=target); C.object.name = "Thing"


def same_steps(was, *where):
    datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick(); now = steps()
    assert now == was, (*where, "gone", [x for x in was if x not in now], "made", [x for x in now if x not in was])


def test_a_modifier_keeps_its_object_whichever_is_made_first():
    """The ids decide which of the two a jump makes first: both ways."""
    makers = [(m, m.new_uid) for m in (registry, idmap, runtime, dupsep)]
    plane, circle = bpy.ops.mesh.primitive_plane_add, bpy.ops.curve.primitive_bezier_circle_add
    def cutter(kind): named(bpy.ops.mesh.primitive_cube_add, "Cut"); C.object.modifiers.new('A "Mod"]', kind).object = D.objects["Thing"]
    try:
        for up, (add, kind, target) in itertools.product((True, False), ((plane, "BOOLEAN", None), (plane, "BOOLEAN", "CURVE"), (circle, "CURVE", "MESH"))):
            n = itertools.count(1)
            for m, _f in makers: m.new_uid = lambda: f"{next(n) if up else 2 ** 60 - next(n):016x}"
            was, low, top = record(("Add", lambda: named(add)), ("Cutter", lambda: cutter(kind)), *([("Convert", lambda: convert(target))] if target else ()),
                                   ("Move", lambda: setattr(D.objects["Thing"].location, "x", 2.0)))
            for place in (low, top, low, low + 2, top, low + 1, top):
                runtime.global_goto(C, place); tick(); same_steps(was, up, kind, target, place)
                assert place < low + 2 or D.objects["Cut"].modifiers[0].object == D.objects["Thing"], (up, kind, target, place)
    finally:
        for m, f in makers: m.new_uid = f


def test_a_text_turned_into_a_curve_keeps_its_id_in_files():
    """The data a jump put away got an id of its own, and the crash record gave that to the file's curve."""
    was, low, top = record(("Add", lambda: named(bpy.ops.object.text_add)), ("Convert", lambda: convert("CURVE")), ("Edit", lambda: setattr(D.objects["Thing"].data, "resolution_u", 5)))
    path = os.path.join(tempfile.mkdtemp(), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path); tick(); tick()
    for place in (low + 1, top):        # over Convert only: nothing else goes
        runtime.global_goto(C, place); tick()
        gone = set(idmap.given(True)) - {d.session_uid for c in idmap.COLLECTIONS for d in getattr(D, c, ())}
        assert not gone, (place, "the crash record is told ids of what is gone", gone)
    runtime.global_goto(C, low); tick()
    for _ in range(2):
        bpy.ops.wm.save_mainfile(); bpy.ops.wm.open_mainfile(filepath=path); tick(); tick()
    for place in (top, low, top):
        runtime.global_goto(C, place); tick(); same_steps(was, place)
    assert D.objects["Thing"].type == "CURVE" and D.objects["Thing"].data.resolution_u == 5


def test_a_converted_mesh_gone_from_the_file_is_told():
    was, low, top = record(("Add", lambda: named(bpy.ops.curve.primitive_bezier_circle_add)), ("Convert", lambda: convert("MESH")), ("Edit", lambda: setattr(D.objects["Thing"].data.vertices[0].co, "x", 3.0)))
    mesh = D.objects["Thing"].data; runtime.global_goto(C, low + 1); D.meshes.remove(mesh)
    told, tell = [], runtime.tell
    runtime.tell = told.append
    try: runtime.global_goto(C, top)
    finally: runtime.tell = tell
    assert told and steps() == was, (told, steps(), was)


def shape():
    d = D.objects["Thing"].data
    if d.id_type == "MESH": return d.name, [[round(c, 4) for c in v.co] for v in d.vertices]
    return d.name, [(s.type, [[round(c, 4) for c in q.co] for q in (*s.points, *s.bezier_points)]) for s in d.splines]


def own_goto(place):
    real, told = runtime.tell, []
    runtime.tell = told.append
    try: runtime.goto(C, place)
    finally: runtime.tell = real
    return told


def nothing_put_away(*where):
    left = [d.name for d in (*D.objects, *D.curves, *D.meshes) if "(old)" in d.name]
    assert not left, (*where, "left in the file", left)


def test_converted_there_and_back():
    """Two changes of kind in one history: a jump over both wrote the mesh of the place it came from, and took the last curve's shape for the first one's."""
    circle, edit = bpy.ops.curve.primitive_bezier_circle_add, lambda: setattr(D.objects["Thing"].data.vertices[0].co, "x", 3.0)
    # stop: beside the first of the two, where its own slider goes no further
    for add, stop, acts in ((circle, 1, ("MESH", edit, "CURVE")), (circle, 1, ("MESH", "CURVE")), (bpy.ops.mesh.primitive_plane_add, 2, (edit, "CURVE", "MESH"))):
        seen = []       # the shape before each act, so at each place of its own history
        def then(act): return lambda: (seen.append(shape()), act() if callable(act) else convert(act))
        was, low, top = record(("Add", lambda: named(add)), *((f"Act {i}", then(act)) for i, act in enumerate(acts[0]))); seen.append(shape()); n = len(seen) - 1
        for own in (True, False):
            runtime.set_global(C, not own); C.view_layer.objects.active = D.objects["Thing"]
            for place in (0, 1, 2, n, 0, n, *range(n, -1, -1), *range(n + 1)):
                if own: told = own_goto(place); assert told == ([runtime.TWICE_TEXT.format(way="back")] if place < stop else []), (acts, place, told)
                else: runtime.global_goto(C, top - n + place)
                tick(); datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()      # (a look at everything finds nothing either)
                same_steps(was, acts, "own" if own else "Global", place); nothing_put_away(acts, place); at = max(place, stop) if own else place
                assert shape() == seen[at] and (not own or runtime.scrub_info(C)["pos"] == at), (acts, "own" if own else "Global", place, shape(), seen[at])
        runtime.global_goto(C, top - n); tick(); runtime.set_global(C, False); told = own_goto(n); tick(); same_steps(was, acts, "from before both")
        assert told == [runtime.TWICE_TEXT.format(way="forward")] and runtime.scrub_info(C)["pos"] == stop - 1 and shape() == seen[stop - 1], (acts, told, shape())


def test_a_converted_object_keeps_its_place_under_its_parent():
    """with_data makes the object again: the parent's inverse too, and nothing it put away stays. From Edit Mode as well."""
    def parent():
        t = D.objects["Thing"]; bpy.ops.object.empty_add(location=(5, 1, 0)); e = C.object; C.view_layer.update()
        t.parent, t.matrix_parent_inverse = e, e.matrix_world.inverted()
    def at(): C.view_layer.update(); return [round(c, 4) for r in D.objects["Thing"].matrix_world for c in r]
    was, low, top = record(("Add", lambda: named(bpy.ops.curve.primitive_bezier_circle_add)), ("Parent", parent), ("Convert", lambda: convert("MESH"))); want = at()
    for place in (top - 1, top, top - 1, top):
        runtime.global_goto(C, place); tick(); same_steps(was, place); nothing_put_away(place); assert at() == want, (place, at(), want)
    for mode in ("EDIT", "SCULPT"):
        runtime.global_goto(C, top); tick(); C.view_layer.objects.active = D.objects["Thing"]; bpy.ops.object.mode_set(mode=mode)
        runtime.global_goto(C, top - 1); tick(); ob = D.objects["Thing"]
        assert (ob.type, ob.mode, C.mode) == ("CURVE", "OBJECT", "OBJECT") and at() == want, (mode, ob.type, ob.mode, C.mode, at(), want)
        same_steps(was, "from", mode)


def test_what_a_text_was_turned_into_is_put_away_without_its_id():
    was, low, top = record(("Add", lambda: named(bpy.ops.object.text_add)), ("Convert", lambda: convert("CURVE"))); real, looked = datarec.adapters.data_as_recorded, []
    def look_at_it(d, values):
        uid, new = idmap.uid_of(d), real(d, values)
        if new != d: looked.append((d.session_uid in idmap.given(True), idmap.find(uid) == new))
        return new
    datarec.adapters.data_as_recorded = look_at_it
    try:
        for place in (top - 1, top): runtime.global_goto(C, place); tick(); same_steps(was, place); nothing_put_away(place)
    finally: datarec.adapters.data_as_recorded = real
    assert len(looked) == 2 and set(looked) == {(False, True)}, ("(its id is still told of, the id is the new data's)", looked)


if __name__ == "__main__":
    for t in (test_converted_there_and_back, test_a_converted_object_keeps_its_place_under_its_parent, test_what_a_text_was_turned_into_is_put_away_without_its_id,
              test_a_modifier_keeps_its_object_whichever_is_made_first, test_a_text_turned_into_a_curve_keeps_its_id_in_files, test_a_converted_mesh_gone_from_the_file_is_told, test_saved_before_it_and_opened, test_a_text_converted_to_a_mesh_and_to_a_curve, test_what_points_at_it_still_does, test_a_curve_converted_to_a_mesh, test_a_metaball_converted_to_a_mesh, test_a_grease_pencil_converted_to_a_mesh):
        H.run(t)
    H.finish()
