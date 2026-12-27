"""#594, #1030: a stroke's step has its own name, not that of the operator that ended before it.

The strokes here are stand-ins (the mesh changes, the recorder is told a stroke ran, Blender lists no operator, as for a
real sculpt stroke); tests_ui/scenarios/s_stroke_names.py makes them with the mouse in a real window.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context
SEED = [0]


def tick():
    runtime._tick_once()
    datarec.tick()


def listed(op, label, **kw):
    """Run op as a person does: Blender lists it."""
    assert "FINISHED" in op("EXEC_DEFAULT", True, **kw)
    ops = C.window_manager.operators
    assert len(ops) and ops[-1].bl_label == label, [o.bl_label for o in ops]


def start():
    H.fresh()
    ob = H.make_mesh()
    bpy.ops.ed.undo_push(message="Start")     # without it Blender ends itself at the first listed mode change
    H.enter(ob, "OBJECT")
    tick()
    return ob


def change(ob, seen=True):
    uid = runtime.obj_uid(ob, create=True)
    SEED[0] += 1
    H.fake_stroke(ob, SEED[0])
    runtime._DIRTY[uid] = 0.0
    if seen:
        runtime._STROKE_SEEN.add(uid)
    tick()


def names(ob):
    h = runtime.history_of(ob)
    return [e.meta["label"] for e in h.entries] if h else []


def test_after_other_operators():
    ob = start()
    before = len(names(ob))
    listed(bpy.ops.object.mode_set, "Sculpt Mode", mode="SCULPT")
    tick()
    for seen in (True, True, False):         # False: a dab too quick to be seen running
        change(ob, seen)
    assert names(ob)[before:] == ["Sculpt"] * 3, names(ob)
    listed(bpy.ops.object.mode_set, "Sculpt Mode", mode="OBJECT")
    tick()
    listed(bpy.ops.object.mode_set, "Sculpt Mode", mode="SCULPT")
    runtime.check_mode_transition()
    change(ob)                               # no tick between the operator and the stroke
    assert names(ob)[before:] == ["Sculpt"] * 4, names(ob)


def test_remesh_keeps_its_name():
    ob = start()
    listed(bpy.ops.object.mode_set, "Sculpt Mode", mode="SCULPT")
    tick()
    change(ob)
    listed(bpy.ops.object.voxel_remesh, "Voxel Remesh")
    runtime._DIRTY[runtime.obj_uid(ob)] = 0.0
    tick()
    change(ob)
    change(ob, False)
    assert names(ob)[-4:] == ["Sculpt", "Voxel Remesh", "Sculpt", "Sculpt"], names(ob)


def test_a_filter_ran_as_a_stroke_keeps_its_name():
    ob = start()
    listed(bpy.ops.object.mode_set, "Sculpt Mode", mode="SCULPT")
    tick()
    keep = runtime._STROKE_OPS
    runtime._STROKE_OPS = keep | {"OBJECT_OT_voxel_remesh"}      # stands for the Mesh Filter: seen running, then listed
    try:
        listed(bpy.ops.object.voxel_remesh, "Voxel Remesh")
        change(ob)
        change(ob)
    finally:
        runtime._STROKE_OPS = keep
    assert names(ob)[-2:] == ["Voxel Remesh", "Sculpt"], names(ob)


def test_after_undo_and_slider():
    ob = start()
    listed(bpy.ops.object.mode_set, "Sculpt Mode", mode="SCULPT")
    tick()
    for _ in range(3):
        change(ob)
    h = runtime.history_of(ob)
    ids = [e.meta["label"] for e in h.entries]
    runtime.goto(C, h.cursor - 1)
    tick()
    runtime.goto(C, h.cursor + 1)
    tick()
    assert names(ob) == ids, names(ob)
    change(ob, False)
    change(ob)
    assert names(ob) == ids + ["Sculpt"] * 2, names(ob)


def test_paint_modes():
    ob = start()
    me = ob.data
    me.color_attributes.active_color = me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
    group = ob.vertex_groups.new(name="Group")
    tick()
    for k, (mode, want) in enumerate((("VERTEX_PAINT", "Vertex Paint"), ("WEIGHT_PAINT", "Weight Paint"))):
        listed(bpy.ops.object.mode_set, f"{want} Mode", mode=mode)
        tick()
        old = len(names(ob))
        for seen in (True, False):
            if k:
                group.add(list(range(20 + 9 * seen)), 0.4 + 0.2 * seen, "REPLACE")
            else:
                me.color_attributes["Col"].data[seen].color = (0.2, 0.4, 0.6, 1.0)
            uid = runtime.obj_uid(ob, create=True)
            runtime._DIRTY[uid] = 0.0
            if seen:
                runtime._STROKE_SEEN.add(uid)
            tick()
        assert names(ob)[old:] == [want] * 2, names(ob)
        listed(bpy.ops.object.mode_set, f"{want} Mode", mode="OBJECT")
        tick()


if __name__ == "__main__":
    for t in (test_after_other_operators, test_remesh_keeps_its_name, test_a_filter_ran_as_a_stroke_keeps_its_name,
              test_after_undo_and_slider, test_paint_modes):
        H.run(t)
    H.finish()
