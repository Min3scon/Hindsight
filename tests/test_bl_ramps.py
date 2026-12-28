"""#727: a colour ramp, a curve mapping, a bevel profile and the Normal node's direction are recorded."""
import contextlib, os, shutil, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime
from hindsight.bl.adapters import core, materials, objects, settings
from hindsight.core.history import known

D = bpy.data


def fresh():
    L.fresh_scene()
    m = D.materials.new("M")
    m.use_nodes = True
    D.objects["B"].data.materials.append(m)
    for kind, name in (("ShaderNodeValToRGB", "Ramp"), ("ShaderNodeRGBCurve", "Curve"), ("ShaderNodeNormal", "Normal")):
        m.node_tree.nodes.new(kind).name = name
    D.objects["B"].modifiers.new("Bevel", "BEVEL").profile_type = "CUSTOM"
    bpy.context.view_layer.update()
    L.track_all()
    L.tick_like("set up")


def node(name):
    return D.materials["M"].node_tree.nodes[name]


def ramp():
    r = node("Ramp").color_ramp
    return [(round(e.position, 4), tuple(round(c, 4) for c in e.color)) for e in r.elements], r.interpolation, r.color_mode


def points(pts):
    return [(tuple(round(x, 4) for x in p.location), getattr(p, "handle_type", "")) for p in pts]


def curve():
    m = node("Curve").mapping
    return [points(c.points) for c in m.curves], tuple(round(x, 4) for x in (*m.black_level, m.clip_min_x, m.clip_max_x))


def profile():
    return points(D.objects["B"].modifiers["Bevel"].custom_profile.points)


def direction():
    return tuple(round(x, 4) for x in node("Normal").outputs[0].default_value)


@contextlib.contextmanager
def before_727():
    """What is recorded in here is as an older version recorded it: without ramps and curves."""
    types, core._CURVE_TYPES = core._CURVE_TYPES, frozenset()
    core._PROPS.clear()
    materials.forget_materials()
    try:
        yield
    finally:
        core._CURVE_TYPES = types
        core._PROPS.clear()
        materials.forget_materials()


@contextlib.contextmanager
def refused():
    try:
        yield
    except ValueError:
        return
    raise AssertionError("written")


def hist():
    return runtime.reg().history_for(idmap.uid_of(D.objects["B"]))


def do(change):
    change()
    D.materials["M"].node_tree.update_tag()
    D.materials["M"].update_tag()
    D.objects["B"].update_tag()
    bpy.context.view_layer.update()
    L.tick_like("Change")


def walk(read, changes):
    """Each change is one step, and every place shows what was there, back and forward twice."""
    first, want = len(hist().entries) if hist() else 0, [read()]
    for c in changes:
        do(c)
        want.append(read())
    assert len(hist().entries) == first + len(changes), (len(hist().entries) - first, "steps")
    see(read, first, want)
    return first, want


def see(read, first, want):
    n = len(want)
    for i in [*range(n - 1, -1, -1), *range(n), *range(n - 1, -1, -1), n - 1]:
        runtime._goto_history(hist(), first + i, True)
        assert read() == want[i], (i, read(), want[i])
        L.tick_like("nothing")
        assert len(hist().entries) == first + n - 1, (i, "a step nobody made")


def ramp_changes():
    r = lambda: node("Ramp").color_ramp
    return [lambda: setattr(r().elements[1], "position", 0.7), lambda: setattr(r().elements[0], "color", (1, 0, 0, 0.5)),
            lambda: setattr(r().elements.new(0.3), "color", (0, 1, 0, 1)), lambda: r().elements.new(0.5),
            lambda: r().elements.remove(r().elements[1]), lambda: setattr(r(), "interpolation", "CONSTANT"),
            lambda: setattr(r(), "color_mode", "HSV")]


def test_ramp():
    fresh()
    walk(ramp, ramp_changes())


def test_curve():
    fresh()
    m = lambda: node("Curve").mapping

    def clip():
        m().clip_max_x = 3
        m().clip_min_x = 2
        m().update()
    walk(curve, [lambda: (m().curves[3].points.new(0.4, 0.8), m().update()),
                 lambda: setattr(m().curves[3].points[1], "handle_type", "VECTOR"),
                 lambda: (setattr(m().curves[0].points[0], "location", (0.1, 0.4)), m().update()),
                 lambda: (m().curves[3].points.remove(m().curves[3].points[1]), m().update()),
                 lambda: setattr(m(), "black_level", (0.2, 0.1, 0)), clip])


def test_profile():
    fresh()
    p = lambda: D.objects["B"].modifiers["Bevel"].custom_profile
    walk(profile, [lambda: (p().points.add(0.7, 0.2), p().update()), lambda: (p().points.add(0.9, 0.6), p().update()),
                   lambda: (p().points.remove(p().points[1]), p().update())])


def test_normal_node():
    fresh()
    walk(direction, [lambda: setattr(node("Normal").outputs[0], "default_value", (0.6, 0, 0.8))])


def test_saved_and_opened():
    fresh()
    first, want = walk(ramp, ramp_changes()[:4])
    path = os.path.join(tempfile.mkdtemp(), "ramps.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    L.tick_like("opened")
    see(ramp, first, want)


def test_a_file_from_before_727():
    """Opening it makes no step, and going back over the first change of a ramp gives the ramp there was."""
    with before_727():
        fresh()
        do(lambda: setattr(node("Ramp").color_ramp.elements[1], "position", 0.7))
        do(lambda: setattr(D.objects["B"], "location", (1, 2, 3)))
        n, was = len(hist().entries), ramp()
        path = os.path.join(tempfile.mkdtemp(), "old.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    L.tick_like("opened")
    assert len(hist().entries) == n, (len(hist().entries) - n, "steps nobody made")
    do(lambda: setattr(node("Ramp").color_ramp.elements[1], "position", 0.4))
    assert len(hist().entries) == n + 1
    now = ramp()
    for again in range(2):          # the second time saved by this version and opened again
        for i, want in ((n, was), (n + 1, now), (0, was), (n, was), (n + 1, now), (0, was), (n + 1, now)):
            runtime._goto_history(hist(), i, True)
            L.tick_like("nothing")
            assert ramp() == want, (again, i, ramp(), want)
            assert len(hist().entries) == n + 1, (again, i, "a step nobody made")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        L.tick_like("opened")


def older_file():
    """Saved by the same Blender, or the last one before it: one from a newer Blender loses settings on opening, and that is a change of its own."""
    return max(f for f in os.listdir(os.path.join(os.path.dirname(__file__), "fixtures", "older_builds", "ramps")) if f <= "ramp_%d%d.blend" % bpy.app.version[:2])


def test_a_ramp_changed_in_an_older_version():
    """The file: a handle to 0.7 here, saved; to 0.4 in the version before #727 (d76f9636), saved there. That is a change from outside."""
    fresh()
    name = older_file()
    path = shutil.copy(os.path.join(os.path.dirname(__file__), "fixtures", "older_builds", "ramps", name), tempfile.mkdtemp())
    bpy.ops.wm.open_mainfile(filepath=path)
    L.tick_like("opened")
    h = hist()
    n = len(h.entries)
    assert h.entries[-1].meta["label"] == runtime.OUTSIDE_LABEL and h.cursor == n, [e.meta["label"] for e in h.entries]
    for i, want in ((n, 0.4), (n - 1, 0.7), (0, 1.0), (n - 1, 0.7), (n, 0.4)):
        runtime._goto_history(hist(), i, True)
        L.tick_like("nothing")
        assert ramp()[0][1][0] == want, (i, ramp(), want)
        assert len(hist().entries) == n, (i, "a step nobody made")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    L.tick_like("opened")
    assert len(hist().entries) == n and ramp()[0][1][0] == 0.4, "said once"
    # two such steps: the last one holds what was there, and another object's step (a shared mesh, one history) says nothing
    ob, u = D.objects["B"], idmap.uid_of(D.objects["B"])
    held = dict(datarec._state(u).values)
    do(lambda: setattr(node("Ramp").color_ramp.elements[1], "position", 0.2))
    assert len(hist().entries) == n + 1
    hist().entries[-1].meta["label"] = runtime.OUTSIDE_LABEL
    with before_727():
        rec = {"values": [[a, p, v] for (a, p), v in datarec.capture(ob).items()]}
    keys = [(r.adapter, p) for r in hist().step(n).records for p in r.changes]
    got, saved = runtime._saved_or_dropped(rec, u, [1 << 30]), runtime._saved_values(rec)
    assert keys and all(got[k] == held[k] != saved[k] for k in keys), "the first of the two counted"
    with mock.patch.object(type(hist().entries[0]), "target", "another"):
        assert runtime._saved_or_dropped(rec, u, [1 << 30]) == saved, "filled in from another object's step"


def test_a_ramp_changed_in_an_older_version_with_the_position_back():
    """The same file with the slider back, before the step in which the older version took the ramp out. Its slider doesn't move a ramp: 0.7 is untouched."""
    name = older_file()
    fresh()
    for at in (0, 1):
        for put in (0.4, 0.7):
            path = shutil.copy(os.path.join(os.path.dirname(__file__), "fixtures", "older_builds", "ramps", name), tempfile.mkdtemp())
            with before_727(), mock.patch.object(runtime, "_saved_or_dropped", lambda rec, u, left: runtime._saved_values(rec)):
                bpy.ops.wm.open_mainfile(filepath=path)
                L.tick_like("opened")
                n = len(hist().entries)
                assert [e.meta["label"] for e in hist().entries].index(runtime.OUTSIDE_LABEL) == 1 and n == 2, [e.meta["label"] for e in hist().entries]
                runtime._goto_history(hist(), at, True)
                node("Ramp").color_ramp.elements[1].position = put
                datarec._state(idmap.uid_of(D.objects["B"])).values = datarec.capture(D.objects["B"])
                bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            L.tick_like("opened")
            made = [e.meta["label"] for e in hist().entries[n:]]
            assert ramp()[0][1][0] == put, (at, ramp())
            if put == 0.7:
                assert not made and hist().cursor == at, (at, made, "a step nobody made")
                continue
            assert made == [runtime.OUTSIDE_LABEL] and hist().cursor == n + 1, (at, made, "the change is lost")
            for i, want in ((n, 0.7), (n + 1, 0.4), (0, None), (n + 1, 0.4)):
                runtime._goto_history(hist(), i, True)
                L.tick_like("nothing")
                assert want is None or ramp()[0][1][0] == want, (at, i, ramp(), want)
                assert len(hist().entries) == n + 1, (at, i, "a step nobody made")


def test_a_ramp_changed_in_an_older_version_takes_every_history_to_its_end():
    """One position for all and it is back: with only B's ramp changed C's position goes to its end too, what is on screen stays, and C's step is kept."""
    name = older_file()
    fresh()
    path = shutil.copy(os.path.join(os.path.dirname(__file__), "fixtures", "older_builds", "ramps", name), tempfile.mkdtemp())
    with before_727(), mock.patch.object(runtime, "_saved_or_dropped", lambda rec, u, left: runtime._saved_values(rec)):
        bpy.ops.wm.open_mainfile(filepath=path)
        L.tick_like("opened")
        L.track_all()
        runtime.set_global(bpy.context, True)
        do(lambda: setattr(D.objects["C"], "location", (1, 2, 3)) or D.objects["C"].update_tag())
        runtime.global_goto(bpy.context, len(runtime._groups(runtime._visible_uids())) - 1)
        node("Ramp").color_ramp.elements[1].position = 0.4
        datarec._state(idmap.uid_of(D.objects["B"])).values = datarec.capture(D.objects["B"])
        c = runtime.reg().history_for(idmap.uid_of(D.objects["C"]))
        at = tuple(D.objects["C"].location)
        assert (c.cursor, len(c.entries)) == (0, 1) and at != (1, 2, 3), "C is back"
        bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    L.tick_like("opened")
    c = runtime.reg().history_for(idmap.uid_of(D.objects["C"]))
    assert c.cursor == len(c.entries) == 2 and tuple(D.objects["C"].location) == at, (c.cursor, len(c.entries), "C stays back")
    assert hist().entries[-1].meta["label"] == runtime.OUTSIDE_LABEL and hist().cursor == len(hist().entries) and ramp()[0][1][0] == 0.4
    runtime._goto_history(c, 1, True)
    assert tuple(D.objects["C"].location) == (1, 2, 3), "C's own step"


def test_only_what_older_versions_lacked_is_filled_in():
    """Anything else that is new in a record is a change."""
    old = {"a": 1}
    assert known(old, {"a": 1, "b": 2}) is old
    trees = [{"nodes": [["custom", "T"]], "links": [], "node": {"custom": rec}} for rec in (old, {"a": 1, "out": 2, "node_tree": 3})]
    assert known(*trees) == {**trees[0], "node": {"custom": {"a": 1, "out": 2}}}
    assert known(old, {"a": 1, "out": 2, "node_tree": 3}, "data.values") == {"a": 1, "node_tree": 3}


class Settings(bpy.types.PropertyGroup):
    """An add-on's own, with names that are ours elsewhere."""
    out: bpy.props.IntProperty()
    node_tree: bpy.props.IntProperty()
    prop: bpy.props.IntProperty()


def test_a_persons_own_names():
    """A property or a node a person or an add-on named like a part of a record: made, changed, renamed and deleted are a step each,
    and every place has what there was, by the object's slider and by Global's."""
    curve_like = {"set": 1, "points": 2}

    def plain(v):
        return v.to_dict() if hasattr(v, "to_dict") else v

    def props(of, inside=None):
        """The properties of a datablock, or of a group in it."""
        at = lambda: of()[inside] if inside else of()

        def put(k, v):
            at()[k] = v
        return lambda: {k: plain(v) for k, v in at().items() if not k.startswith(("_hindsight", "hindsight"))}, put, lambda k: at().__delitem__(k)

    def addon():
        ob = lambda: D.objects["B"].ours
        return (lambda: {k: getattr(ob(), k) for k in ("out", "node_tree", "prop") if ob().is_property_set(k)},
                lambda k, v: setattr(ob(), k, v), lambda k: ob().property_unset(k))

    def nodes():
        nt = lambda: D.materials["M"].node_tree.nodes

        def put(k, v):
            (nt().get(k) or nt().new("ShaderNodeValue")).name = k
            nt()[k].outputs[0].default_value = v if type(v) is int else 9
        return (lambda: {n.name: n.outputs[0].default_value for n in nt() if n.type == "VALUE"}, put, lambda k: nt().remove(nt()[k]))

    def layers():
        vls = lambda: bpy.context.scene.view_layers

        def put(k, v):
            (vls().get(k) or vls().new(k)).pass_alpha_threshold = v / 10
        return lambda: {v.name: round(v.pass_alpha_threshold * 10) for v in vls()}, put, lambda k: vls().remove(vls()[k])

    def hair():
        d = lambda: D.objects["Other"].data

        def put(k, v):
            (d().attributes.get(k) or d().attributes.new(k, "FLOAT", "POINT")).data[0].value = v
            d().update_tag()
        return (lambda: {a.name: a.data[0].value for a in d().attributes if a.name in ("out", "node_tree", "prop")}, put,
                lambda k: (d().attributes.remove(d().attributes[k]), d().update_tag()))

    bpy.utils.register_class(Settings)
    bpy.types.Object.ours = bpy.props.PointerProperty(type=Settings)
    try:
        for where in ("object", "group", "mesh", "material", "light", "bone", "add-on", "nodes", "view layer", "hair"):
            fresh()
            name = "B"
            if where in ("light", "bone", "hair"):
                name = "Other"
                data = {"light": lambda: D.lights.new("L", "POINT"), "bone": lambda: D.armatures.new("L"), "hair": lambda: D.hair_curves.new("L")}[where]()
                if where == "hair":
                    data.add_curves([3])
                bpy.context.scene.collection.objects.link(D.objects.new(name, data))
            if where == "bone":
                bpy.context.view_layer.objects.active = D.objects[name]
                bpy.ops.object.mode_set(mode="EDIT")
                data.edit_bones.new("node").tail = (0, 0, 1)
                bpy.ops.object.mode_set(mode="OBJECT")
            D.objects["B"]["cfg"] = {"in": 1}
            bpy.context.view_layer.update()
            L.track_all()
            L.tick_like("set up")
            read, put, drop = {
                "object": lambda: props(lambda: D.objects["B"]), "group": lambda: props(lambda: D.objects["B"], "cfg"),
                "mesh": lambda: props(lambda: D.objects["B"].data), "material": lambda: props(lambda: D.materials["M"]),
                "light": lambda: props(lambda: D.lights["L"]), "view layer": layers, "hair": hair,
                "bone": lambda: props(lambda: D.objects["Other"].pose.bones["node"]), "add-on": addon, "nodes": nodes}[where]()
            owner = lambda: bpy.context.scene if where == "view layer" else D.objects[name]
            h = lambda: runtime.reg().history_for(idmap.uid_of(owner()))
            count = lambda: len(h().entries) if h() else 0
            changes = []
            for k in ("out", "node_tree"):
                changes += [lambda k=k: put(k, 5), lambda k=k: put(k, 6), lambda k=k: (drop(k), put("prop", 6)),
                            lambda k=k: (drop("prop"), put(k, 6)), lambda k=k: drop(k)]
            if where not in ("add-on", "nodes", "view layer", "hair"):
                changes += [lambda: put("like", curve_like), lambda: drop("like")]
            want, places, first = [read()], [L.max_seq()], count()
            for i, c in enumerate(changes):
                do(lambda: (c(), owner().update_tag()))
                assert count() == first + i + 1, (where, i, count() - first, "steps")
                want.append(read())
                places.append(L.max_seq())
            n = len(changes)
            for i in [*range(n, -1, -1), *range(n + 1)]:
                runtime._goto_history(h(), first + i, True)
                assert read() == want[i], (where, i, read(), want[i])
                L.tick_like("nothing")
                assert count() == first + n, (where, i, "a step nobody made")
            for i in [*range(n, -1, -1), *range(n + 1)]:
                L.goto_after(places[i])
                assert read() == want[i], ("Global", where, i, read(), want[i])
                L.tick_like("nothing")
                assert count() == first + n, ("Global", where, i, "a step nobody made")
    finally:
        del bpy.types.Object.ours
        bpy.utils.unregister_class(Settings)


def test_more_points_than_a_curve_can_have():
    """A record like that is damaged: nothing of it is written, and the ramp, curve or profile stays as it is."""
    fresh()
    bevel = D.objects["B"].modifiers["Bevel"].custom_profile
    for cv, most, other in ((node("Ramp").color_ramp, 32, {"color_mode": "HSV"}), (bevel, 511, {"use_clip": False}),
                            (node("Curve").mapping, 32767, {"clip_max_x": 3.0})):
        was, record = core.curve_values(cv), core.curve_values(cv)
        assert record["set"] != record["set"] | other
        record["set"].update(other)
        record["points"][-1] = record["points"][-1][:1] * (most + 1)
        with refused():
            core.set_curve_values(cv, record)
        assert core.curve_values(cv) == was, cv
    record["set"], record["points"] = {}, [core.curve_values(bevel)["points"][0][:1] * 600]
    with refused(), mock.patch.dict(core._CURVE_TYPES, CurveProfile=1000):      # (a Blender that takes fewer than is written there)
        core.set_curve_values(bevel, record)


def test_the_settings_of_a_ramp_and_a_curve():
    """What is read of a ramp, a curve, a profile and their points is what is written back, and nothing else."""
    fresh()
    b = D.objects["B"]
    names = lambda: [x.name for x in (b, b.data, D.materials["M"], D.materials["M"].node_tree)]
    other, first = {"set": {"name": "Other"}, "points": []}, names()
    for cv in (b.modifiers["Bevel"].custom_profile, node("Ramp").color_ramp, node("Curve").mapping):
        for st in (cv, core._curve_lists(cv)[0][0]):
            read_of = {row[0] for row in core._props(st, core._CURVE_SKIP, ())}
            was = core.struct_values(st, core._CURVE_SKIP)
            core.REFUSED.clear()
            core.set_struct_values(st, {**was, "id_data": other})
            assert len(core.REFUSED) == 1 and core.struct_values(st, core._CURVE_SKIP) == was, (st, core.REFUSED)
            assert names() == first, (st, names())
            assert read_of == core._CURVE_NAMES[st.bl_rna.identifier], (st, read_of)
    for st, name in ((b, "data"), (b.modifiers["Bevel"], "id_data"), (node("Ramp"), "id_data")):
        core.set_struct_values(st, {name: other})
        assert names() == first, (st, names())
    core.REFUSED.clear()
    bevel = b.modifiers["Bevel"].custom_profile
    bevel.initialize(5)
    core.set_curve_values(bevel, core.curve_values(bevel))
    assert len(bevel.segments) == 5, "its number of segments stays"


def test_as_many_points_as_a_curve_can_have():
    """A full ramp, a long curve and a long profile are recorded, and the slider brings them back."""
    fresh()
    line = lambda n: [(i + 1) / (n + 2) for i in range(n)]

    def fill():
        r, m, p = node("Ramp").color_ramp, node("Curve").mapping, D.objects["B"].modifiers["Bevel"].custom_profile
        for x in line(32 - len(r.elements)):
            r.elements.new(x).color = (x, 0, 1 - x, 1)
        for x in line(500):
            m.curves[3].points.new(x, x * x)
        m.update()
        for x in line(511 - len(p.points)):
            p.points.add(1 - x, x)
        p.initialize(len(p.segments))       # (update() would take one away of two that are closer than 1%)

    def bevelled():
        me = D.objects["B"].evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        return [tuple(round(x, 4) for x in v.co) for v in me.vertices]
    D.objects["B"].modifiers["Bevel"].segments = 8
    do(lambda: None)
    walk(lambda: (ramp(), curve(), profile(), bevelled()), [fill, lambda: setattr(node("Ramp").color_ramp.elements[5], "color", (1, 1, 1, 1))])
    assert (len(ramp()[0]), len(curve()[0][3]), len(profile())) == (32, 502, 511)


def test_back_over_a_deleted_node():
    """The node comes back as the last of the tree's list: no step, and the steps ahead stay (also when the file is saved)."""
    fresh()
    first, was = len(hist().entries) if hist() else 0, ramp()
    do(lambda: D.materials["M"].node_tree.nodes.remove(node("Ramp")))
    do(lambda: setattr(D.objects["B"], "location", (1, 2, 3)))
    runtime._goto_history(hist(), first, True)
    assert ramp() == was
    L.tick_like("nothing")
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "back.blend"))
    assert (len(hist().entries), hist().cursor) == (first + 2, first), "a step nobody made"


def test_a_deleted_node_in_a_file_from_before_727():
    """The old record doesn't hold the ramp of the node that comes back: what it comes back with is known at once."""
    with before_727():
        fresh()
        first = len(hist().entries) if hist() else 0
        do(lambda: D.materials["M"].node_tree.nodes.remove(node("Ramp")))
    runtime._goto_history(hist(), first, True)
    was = ramp()
    do(lambda: setattr(node("Ramp").color_ramp.elements[1], "position", 0.4))
    at, now = hist().cursor, ramp()
    assert at == first + 3, (at, first)             # the removal, a Back to where the slider stood, the value
    for i, want in ((first, was), (first + 2, was), (at, now)) * 2:
        runtime._goto_history(hist(), first + 1, True)
        assert "Ramp" not in D.materials["M"].node_tree.nodes
        runtime._goto_history(hist(), i, True)
        assert ramp() == want, (i, ramp(), want)


def test_a_node_of_another_type_in_a_file_from_before_727():
    """An RGB curve made into a vector curve of the same name: going back doesn't give the RGB curve the other one's points."""
    with before_727():
        fresh()
        first, was = len(hist().entries) if hist() else 0, curve()
        do(lambda: D.materials["M"].node_tree.nodes.remove(node("Curve")) or
           setattr(D.materials["M"].node_tree.nodes.new("ShaderNodeVectorCurve"), "name", "Curve"))
    L.tick_like("nothing")
    now = curve()
    assert now != was and len(hist().entries) == first + 1
    for i, want in ((first, was), (first + 1, now)) * 2:
        runtime._goto_history(hist(), i, True)
        assert curve() == want, (i, curve(), want)


def test_a_file_from_before_727_saved_with_the_position_back():
    """One position for all, steps of another object are ahead: B's record is filled in all the same, or the first change of its profile would be lost."""
    with before_727():
        fresh()
        runtime.set_global(bpy.context, True)
        do(lambda: setattr(D.objects["C"], "location", (1, 2, 3)) or D.objects["C"].update_tag())
        c = runtime.reg().history_for(idmap.uid_of(D.objects["C"]))
        n, first = len(c.entries), len(hist().entries) if hist() else 0
        runtime.global_goto(bpy.context, len(runtime._groups(runtime._visible_uids())) - 1)
        path = os.path.join(tempfile.mkdtemp(), "back.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    c = runtime.reg().history_for(idmap.uid_of(D.objects["C"]))
    assert (len(c.entries), c.cursor) == (n, n - 1), "the step ahead is still there"
    was = profile()
    do(lambda: setattr(D.objects["B"].modifiers["Bevel"].custom_profile.points[0], "location", (0.8, 0.1)))
    assert hist() and len(hist().entries) == first + 1 and profile() != was, "the change is a step"
    runtime._goto_history(hist(), first, True)
    assert profile() == was, (profile(), was)


def gn(name):
    return D.node_groups["G"].nodes[name]


def join(*names):
    """The links into the Join Geometry node made anew, in this order."""
    ln = D.node_groups["G"].links
    for l in [l for l in ln if l.to_node.name == "Join"]:
        ln.remove(l)
    for x in names:
        ln.new(gn(x).outputs[0], gn("Join").inputs[0])


def joined():
    """The order of the links into the Join Geometry node, and the corners of the mesh it gives."""
    bpy.context.view_layer.update()
    me = D.objects["B"].evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    return [l.from_node.name for l in D.node_groups["G"].links if l.to_node.name == "Join"], [round(x, 3) for v in me.vertices for x in v.co]


def fresh_join():
    """B's mesh is a cube (its size from a curve), a grid and a line, joined in that order."""
    fresh()
    D.objects["B"].modifiers.remove(D.objects["B"].modifiers["Bevel"])
    g = D.node_groups.new("G", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    for kind, name in (("NodeGroupOutput", "Out"), ("GeometryNodeJoinGeometry", "Join"), ("GeometryNodeMeshCube", "Cube"),
                       ("GeometryNodeMeshGrid", "Grid"), ("GeometryNodeMeshLine", "Line"), ("ShaderNodeFloatCurve", "Size")):
        g.nodes.new(kind).name = name
    gn("Size").inputs["Value"].default_value = 0.5
    g.links.new(gn("Size").outputs[0], gn("Cube").inputs["Size"])
    join("Cube", "Grid", "Line")
    g.links.new(gn("Join").outputs[0], gn("Out").inputs[0])
    D.objects["B"].modifiers.new("GN", "NODES").node_group = g
    bpy.context.view_layer.update()
    L.track_all()
    L.tick_like("set up")


def join_changes():
    return [lambda: join("Grid", "Cube", "Line"), lambda: (join("Cube", "Grid", "Line"), setattr(gn("Grid").inputs[0], "default_value", 3.0)),
            lambda: join("Grid", "Line", "Cube"), lambda: D.node_groups["G"].nodes.remove(gn("Line"))]


def test_link_order():
    """Two links into one socket swapped, swapped back together with a value, one put back at the end, and a node
    deleted (it comes back as the last of its list): a step each, and each place has its order."""
    fresh_join()
    walk(joined, join_changes())


def test_link_order_in_a_file_from_before_727():
    with before_727():
        fresh_join()
        first, want = walk(joined, join_changes())
        path = os.path.join(tempfile.mkdtemp(), "old.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    L.tick_like("opened")
    see(joined, first, want)


def test_a_curve_in_geometry_nodes():
    """The mesh follows the curve at once: its table is made again and Blender is told."""
    fresh_join()
    m = lambda: gn("Size").mapping
    walk(joined, [lambda: (m().curves[0].points.new(0.5, 0.9), m().update(), D.node_groups["G"].update_tag()),
                  lambda: (setattr(m().curves[0].points[1], "location", (0.5, 0.2)), m().update(), D.node_groups["G"].update_tag())])


def test_a_keyed_handle_and_normal():
    """What an animation sets follows the frame: another frame is no step."""
    fresh()
    nt = D.materials["M"].node_tree
    for f, x in ((1, 0.2), (10, 0.8)):
        node("Ramp").color_ramp.elements[1].position = x
        nt.keyframe_insert('nodes["Ramp"].color_ramp.elements[1].position', frame=f)
        node("Normal").outputs[0].default_value = (x, 0, (1 - x * x) ** 0.5)
        nt.keyframe_insert('nodes["Normal"].outputs[0].default_value', frame=f)
    do(lambda: bpy.context.scene.frame_set(1))
    n = len(hist().entries) if hist() else 0
    for f in (10, 1, 10):
        do(lambda: bpy.context.scene.frame_set(f))
        assert (len(hist().entries) if hist() else 0) == n, "a step for another frame"
    told = []
    with mock.patch.object(runtime, "tell", told.append):
        walk(lambda: ramp()[1:], [lambda: setattr(node("Ramp").color_ramp, "interpolation", "CONSTANT")])
    assert not told, told
    core.REFUSED.clear()
    materials.write_tree(nt, materials.capture_tree(nt))
    assert not core.REFUSED, "what follows the animation isn't written, so nothing is refused"


def test_the_views_curve_in_a_new_scene():
    """A new scene has no view curve until its switch is on: the switch is written first."""
    one, two = (D.scenes.new(n).view_settings for n in ("one", "two"))
    one.use_curve_mapping = True
    one.curve_mapping.curves[3].points.new(0.4, 0.8)
    want = core.struct_values(one)
    core.set_struct_values(two, want)
    assert core.struct_values(two) == want


def test_a_damaged_record():
    """What a damaged record holds is compared as it is: nothing raises, and recording goes on."""
    fresh()
    do(lambda: setattr(node("Ramp").color_ramp.elements[1], "position", 0.7))
    v = datarec._state(idmap.uid_of(D.objects["B"])).values
    k = next(k for k in v if k[1].startswith("@mat:"))
    good = v[k]
    for part in ("nodes", "links", "node"):
        for bad in (5, None, [5], [[1]], [[[], {}]], {"a": 1}, "x"):
            harmed = {**good, "tree": {**good["tree"], part: bad}}
            known(harmed, good), known(good, harmed)
    v[k] = {**good, "tree": {**good["tree"], "nodes": 5}}
    n = len(hist().entries)
    do(lambda: setattr(D.objects["B"].location, "x", 3.0))
    do(lambda: setattr(D.objects["B"].location, "x", 5.0))
    assert len(hist().entries) == n + 2, (n, len(hist().entries))


def light():
    nt = D.lights["L"].node_tree
    return (round(nt.nodes["Emission"].inputs["Strength"].default_value, 4), sorted(n.name for n in nt.nodes),
            [round(e.position, 4) for e in nt.nodes["LR"].color_ramp.elements], len(nt.links))


def test_a_lights_nodes():
    L.fresh_scene()
    li = D.lights.new("L", "POINT")
    ob = D.objects.new("Lamp", li)
    bpy.context.scene.collection.objects.link(ob)
    li.use_nodes = True
    li.node_tree.nodes.new("ShaderNodeValToRGB").name = "LR"
    bpy.context.view_layer.update()
    L.track_all()
    L.tick_like("set up")
    nt = lambda: D.lights["L"].node_tree
    h = lambda: runtime.reg().history_for(idmap.uid_of(D.objects["Lamp"]))
    want = [light()]
    for c in (lambda: setattr(nt().nodes["Emission"].inputs["Strength"], "default_value", 5.0),
              lambda: setattr(nt().nodes["LR"].color_ramp.elements[1], "position", 0.6),
              lambda: nt().links.new(nt().nodes["LR"].outputs[0], nt().nodes["Emission"].inputs[0]),
              lambda: nt().nodes.new("ShaderNodeTexNoise")):
        c()
        nt().update_tag()
        bpy.context.view_layer.update()
        L.tick_like("Change")
        want.append(light())
    assert len(h().entries) == 4, len(h().entries)
    for i in (3, 2, 1, 0, 4, 0, 1, 2, 3, 4):
        runtime._goto_history(h(), i, True)
        L.tick_like("nothing")
        assert light() == want[i], (i, light(), want[i])
    assert len(h().entries) == 4, "a step nobody made"
    # a file from before #727 has no nodes in the light's record: no step for them
    held = [v for v in datarec._state(idmap.uid_of(D.objects["Lamp"])).values.values() if isinstance(v, dict) and "node_tree" in v]
    assert len(held) == 1, len(held)
    del held[0]["node_tree"]
    D.lights["L"].update_tag()
    bpy.context.view_layer.update()
    L.tick_like("nothing")
    assert len(h().entries) == 4, "a step for what the older version did not read"
    # made again with its nodes switched off: the nodes are there all the same
    D.lights["L"].use_nodes = False
    materials.forget_materials()        # (what was read before it)
    was, want = settings.settings_of(D.lights["L"], objects._DATA_SKIP), light()
    D.lights.remove(D.lights["L"])
    settings.write_settings(D.lights.new("L", "POINT"), was)
    assert light() == want and settings.settings_of(D.lights["L"], objects._DATA_SKIP) == was, light()
    assert was["use_nodes"] is (bpy.app.version >= (5, 1)), "(a light always has its nodes on from 5.1)"


def test_video_strips_are_named():
    """Strips aren't recorded: said once, and only when the scene has one."""
    from hindsight.bl import warnings as W
    fresh()
    said = lambda: [t for _l, t in W.everything_notes(bpy.context, D.objects["B"])].count(W.TXT_EV_STRIPS)
    assert said() == 0, "said without a Video Editor"
    se = bpy.context.scene.sequence_editor_create()
    assert said() == 0, "said without a strip"
    strips = se.strips if hasattr(se, "strips") else se.sequences
    for i in (1, 2):
        end = {"length": 20} if bpy.app.version >= (5, 0) else {"frame_end": 21}
        strips.new_effect(name=f"S{i}", type="COLOR", channel=i, frame_start=1, **end)
        assert said() == 1, (i, said())
    while len(strips):
        strips.remove(strips[0])
    assert said() == 0, "said after the last strip was deleted"


if __name__ == "__main__":
    for test in (test_ramp, test_curve, test_profile, test_normal_node, test_saved_and_opened,
                 test_a_file_from_before_727, test_back_over_a_deleted_node,
                 test_a_deleted_node_in_a_file_from_before_727, test_a_lights_nodes,
                 test_video_strips_are_named, test_link_order, test_link_order_in_a_file_from_before_727,
                 test_a_curve_in_geometry_nodes, test_a_keyed_handle_and_normal, test_the_views_curve_in_a_new_scene,
                 test_a_damaged_record, test_a_ramp_changed_in_an_older_version,
                 test_a_ramp_changed_in_an_older_version_with_the_position_back,
                 test_a_ramp_changed_in_an_older_version_takes_every_history_to_its_end,
                 test_only_what_older_versions_lacked_is_filled_in, test_more_points_than_a_curve_can_have, test_the_settings_of_a_ramp_and_a_curve,
                 test_as_many_points_as_a_curve_can_have,
                 test_a_node_of_another_type_in_a_file_from_before_727,
                 test_a_file_from_before_727_saved_with_the_position_back, test_a_persons_own_names):
        H.run(test)
    H.finish()
