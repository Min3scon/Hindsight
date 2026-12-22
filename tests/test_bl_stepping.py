"""#329, 10 to 16: stepping the way a person does, with the real recorder. The parts that need a real window (the keys,
the question, Esc in a drag) are in tests_ui/scenarios/s_stepping.py."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.test_bl_history_buttons import cube, save_and_reopen, sculpt, sidebar, step_line, walk
from hindsight.bl import adapters, runtime, slider_prop

C = bpy.context


def steps(ob):
    h = runtime.history_of(ob)
    return h.cursor, len(h.entries)


def same(ob, state, where):
    H.assert_same(H.snapshot(ob), state, where)


# ---- 10. Start a new branch
def far_back():
    """A sculpt with so many later steps that the next stroke asks first, standing at step 2."""
    H.fresh()
    many = runtime.SETTINGS.truncation_threshold
    assert many > 0, "the question is on by default"
    ob, states = cube(strokes=many + 2)
    for _ in range(many):
        bpy.ops.hindsight.step_back()
    return ob, states


def test_new_branch_cancelled_keeps_every_step():
    ob, states = far_back()
    n = len(states) - 1
    for seed in (50, 51):                    # the question is cancelled, and again
        sculpt(ob, seed)
        assert step_line() == (2, n), step_line()
        same(ob, states[2], "the stroke waits for the answer")
    ob, _ = save_and_reopen()
    assert step_line() == (2, n), step_line()
    for _ in range(n - 2):
        bpy.ops.hindsight.step_forward()
    walk(ob, states)


def test_new_branch_ok_drops_only_later_steps():
    ob, states = far_back()
    sculpt(ob, 50)
    assert bpy.ops.hindsight.confirm_truncate('EXEC_DEFAULT') == {'FINISHED'}
    assert step_line() == (2, 2), step_line()
    walk(ob, states[:3])
    walk(ob, states[:3] + sculpt(ob, 50))


# ---- 11. Bring Back
def test_bring_back_returns_the_object_with_its_steps():
    L.fresh_scene()
    post = H.make_mesh(300, name="Post")
    post.location = (1, 2, 3)
    post.data.materials.append(bpy.data.materials.new("Oak"))
    a = bpy.data.objects["A"]
    L.track_all()
    L.tick_like("baseline")
    for x in (4, 5):
        post.location.x = x
        L.tick_like("move")
    before, mesh = steps(post), H.snapshot(post)
    a.parent = post
    L.tick_like("parent")
    a.parent = None
    L.tick_like("clear parent")
    with C.temp_override(selected_objects=[post], active_object=post, object=post):
        bpy.ops.object.delete()
    L.tick_like("delete")
    assert bpy.data.objects.get("Post") is None
    T.select("A")
    bpy.ops.hindsight.step_back()
    assert "Bring back Post" in sidebar()[1], sorted(map(str, sidebar()[1]))
    assert bpy.ops.hindsight.bring_back(uid=adapters.missing_refs(a)[0][1]) == {'FINISHED'}
    assert "Bring back Post" not in sidebar()[1], "nothing is missing any more"
    post = bpy.data.objects["Post"]
    assert tuple(post.location) == (5, 2, 3), tuple(post.location)
    assert [m.name for m in post.data.materials] == ["Oak"]
    same(post, mesh, "the mesh is back")
    assert steps(post) == before, (steps(post), before)
    T.select("Post")
    bpy.ops.hindsight.step_back()
    assert tuple(bpy.data.objects["Post"].location) == (4, 2, 3), tuple(bpy.data.objects["Post"].location)


# ---- 12. The slider in the panel
def test_panel_slider():
    H.fresh()
    ob, states = cube(strokes=6)
    for again in (False, True):
        slider_prop.sync()                   # a timer does this in a window
        for at in (0, 3, 6, 3, 0, 6):
            C.window_manager.hindsight_step = at
            assert step_line() == (at, 6), step_line()
            same(ob, states[at], f"step {at}, reopened: {again}")
        if not again:
            ob, _ = save_and_reopen()
    C.view_layer.objects.active = None
    C.window_manager.hindsight_step = 2
    assert steps(ob) == (6, 6), "nothing selected: nothing moves"
    same(ob, states[6], "nothing selected")


# ---- 13 and 14. Nothing selected, another object selected
def two():
    H.fresh()
    a, sa = cube("A", strokes=3)
    b, sb = cube("B", strokes=2, first_seed=30)
    H.enter(b, "OBJECT")
    return a, sa, b, sb


def test_step_back_nothing_selected():
    a, sa, b, sb = two()
    bpy.ops.object.select_all(action='DESELECT')
    bpy.ops.hindsight.step_back()            # B is still the object the panel shows
    assert (steps(a), steps(b)) == ((3, 3), (1, 2)), (steps(a), steps(b))
    same(b, sb[1], "B")
    C.view_layer.objects.active = None
    assert step_line() is None, step_line()
    for op in (bpy.ops.hindsight.step_back, bpy.ops.hindsight.step_forward, bpy.ops.hindsight.step_back):
        op()
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    assert (steps(a), steps(b)) == ((3, 3), (1, 2)), (steps(a), steps(b))
    same(a, sa[3], "A")
    same(b, sb[1], "B")


def test_step_back_moves_only_the_shown_object():
    a, sa, b, sb = two()
    a.select_set(True)                       # both selected, B is the one the panel shows
    bpy.ops.hindsight.step_back()
    assert (steps(a), steps(b)) == ((3, 3), (1, 2)), (steps(a), steps(b))
    same(a, sa[3], "A")
    same(b, sb[1], "B")
    C.view_layer.objects.active = a
    bpy.ops.hindsight.step_back()
    bpy.ops.hindsight.step_back()
    assert (steps(a), steps(b)) == ((1, 3), (1, 2)), (steps(a), steps(b))
    same(a, sa[1], "A")
    same(b, sb[1], "B")


# ---- 16. Edit, Texture Paint and Pose Mode
def step_in(mode):
    H.fresh()
    ob, states = cube(strokes=3)
    H.enter(ob, mode)
    for at in (2, 1):
        bpy.ops.hindsight.step_back()
        assert (steps(ob), ob.mode) == ((at, 3), mode), (steps(ob), ob.mode)
    bpy.ops.hindsight.step_forward()
    assert (steps(ob), ob.mode) == ((2, 3), mode), (steps(ob), ob.mode)
    H.enter(ob, "OBJECT")
    same(ob, states[2], f"after stepping in {mode}")
    H.enter(ob, "SCULPT")
    walk(ob, states[:3] + sculpt(ob, 40))


def test_step_back_in_edit_mode():
    step_in("EDIT")


def test_step_back_in_texture_paint():
    step_in("TEXTURE_PAINT")


def test_step_back_in_pose_mode():
    L.fresh_scene()
    arm = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    C.scene.collection.objects.link(arm)
    T.select("Rig")
    bpy.ops.object.mode_set(mode='EDIT')
    arm.data.edit_bones.new("Bone").tail = (0, 0, 1)
    bpy.ops.object.mode_set(mode='POSE')
    L.track_all()
    T.select("Rig")
    L.tick_like("baseline")
    for x in (1, 2):
        arm.pose.bones["Bone"].location.x = x
        L.tick_like("pose")
    at, n = steps(arm)
    bpy.ops.hindsight.step_back()
    assert (steps(arm), arm.mode) == ((at - 1, n), 'POSE'), (steps(arm), arm.mode)
    assert arm.pose.bones["Bone"].location.x == 1, arm.pose.bones["Bone"].location.x
    bpy.ops.hindsight.step_forward()
    assert (arm.pose.bones["Bone"].location.x, arm.mode) == (2, 'POSE'), (arm.pose.bones["Bone"].location.x, arm.mode)


if __name__ == "__main__":
    for name, t in list(globals().items()):
        if name.startswith("test_"):
            H.run(t)
    H.finish()
