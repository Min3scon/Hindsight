"""Blender's undo moves the cursor only to a position whose shape the open mesh has (#467)."""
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


if __name__ == "__main__":
    H.run(test_an_undo_that_leaves_the_mesh_does_not_undo_a_jump_made_in_sculpt_mode)
    H.finish()
