"""Blender's undo moves the cursor only to a position whose shape the open mesh has (#467)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
from tests import t1_ops as T
from tests.test_bl_position_true import Desk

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


def test_ctrl_z_of_a_jump_made_while_a_linked_copy_was_open():
    """Ctrl+Z puts the copy back into Edit Mode: the first object is in Object Mode then, and its mesh is open too (#500)"""
    d = Desk(("Blob",), everywhere=True)
    try:
        o = bpy.data.objects
        stroked(o["Blob"])                                  # the mesh is recorded as Blob's
        H.enter(o["Blob"], "OBJECT")
        bpy.ops.object.duplicate(linked=True)
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Duplicate Linked")
        datarec.finish_operation("Duplicate Linked")
        for seed in (1, 2):
            H.enter(o["Blob.001"], "SCULPT")
            H.fake_stroke(o["Blob.001"], seed)
            H.commit(o["Blob.001"])
        H.enter(o["Blob.001"], "OBJECT")
        bpy.ops.ed.undo_push(message="Object Mode")
        H.enter(o["Blob.001"], "EDIT")
        bpy.ops.ed.undo_push(message="Edit Mode")
        d.learn()                                           # what the undo must bring back
        runtime.global_goto(C, 0, True)
        assert "Blob.001" not in o, "the jump to the start left the copy there"
        jump = datarec._JUMPS[-1]
        assert jump["meshes"], "the jump wrote no mesh"
        d.native("undo")
        o = bpy.data.objects                                # Blender's undo made it anew
        assert o["Blob"].mode == "OBJECT" and o["Blob.001"].mode == "EDIT", [(x.name, x.mode) for x in o]
        now, before = runtime.mesh_fingerprint(o["Blob"]), [m[0] for m in jump["meshes"].values()]
        assert [now] == before, f"the open mesh is as before the jump, but is read as {now}, not {before}"
    finally:
        d.close()


def test_redo_of_a_change_of_mesh_ends_after_both_its_steps():
    """D231: the operation recorded two steps. Ended between them, the next stroke would replace the second (#500)"""
    d = Desk(("Blob", "Cube"), everywhere=True)
    try:
        o = bpy.data.objects
        stroked(o["Blob"])
        H.enter(o["Blob"], "OBJECT")
        bpy.ops.ed.undo_push(message="Object Mode")
        me = o["Cube"].data.copy()
        me.use_fake_user = True
        o["Blob"].data = me
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Change Mesh")
        datarec.finish_operation("Change Mesh")
        seqs = [e.seq for e in d.hist("Blob").entries]
        assert len(seqs) == 3, seqs
        bpy.ops.ed.undo()
        assert d.hist("Blob").cursor == 1, d.hist("Blob").cursor
        bpy.ops.ed.redo()
        C.view_layer.update()
        h = stroked(bpy.data.objects["Blob"])
        assert [e.seq for e in h.entries][:3] == seqs, f"the stroke replaced a step: {seqs}, now {[e.seq for e in h.entries]}"
    finally:
        d.close()


def test_a_stroke_on_another_object_right_after_an_undo_is_a_step():
    """Blender's undo is only the change it made itself; what the user does next on an object it didn't look at is theirs (#500)"""
    H.fresh()
    a, b = H.make_mesh(300, "A"), H.make_mesh(300, "B")
    h, _ = stroked(b), stroked(a)
    runtime._after_native_undo()                            # it looks at the active object only, B's look is still to come
    H.enter(b, "SCULPT")
    runtime._tick_once()                                    # Sculpt Mode is entered before the stroke, nothing has changed yet
    runtime._NATIVE_PENDING.add(runtime.obj_uid(b))         # by hand: entering a mode has taken the mark already
    H.fake_stroke(b, 2)
    C.view_layer.update()
    runtime._DIRTY[runtime.obj_uid(b)] = 0.0                # the stroke has settled
    runtime._tick_once()
    datarec.tick()
    assert (len(h.entries), h.cursor) == (2, 2), (len(h.entries), h.cursor, h.away())


def test_what_was_moved_while_its_history_was_off_comes_back_as_it_was_deleted():
    """The history of an object is off, the person moves it and deletes it: the slider brings it back where they put it (#467)"""
    d = Desk(everywhere=True)
    try:
        d.change("location"), d.change("location")
        ob, d.hist("Ball").enabled = bpy.data.objects["Ball"], False
        ob.location.z = 9.0
        C.view_layer.update()
        datarec.finish_operation("Move")
        T.select("Ball")
        bpy.ops.object.delete()
        datarec.finish_operation("Delete")
        runtime._tick_once(), datarec.tick()
        assert "Ball" not in C.scene.objects
        for pos in range(len(runtime._groups(runtime._visible_uids())) - 1, -1, -1):
            runtime.global_goto(C, pos, True)
            if "Ball" in C.scene.objects:
                break
        assert round(C.scene.objects["Ball"].location.z, 3) == 9.0, tuple(C.scene.objects["Ball"].location)
    finally:
        d.close()


def test_ctrl_z_of_a_jump_made_with_record_everything_off_has_the_values_too():
    """Record everything is off, the slider goes back over a move, Ctrl+Z: on again, nothing has changed since the last step (#500)"""
    d = Desk()
    try:
        d.change("location"), d.change("stroke"), d.change("location")
        h, want = d.hist("Ball"), d.look("Ball")
        n = len(h.entries)
        datarec.set_file_tracked(False)
        bpy.ops.ed.undo_push(message="Record Everything")
        runtime._tick_once(), datarec.tick()
        runtime.goto(C, 0, True)
        assert h.cursor == 0 and d.look("Ball") != want
        bpy.ops.ed.undo()
        runtime._tick_once(), datarec.tick()
        assert (h.cursor, d.look("Ball")) == (n, want), (h.cursor, n, d.look("Ball"))
        datarec.set_file_tracked(True)
        C.view_layer.update()
        datarec.finish_operation("Select")
        runtime._tick_once(), datarec.tick()
        assert (h.cursor, len(h.entries), bool(h.away()), d.look("Ball")) == (n, n, False, want), (h.cursor, len(h.entries), h.away(), n)
    finally:
        d.close()


if __name__ == "__main__":
    H.run(test_an_undo_that_leaves_the_mesh_does_not_undo_a_jump_made_in_sculpt_mode)
    H.run(test_ctrl_z_of_a_jump_made_while_a_linked_copy_was_open)
    H.run(test_redo_of_a_change_of_mesh_ends_after_both_its_steps)
    H.run(test_a_stroke_on_another_object_right_after_an_undo_is_a_step)
    H.run(test_what_was_moved_while_its_history_was_off_comes_back_as_it_was_deleted)
    H.run(test_ctrl_z_of_a_jump_made_with_record_everything_off_has_the_values_too)
    H.finish()
