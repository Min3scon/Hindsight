"""#446: only the object that records a mesh gets its steps, and Blender's undo moves the cursor only to a position whose
shape the open mesh has."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context


def stroked(ob):
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1)
    H.commit(ob)
    return runtime.history_of(ob)


def test_a_mark_from_before_the_copy_recorded_the_mesh_makes_no_step():
    H.fresh()
    a = H.make_mesh(300, "Blob")
    b = a.copy()
    b.name = "Blob.002"
    C.collection.objects.link(b)
    datarec.set_file_tracked(True)
    datarec.finish_operation("Duplicate Linked")
    h = stroked(b)
    datarec._MESH_DIRTY.add(runtime.obj_uid(a))          # an update seen while a was still the first by name
    bpy.ops.object.mode_set(mode="OBJECT")
    runtime.check_mode_transition()
    datarec.finish_operation("Edit Mode")
    assert datarec.mesh_owned_elsewhere(a) and len(h.entries) == 1, (datarec._MESH_OWNER, len(h.entries))
    ha = runtime.history_of(a)
    assert ha is None or not ha.entries, [e.meta.get("label") for e in ha.entries]


def test_an_undo_that_leaves_the_mesh_does_not_undo_a_jump_made_in_sculpt_mode():
    H.fresh()
    ob = H.make_mesh(300, "Blob")
    datarec.set_file_tracked(True)
    datarec.finish_operation("Add")
    h = stroked(ob)
    datarec.PUSH_IN_BACKGROUND[0] = True
    try:
        runtime.goto(C, 0)
        assert datarec._JUMPS and h.cursor == 0, (datarec._JUMPS, h.cursor)
        datarec.on_undo("undo")                             # of a change of mode: the mesh is as the jump left it
        assert h.cursor == 0, h.cursor
        runtime.goto(C, 1)
        assert h.cursor == 1
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False


def test_the_slider_names_what_is_on_screen_after_undos_past_a_jump_whose_steps_were_cut():
    """By hand, 22 Dec: 4 steps, the slider to 0, 3 new steps (the 4 are cut), Ctrl+Z past the jump: Blender shows the
    old step 4, which no position has."""
    H.fresh()
    ob = H.make_mesh(300, "Ball")
    datarec.set_file_tracked(True)
    datarec.finish_operation("Add")
    look = lambda: tuple(round(x, 4) for v in (ob.location, ob.rotation_euler, ob.scale) for x in v)   # noqa: E731

    def step(name, attr, value):
        setattr(ob, attr, value)
        C.view_layer.update()
        datarec.finish_operation(name)
    datarec.PUSH_IN_BACKGROUND[0] = True
    try:
        first = look()
        for name, attr, value in (("Move", "location", (1, 0, 0)), ("Rotate", "rotation_euler", (0, 0, 1)),
                                  ("Resize", "scale", (2, 2, 2)), ("Move", "location", (3, 0, 0))):
            step(name, attr, value)
        h = runtime.history_of(ob)
        assert len(h.entries) == 4 and h.cursor == 4, (len(h.entries), h.cursor)
        old = look()
        runtime.goto(C, 0)
        assert look() == first, look()
        step("Move", "location", (0, 5, 0))
        seen = [first, look()]
        assert len(h.entries) == 1, len(h.entries)
        ob.location, ob.rotation_euler, ob.scale = old[:3], old[3:6], old[6:]     # Blender's undo, past the jump
        C.view_layer.update()
        datarec.on_undo("undo")
        assert look() == old, look()
        assert runtime.changed_since(C, True) or h.cursor < len(seen) and look() == seen[h.cursor] \
            or len(h.entries) != 1, ("the slider names a position that isn't on screen", h.cursor, len(h.entries), look())
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False


if __name__ == "__main__":
    H.run(test_a_mark_from_before_the_copy_recorded_the_mesh_makes_no_step)
    H.run(test_an_undo_that_leaves_the_mesh_does_not_undo_a_jump_made_in_sculpt_mode)
    H.run(test_the_slider_names_what_is_on_screen_after_undos_past_a_jump_whose_steps_were_cut)
    H.finish()
