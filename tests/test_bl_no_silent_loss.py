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
              test_delete_earlier_steps_asks):
        H.run(t)
    H.finish()
