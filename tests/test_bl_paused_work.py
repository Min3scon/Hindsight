"""#308: whatever is done while recording is paused comes back as a step, and no later step is lost. The baseline never
moves over a change that has no step: not on leaving and entering a mode, not for another object of the same history,
not in a Multires visit, not across a join."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
import tests.test_bl_multires as MR
from hindsight.bl import joinsep, runtime, scrubber, slider_prop
from hindsight.core import native, step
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


def multires_paused(steps, at):
    ob = MR.setup()
    tops = [MR.top_hash(ob)]
    for s in range(steps):
        MR.visit(ob, s)
        tops.append(MR.top_hash(ob))
    h = runtime.history_of(ob)
    assert len(h.entries) == steps, len(h.entries)
    runtime.goto(C, at)
    runtime.turn_off(C, ob)
    return ob, h, tops


def top_with_multires(ob):
    """The sculpted shape in the mesh of an object that has no Multires modifier now: a copy gets one, which takes its
    levels from the mesh."""
    with runtime.suspended():
        o = ob.copy()
        o.data = ob.data.copy()
        C.collection.objects.link(o)
        o.modifiers.new("Multires", "MULTIRES")
        top = MR.top_hash(o)
        me = o.data
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(me)
    return top


def test_multires():
    for at in (2, 4):
        for work in (True, False):
            ob, h, tops = multires_paused(4, at)
            if work:
                MR.visit(ob, 9)
                MR.visit(ob, 10)
                tops.append(MR.top_hash(ob))
            runtime.turn_on(C, ob)
            assert len(h.entries) == len(tops) - 1, (at, work, len(h.entries))
            assert h.cursor == (5 if work else at), (at, work, h.cursor)
            for i in [*range(len(tops) - 1, -1, -1), *range(len(tops))]:
                runtime.goto(C, i)
                assert MR.top_hash(ob) == tops[i], (at, work, i)


def test_multires_slider_moves():
    """#515: only what was changed while paused gets a step, once, however often the slider moves."""
    for at in (4, 2):
        for work in (False, True):
            for mode in ("OBJECT", "SCULPT"):
                ob, h, tops = multires_paused(4, at)
                if work:
                    MR.visit(ob, 9)
                    tops.append(MR.top_hash(ob))
                H.enter(ob, mode)
                for i in (3, 1, 4, 2, 0) * 2:
                    runtime.goto(C, i)
                    C.view_layer.update()              # as a window does between two moves
                    assert len(h.entries) == len(tops) - 1, (at, work, mode, i, len(h.entries))
                H.enter(ob, "OBJECT")
                runtime.turn_on(C, ob)
                assert len(h.entries) == len(tops) - 1, (at, work, mode, len(h.entries))
                for i in [*range(len(tops) - 1, -1, -1), *range(len(tops))]:
                    runtime.goto(C, i)
                    assert MR.top_hash(ob) == tops[i], (at, work, mode, i)


def test_multires_applied_or_removed():
    for how in ("apply", "remove"):
        ob, h, tops = multires_paused(3, 1)
        if how == "apply":
            bpy.ops.object.modifier_apply(modifier=ob.modifiers[0].name)
        else:
            ob.modifiers.remove(ob.modifiers[0])
            H.fake_stroke(ob, 5, n=40)
        want = H.snapshot(ob)
        runtime.turn_on(C, ob)
        assert (h.cursor, len(h.entries)) == (4, 4), (how, h.cursor, len(h.entries))
        for i in (3, 2, 1, 0, 1, 2, 3):
            runtime.goto(C, i)
            top = top_with_multires(ob)
            assert top == tops[i], (how, i, [t == top for t in tops])
        runtime.goto(C, 4)
        H.assert_same(H.snapshot(ob), want, how)
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, 6, n=40)
        assert runtime.commit(ob) is not None and len(h.entries) == 5, (how, "a stroke afterwards")


def test_multires_added():
    """Work on the plain mesh, then a Multires modifier with strokes on it, all while paused."""
    ob, h, states = paused_in_the_middle(3, 3)
    MR.prefs.FORCE["record_multires"], MR.multires.SETTLE[0] = True, 0.0
    H.enter(ob, "OBJECT")
    m = ob.modifiers.new("Multires", "MULTIRES")
    for _ in range(2):
        bpy.ops.object.multires_subdivide(modifier=m.name)
    MR.visit(ob, 7)
    want = MR.top_hash(ob)
    before = len(h.entries)
    runtime.turn_on(C, ob)
    assert len(h.entries) == before + 1, (before, len(h.entries))
    for i in (1, 0, 3, 2):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")
    runtime.goto(C, len(h.entries))
    assert MR.top_hash(ob) == want
    MR.visit(ob, 8)
    assert len(h.entries) == before + 2, "a visit afterwards"


def test_blenders_own_undo():
    for undos in (1, 2):
        ob, h, states = paused_in_the_middle(5, 2, work=False)
        H.enter(ob, "OBJECT")
        bpy.ops.ed.undo_push(message="paused")
        for s in (500, 501):
            H.fake_stroke(ob, s, n=60)
            bpy.ops.ed.undo_push(message="work")
            if s == 500:
                states.append(H.snapshot(ob))
        for _ in range(undos):
            bpy.ops.ed.undo()
        ob = bpy.data.objects["Cube"]
        H.assert_same(H.snapshot(ob), states[-1 if undos == 1 else 2], "Blender's undo itself")
        runtime._tick_once()
        assert len(h.entries) == 5, "still paused"
        runtime.turn_on(C, ob)
        h = runtime.history_of(ob)
        if undos == 1:
            everything_is_there(ob, h, states)
        else:
            assert (h.cursor, len(h.entries)) == (2, 5), (h.cursor, len(h.entries))


def test_a_drag_compares_once():
    ob, h, states = paused_in_the_middle(5, 2)
    seen, real = [], runtime._changed_while_paused
    runtime._changed_while_paused = lambda *a: seen.append(1) or real(*a)
    try:
        s = scrubber._Drag(None, {"pos": 2, "len": 5})
        for t in (1, 3, 4, 0):
            s.target = t
            s._apply(C, force=True)
    finally:
        runtime._changed_while_paused = real
    assert len(seen) == 1, len(seen)
    everything_after_a_jump(h, ob, states)


def test_the_sidebar_slider_compares_once_a_drag():
    ob, h, states = paused_in_the_middle(5, 2)
    seen, real, ui = [], runtime._changed_while_paused, runtime.from_ui
    runtime._changed_while_paused = lambda *a: seen.append(1) or real(*a)
    try:
        runtime.from_ui = lambda: True
        for t in (1, 3, 4, 0):
            slider_prop._set(None, t)
        assert len(seen) == 1, len(seen)
        runtime._DRAG[1] -= 1              # the mouse rested: anything can have happened since
        slider_prop._set(None, 2)
        assert len(seen) == 2, len(seen)
        runtime.from_ui = ui               # a script: compared every time
        slider_prop._set(None, 3)
        slider_prop._set(None, 1)
        assert len(seen) == 4, len(seen)
    finally:
        runtime._changed_while_paused, runtime.from_ui = real, ui
    everything_after_a_jump(h, ob, states)


def everything_after_a_jump(h, ob, states):
    assert len(h.entries) == len(states) - 1, len(h.entries)
    for i, st in enumerate(states):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), st, f"position {i}")


def test_encoding_32_is_only_an_unjoin_step():
    from hindsight.core import step as S
    b = S.step_to_bytes(S.Step(seq=1, label="x", mode="SCULPT", target="t", time=1.0, kind=S.DELTA))
    for read in (S.step_from_bytes, S.read_header):
        try:
            read(S.with_encoding(b, S.UNJOIN_ENCODING))
        except S.CorruptStep:
            continue
        raise AssertionError(f"{read.__name__} accepted it")


def test_an_older_version_keeps_the_unjoin_step_and_never_plays_it():
    a, h = two_joins()
    runtime.goto(C, next(i for i, e in enumerate(h.entries) if e.meta.get("kind") == "JOIN"))
    a = bpy.data.objects["A"]
    C.view_layer.objects.active = a
    runtime.turn_off(C, a)
    H.enter(bpy.data.objects["B"], "SCULPT")
    H.fake_stroke(bpy.data.objects["B"], 700, n=30)
    runtime.turn_on(C, a)
    st = next(s for s in (e.load() for e in h.entries) if (s.extra or {}).get(step.UNJOIN))
    b = step.step_to_bytes(st)
    assert native.ENGINE.step_encoding(b[:11]) not in native.ENGINE.ENCODINGS, "an older build would play it"
    assert not step.is_unknown(b) and step.same_step(step.step_from_bytes(b), st)
    try:
        step.step_from_bytes(b[:-1] + bytes((b[-1] ^ 1,)))
    except step.CorruptStep:
        return
    raise AssertionError("damage not seen")


if __name__ == "__main__":
    for t in (test_leaving_and_entering_the_mode, test_a_jump_while_paused, test_edit_mode, test_weight_paint,
              test_three_objects_two_joins, test_multires, test_multires_slider_moves,
              test_multires_applied_or_removed,
              test_multires_added, test_blenders_own_undo, test_a_drag_compares_once,
              test_the_sidebar_slider_compares_once_a_drag, test_encoding_32_is_only_an_unjoin_step,
              test_an_older_version_keeps_the_unjoin_step_and_never_plays_it):
        H.run(t)
    H.finish()
