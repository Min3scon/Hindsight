"""False and 0, True and 1 are not the same: a person's change from one to the other is a step and the slider gives the
right type back. A file that saves one as the other makes no step by opening it."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
import tests.test_bl_driver_walk as W
from hindsight.core import globaltl
from hindsight.bl import adapters, datarec, prefs, runtime
from hindsight.bl.adapters import core

D = bpy.data
PAIRS = ((0, False), (False, 0), (1, True), (True, 1), ([1, 0], [True, False]))
PLACES = {"object": lambda: D.objects["A"], "data": lambda: D.objects["A"].data, "nested": lambda: D.objects["A"]["g"]["in"],
          "bone": lambda: D.objects["Arm"].pose.bones[0]}


def put(place, i, v):
    g = PLACES[place]()
    if f"p{i}" in g:
        del g[f"p{i}"]          # (Blender 5 keeps the type it has)
    g[f"p{i}"] = v
    D.objects["A"].update_tag()
    D.objects["A"].data.update_tag()
    D.objects["Arm"].update_tag()


def value(place, i):
    v = PLACES[place]()[f"p{i}"]
    return v.to_list() if hasattr(v, "to_list") else v


def changes(turn, bad):
    """Each pair (turned round if turn) at each place: one step, and the type one step back and forward again."""
    for place in PLACES:
        for i, pair in enumerate(PAIRS):
            a, b = pair[::-1] if turn else pair
            o = "Arm" if place == "bone" else "A"
            t, n = W.total(), len(W.steps(o))
            W.do("Type", lambda: put(place, i, b))
            got = [W.total() - t]
            for k in (n, n + 1):
                W.go(o, k)
                got.append(value(place, i))
            if [*map(repr, got)] != [*map(repr, (1, a, b))] or W.total() != t + 1:
                bad.append((turn, place, a, b, got, W.total() - t))


def test_bool_and_int_differ_and_opening_makes_no_step():
    bad = []
    for driver in (False, True):
        W.scene()
        bpy.ops.object.armature_add()
        bpy.context.object.name = "Arm"
        ob = D.objects["A"]
        ob["g"] = {"in": {"x": 2}}
        for place in PLACES:
            for i, (a, _b) in enumerate(PAIRS):
                put(place, i, a)
        if driver:
            ob["d"] = 0.5
            ob.driver_add('["d"]').driver.expression = "0.25"
        W.do("Start values", lambda: ob.update_tag())
        changes(False, bad)
        t, n = W.total(), len(W.steps("A"))
        f = os.path.join(tempfile.mkdtemp(), "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=f)
        W.timer()
        made = [W.total() - t]
        for k in (n - 1, n):
            W.go("A", k)
            made.append(W.total() - t)
        if made != [0, 0, 0]:
            bad.append(("opened", driver, made))
        changes(True, bad)
    print("RESULT wrong", len(bad), "of", 2 * (2 * len(PLACES) * len(PAIRS) + 1), flush=True)
    assert not bad, bad


def test_a_bool_input_of_geometry_nodes_and_the_position_after_opening():
    """Below 5.2 a file holds such a modifier's "use attribute" False as 0: opening it is no change, in Global mode too."""
    for use_global in (False, True):
        W.scene(use_global)
        g = D.objects["A"].modifiers["GN"].node_group
        s = g.interface.new_socket("On", in_out="INPUT", socket_type="NodeSocketBool").identifier
        new = bpy.app.version >= (5, 2)

        def on(v=None):
            m = D.objects["A"].modifiers["GN"]
            o, k = (getattr(m.properties.inputs, s), "value") if new else (m, s)
            if v is not None:
                setattr(o, k, v) if new else o.__setitem__(k, v)
                D.objects["A"].update_tag()
            return getattr(o, k) if new else o[k]
        W.do("Start values", lambda: on(False))
        t, n = W.total(), len(W.steps("A"))
        W.do("On", lambda: on(True))
        W.do("Move", lambda: setattr(D.objects["A"].location, "z", 2))
        assert W.total() == t + 2, (use_global, W.total() - t)
        for at in (n + 1, n + 2):           # with a step ahead, and at the end
            W.go("A", at)
            f = os.path.join(tempfile.mkdtemp(), "x.blend")
            bpy.ops.wm.save_as_mainfile(filepath=f)
            H.fresh()
            prefs.FORCE["record_scope"] = "EVERYTHING"
            bpy.ops.wm.open_mainfile(filepath=f)
            W.timer()
            h = runtime.history_of(D.objects["A"])
            assert (W.total(), h.cursor, on()) == (t + 2, at, True), (use_global, at, W.total() - t, h.cursor, on())
            for k, v in ((n, False), (n + 1, True), (n + 2, True)):
                W.go("A", k)
                assert on() is v and W.total() == t + 2, (use_global, at, k, on(), W.total() - t)


def test_a_socket_gives_its_input_the_type():
    """A Bool input that is an Int now: back to where it was True it is 1 and does what it did, not the group's default."""
    for use_global in (False, True):
        W.scene(use_global)
        ob, C = D.objects["A"], bpy.context
        ob.modifiers.clear()                # (its own group gives no geometry)
        g = D.node_groups.new("Cut", "GeometryNodeTree")
        for way, kind in (("OUTPUT", "Geometry"), ("INPUT", "Geometry"), ("INPUT", "Bool")):
            s = g.interface.new_socket(kind, in_out=way, socket_type="NodeSocket" + kind)
        i, o, cut = (g.nodes.new(t) for t in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeDeleteGeometry"))
        for a, b in ((i.outputs[0], cut.inputs[0]), (i.outputs[1], cut.inputs[1]), (cut.outputs[0], o.inputs[0])):
            g.links.new(a, b)
        ob.modifiers.new("Cut", "NODES").node_group = g
        new, key = bpy.app.version >= (5, 2), s.identifier

        def put_in(v):
            m = D.objects["A"].modifiers["Cut"]
            setattr(getattr(m.properties.inputs, key), "value", v) if new else m.__setitem__(key, v)
            D.objects["A"].update_tag()

        def points():
            C.view_layer.update()
            return len(D.objects["A"].evaluated_get(C.evaluated_depsgraph_get()).data.vertices)

        def at():
            return len(globaltl.global_groups(runtime.reg())) if use_global else len(W.steps("A"))
        W.do("Start values", lambda: put_in(False))
        whole, n = points(), at()
        W.do("On", lambda: put_in(True))
        on = at()
        assert (points(), on) == (0, n + 1) and whole, (use_global, points(), on, n)
        W.do("Type", lambda: setattr(D.node_groups["Cut"].interface.items_tree["Bool"], "socket_type", "NodeSocketInt"))
        W.do("Move", lambda: setattr(D.objects["A"].location, "z", 2))
        t = W.total()
        for k, want in ((on, 0), (n, whole)):
            if use_global:
                runtime.global_goto(C, k, True)
                W.timer()
            else:
                W.go("A", k)
            assert (points(), W.total()) == (want, t), (use_global, k, points(), want, W.total() - t)


def test_an_input_changed_without_hindsight_is_one_step():
    for use_global in (False, True):
        W.scene(use_global)
        s = D.objects["A"].modifiers["GN"].node_group.interface.new_socket("On", in_out="INPUT", socket_type="NodeSocketBool").identifier
        new = bpy.app.version >= (5, 2)

        def on(v=None):
            m = D.objects["A"].modifiers["GN"]
            o = getattr(m.properties.inputs, s) if new else m
            if v is not None:
                setattr(o, "value", v) if new else o.__setitem__(s, v)
                D.objects["A"].update_tag()
            return o.value if new else o[s]
        W.do("Start values", lambda: on(False))
        W.do("On", lambda: on(True))
        t, n, f = W.total(), len(W.steps("A")), os.path.join(tempfile.mkdtemp(), "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f)
        H.fresh(register=False)
        bpy.ops.wm.open_mainfile(filepath=f)
        on(False)
        bpy.ops.wm.save_mainfile()
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=f)
        W.timer()
        assert (W.total() - t, W.steps("A")[-1], on()) == (1, runtime.OUTSIDE_LABEL, False), (use_global, W.total() - t, W.steps("A"), on())
        for k, v in ((n, True), (n - 1, False), (n + 1, False)):
            W.go("A", k)
            assert (on(), W.total()) == (v, t + 1), (use_global, k, on(), W.total() - t)


def test_only_a_bool_and_the_int_equal_to_it_are_taken_from_the_file():
    if bpy.app.version >= (5, 2):
        return                              # a modifier has no properties of its own there
    W.scene()
    ob = D.objects["A"]
    for was, now in ((True, 1), (False, 0), (0, False), (True, 0), (1, 2), (1, 1.0), (0.0, -0.0), (False, 0.0)):
        if "x" in ob.modifiers["GN"]:
            del ob.modifiers["GN"]["x"]
        ob.modifiers["GN"]["x"] = now
        file = adapters.modifier_values(ob)["mod:GN"]
        rec = {**file, "custom": {**file["custom"], "x": was}}
        got = adapters.as_in_file(ob, "mod:GN", rec)
        same = was == now and {type(was), type(now)} == {bool, int}
        assert core.same(got["custom"]["x"], now if same else was), (was, now, got["custom"]["x"])
        key = ("object", "mod:GN")
        assert bool(datarec._diff({key: got}, {key: file})) is not same, (was, now)


if __name__ == "__main__":
    H.run(test_bool_and_int_differ_and_opening_makes_no_step)
    H.run(test_a_bool_input_of_geometry_nodes_and_the_position_after_opening)
    H.run(test_a_socket_gives_its_input_the_type)
    H.run(test_an_input_changed_without_hindsight_is_one_step)
    H.run(test_only_a_bool_and_the_int_equal_to_it_are_taken_from_the_file)
    H.finish()
