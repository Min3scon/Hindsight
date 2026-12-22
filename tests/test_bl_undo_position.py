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
        runtime.goto(ob, 0)
        assert datarec._JUMPS and h.cursor == 0, (datarec._JUMPS, h.cursor)
        datarec.on_undo("undo")                             # of a change of mode: the mesh is as the jump left it
        assert h.cursor == 0, h.cursor
        runtime.goto(ob, 1)
        assert h.cursor == 1
    finally:
        datarec.PUSH_IN_BACKGROUND[0] = False


if __name__ == "__main__":
    H.run(test_a_mark_from_before_the_copy_recorded_the_mesh_makes_no_step)
    H.run(test_an_undo_that_leaves_the_mesh_does_not_undo_a_jump_made_in_sculpt_mode)
    H.finish()
