"""#727: a colour ramp, a curve mapping, a bevel profile and the Normal node's direction are recorded."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import idmap, runtime
from hindsight.bl.adapters import core, materials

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
    assert len(hist().entries) == first + n - 1, "a step nobody made"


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
    types, core._CURVE_TYPES = core._CURVE_TYPES, frozenset()
    core._PROPS.clear()
    try:
        fresh()
        do(lambda: setattr(node("Ramp").color_ramp.elements[1], "position", 0.7))
        do(lambda: setattr(D.objects["B"], "location", (1, 2, 3)))
        n, was = len(hist().entries), ramp()
        path = os.path.join(tempfile.mkdtemp(), "old.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
    finally:
        core._CURVE_TYPES = types
        core._PROPS.clear()
        materials.forget_materials()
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
    types, core._CURVE_TYPES = core._CURVE_TYPES, frozenset()
    core._PROPS.clear()
    try:
        fresh()
        first = len(hist().entries) if hist() else 0
        do(lambda: D.materials["M"].node_tree.nodes.remove(node("Ramp")))
    finally:
        core._CURVE_TYPES = types
        core._PROPS.clear()
        materials.forget_materials()
    runtime._goto_history(hist(), first, True)
    was = ramp()
    do(lambda: setattr(node("Ramp").color_ramp.elements[1], "position", 0.4))
    at, now = hist().cursor, ramp()
    assert at == first + 1, (at, first)
    for i, want in ((at - 1, was), (at, now)) * 2:
        runtime._goto_history(hist(), i, True)
        assert ramp() == want, (i, ramp(), want)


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
    assert said() == 1, said()
    while len(strips):
        strips.remove(strips[0])
    assert said() == 0, "said after the last strip was deleted"


if __name__ == "__main__":
    for test in (test_ramp, test_curve, test_profile, test_normal_node, test_saved_and_opened,
                 test_a_file_from_before_727, test_back_over_a_deleted_node,
                 test_a_deleted_node_in_a_file_from_before_727, test_a_lights_nodes,
                 test_video_strips_are_named):
        H.run(test)
    H.finish()
