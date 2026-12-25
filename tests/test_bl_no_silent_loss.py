"""#308, #312: nobody loses steps or sculpting without choosing it. Resuming a paused recording (or saving while it is
paused) in the middle of the history keeps the paused work and every later step; Clear history and Delete earlier steps
ask first, with what goes, and don't ask when nothing goes."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
from types import SimpleNamespace
import bpy
import tests.harness as H
from hindsight.bl import runtime, ui_menu
from hindsight.core.types import SETTINGS

C = bpy.context


def paused_in_the_middle(steps, at, work=True):
    """An object with `steps` recorded strokes, put at step `at` and paused; with work, one stroke made while paused.
    Returns the object, its history and the mesh at every position."""
    H.fresh()
    assert SETTINGS.truncation_threshold == 10, "the default"
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    for s in range(steps):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
        states.append(H.snapshot(ob))
    runtime.goto(C, at)
    runtime.turn_off(C, ob)
    if work:
        H.fake_stroke(ob, 500, n=60)
        assert runtime.commit(ob) is None, "paused: not recorded"
        states.append(H.snapshot(ob))
    return ob, runtime.history_of(ob), states


def everything_is_there(ob, h, states):
    H.assert_same(H.snapshot(ob), states[-1], "the mesh stays as it was sculpted while paused")
    assert len(h.entries) == len(states) - 1, f"{len(h.entries)} steps, expected {len(states) - 1}"
    assert h.cursor == len(h.entries) and h.entries[-1].load().label == "Changes While Off"
    for i in [*range(len(states) - 1, -1, -1), len(states) - 1]:
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")


def test_resume_with_many_later_steps():
    ob, h, states = paused_in_the_middle(20, 5)
    runtime.turn_on(C, ob)
    everything_is_there(ob, h, states)


def test_resume_with_a_few_later_steps():
    ob, h, states = paused_in_the_middle(4, 1)
    runtime.turn_on(C, ob)
    everything_is_there(ob, h, states)


def test_resume_after_ctrl_z_while_paused():
    ob, h, states = paused_in_the_middle(4, 1)
    runtime._NATIVE_PENDING.update(runtime._STATES)      # what Blender's undo leaves (_after_native_undo)
    runtime.turn_on(C, ob)
    everything_is_there(ob, h, states)


def test_resume_with_nothing_changed():
    ob, h, states = paused_in_the_middle(4, 1, work=False)
    runtime.turn_on(C, ob)
    assert (h.cursor, len(h.entries)) == (1, 4), (h.cursor, len(h.entries))
    H.assert_same(H.snapshot(ob), states[1])


def back_and_sculpt(steps, at, save=False, again=1):
    """`steps` strokes, the slider to `at`, then `again` strokes with the default preferences: every one is a step, no
    later step goes, and every position shows what it showed."""
    H.fresh()
    assert SETTINGS.truncation_threshold == 10, "the default"
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    for s in range(steps):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
        states.append(H.snapshot(ob))
    if save:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "many.blend"))
    runtime.goto(C, at)
    for s in range(again):
        H.fake_stroke(ob, 700 + s, n=60)
        done = H.snapshot(ob)
        step = runtime.commit(ob)
        H.assert_same(H.snapshot(ob), done, "the stroke stays on the mesh")
        assert step is not None, "the stroke is recorded"
        states.append(done)
    h = runtime.history_of(ob)
    assert (h.cursor, len(h.entries)) == (steps + again, steps + again), (h.cursor, len(h.entries))
    for i in [*range(len(states) - 1, -1, -1), len(states) - 1]:
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")


def test_sculpt_after_going_back_over_many_steps():
    back_and_sculpt(25, 1)


def test_sculpt_after_going_back_over_exactly_ten_steps():
    back_and_sculpt(11, 1, again=2)


def test_sculpt_after_going_back_to_the_start_and_a_save():
    back_and_sculpt(21, 0, save=True, again=3)


def test_sculpt_after_going_back_over_many_steps_with_global_history():
    H.fresh()
    C.scene.hindsight.use_global = True
    obs = [H.make_mesh(400, name=n) for n in ("A", "B")]
    states = [[H.snapshot(o) for o in obs]]
    for s in range(24):
        ob = obs[s // 12]
        if s % 12 == 0:
            H.enter(obs[0], "OBJECT")
            H.enter(ob, "SCULPT")
        H.fake_stroke(ob, s, n=40)
        assert runtime.commit(ob) is not None
        states.append([H.snapshot(o) for o in obs])
    runtime.goto(C, 1)
    H.enter(obs[0], "SCULPT")
    H.fake_stroke(obs[0], 700, n=40)
    done = [H.snapshot(o) for o in obs]
    assert runtime.commit(obs[0]) is not None, "the stroke is recorded"
    count = runtime.scrub_info(C)["len"]
    assert count >= 25 and runtime.scrub_info(C)["pos"] == count, runtime.scrub_info(C)
    for i, want in [*enumerate(states), (count, done), (3, states[3]), (count, done)]:
        runtime.goto(C, i)
        for o, w in zip(obs, want):
            H.assert_same(H.snapshot(o), w, f"position {i}, {o.name}")


def test_sculpt_after_going_back_when_memory_is_short():
    """The later steps can't be played right now: the stroke stays on the mesh, they are marked as steps that wait (a save
    keeps that), and with memory back the stroke is the last step."""
    H.fresh()
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    for s in range(12):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
    last = H.snapshot(ob)
    runtime.goto(C, 1)
    h = runtime.history_of(ob)
    H.fake_stroke(ob, 700, n=60)
    done = H.snapshot(ob)

    def short(*a, **k):
        raise MemoryError("planted")
    h.goto = short
    try:
        runtime.commit(ob)
        raise AssertionError("the planted fault was not reached")
    except MemoryError:
        pass
    finally:
        del h.goto
    H.assert_same(H.snapshot(ob), done, "the stroke stays on the mesh")
    assert (h.cursor, len(h.entries), h.waits_at()) == (1, 12, 1), (h.cursor, len(h.entries), h.waits_at())
    assert runtime.commit(ob) is not None
    assert (h.cursor, len(h.entries), h.waits) == (13, 13, False), (h.cursor, len(h.entries), h.waits)
    runtime.goto(C, 12)
    H.assert_same(H.snapshot(ob), last, "the last of the later steps")
    runtime.goto(C, 13)
    H.assert_same(H.snapshot(ob), done, "the stroke")


def test_save_while_paused():
    ob, h, states = paused_in_the_middle(4, 1)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "paused.blend"))
    assert not h.enabled, "still paused"
    everything_is_there(ob, h, states)


def click(name):
    """What a click on a button does: invoke where there is one, else execute. Returns the question asked, or None."""
    cls = getattr(ui_menu, name)
    op = SimpleNamespace(report=lambda *a: None)
    op.execute = lambda context: cls.execute(op, context)
    asked, real = [], ui_menu._confirm
    ui_menu._confirm = lambda op, context, event, message: asked.append(message) or {'CANCELLED'}
    try:
        (cls.invoke(op, C, None) if hasattr(cls, "invoke") else cls.execute(op, C))
    finally:
        ui_menu._confirm = real
    return asked[0] if asked else None


def three_steps():
    H.fresh()
    ob = H.make_mesh(1500, name="Cube")
    H.enter(ob, "SCULPT")
    for s in range(3):
        H.fake_stroke(ob, s, n=60)
        assert runtime.commit(ob) is not None
    return runtime.history_of(ob)


def test_clear_history_asks():
    h = three_steps()
    asked = click("HINDSIGHT_OT_reset_history")
    assert len(h.entries) == 3, "one click, and the steps are gone"
    assert asked == "Delete 3 steps of Cube? This can't be undone.", asked
    assert bpy.ops.hindsight.reset_history() == {'FINISHED'} and not h.entries
    assert click("HINDSIGHT_OT_reset_history") is None, "nothing to lose, no question"


def test_delete_earlier_steps_asks():
    h = three_steps()
    runtime.goto(C, 1)
    asked = click("HINDSIGHT_OT_delete_past")
    assert len(h.entries) == 3, "one click, and the step is gone"
    assert asked == "Delete 1 earlier step of Cube? This can't be undone.", asked
    assert bpy.ops.hindsight.delete_past() == {'FINISHED'} and (h.cursor, len(h.entries)) == (0, 2)
    assert click("HINDSIGHT_OT_delete_past") is None, "nothing to lose, no question"


if __name__ == "__main__":
    for t in (test_resume_with_many_later_steps, test_resume_with_a_few_later_steps, test_resume_after_ctrl_z_while_paused,
              test_resume_with_nothing_changed, test_save_while_paused, test_clear_history_asks,
              test_delete_earlier_steps_asks, test_sculpt_after_going_back_over_many_steps,
              test_sculpt_after_going_back_over_exactly_ten_steps, test_sculpt_after_going_back_to_the_start_and_a_save,
              test_sculpt_after_going_back_over_many_steps_with_global_history,
              test_sculpt_after_going_back_when_memory_is_short):
        H.run(t)
    H.finish()
