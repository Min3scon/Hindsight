"""#15 (found by the extra_curve_objectes add-on of the harness): a curve left in Edit Mode, with Hindsight
following the object and its mode, made a walk of the global timeline fail: the mesh state of an object in
Edit Mode was read for the active object whatever its type ("'Curve' object has no attribute 'vertices'", then
"BlendDataMeshes.remove(): expected a Mesh type, not Curve"). A walk back and forward over the steps of a
curve object in Edit Mode must go through and give back each state."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L

C = bpy.context


def test_a_walk_with_a_curve_in_edit_mode():
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    bpy.ops.curve.primitive_bezier_curve_add()
    cu = C.object
    L.track_all()
    seqs, depths = [L.max_seq()], [cu.data.bevel_depth]
    cu.data.bevel_depth = 0.1
    L.tick_like("bevel")
    seqs.append(L.max_seq()); depths.append(cu.data.bevel_depth)
    bpy.ops.object.mode_set(mode="EDIT")
    cu.data.bevel_depth = 0.2
    L.tick_like("bevel in Edit Mode")
    seqs.append(L.max_seq()); depths.append(cu.data.bevel_depth)
    assert all(abs(a - b) < 1e-6 for a, b in zip(depths, [0.0, 0.1, 0.2])), depths
    sp = C.scene.hindsight
    sp.use_global = True
    try:
        for i in list(range(len(seqs) - 1, -1, -1)) + list(range(len(seqs))):
            L.goto_after(seqs[i])
            assert abs(cu.data.bevel_depth - depths[i]) < 1e-6, (i, cu.data.bevel_depth, depths[i])
    finally:
        L.goto_after(seqs[-1])
        sp.use_global = False


if __name__ == "__main__":
    H.run(test_a_walk_with_a_curve_in_edit_mode)
    H.finish()
