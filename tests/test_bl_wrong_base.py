"""A step's difference is only ever added to the shape it was made from. Blender's undo can leave a mesh at a shape that
isn't next to the cursor, or at none of the recorded ones: every jump after it gives the recorded shapes, bit for bit
(read from Blender's mesh, not through Hindsight), or moves nothing at all and says so."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, log, runtime
from hindsight.core.history import MeshState

C = bpy.context


def shape(name="E"):
    me = bpy.data.objects[name].data
    a = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", a)
    return a


def put(a, name="E"):
    me = bpy.data.objects[name].data
    me.vertices.foreach_set("co", a)
    me.update()


def undone_to(a, handler=runtime.on_undo):
    """What Blender's undo does: other data under Hindsight, then its handler"""
    put(a)
    handler()


def hist(name="E"):
    return runtime.reg().history_for(runtime.obj_uid(bpy.data.objects[name]))


def scene(n=4, names=("E",)):
    L.fresh_scene()
    for x in names[1:]:
        C.scene.collection.objects.link(bpy.data.objects.new(x, bpy.data.objects["E"].data.copy()))
    L.track_all()
    shapes = {x: [shape(x)] for x in names}
    for i in range(n):
        for x in names:
            put(shape(x) * np.float32(1.1) + np.float32(0.3 * (i + 1)), x)
            L.tick_like(f"{x}{i}")
            shapes[x].append(shape(x))
    for x in names:
        assert len(hist(x).entries) == n, (x, len(hist(x).entries))
    return shapes


def every_jump_right(want, order=(0, 3, 1, 4, 2, 0, 4)):
    for p in order:
        runtime._goto_history(hist(), p, True)
        bad = int((shape() != want[p]).sum())
        assert hist().cursor == p and not bad, f"at {p}: cursor {hist().cursor}, {bad} values wrong"


def test_blenders_undo_lands_two_steps_away():
    want = scene()["E"]
    runtime._goto_history(hist(), 1, True)
    undone_to(want[3])
    assert hist().cursor == 3, f"the mesh is step 3's, the cursor says {hist().cursor}"
    assert len(hist().entries) == 4
    every_jump_right(want)


def test_blenders_undo_lands_on_a_shape_no_step_has():
    for first in (0, 2, 4):
        want = scene()["E"]
        runtime._goto_history(hist(), 1, True)
        undone_to(want[3] + np.float32(0.77))
        assert hist().cursor == 1 and len(hist().entries) == 4
        every_jump_right(want, (first, 1, 3, 0, 4))


def test_the_same_in_sculpt_mode():
    for extra, at in ((0, 3), (0.77, 1)):
        want = scene()["E"]
        runtime._goto_history(hist(), 1, True)
        C.view_layer.objects.active = bpy.data.objects["E"]
        bpy.ops.object.mode_set(mode="SCULPT")
        runtime._WROTE.discard(runtime.obj_uid(C.object))       # with it the mesh is put back, another rule
        undone_to(want[3] + np.float32(extra))
        assert hist().cursor == at and len(hist().entries) == 4, (extra, hist().cursor, len(hist().entries))
        every_jump_right(want, (4, 1, 3, 0))
        bpy.ops.object.mode_set(mode="OBJECT")


def in_sculpt_mode():
    want = scene()["E"]
    ob = bpy.data.objects["E"]
    C.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="SCULPT")
    L.tick_like("entered")
    assert len(hist().entries) == 4, len(hist().entries)
    return want, ob


def test_a_mask_blenders_undo_leaves_in_sculpt_mode_goes_with_the_next_jump():
    """Steps 3 and 4 change the positions alone: only a mesh written whole loses a mask that no step has."""
    want, ob = in_sculpt_mode()
    mask = ob.data.attributes.new(".sculpt_mask", "FLOAT", "POINT")
    mask.data.foreach_set("value", np.full(len(ob.data.vertices), 0.5, np.float32))
    undone_to(want[4] + np.float32(0.77))
    assert hist().cursor == 4 and len(hist().entries) == 4, (hist().cursor, len(hist().entries))
    every_jump_right(want, (3,))
    left = ob.data.attributes.get(".sculpt_mask")
    assert left is None or not any(d.value for d in left.data), "the mask no step has is still there"
    bpy.ops.object.mode_set(mode="OBJECT")


def test_undo_history_in_sculpt_mode_past_a_move_and_a_stroke():
    """Edit > Undo History, two entries up: the place and the shape change at once, and only both together fit step 4."""
    want, ob = in_sculpt_mode()
    was = ob.location.x
    ob.location.x = was + 2
    L.tick_like("move")
    put(shape() + np.float32(0.5))
    assert runtime.commit(ob, label="stroke", mode="SCULPT") is not None
    assert len(hist().entries) == 6, len(hist().entries)
    ob.location.x = was
    undone_to(want[4])
    assert hist().cursor == 4, hist().cursor
    ob.update_tag()
    L.tick_like("nothing")
    assert hist().cursor == 4 and len(hist().entries) == 6, (hist().cursor, len(hist().entries))
    bpy.ops.object.mode_set(mode="OBJECT")


def test_what_changes_a_mesh_as_the_slider_writes_it_makes_no_step():
    """An add-on that answers a new mesh at once (played here by the write itself): no edit of the user's, so no step
    of it, which would cut the undone ones."""
    want, plain = scene()["E"], runtime._after_mesh_write
    C.view_layer.objects.active = bpy.data.objects["E"]

    def answered(ob):
        plain(ob)
        put(shape() + np.float32(0.25))
    runtime._after_mesh_write, datarec.PUSH_IN_BACKGROUND[0] = answered, True    # as with a window: meshes are noted
    try:
        runtime.goto(C, 2)
    finally:
        runtime._after_mesh_write, datarec.PUSH_IN_BACKGROUND[0] = plain, False
    assert (shape() != want[2]).any(), "nothing answered"
    for _ in range(2):
        bpy.data.objects["E"].data.update()         # looked at again, nothing edited
        C.view_layer.update()
        L.tick_like("nothing")
        assert hist().cursor == 2 and len(hist().entries) == 4, (hist().cursor, len(hist().entries))
    every_jump_right(want, (3, 0, 4))


def test_an_edit_after_such_an_undo_is_a_step_from_the_recorded_shape():
    want = scene()["E"]
    runtime._goto_history(hist(), 1, True)
    undone_to(want[3] + np.float32(0.77))
    put(shape() + np.float32(0.05))
    L.tick_like("after")
    new = shape()
    assert len(hist().entries) == 5, len(hist().entries)       # after the last step: none of the four is cut (#467)
    every_jump_right([*want, new], (0, 5, 1, 4, 2, 5, 3, 0))


def test_a_change_between_opening_a_file_and_the_first_jump():
    """Sculpted without Record everything, so nothing else reads the mesh when the file is opened."""
    L.fresh_scene()
    ob = bpy.data.objects["E"]
    C.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="SCULPT")
    runtime.check_mode_transition()
    want = [shape()]
    for i in range(3):
        put(shape() * np.float32(1.1) + np.float32(0.3))
        assert runtime.commit(ob, label=f"stroke {i}", mode="SCULPT") is not None
        want.append(shape())
    bpy.ops.object.mode_set(mode="OBJECT")
    runtime.check_mode_transition()
    path = os.path.join(tempfile.mkdtemp(), "piece.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert len(hist().entries) == 3 and hist().cursor == 3, (len(hist().entries), hist().cursor)
    put(shape() + np.float32(0.77))                      # a script, before anything asked for this object
    for p in (1, 3, 0, 2):
        runtime._goto_history(hist(), p, True)
        bad = int((shape() != want[p]).sum())
        assert hist().cursor == p and not bad, f"at {p}: cursor {hist().cursor}, {bad} values wrong"


def test_a_jump_that_cant_be_right_moves_no_object():
    shapes = scene(names=("E", "F"))
    ob = bpy.data.objects["F"]
    uid = runtime.obj_uid(ob)
    old = runtime._STATES[uid]
    arrays = {k: a.copy() for k, a in old.arrays.items()}
    key = next(k for k in arrays if k.startswith("position"))
    arrays[key] = arrays[key] + np.float32(5)
    runtime._STATES[uid] = MeshState(old.counts, arrays, old.values)
    said, warn = [], log.warn
    log.warn = lambda t, *a, **k: said.append(t)
    try:
        runtime.global_goto(C, 0)
    finally:
        log.warn = warn
    for x in "EF":
        assert hist(x).cursor == 4 and (shape(x) == shapes[x][4]).all(), f"{x} moved"
    assert any("F was changed outside" in t for t in said), said


if __name__ == "__main__":
    H.run(test_blenders_undo_lands_two_steps_away)
    H.run(test_blenders_undo_lands_on_a_shape_no_step_has)
    H.run(test_the_same_in_sculpt_mode)
    H.run(test_a_mask_blenders_undo_leaves_in_sculpt_mode_goes_with_the_next_jump)
    H.run(test_undo_history_in_sculpt_mode_past_a_move_and_a_stroke)
    H.run(test_what_changes_a_mesh_as_the_slider_writes_it_makes_no_step)
    H.run(test_an_edit_after_such_an_undo_is_a_step_from_the_recorded_shape)
    H.run(test_a_change_between_opening_a_file_and_the_first_jump)
    H.run(test_a_jump_that_cant_be_right_moves_no_object)
    H.finish()
