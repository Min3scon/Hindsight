"""#719: two different changes 0.8 s apart are two steps, and the value in between is on the slider. A change
only continues the step before it (D147) when it changes the same settings, compared inside a value that holds
several (a constraint stack, a modifier, a vector). A colour is one value: its wheel moves any of its channels."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, guard, idmap, runtime
from hindsight.core import globaltl
from hindsight.core.history import History

clock = [100.0]


def wait(dt):
    """Blender's timer for dt seconds."""
    end = clock[0] + dt
    while clock[0] < end - 1e-9:
        clock[0] = min(end, clock[0] + 0.05)
        runtime._tick_once()
        datarec.tick()


def fresh():
    L.fresh_scene()
    L.track_all()
    clock[0] = 100.0
    datarec._now = lambda: clock[0]
    datarec._CLOCK.update(last=None, gap=0.0, batch=None)
    L.tick_like("baseline")
    datarec._RECENT.clear()
    wait(3)
    return bpy.data.objects["B"]


def drag(write, values, gap=0.05):
    """A slider in a panel: an update for each value. A gap of 0.44 s is a slow redraw: the timer commits in it."""
    for i, v in enumerate(values):
        if i:
            wait(gap)
        write(v)
        bpy.context.view_layer.update()


def hist(idb):
    return runtime.reg().history_for(idmap.uid_of(idb))


def places(idb, first, read):
    """What `read` gives at every place from step `first` to the end."""
    h = hist(idb)
    n, out = len(h.entries), []
    for i in range(first, n + 1):
        runtime._goto_history(h, i, True)
        out.append(read())
    runtime._goto_history(h, n, True)
    return out


def setter(owner, attr, index=None):
    if index is None:
        return lambda v: setattr(owner(), attr, v)
    return lambda v: getattr(owner(), attr).__setitem__(index, v)


def plain(v):
    if isinstance(v, (bool, int, str)):
        return v
    return round(v, 3) if isinstance(v, float) else tuple(round(x, 3) for x in v)


def con(ob, i=0):
    return lambda: ob.constraints[i]


def scene_of(kind):
    """(owner of the history, first setting, its values, second setting, its values, what to read)"""
    ob = fresh()
    if kind in ("one constraint", "two constraints"):
        ob.constraints.new("COPY_LOCATION")
        ob.constraints.new("COPY_ROTATION")
        a, b = con(ob), con(ob, 1)
        read = lambda: (plain(a().influence), a().invert_x, plain(b().influence))
        second = (setter(a, "invert_x"), [True]) if kind == "one constraint" else (setter(b, "influence"), [0.7, 0.3])
        return ob, setter(a, "influence"), [0.8, 0.6, 0.4], *second, read
    if kind == "one modifier":
        ob.modifiers.new("Array", "ARRAY")
        m = lambda: ob.modifiers["Array"]
        return (ob, setter(m, "count"), [3, 4, 5], setter(m, "use_merge_vertices"), [True],
                lambda: (m().count, m().use_merge_vertices))
    if kind in ("location", "rotation_euler", "scale"):
        o = lambda: ob
        return ob, setter(o, kind, 0), [2.5], setter(o, kind, 1), [3.5], lambda: plain(getattr(ob, kind))
    if kind == "colour, roughness":
        mat = bpy.data.materials.new("M")
        mat.use_nodes = True
        ob.data.materials.append(mat)
        s = lambda name: lambda: bpy.data.materials["M"].node_tree.nodes["Principled BSDF"].inputs[name]
        c, r = s("Base Color"), s("Roughness")
        return (ob, setter(c, "default_value"), [(0.9, 0.2, 0.1, 1), (0.7, 0.3, 0.1, 1)], setter(r, "default_value"),
                [0.3, 0.1], lambda: (plain(c().default_value), plain(r().default_value)))
    if kind == "two shape keys":
        for n in ("Basis", "K1", "K2"):
            ob.shape_key_add(name=n)
        k = lambda n: lambda: ob.data.shape_keys.key_blocks[n]
        return (ob, setter(k("K1"), "value"), [0.2, 0.5], setter(k("K2"), "value"), [0.3, 0.6],
                lambda: (plain(k("K1")().value), plain(k("K2")().value)))
    raise KeyError(kind)


def made(ob):
    """The set-up is recorded and long ago."""
    L.track_all()
    bpy.context.view_layer.update()
    datarec.finish_operation("Add")
    wait(3)


def check_two(kind):
    ob, w1, v1, w2, v2, read = scene_of(kind)
    made(ob)
    first = len(hist(ob).entries) if hist(ob) else 0
    want = [read()]
    drag(w1, v1)
    want.append(read())
    wait(0.8)
    drag(w2, v2)
    want.append(read())
    wait(2)
    got = places(ob, first, read)
    print(f"RESULT {bpy.app.version_string[:3]} {kind}: {len(got) - 1} steps", got, flush=True)
    assert got == want, f"{kind}: {got} instead of {want}"


def test_one_constraint():
    check_two("one constraint")


def test_two_constraints():
    check_two("two constraints")


def test_one_modifier():
    check_two("one modifier")


def test_x_then_y():
    for kind in ("location", "rotation_euler", "scale"):
        check_two(kind)


def test_x_y_z_typed_with_tab():
    """X, Tab, Y, Tab, Z: Blender makes three undo steps of them."""
    ob = fresh()
    ob.location = (0, 0, 0)
    made(ob)
    first = len(hist(ob).entries) if hist(ob) else 0
    for i in range(3):
        drag(setter(lambda: ob, "location", i), [i + 1.0])
        wait(0.7)
    wait(2)
    got = places(ob, first, lambda: plain(ob.location))
    assert got == [(0, 0, 0), (1, 0, 0), (1, 2, 0), (1, 2, 3)], got


def test_colour_then_roughness():
    check_two("colour, roughness")


def test_two_shape_keys():
    check_two("two shape keys")


def test_two_objects():
    fresh()
    a, b = (bpy.data.objects.new(n, None) for n in ("One", "Two"))
    for o in (a, b):
        bpy.context.scene.collection.objects.link(o)
    made(b)
    na, nb = (len(hist(o).entries) if hist(o) else 0 for o in (a, b))
    drag(setter(lambda: a, "location", 0), [1.0, 2.0])
    wait(0.8)
    drag(setter(lambda: b, "location", 0), [1.5, 2.5])
    wait(2)
    assert (len(hist(a).entries) - na, len(hist(b).entries) - nb) == (1, 1)


def check_one(kind, write, values, read, idb):
    first = len(hist(idb).entries) if hist(idb) else 0
    before = read()
    drag(write, values, 0.44)
    after = read()
    wait(2)
    got = places(idb, first, read)
    print(f"RESULT {bpy.app.version_string[:3]} drag of {kind}: {len(got) - 1} steps", got, flush=True)
    assert got == [before, after], f"{kind}: {got}"


def test_a_slow_drag_stays_one_step():
    for kind in ("one constraint", "one modifier", "location", "colour, roughness", "two shape keys"):
        ob, w1, v1, _w2, _v2, read = scene_of(kind)
        made(ob)
        check_one(kind, w1, v1 if len(v1) > 1 else [2.5, 2.7, 3.0], read, ob)


def test_all_axes_at_once_are_one_step():
    """Ctrl held on the three fields, or a tool that moves all three; one of them stands still for a moment."""
    ob = fresh()
    ob.location = (0, 0, 0)
    made(ob)
    check_one("three axes", setter(lambda: ob, "location"), [(1, 1, 1), (2, 1, 2), (0, 3, 3), (4, 4, 4)],
              lambda: plain(ob.location), ob)


def test_a_colour_wheel_is_one_step():
    """Round the rim of the wheel one channel moves at a time."""
    ob = scene_of("colour, roughness")[0]
    mat = bpy.data.materials["M"]
    made(ob)
    s = lambda: bpy.data.materials["M"].node_tree.nodes["Principled BSDF"].inputs["Base Color"]
    drag(setter(s, "default_value"), [(1, 0, 0, 1)])
    wait(3)
    check_one("a wheel", setter(s, "default_value"), [(1, 0.5, 0, 1), (1, 1, 0, 1), (0.5, 1, 0, 1), (0, 1, 0.5, 1)],
              lambda: plain(s().default_value), ob)
    drag(setter(lambda: mat, "diffuse_color"), [(1, 0, 0, 1)])
    wait(3)
    check_one("the viewport colour", setter(lambda: mat, "diffuse_color"),
              [(1, 0.5, 0, 1), (0.5, 0.5, 0, 1), (0.5, 0.5, 1, 1)], lambda: plain(mat.diffuse_color), ob)


def test_a_custom_colour_is_one_step():
    """An add-on's colour of three numbers, dragged round the rim of its wheel."""
    ob = fresh()
    ob["tint"] = [1.0, 0.0, 0.0]
    made(ob)

    def write(v):
        ob["tint"] = v
        ob.update_tag()
    check_one("a custom colour", write, [[1.0, 0.5, 0.0], [0.5, 0.5, 0.0], [0.5, 0.5, 1.0]], lambda: plain(ob["tint"]), ob)


def test_a_lights_colour_is_one_step():
    """A colour of three numbers (a light's), dragged round the rim of its wheel."""
    fresh()
    ob = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
    bpy.context.scene.collection.objects.link(ob)
    data = lambda: bpy.data.lights["Lamp"]
    data().color = (1, 0, 0)
    made(ob)
    check_one("a light's colour", setter(data, "color"), [(1, 0.5, 0), (0.5, 0.5, 0), (0.5, 0.5, 1)],
              lambda: plain(data().color), ob)


def test_quaternion_w_then_x():
    ob = fresh()
    ob.rotation_mode = "QUATERNION"
    made(ob)
    first = len(hist(ob).entries) if hist(ob) else 0
    read = lambda: plain(ob.rotation_quaternion)
    want = [read()]
    for i, v in ((0, 0.5), (1, 0.25)):
        drag(setter(lambda: ob, "rotation_quaternion", i), [v])
        want.append(read())
        wait(0.8)
    wait(2)
    got = places(ob, first, read)
    assert got == want, got


def two_objects():
    """B and One, both at x = 0, recorded and long ago."""
    ob = fresh()
    ob.location = (0, 0, 0)
    one = bpy.data.objects.new("One", None)
    bpy.context.scene.collection.objects.link(one)
    made(ob)
    return ob, one


def both_x():
    return tuple(plain(bpy.data.objects[n].location.x) for n in ("B", "One"))


def steps_of(*names):
    return [len(hist(o).entries) if hist(o) else 0 for o in (bpy.data.objects[n] for n in names)]


def by_id(*names):
    """The names in the order in which one commit records them."""
    return sorted(names, key=lambda n: idmap.uid_of(bpy.data.objects[n]))


def global_places(first, read=both_x):
    """What `read` gives at every place of Global history from `first` to the end."""
    runtime.set_global(bpy.context, True)
    out = []
    for g in range(first, globaltl.global_length(runtime.reg()) + 1):
        runtime.global_goto(bpy.context, g)
        out.append(read())
    runtime.set_global(bpy.context, False)
    return out


def check_between(kind, between, read=both_x):
    """#731: B to 1, something else, B to 3, half a second apart: each is a step, no place is a mix."""
    ob, _one = two_objects()
    between = between(ob)
    first, g0 = len(hist(ob).entries) if hist(ob) else 0, globaltl.global_length(runtime.reg())
    want = [read()]
    for write in (lambda: setattr(ob.location, "x", 1), between, lambda: setattr(ob.location, "x", 3)):
        write()
        bpy.context.view_layer.update()
        want.append(read())
        wait(0.5)
    wait(2)
    own, got = places(ob, first, lambda: plain(ob.location.x)), global_places(g0, read)
    print(f"RESULT {bpy.app.version_string[:3]} {kind} in between: own {own} Global {got}", flush=True)
    assert own == [0, 1, 3], f"{kind}: {own}"
    assert got == want, f"{kind}: {got} instead of {want}"


def test_another_object_in_between():
    check_between("another object", lambda ob: lambda: setattr(bpy.data.objects["One"].location, "x", 1))


def test_a_mesh_change_in_between():
    """A stroke is a step of the mesh's own kind."""
    def between(_ob):
        o = bpy.data.objects.new("M", bpy.data.meshes.new("M"))
        o.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        bpy.context.scene.collection.objects.link(o)
        made(o)

        def write():
            o.data.vertices[0].co.z = 1
            o.data.update()
            bpy.context.view_layer.update()
            datarec.finish_operation("Stroke")
        return write
    check_between("a mesh change", between, lambda: (*both_x(), plain(bpy.data.objects["M"].data.vertices[0].co.z)))


def test_an_edit_mode_stroke_in_between():
    """Edit Mode records its step itself, not with the settled changes."""
    def between(_ob):
        o = bpy.data.objects.new("M", bpy.data.meshes.new("M"))
        o.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        bpy.context.scene.collection.objects.link(o)
        bpy.context.view_layer.objects.active = o
        made(o)
        bpy.ops.object.mode_set(mode="EDIT")
        wait(3)

        def write():
            bm = bmesh.from_edit_mesh(o.data)
            bm.verts.ensure_lookup_table()
            bm.verts[0].co.z = 1
            bmesh.update_edit_mesh(o.data)
            assert runtime.commit_edit(o, "Move")
        return write

    def read():
        o = bpy.data.objects["M"]
        if o.mode == "EDIT":
            o.update_from_editmode()
        return (*both_x(), plain(o.data.vertices[0].co.z))
    try:
        check_between("an Edit Mode stroke", between, read)
    finally:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")


def test_an_added_object_in_between():
    def write():
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("New", None))
        bpy.context.view_layer.update()
        datarec.finish_operation("Add")
    check_between("an added object", lambda _ob: write, lambda: (*both_x(), "New" in bpy.context.scene.objects))


def test_a_scene_setting_in_between():
    def write():
        bpy.context.scene.gravity[2] = -1
        bpy.context.scene.update_tag()
    check_between("a scene setting", lambda _ob: write, lambda: (*both_x(), plain(bpy.context.scene.gravity[2])))


def check_drag(kind, write):
    """A slow drag: one step for each object that was dragged, one place in Global."""
    first, g0, before = steps_of("B", "One"), globaltl.global_length(runtime.reg()), both_x()
    drag(write, [1.0, 2.0, 3.0, 4.0], 0.44)
    after = both_x()
    wait(2)
    own, got = [b - a for a, b in zip(first, steps_of("B", "One"))], global_places(g0)
    print(f"RESULT {bpy.app.version_string[:3]} drag, {kind}: own steps {own} Global {got}", flush=True)
    assert own == [1, 1] and got == [before, after], f"{kind}: {own} {got}"


def test_a_drag_while_another_object_changes_by_itself():
    for kind in ("a driver", "an animation", "a constraint"):
        ob, one = two_objects()
        if kind == "a driver":
            d = one.driver_add("location", 0).driver
            v = d.variables.new()
            v.targets[0].id, v.targets[0].data_path, d.expression = ob, "location.x", v.name
        elif kind == "an animation":
            for f in (1, 50):
                one.location.x = f
                one.keyframe_insert("location", index=0, frame=f)
        else:
            one.constraints.new("COPY_LOCATION").target = ob
        made(ob)

        def write(v):
            if kind == "an animation":
                bpy.context.scene.frame_set(1 + int(v))
            ob.location.x = v
        (first,), g0 = steps_of("B"), globaltl.global_length(runtime.reg())
        drag(write, [1.0, 2.0, 3.0, 4.0], 0.44)
        wait(2)
        n, g = steps_of("B")[0] - first, globaltl.global_length(runtime.reg()) - g0
        print(f"RESULT {bpy.app.version_string[:3]} drag beside {kind}: {n} own, {g} in Global", flush=True)
        assert (n, g) == (1, 1), f"{kind}: {n} own steps, {g} in Global"


def test_two_objects_dragged_at_once():
    """G on both: Blender's operator ends once. A field of both (Alt held): the timer commits in the drag."""
    ob, one = two_objects()

    def write(v):
        ob.location.x = one.location.x = v
    check_drag("a field of two objects", write)
    wait(3)
    first, g0 = steps_of("B", "One"), globaltl.global_length(runtime.reg())
    write(7.0)
    bpy.context.view_layer.update()
    datarec.finish_operation("Move")
    wait(2)
    assert steps_of("B", "One") == [n + 1 for n in first]
    assert global_places(g0) == [(4, 4), (7, 7)]


def test_another_object_joins_the_drag():
    """One alone, then both at once: one step each, one place. Whichever of the two is recorded first."""
    for turn in (1, -1):
        two_objects()
        a, b = by_id("B", "One")[::turn]
        first, g0, o = steps_of(a, b), globaltl.global_length(runtime.reg()), bpy.data.objects
        live = [both_x()]
        for names, v in (((a,), 1.0), ((a, b), 2.0), ((a, b), 3.0)):
            for n in names:
                o[n].location.x = v
            bpy.context.view_layer.update()
            live.append(both_x())
            wait(0.5)
        wait(2)
        got = global_places(g0)
        own = [n - m for m, n in zip(first, steps_of(a, b))]
        print(f"RESULT {bpy.app.version_string[:3]} {b} joins {a}: own steps {own} Global {got}", flush=True)
        assert own == [1, 1] and got == [live[0], live[-1]], f"{own} {got}"


def test_a_scene_setting_joins_the_drag():
    """The scene is recorded first, but not before the step that goes on: one step, one place."""
    ob, _one = two_objects()
    scene = bpy.context.scene
    scene.gravity[2] = 0
    made(ob)
    first, g0 = steps_of("B"), globaltl.global_length(runtime.reg())
    for x, gravity in ((1.0, 0.0), (2.0, -2.0), (3.0, -3.0)):
        ob.location.x, scene.gravity[2] = x, gravity
        scene.update_tag()
        bpy.context.view_layer.update()
        wait(0.5)
    wait(2)
    own = steps_of("B")[0] - first[0]
    got = global_places(g0, lambda: (plain(ob.location.x), plain(scene.gravity[2])))
    print(f"RESULT {bpy.app.version_string[:3]} a scene setting joins: own steps {own} Global {got}", flush=True)
    assert own == 1 and got == [(0, 0), (3, -3)], f"{own} {got}"


def test_a_scene_value_typed_in_the_drag_after_its_driver_broke():
    """#717: the scene waits for the step that goes on, and what its broken driver left is noted once, after the wait:
    noted before it too, the typed value counts as the driver's and is no step."""
    ob, _one = two_objects()
    scene = bpy.context.scene
    ob.location.x, scene.frame_end = 1, scene.frame_end + 1     # (the scene's first step)
    bpy.context.view_layer.update()
    wait(3)
    f = scene.driver_add("audio_volume")
    v = f.driver.variables.new()
    v.name, v.type, v.targets[0].id = "far", "TRANSFORMS", ob
    f.driver.expression = "1/far"
    scene.update_tag()
    made(ob)
    ob.location.x = 0           # the driver breaks
    bpy.context.view_layer.update()
    wait(3)
    was = len(hist(scene).entries)
    for y in (1, 2):
        ob.location.y = y
        if y == 2:
            scene.audio_volume = 0.7
            scene.update_tag()
        bpy.context.view_layer.update()
        wait(0.5)
    wait(2)
    got = len(hist(scene).entries) - was
    print(f"RESULT {bpy.app.version_string[:3]} typed under a broken driver in the drag: scene {got}", flush=True)
    assert got == 1, got


def test_an_object_deleted_in_the_drag():
    """One is dragged with B, B is deleted while the drag goes on: One's drag stays one step."""
    ob, one = two_objects()
    n = steps_of("One")[0]
    ob.location.x = one.location.x = 1
    bpy.context.view_layer.update()
    wait(0.5)
    bpy.data.objects.remove(ob)
    for x in (2, 3):
        one.location.x = x
        bpy.context.view_layer.update()
        wait(0.5)
    wait(2)
    got = steps_of("One")[0] - n
    print(f"RESULT {bpy.app.version_string[:3]} deleted in the drag: steps of One {got}", flush=True)
    assert got == 1 and "B" not in bpy.data.objects


def test_a_third_object_joins_the_second():
    """Two at once share a place; the second of them goes on with a third: all three share it."""
    two_objects()
    three = bpy.data.objects.new("Three", None)
    bpy.context.scene.collection.objects.link(three)
    made(three)
    names, g0 = by_id("B", "One", "Three"), globaltl.global_length(runtime.reg())
    for who, v in ((names[:2], 1.0), (names[1:], 2.0)):
        for n in who:
            bpy.data.objects[n].location.x = v
        bpy.context.view_layer.update()
        wait(0.5)
    wait(2)
    got = global_places(g0, lambda: tuple(plain(bpy.data.objects[n].location.x) for n in names))
    print(f"RESULT {bpy.app.version_string[:3]} a third joins the second: Global {got}", flush=True)
    assert got == [(0, 0, 0), (1, 2, 2)], got


class QuickTwoGroup(bpy.types.PropertyGroup):
    a: bpy.props.FloatProperty()
    b: bpy.props.FloatProperty()


class QuickTwoBalance(bpy.types.PropertyGroup):
    def moved(self, _context):
        self.b, self.c = max(0.0, 0.5 - self.a), min(0.5, 1 - self.a)

    a: bpy.props.FloatProperty(update=moved)
    b: bpy.props.FloatProperty()
    c: bpy.props.FloatProperty()


def test_an_addons_group():
    """Its values are stored by the first move of a slider: that drag is one step, the next slider another."""
    bpy.utils.register_class(QuickTwoGroup)
    bpy.types.Object.quick_two = bpy.props.PointerProperty(type=QuickTwoGroup)
    try:
        ob = fresh()
        made(ob)
        first = len(hist(ob).entries) if hist(ob) else 0
        read = lambda: (plain(ob.quick_two.a), plain(ob.quick_two.b))

        def write(name):
            def w(v):
                setattr(ob.quick_two, name, v)
                ob.update_tag()
            return w
        drag(write("a"), [0.2, 0.4, 0.6], 0.44)
        wait(0.8)
        drag(write("b"), [0.3])
        wait(2)
        got = places(ob, first, read)
        assert got == [(0, 0), (0.6, 0), (0.6, 0.3)], got
    finally:
        del bpy.types.Object.quick_two
        bpy.utils.unregister_class(QuickTwoGroup)


def test_a_direction_ball_is_one_step():
    """The sky's sun: across moves x and z, then up moves y and z."""
    ob = fresh()
    mat = bpy.data.materials.new("M")
    mat.use_nodes = True
    ob.data.materials.append(mat)
    mat.node_tree.nodes.new("ShaderNodeTexSky").name = "Sky"
    sky = lambda: bpy.data.materials["M"].node_tree.nodes["Sky"]
    sky().sun_direction = (0, 0, 1)
    made(ob)
    check_one("a direction ball", setter(sky, "sun_direction"), [(0.6, 0, 0.8), (0.6, 0.48, 0.64), (0.6, 0.64, 0.48)],
              lambda: plain(sky().sun_direction), ob)


def test_a_slider_that_moves_others_is_one_step():
    """An add-on's balance of three: what `a` gains, `b` loses first and `c` when `b` is empty."""
    bpy.utils.register_class(QuickTwoBalance)
    bpy.types.Object.quick_two = bpy.props.PointerProperty(type=QuickTwoBalance)
    try:
        ob = fresh()
        ob.quick_two.b = ob.quick_two.c = 0.5
        ob.update_tag()
        made(ob)

        def write(v):
            ob.quick_two.a = v
            ob.update_tag()
        check_one("a balance", write, [0.25, 0.5, 0.75, 1.0],
                  lambda: plain((ob.quick_two.a, ob.quick_two.b, ob.quick_two.c)), ob)
    finally:
        del bpy.types.Object.quick_two
        bpy.utils.unregister_class(QuickTwoBalance)


def test_an_operation_and_its_redo_panel():
    """G, then its panel (X, then Y, 0.8 s apart): each is Blender's operator ending, never a settled change."""
    ob = fresh()
    made(ob)
    first = len(hist(ob).entries) if hist(ob) else 0
    for v in ((1, 1, 1), (2, 1, 1), (2, 3, 1)):
        ob.location = v
        bpy.context.view_layer.update()
        datarec.finish_operation("Move")
        wait(0.8)
    got = places(ob, first, lambda: plain(ob.location))
    print(f"RESULT {bpy.app.version_string[:3]} redo panel: {len(got) - 1} steps", got, flush=True)
    assert got[-3:] == [(1, 1, 1), (2, 1, 1), (2, 3, 1)]


def drive(idb, path, index=-1):
    """A driver that follows the object E."""
    f = idb.driver_add(path, index)
    v = f.driver.variables.new()
    v.name, v.type, v.targets[0].id = "far", "TRANSFORMS", bpy.data.objects["E"]
    f.driver.expression = "far"


def with_e():
    ob = fresh()
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("E", None))
    return ob


def test_two_values_beside_driven_ones():
    """#715: a third of a modifier's values follow a driver, and what it follows moves with each change."""
    ob = with_e()
    m = ob.modifiers.new("Array", "ARRAY")
    drive(ob, 'modifiers["Array"].constant_offset_displace', 0)
    drive(ob, 'modifiers["Array"].merge_threshold')
    made(ob)
    e = bpy.data.objects["E"]
    read = lambda: (ob.modifiers[0].count, plain(ob.modifiers[0].constant_offset_displace[1]))
    first, want = len(hist(ob).entries), [read()]

    def write(attr, index, x):
        def w(v):
            setter(lambda: m, attr, index)(v)
            e.location.x = x
        return w
    drag(write("count", None, 0.3), [5])
    want.append(read())
    wait(0.8)
    drag(write("constant_offset_displace", 1, 0.6), [3.0])
    want.append(read())
    wait(2)
    h = hist(ob)
    told = [set() for _ in h.entries[first:]]
    for i, out in enumerate(told):
        for r in h.step(first + i).records:
            for path, (old, new) in r.changes.items():
                datarec._settings(old, new, (r.adapter, path), out)
    names = [sorted({str(x) for at in t for x in at if x in ("count", "constant_offset_displace", "merge_threshold")}) for t in told]
    got = places(ob, first, read)
    print(f"RESULT {bpy.app.version_string[:3]} beside driven values: {len(got) - 1} steps", got, names, flush=True)
    assert got == want, f"{got} instead of {want}"
    assert names == [["count"], ["constant_offset_displace"]], names
    assert [at for at in told[1] if at[-1] == 0] == [], told      # (the driven item of that vector)
    for old, new in ((datarec.adapters.ANIMATED, 0.0), (0.0, datarec.adapters.ANIMATED)):
        out = set()                 # the driver breaks or runs again during the drag: that is not a setting they share
        datarec._settings([1.0, old, 0.5], [2.0, new, 0.5], ("rna", "limits"), out)
        assert out == {("rna", "limits", 0)}, out


def test_a_colour_with_a_driven_channel_is_one_step():
    ob = with_e()
    mat = bpy.data.materials.new("M")
    ob.data.materials.append(mat)
    drive(mat, "diffuse_color", 1)
    made(ob)
    c = setter(lambda: mat, "diffuse_color", 0), setter(lambda: mat, "diffuse_color", 2)
    c[0](0.1), c[1](0.1)
    bpy.context.view_layer.update()
    wait(3)
    check_one("a colour with a driven channel", lambda v: c[v[0]](v[1]), [(0, 0.5), (1, 0.5), (0, 0.9), (1, 0.7)],
              lambda: plain([mat.diffuse_color[0], mat.diffuse_color[2]]), ob)


def test_values_typed_after_a_far_stroke():
    """#647: a stroke with 12 later steps goes after them. A value typed 0.8 s later is a step of its own, also when the
    stroke's step holds a value too (`along`), and the stroke's step stays as it was made."""
    for along in (None, 5.0):
        for typed, want in (([(0, 1.0)], [1.0]), ([(0, 1.0), (1, 4.0)], [1.0, (1.0, 4.0)]), ([(0, 1.0), (0, 3.0)], [3.0])):
            ob, what = fresh(), (along, typed)
            H.enter(ob, "SCULPT")
            for i in range(13):
                H.fake_stroke(ob, i, n=3)
                assert runtime.commit(ob) is not None, what
            h = hist(ob)
            n = len(h.entries)
            runtime.goto(bpy.context, n - 12)
            if along:
                ob.location.x = along
            H.fake_stroke(ob, 90, n=3)
            shape = H.snapshot(ob)
            step = runtime.commit(ob)
            assert (h.cursor, len(h.entries)) == (n + 2, n + 2), (what, h.cursor, len(h.entries), n)
            assert bool(step.records) == bool(along), (what, "the stroke's step holds the value made with it")
            seq, far = step.seq, tuple(ob.location)
            for axis, value in typed:
                wait(0.8)
                ob.location[axis] = value
                bpy.context.view_layer.update()
            wait(3)
            assert h.entries[n + 1].seq == seq, what
            H.went_back(n, n - 12, after=1 + len(want))
            shown = [far] + [(w if isinstance(w, tuple) else (w, far[1])) + far[2:] for w in want]
            got = places(ob, n + 2, lambda: (plain(tuple(ob.location)), H.assert_same(H.snapshot(ob), shape, what)))
            assert [g[0] for g in got] == [plain(x) for x in shown], (what, got, shown)


def test_a_drag_right_after_a_far_stroke_in_global():
    """#647, #731: the far stroke is one place, with One back as it was on screen then; a slow drag of One straight after
    it is one step and one place of its own."""
    ob, one = two_objects()
    runtime.set_global(bpy.context, True)
    try:
        def read():
            return {**H.snapshot(ob), "One": np.array([one.location.x], np.float32)}
        H.enter(ob, "SCULPT")
        for i in range(13):
            H.fake_stroke(ob, i, n=3)
            assert runtime.commit(ob) is not None
        one.location.x = 1.0
        bpy.context.view_layer.update()
        wait(3)
        n = globaltl.global_length(runtime.reg())
        runtime.goto(bpy.context, n - 13)
        assert one.location.x == 0
        H.fake_stroke(ob, 90, n=3)
        assert runtime.commit(ob) is not None
        shown, first = [read()], steps_of("One")[0]
        drag(setter(lambda: one, "location", 0), [2.0, 3.0, 4.0], 0.5)
        shown.append(read())
        wait(3)
        own, g = steps_of("One")[0] - first, globaltl.global_length(runtime.reg())
        print(f"RESULT {bpy.app.version_string[:3]} a drag right after a far stroke: own {own}, places {g - n}", flush=True)
        assert (own, g) == (1, n + 3), (own, g, n)
        H.went_back(n, n - 13, after=2, look=lambda: {k: v.tobytes() for k, v in read().items()})
        for i, want in ((n + 2, shown[0]), (n + 3, shown[1]), (n + 2, shown[0])):
            runtime.goto(bpy.context, i)
            H.assert_same(read(), want, f"place {i} of {n + 2}")
    finally:
        runtime.set_global(bpy.context, False)
        bpy.ops.object.mode_set(mode="OBJECT")


def fail_once(uid, where, times=1):
    """An error (or more) while one object is recorded: before its step is made, as it goes into the history, or right after."""
    owner, name, hit = {"before": (datarec, "_owner_moves", lambda a: a[0] is runtime._STATES.get(uid)),
                        "push": (History, "push", lambda a: uid in a[0].members),
                        "after": (runtime, "_enforce", lambda a: a and a[0] is not None and uid in a[0].members)}[where]
    real, hits = getattr(owner, name), []

    def bad(*a):
        if len(hits) < times and hit(a):
            hits.append(1)
            raise MemoryError("planted")
        return real(*a)
    setattr(owner, name, bad)
    return hits, lambda: setattr(owner, name, real)


def test_an_error_with_one_object_leaves_the_others():
    """One is dragged, two join: an error with the first, the second or the last one recorded takes nothing of the
    others, and its own change is recorded at the next tick."""
    for i, where in [(i, w) for i in range(3) for w in ("before", "push", "after") if i or w != "push"]:
        two_objects()
        o = bpy.data.objects
        bpy.context.scene.collection.objects.link(o.new("Three", None))
        made(o["Three"])
        ids = by_id("B", "One", "Three")
        order = [ids[2], *ids[:2]]           # the one that is dragged is recorded first
        read = lambda: tuple(plain(o[n].location.x) for n in order)
        for n in order:                      # each has a history
            o[n].location.y = 1
        bpy.context.view_layer.update()
        wait(3)
        g0, first = globaltl.global_length(runtime.reg()), steps_of(*order)
        o[order[0]].location.x = 1
        bpy.context.view_layer.update()
        wait(0.5)
        hits, over = fail_once(idmap.uid_of(o[order[i]]), where)
        try:
            for n in order:
                o[n].location.x = 2
            bpy.context.view_layer.update()
            wait(2)
        finally:
            over()
        own, got = [b - a for a, b in zip(first, steps_of(*order))], global_places(g0, read)
        print(f"RESULT {bpy.app.version_string[:3]} error {where}, object {i}: own {own} Global {got}", flush=True)
        if where == "after":
            want = [(0, 0, 0), (2, 2, 2)]
        elif i == 0:
            want = [(0, 0, 0), (1, 0, 0), (1, 2, 2), (2, 2, 2)]
        else:
            want = [(0, 0, 0), tuple(0 if k == i else 2 for k in range(3)), (2, 2, 2)]
        assert hits and own == [len(want) // 2, 1, 1] and got == want, f"{where} {i}: {own} {got}"


def test_an_error_with_a_mesh_change():
    """Its mesh and its place changed at once: tried again, both are in one step, and the way back has both."""
    ob, _one = two_objects()
    read = lambda: (plain(ob.location.x), plain(ob.data.vertices[0].co.x))
    was, first = read(), steps_of("B")[0]
    hits, over = fail_once(idmap.uid_of(ob), "push")
    try:
        ob.data.vertices[0].co.x += 1
        ob.data.update()
        ob.location.x = 2
        bpy.context.view_layer.update()
        now = read()
        wait(2)
    finally:
        over()
    got = places(ob, first, read)
    print(f"RESULT {bpy.app.version_string[:3]} error with a mesh change: {got}", flush=True)
    assert hits and got == [was, now], got


def test_an_error_with_a_new_scene_or_another_mesh():
    """A scene is made, or B gets another mesh, and recording it fails: tried again, its making is a step, and the
    change of its mesh is one, with the state of the new mesh. The other object's change is recorded at once."""
    for kind in ("scene", "mesh"):
        ob, one = two_objects()
        ob.data.vertices[0].co.x += 1        # a step of the mesh B leaves
        ob.data.update()
        bpy.context.view_layer.update()
        wait(3)
        first = steps_of("B", "One")
        if kind == "scene":
            it = bpy.data.scenes.new("Made")
        else:
            it, was = ob, ob.data
            it.data = bpy.data.meshes.new("Other")
            it.data.from_pydata([(0, 0, 0), (5, 0, 0), (0, 5, 0)], [], [(0, 1, 2)])
        one.location.x = 1
        hits, over = fail_once(idmap.claim(it), "push")
        try:
            bpy.context.view_layer.update()
            wait(3)
        finally:
            over()
        got = [(e.extra or {}).get("scene" if kind == "scene" else "mesh") for e in
               (hist(it).step(i) for i in range(first[0] if it is ob else 0, len(hist(it).entries)))] if hist(it) else None
        own = steps_of("One")[0] - first[1]
        print(f"RESULT {bpy.app.version_string[:3]} error with a new {kind}: {got}, One {own}", flush=True)
        assert hits and own == 1, (kind, hits, own)
        if kind == "scene":
            assert got == ["made"], got
        else:
            assert got == ["read"], got
            runtime._goto_history(hist(ob), first[0], True)
            assert ob.data == was and len(was.vertices) != 3, ob.data
            runtime._goto_history(hist(ob), len(hist(ob).entries), True)
            assert ob.data.name.startswith("Other") and len(ob.data.vertices) == 3, ob.data


def test_an_error_that_never_ends():
    """Recording B fails every time: it is said, One goes on, and B's change is recorded when the error is over."""
    ob, one = two_objects()
    for o in (ob, one):
        o.location.y = 1
    bpy.context.view_layer.update()
    wait(3)
    first = steps_of("B", "One")
    runtime._TOLD[:] = "", 0.0, False
    hits, over = fail_once(idmap.uid_of(ob), "before", 10 ** 9)
    try:
        ob.location.x = 5
        for v in (1, 2, 3):
            one.location.x = v
            bpy.context.view_layer.update()
            wait(3)
        own, told = [b - a for a, b in zip(first, steps_of("B", "One"))], runtime._TOLD[0]
    finally:
        over()
    wait(3)
    after = [b - a for a, b in zip(first, steps_of("B", "One"))]
    print(f"RESULT {bpy.app.version_string[:3]} an error that never ends: tries {len(hits)}, own {own}, then {after}: {told}", flush=True)
    assert own == [0, 3] and after == [1, 3], (own, after)
    assert told == guard.LOST_TEXT.format(guard.LABELS["datarec"]), told
    assert places(ob, first[0], lambda: plain(ob.location.x)) == [0, 5]


def test_an_object_added_with_a_modifier_that_points_at_it():
    """#731: one operation adds an object and a modifier of B that points at it, after B moved (or in the middle of
    its drag): one place back and forward in Global, the modifier points at the object again."""
    def target():
        return [m.object and m.object.name for m in bpy.data.objects["B"].modifiers]

    def hook():
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.object.hook_add_newob()
        bpy.ops.object.mode_set(mode="OBJECT")

    def script():
        e = bpy.data.objects.new("New", None)
        bpy.context.scene.collection.objects.link(e)
        bpy.data.objects["B"].modifiers.new("Hook", "HOOK").object = e

    wrong = []
    for add in (hook, script):
        for how in ("operator", "settled", "dragged"):
            ob, _one = two_objects()
            bpy.context.view_layer.objects.active = ob
            for o in bpy.context.view_layer.objects:
                o.select_set(o == ob)
            ob.location.x = 1
            bpy.context.view_layer.update()
            wait(0.6 if how == "dragged" else 3)
            if how == "dragged":
                ob.location.x = 2
            add()
            bpy.context.view_layer.update()
            if how == "operator":
                datarec.finish_operation("Add")
            wait(3)
            made, end = target(), globaltl.global_length(runtime.reg())
            runtime.set_global(bpy.context, True)
            runtime.global_goto(bpy.context, end - 1)
            runtime.global_goto(bpy.context, end)
            got = target()
            runtime.set_global(bpy.context, False)
            print(f"RESULT {bpy.app.version_string[:3]} added with a modifier: {add.__name__} {how}: {made} {got}", flush=True)
            if got != made or None in made or not made:
                wrong.append((add.__name__, how, made, got))
    assert not wrong, wrong


def points_at_new(kind):
    """A script lets B point at something new that no scene holds."""
    D, ob = bpy.data, bpy.data.objects["B"]
    if kind in ("collection", "collection of One", "collection in a collection"):
        c = D.collections.new("NewC")
        if kind == "collection of One":
            c.objects.link(D.objects["One"])
        elif kind == "collection in a collection":
            parent = D.collections.new("P")
            bpy.context.scene.collection.children.link(parent)
            wait(3)
            parent.children.link(c)
        m = ob.modifiers.new("Bo", "BOOLEAN")
        m.operand_type, m.collection = "COLLECTION", c
    elif kind == "Boolean object":
        ob.modifiers.new("Bo", "BOOLEAN").object = D.objects.new("Cut", D.meshes.new("CutM"))
    elif kind == "Hook":
        ob.modifiers.new("H", "HOOK").object = D.objects.new("Cut", None)
    elif kind == "constraint":
        ob.constraints.new("COPY_ROTATION").target = D.objects.new("Cut", None)
    elif kind == "parent":
        ob.parent = D.objects.new("Cut", None)
    elif kind == "collection in nodes":
        g = D.node_groups.new("G", "GeometryNodeTree")
        g.nodes.new("GeometryNodeCollectionInfo").inputs[0].default_value = D.collections.new("NewC")
        ob.modifiers.new("N", "NODES").node_group = g
    else:
        ob["it"] = D.node_groups.new("G", "ShaderNodeTree")


def pointed_at():
    ob = bpy.data.objects["B"]
    out = [ob.parent, ob.get("it"), *(c.target for c in ob.constraints)]
    for m in ob.modifiers:
        out += [getattr(m, k, None) for k in ("object", "collection", "node_group")]
        out += [n.inputs[0].default_value for n in getattr(out[-1], "nodes", ())]
    return [x and x.name for x in out]


def test_new_data_in_no_scene_that_an_object_points_at():
    """#731: after one place back and one forward in Global, B points at it again, B moved before or One did."""
    wrong = []
    for kind in ("collection", "collection of One", "Boolean object", "Hook", "collection in a collection", "constraint",
                 "parent", "collection in nodes", "node group"):
        for moved in ("B", "One"):
            two_objects()
            bpy.data.objects[moved].location.x = 1
            bpy.context.view_layer.update()
            wait(3)
            points_at_new(kind)
            bpy.context.view_layer.update()
            wait(3)
            made, end = pointed_at(), globaltl.global_length(runtime.reg())
            runtime.set_global(bpy.context, True)
            runtime.global_goto(bpy.context, end - 1)
            runtime.global_goto(bpy.context, end)
            got = pointed_at()
            runtime.set_global(bpy.context, False)
            print(f"RESULT {bpy.app.version_string[:3]} new {kind}, {moved} moved before: {made} {got}", flush=True)
            if got != made or not any(made):
                wrong.append((kind, moved, made, got))
    assert not wrong, wrong


def test_data_no_object_uses_in_the_drag():
    """#731: data no object uses is deleted or changes in the middle of a drag: the drag stays one step."""
    for kind, new, change in (
            ("collection deleted", lambda: bpy.data.collections.new("L"), lambda c: bpy.data.collections.remove(c)),
            ("node group deleted", lambda: bpy.data.node_groups.new("L", "ShaderNodeTree"), lambda g: bpy.data.node_groups.remove(g)),
            ("text changed", lambda: bpy.data.texts.new("L"), lambda t: t.write("x"))):
        ob, _one = two_objects()
        it = new()
        if hasattr(it, "use_fake_user"):
            it.use_fake_user = True
        bpy.context.scene.frame_end += 1
        bpy.context.view_layer.update()
        wait(3)
        sc = bpy.context.scene
        first, was = steps_of("B")[0], len(hist(sc).entries)
        for v in (1, 2, 3, 4):
            ob.location.x = v
            if v == 3:
                change(it)
                sc.update_tag()
            bpy.context.view_layer.update()
            wait(0.5)
        wait(3)
        own, scene = steps_of("B")[0] - first, len(hist(sc).entries) - was
        print(f"RESULT {bpy.app.version_string[:3]} {kind} in the drag: own {own}, scene {scene}", flush=True)
        assert (own, scene) == (1, 1), (kind, own, scene)


if __name__ == "__main__":
    for t in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        H.run(t)
    H.finish()
