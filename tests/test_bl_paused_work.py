"""#308: whatever is done while recording is paused comes back as a step, and no later step is lost. The baseline never
moves over a change that has no step: not on leaving and entering a mode, not for another object of the same history,
not in a Multires visit, not across a join."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import joinsep, multires, runtime
from tests.test_bl_no_silent_loss import everything_is_there, paused_in_the_middle

C = bpy.context


def test_leaving_and_entering_the_mode():
    for at in (5, 2):
        ob, h, states = paused_in_the_middle(5, at)
        H.enter(ob, "OBJECT")
        H.enter(ob, "SCULPT")
        runtime.turn_on(C, ob)
        everything_is_there(ob, h, states)


def test_a_jump_while_paused():
    ob, h, states = paused_in_the_middle(5, 2)
    runtime.goto(C, 1)
    assert not h.enabled, "still paused"
    runtime.goto(C, 6)
    everything_is_there(ob, h, states)


def test_edit_mode():
    for leave in (False, True):
        ob, h, states = paused_in_the_middle(5, 2, work=False)
        H.enter(ob, "EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.subdivide()
        if leave:
            H.enter(ob, "OBJECT")
        runtime.turn_on(C, ob)
        if not leave:
            H.enter(ob, "OBJECT")
        states.append(H.snapshot(ob))
        everything_is_there(ob, h, states)


def test_weight_paint():
    ob, h, states = paused_in_the_middle(5, 2)
    ob.vertex_groups.new(name="G")
    H.enter(ob, "WEIGHT_PAINT")
    ob.vertex_groups["G"].add([1, 2, 3], 0.5, "REPLACE")
    H.enter(ob, "OBJECT")
    H.enter(ob, "WEIGHT_PAINT")
    H.enter(ob, "SCULPT")
    runtime.turn_on(C, ob)
    assert len(h.entries) == 6, len(h.entries)
    runtime.goto(C, 0)
    runtime.goto(C, 6)
    H.assert_same(H.snapshot(ob), states[-1], "the last position")
    assert abs(ob.vertex_groups["G"].weight(2) - 0.5) < 1e-6


def world():
    return {o.name: H.snapshot(o) for o in bpy.data.objects if o.type == "MESH"}


def two_joins():
    """A, B and C with one stroke each, B joined to A, a stroke, C joined to A, a stroke: 7 steps."""
    H.fresh()
    obs = [H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC")]
    for i, o in enumerate(obs):
        H.enter(o, "SCULPT")
        H.fake_stroke(o, i, n=30)
        assert runtime.commit(o) is not None
        H.enter(o, "OBJECT")
    a = obs[0]
    for i, name in enumerate("BC"):
        bpy.ops.object.select_all(action="DESELECT")
        for o in (a, bpy.data.objects[name]):
            o.select_set(True)
        C.view_layer.objects.active = a
        assert joinsep.join_with_history(C) is True
        H.enter(a, "SCULPT")
        H.fake_stroke(a, 10 + i, n=30)
        assert runtime.commit(a) is not None
        H.enter(a, "OBJECT")
    return a, runtime.history_of(a)


def test_three_objects_two_joins():
    for how in ("resume", "save"):
        for who in ("B", "C", "AB", "ABC"):
            a, h = two_joins()
            n0 = len(h.entries)
            places = []
            for i in range(n0 + 1):
                runtime.goto(C, i)
                places.append(world())
            first = next(i for i, e in enumerate(h.entries) if e.meta.get("kind") == "JOIN")
            second = next(i for i, e in enumerate(h.entries) if e.meta.get("kind") == "JOIN" and i > first)
            at = second if who == "C" else first           # C is there until the second join
            runtime.goto(C, at)
            a = bpy.data.objects["A"]
            C.view_layer.objects.active = a
            runtime.turn_off(C, a)
            for n in who:
                H.enter(bpy.data.objects[n], "SCULPT")
                H.fake_stroke(bpy.data.objects[n], 700, n=30)
                H.enter(bpy.data.objects[n], "OBJECT")
            want = world()
            C.view_layer.objects.active = a
            if how == "resume":
                runtime.turn_on(C, a)
            else:
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "j.blend"))
            what = f"{how}, work on {who}"
            assert len(h.entries) > n0 and h.cursor == len(h.entries), (what, n0, len(h.entries), h.cursor)
            for i, there in [*enumerate(places), (len(h.entries), want), (0, places[0]), (len(h.entries), want)]:
                runtime.goto(C, i)
                now = world()
                assert sorted(now) == sorted(there), (what, i, sorted(now), sorted(there))
                for n in there:
                    H.assert_same(now[n], there[n], f"{what}: {n} at {i}")


def test_multires():
    for work in (True, False):
        H.fresh()
        ob = H.make_mesh(60, name="M")
        ob.modifiers.new("Multires", "MULTIRES")
        bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
        assert multires.active(ob)

        def visit(seed):
            H.enter(ob, "SCULPT")
            H.enter(ob, "OBJECT")
            H.fake_stroke(ob, seed, n=20)                  # the visit's result: the mesh differs once it has ended
            multires.flush()

        states = [H.snapshot(ob)]
        for s in range(4):
            visit(s)
            states.append(H.snapshot(ob))
        h = runtime.history_of(ob)
        assert len(h.entries) == 4, len(h.entries)
        runtime.goto(C, 2)
        runtime.turn_off(C, ob)
        if work:
            visit(9)
            visit(10)
            states.append(H.snapshot(ob))
        runtime.turn_on(C, ob)
        assert len(h.entries) == len(states) - 1, (work, len(h.entries))
        if work:
            everything_is_there(ob, h, states)


if __name__ == "__main__":
    for t in (test_leaving_and_entering_the_mode, test_a_jump_while_paused, test_edit_mode, test_weight_paint,
              test_three_objects_two_joins, test_multires):
        H.run(t)
    H.finish()
