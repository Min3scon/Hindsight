"""#719: two different changes 0.8 s apart are two steps, and the value in between is on the slider. A change
only continues the step before it (D147) when it changes the same settings, compared inside a value that holds
several (a constraint stack, a modifier, a vector). A colour is one value: its wheel moves any of its channels."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime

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
            assert (h.cursor, len(h.entries)) == (n + 1, n + 1), (what, h.cursor, len(h.entries), n)
            assert bool(step.records) == bool(along), (what, "the stroke's step holds the value made with it")
            seq, far = step.seq, tuple(ob.location)
            for axis, value in typed:
                wait(0.8)
                ob.location[axis] = value
                bpy.context.view_layer.update()
            wait(3)
            assert h.entries[n].seq == seq, what
            shown = [far] + [(w if isinstance(w, tuple) else (w, far[1])) + far[2:] for w in want]
            got = places(ob, n + 1, lambda: (plain(tuple(ob.location)), H.assert_same(H.snapshot(ob), shape, what)))
            assert [g[0] for g in got] == [plain(x) for x in shown], (what, got, shown)


if __name__ == "__main__":
    for t in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        H.run(t)
    H.finish()
