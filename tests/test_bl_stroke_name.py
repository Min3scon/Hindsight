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
    return [e.meta["label"] for e in runtime.history_of(ob).entries]


def test_after_other_operators():
    ob = start()
    listed(bpy.ops.transform.rotate, "Rotate", value=0.3)
    tick()
    before = len(names(ob)) if runtime.history_of(ob) else 0
    listed(bpy.ops.object.mode_set, "Set Object Mode", mode="SCULPT")
    tick()
    for seen in (True, True, False):         # False: a dab too quick to be seen running
        change(ob, seen)
    assert names(ob)[before:] == ["Sculpt"] * 3, names(ob)
    listed(bpy.ops.object.mode_set, "Set Object Mode", mode="OBJECT")
    tick()
    listed(bpy.ops.object.mode_set, "Set Object Mode", mode="SCULPT")
    change(ob)                               # no tick between the operator and the stroke
    assert names(ob)[-1] == "Sculpt", names(ob)


def test_remesh_keeps_its_name():
    ob = start()
    H.enter(ob, "SCULPT")
    tick()
    change(ob)
    listed(bpy.ops.object.voxel_remesh, "Voxel Remesh")
    runtime._DIRTY[runtime.obj_uid(ob)] = 0.0
    tick()
    change(ob)
    change(ob, False)
    assert names(ob)[-4:] == ["Sculpt", "Voxel Remesh", "Sculpt", "Sculpt"], names(ob)


if __name__ == "__main__":
    for t in (test_after_other_operators, test_remesh_keeps_its_name):
        H.run(t)
    H.finish()
