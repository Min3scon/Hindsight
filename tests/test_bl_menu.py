import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""History menu operators with the real recorder: what each one changes, and when it is grey.

The questions, the mesh and the saved file after the buttons that delete steps: test_bl_history_buttons.py."""
import types

import bpy

import tests.harness as H
from tests.fake_layout import FakeLayout
from hindsight.bl import runtime, ui_menu

C = bpy.context
ops = bpy.ops.hindsight
HISTORY_OPS = ("set_morph_target", "delete_past", "reset_history", "turn_off", "reset_and_turn_off")


def sculpted(strokes, name="Cube"):
    """An object in Sculpt Mode with that many steps."""
    if C.active_object is not None:
        H.enter(C.active_object, "OBJECT")
    ob = H.make_mesh(500, name=name)
    H.enter(ob, "SCULPT")
    for s in range(strokes):
        H.fake_stroke(ob, s)
        runtime.commit(ob)
    assert steps(ob) == strokes
    return ob


def steps(ob):
    h = runtime.history_of(ob)
    return len(h.entries) if h is not None else 0


def run(name):
    op = getattr(ops, name)
    assert op.poll(), f"{name} is grey"
    assert op('EXEC_DEFAULT') == {'FINISHED'}, name


def test_registered():
    H.fresh()
    for name in HISTORY_OPS + ("toggle_global", "toggle_preserve_modes", "morph_brush", "turn_on",
                               "reset_all"):
        assert hasattr(bpy.types, "HINDSIGHT_OT_" + name), name
    assert bpy.types.HINDSIGHT_MT_history.bl_label == "History Menu"
    labels = {c.bl_idname: c.bl_label for c in ui_menu.classes if hasattr(c, "bl_idname")}
    assert labels["hindsight.toggle_preserve_modes"] == "Follow object and mode"
    assert labels["hindsight.set_morph_target"] == "Set morph target"
    assert labels["hindsight.morph_brush"] == "Use Morph History brush"
    assert labels["hindsight.delete_past"] == "Delete earlier steps"
    assert labels["hindsight.reset_history"] == "Clear history"
    assert labels["hindsight.turn_off"] == "Pause recording"
    assert labels["hindsight.reset_and_turn_off"] == "Clear and stop recording"
    assert labels["hindsight.turn_on"] == "Record this object"
    assert labels["hindsight.reset_all"] == "Clear all histories"
    for c in ui_menu.classes:
        if issubclass(c, bpy.types.Operator):
            assert 'UNDO' not in c.bl_options, c


def test_poll_without_history():
    H.fresh()
    sculpted(0)
    for name in HISTORY_OPS + ("morph_brush",):
        assert not getattr(ops, name).poll(), name
    assert not ops.turn_on.poll()           # recording is on
    assert ops.toggle_global.poll()
    assert ops.toggle_preserve_modes.poll()
    assert ops.reset_all.poll()


def test_poll_without_active_mesh():
    H.fresh()
    H.enter(sculpted(1), "OBJECT")
    C.view_layer.objects.active = None
    for name in HISTORY_OPS + ("turn_on",):
        assert not getattr(ops, name).poll(), name


def test_toggle_global():
    H.fresh()
    sculpted(1, "Other")
    sculpted(2)
    for on, shown in ((True, 3), (False, 2)):
        run("toggle_global")
        assert C.scene.hindsight.use_global is on and runtime.use_global(C) is on
        info = runtime.scrub_info(C)
        assert info["len"] == shown, f"global {on}: the slider has {info['len']} steps, expected {shown}"


def test_toggle_preserve_modes():
    H.fresh()
    for _ in range(2):
        was = C.scene.hindsight.preserve_modes
        run("toggle_preserve_modes")
        assert C.scene.hindsight.preserve_modes is not was and runtime.reg().preserve_modes is not was


def test_set_morph_target():
    H.fresh()
    ob = sculpted(3)
    ops.step_back()
    run("set_morph_target")
    assert runtime.history_of(ob).morph_target == 2


def test_object_ops():
    """name: (steps left, still recording) after pressing it at step 2 of 3."""
    for name, after in {"delete_past": (1, True), "reset_history": (0, True), "turn_off": (3, False),
                        "reset_and_turn_off": (0, False)}.items():
        H.fresh()
        other = sculpted(1, "Other")
        ob = sculpted(3)
        ops.step_back()
        run(name)
        assert (steps(ob), runtime.is_recording(ob)) == after, f"{name}: {steps(ob)}, {runtime.is_recording(ob)}"
        assert (steps(other), runtime.is_recording(other)) == (1, True), f"{name} changed the other object"


def test_turn_on_off_polls():
    H.fresh()
    ob = sculpted(1)
    run("turn_off")
    assert not ops.turn_off.poll()
    run("turn_on")
    assert runtime.is_recording(ob) and steps(ob) == 1 and not ops.turn_on.poll()
    run("turn_off")
    run("reset_and_turn_off")               # also while paused
    for name in HISTORY_OPS:
        assert not getattr(ops, name).poll(), name
    run("turn_on")                          # Turn On works even when the history was removed
    assert runtime.is_recording(ob) and not ops.turn_on.poll()


def test_reset_all():
    H.fresh()
    obs = [sculpted(2, "Other"), sculpted(3)]
    run("reset_all")
    assert [steps(o) for o in obs] == [0, 0]


def _draw():
    lay = FakeLayout()
    ui_menu.HINDSIGHT_MT_history.draw(types.SimpleNamespace(layout=lay), C)
    return [(a[0], kw.get("text"), kw.get("icon")) for n, a, kw in lay.log if n == "operator"]


def test_menu_draw():
    H.fresh()
    sculpted(1)
    C.scene.hindsight.use_global = False
    C.scene.hindsight.preserve_modes = True
    items = _draw()
    ids = [i[0] for i in items]
    assert ids == ["hindsight.toggle_global", "hindsight.toggle_preserve_modes", "hindsight.set_morph_target",
                   "hindsight.morph_brush", "hindsight.delete_past", "hindsight.reset_history",
                   "hindsight.turn_off", "hindsight.reset_and_turn_off"], ids
    assert items[0][1] == "Use global history"
    assert items[1][2] == 'CHECKBOX_HLT'
    for name in ("toggle_global", "toggle_preserve_modes", "turn_off"):
        run(name)
    items = _draw()
    assert items[0][1] == "Use per-object history"
    assert items[1][2] == 'CHECKBOX_DEHLT'
    assert "hindsight.turn_on" in [i[0] for i in items]
    assert "hindsight.turn_off" not in [i[0] for i in items]


def test_morph_brush():
    H.fresh()
    ob = sculpted(1)
    assert ops.morph_brush.poll()
    try:
        res = ops.morph_brush('EXEC_DEFAULT')
        assert res in ({'FINISHED'}, {'CANCELLED'}), res
    except RuntimeError as e:   # error reports become exceptions headless
        assert "Morph History brush is not available" in str(e), e
    H.enter(ob, "OBJECT")
    assert not ops.morph_brush.poll()        # object mode


def test_unregister():
    H.fresh()
    ui_menu.unregister()
    assert not hasattr(bpy.types, "HINDSIGHT_MT_history")
    ui_menu.register()
    assert hasattr(bpy.types, "HINDSIGHT_MT_history")


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_"):
            H.run(t)
    H.finish()
