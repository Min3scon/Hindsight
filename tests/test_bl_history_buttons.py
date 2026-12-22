"""#329, 1 to 8: the buttons that throw history away, pressed as a user does, with the real recorder.

Each button is looked up by its text in the real sidebar panels and pressed in a 3D view. What is checked is what a user
sees and has: the step line in the panel, the mesh, every step on the way back and forward, and the saved file."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import re
import tempfile
from types import SimpleNamespace
import bpy
import bmesh  # after bpy: the bpy module brings it
import tests.harness as H
from tests.fake_layout import FakeLayout
from hindsight.bl import cleanup, idmap, persistence, runtime, ui_menu, ui_panel

C = bpy.context


# ---- the user's hands and eyes
def view3d():
    win = C.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    return C.temp_override(window=win, area=area, region=next(r for r in area.regions if r.type == 'UI'))


def sidebar():
    """Everything the sidebar draws now: (its label texts, {button text: operator})."""
    lay = FakeLayout()
    with view3d():
        for cls in ui_panel.classes:
            if issubclass(cls, bpy.types.Panel) and (not hasattr(cls, "poll") or cls.poll(C)):
                cls.draw(SimpleNamespace(layout=lay), C)
    return lay.texts(), {kw.get("text"): a[0] for n, a, kw in lay.log if n == "operator"}


def step_line():
    """(step, steps) as the panel says, or None when it shows no history."""
    found = [re.fullmatch(r"Step (\d+) of (\d+), this object", t) for t in sidebar()[0]]
    return next(((int(m[1]), int(m[2])) for m in found if m), None)


class Asking:
    """The context a click gives a button. Blender has no dialogs without a window, so the two that ask are answered here:
    the question is written down and the button waits, as it does until the user picks OK or Cancel."""
    def __init__(self):
        self.asked = []
        ask = lambda *a, **kw: self.asked.append(kw.get("message", "")) or {'RUNNING_MODAL'}
        self.window_manager = SimpleNamespace(invoke_confirm=ask, invoke_props_dialog=ask)

    def __getattr__(self, name):
        return getattr(C, name)


def press(text, answer="OK", **ticked):
    """Click a button. answer: what the user does with the question, "OK" or "Cancel". Returns whether it asked."""
    idname = sidebar()[1][text].split(".")[1]
    op, cls = getattr(bpy.ops.hindsight, idname), next(c for c in (*ui_menu.classes, *cleanup.classes)
                                                       if c.bl_idname == "hindsight." + idname)
    run = lambda *_: op('EXEC_DEFAULT', **ticked)
    before, context = everything_recorded(), Asking()
    with view3d():
        assert op.poll(), f"{text} is grey"
        done = cls.invoke(SimpleNamespace(report=lambda *a: None, execute=run), context, None) \
            if hasattr(cls, "invoke") else run()
        if context.asked:
            assert everything_recorded() == before, f"{text}: something went before the question was answered"
            done = run() if answer == "OK" else None
    assert done in ({'FINISHED'}, None), done
    return bool(context.asked)


def everything_recorded():
    return {u: (h.cursor, len(h.entries), h.enabled) for u, h in runtime.reg().histories.items()}


def refuses(text):
    """The button is grey: Blender doesn't run it, and nothing changes."""
    op, before = getattr(bpy.ops.hindsight, sidebar()[1][text].split(".")[1]), everything_recorded()
    with view3d():
        assert not op.poll(), f"{text} can be pressed"
    assert everything_recorded() == before


# ---- sculpting, stepping and saving
def sculpt(ob, *seeds):
    """One stroke per seed. Returns the mesh after each."""
    out = []
    for s in seeds:
        H.fake_stroke(ob, s, n=60)
        runtime.commit(ob)
        out.append(H.snapshot(ob))
    return out


def cube(name="Cube", strokes=0, first_seed=0):
    if C.active_object is not None:
        H.enter(C.active_object, "OBJECT")
    ob = H.make_mesh(1500, name=name)
    H.enter(ob, "SCULPT")
    return ob, [H.snapshot(ob)] + sculpt(ob, *range(first_seed, first_seed + strokes))


def walk(ob, states):
    """Step from the last step back to the start and forward again with the buttons; states: the mesh at each step."""
    n = len(states) - 1
    assert step_line() == (n, n), f"the panel says {step_line()}, expected {(n, n)}"
    H.assert_same(H.snapshot(ob), states[n], "before stepping")
    for op, at in [(bpy.ops.hindsight.step_back, i) for i in range(n - 1, -1, -1)] + \
                  [(bpy.ops.hindsight.step_forward, i) for i in range(1, n + 1)]:
        op()
        assert step_line() == (at, n), f"the panel says {step_line()}, expected {(at, n)}"
        H.assert_same(H.snapshot(ob), states[at], f"step {at}")


def save_and_reopen(path=None):
    path = path or os.path.join(tempfile.mkdtemp(prefix="hs_buttons_"), "work.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    return bpy.data.objects["Cube"], path


# ---- 1. Clear history
def test_clear_history():
    H.fresh()
    ob, states = cube(strokes=5)
    assert press("Clear history", "Cancel"), "asks first"
    walk(ob, states)
    press("Clear history")
    assert step_line() is None, step_line()
    H.assert_same(H.snapshot(ob), states[5], "the mesh stays")
    assert not press("Clear history"), "pressed again: nothing to delete, no question"
    walk(ob, [states[5]] + sculpt(ob, 20))


def test_clear_history_in_edit_mode():
    """#337"""
    H.fresh()
    ob, _ = cube(strokes=3)
    H.enter(ob, "EDIT")
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.transform.translate(value=(1, 0, 0))
    now = [tuple(v.co) for v in bmesh.from_edit_mesh(ob.data).verts]
    press("Clear history")
    H.enter(ob, "SCULPT")
    sculpt(ob, 20)
    while step_line()[0]:
        bpy.ops.hindsight.step_back()
    assert [tuple(v.co) for v in ob.data.vertices] == now, "the new start is the mesh as it was when Clear was pressed"


# ---- 2 and 7. Delete earlier steps
def test_delete_earlier_steps():
    H.fresh()
    ob, states = cube(strokes=10)
    for _ in range(4):
        bpy.ops.hindsight.step_back()
    assert press("Delete earlier steps", "Cancel"), "asks first"
    assert step_line() == (6, 10)
    press("Delete earlier steps")
    assert step_line() == (0, 4), step_line()
    H.assert_same(H.snapshot(ob), states[6], "the mesh stays")
    assert not press("Delete earlier steps"), "pressed again: nothing to delete, no question"
    for _ in range(4):
        bpy.ops.hindsight.step_forward()
    walk(ob, states[6:])
    walk(ob, states[6:] + sculpt(ob, 20))


def test_delete_earlier_steps_nothing_selected():
    H.fresh()
    ob, states = cube(strokes=3)
    H.enter(ob, "OBJECT")
    ob.select_set(False)
    C.view_layer.objects.active = None
    refuses("Delete earlier steps")
    refuses("Clear history")
    H.enter(ob, "SCULPT")
    walk(ob, states)


def test_delete_earlier_steps_save_reopen():
    H.fresh()
    ob, states = cube(strokes=10)
    for _ in range(4):
        bpy.ops.hindsight.step_back()
    press("Delete earlier steps")
    ob, path = save_and_reopen()
    assert step_line() == (0, 4), step_line()
    for _ in range(4):
        bpy.ops.hindsight.step_forward()
    walk(ob, states[6:])
    ob, _ = save_and_reopen(path)
    walk(ob, states[6:])


# ---- 3. Remove Hindsight data
def test_remove_data():
    H.fresh()
    other, other_states = cube("Other", strokes=2, first_seed=50)
    H.enter(other, "OBJECT")
    other.location = (3, 0, 0)
    ob, states = cube(strokes=3)
    ob, path = save_and_reopen()
    assert step_line() == (3, 3), "saved with its history"
    assert press("Remove Hindsight data from this file", "Cancel"), "asks first"
    H.enter(ob, "SCULPT")
    walk(ob, states)
    press("Remove Hindsight data from this file", delete_folder=True)
    assert step_line() is None
    ob, _ = save_and_reopen(path)
    assert step_line() is None, step_line()
    assert not everything_recorded(), everything_recorded()
    assert persistence.TEXT_NAME not in bpy.data.texts, "the history in the file"
    beside = [f for f in os.listdir(os.path.dirname(path)) if not f.startswith("work.blend")]
    assert not beside, f"left beside the file: {beside}"
    H.assert_same(H.snapshot(ob), states[3], "Cube")
    H.assert_same(H.snapshot(bpy.data.objects["Other"]), other_states[2], "Other")
    assert tuple(bpy.data.objects["Other"].location) == (3, 0, 0)


def ids():
    return [(o.name, o.mode) for o in bpy.data.objects if o.get(idmap.UID_PROP)]


def test_remove_data_in_sculpt_mode():
    """#339: Hindsight's timer runs on, and gives the object in Sculpt Mode an id for the next stroke. The file never
    gets that id, and the next stroke is step 1."""
    H.fresh()
    ob, states = cube(strokes=3)
    press("Remove Hindsight data from this file")
    runtime.tick()
    assert step_line() is None, step_line()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_buttons_"), "copy.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    runtime.tick()
    walk(ob, [states[3]] + sculpt(ob, 20))
    with bpy.data.libraries.load(path, link=True) as (src, dst):     # as stored: Hindsight leaves linked data alone
        dst.objects = list(src.objects)
    stored = {o.name: o.get(idmap.UID_PROP) for o in dst.objects}
    assert stored == {"Cube": None}, f"ids in the saved file: {stored}"


def test_save_before_the_first_stroke():
    """Saving in Sculpt Mode takes the unused id off (D30); the strokes after the save are recorded all the same."""
    H.fresh()
    ob, states = cube()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_buttons_"), "work.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    runtime.tick()
    walk(ob, states + sculpt(ob, 20, 21))


def test_remove_data_then_hindsight_off():
    """#339: taking the data out and then turning Hindsight off leaves nothing of it for the next save."""
    H.fresh()
    cube(strokes=3)
    press("Remove Hindsight data from this file")
    runtime.tick()
    persistence.unregister()
    try:
        assert not ids(), f"ids left on the objects: {ids()}"
    finally:
        persistence.register()


# ---- 4. Clear all histories
def test_clear_all_histories():
    H.fresh()
    other, other_states = cube("Other", strokes=2, first_seed=50)
    ob, states = cube(strokes=3)
    assert press("Clear all histories", "Cancel"), "asks first"
    walk(ob, states)
    press("Clear all histories")
    assert step_line() is None, step_line()
    H.assert_same(H.snapshot(ob), states[3], "Cube")
    walk(ob, [states[3]] + sculpt(ob, 20))
    H.enter(other, "SCULPT")
    assert step_line() is None, step_line()
    H.assert_same(H.snapshot(other), other_states[2], "Other")
    walk(other, [other_states[2]] + sculpt(other, 21))


def test_clear_all_histories_after_deleting_an_object():
    H.fresh()
    cube("Other", strokes=2, first_seed=50)
    H.enter(C.active_object, "OBJECT")
    bpy.ops.object.delete()
    cube(strokes=3)
    press("Clear all histories")
    left = {u: n for u, (_at, n, _on) in everything_recorded().items() if n}
    assert not left, f"'the history of every object', but these keep their steps: {left}"


# ---- 5. Pause recording
def test_pause_and_resume():
    H.fresh()
    ob, states = cube(strokes=2)
    assert not press("Pause recording")
    assert "Pause recording" not in sidebar()[1], "the button is Record this object now"
    states += sculpt(ob, 20)
    assert step_line() in (None, (2, 2)), step_line()
    press("Record this object")
    states += sculpt(ob, 21)
    walk(ob, states)


def test_pause_save_reopen_resume():
    H.fresh()
    ob, states = cube(strokes=2)
    press("Pause recording")
    ob, _ = save_and_reopen()
    H.enter(ob, "SCULPT")
    assert "Record this object" in sidebar()[1], "still paused after reopening"
    states += sculpt(ob, 20)
    press("Record this object")
    states += sculpt(ob, 21)
    walk(ob, states)


# ---- 6. Clear and stop
def test_clear_and_stop():
    H.fresh()
    ob, states = cube(strokes=3)
    assert press("Clear and stop", "Cancel"), "asks first"
    walk(ob, states)
    press("Clear and stop")
    refuses("Clear and stop")
    start = sculpt(ob, 20, 21)[-1]
    assert step_line() is None, step_line()
    assert not any(n for _at, n, _on in everything_recorded().values()), everything_recorded()
    press("Record this object")
    walk(ob, [start] + sculpt(ob, 22))


def test_clear_and_stop_save_reopen():
    H.fresh()
    ob, _ = cube(strokes=3)
    press("Clear and stop")
    ob, _ = save_and_reopen()
    H.enter(ob, "SCULPT")
    start = sculpt(ob, 20)[-1]
    assert step_line() is None, f"recorded without Record this object: {step_line()}"
    press("Record this object")
    walk(ob, [start] + sculpt(ob, 21))


# ---- 8. Clear history, then Blender's undo
def test_clear_history_then_blender_undo():
    H.fresh()
    ob, states = cube()
    bpy.ops.ed.undo_push(message="start")
    for s in range(3):
        states += sculpt(ob, s)
        bpy.ops.ed.undo_push(message="Sculpt")
    press("Clear history")
    bpy.ops.ed.undo()
    ob = bpy.data.objects["Cube"]
    H.assert_same(H.snapshot(ob), states[2], "Blender's undo takes the last stroke back")
    h = runtime.history_of(ob)
    shown = step_line()
    assert (shown or (0, 0)) == (h.cursor, len(h.entries)), f"the panel says {shown}, the list {h.cursor} of {len(h.entries)}"
    after = sculpt(ob, 20)[-1]
    n = step_line()[0]
    bpy.ops.hindsight.step_back()
    H.assert_same(H.snapshot(ob), states[2], "stepping back over the new stroke")
    while step_line()[0]:
        bpy.ops.hindsight.step_back()
    if n > 1:
        H.assert_same(H.snapshot(ob), states[3], "the start is the mesh when Clear was pressed")
    while step_line()[0] < n:
        bpy.ops.hindsight.step_forward()
    H.assert_same(H.snapshot(ob), after, "forward again")


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_"):
            H.run(t)
    H.finish()
