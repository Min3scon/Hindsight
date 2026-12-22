import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
import bmesh        # after bpy
from hindsight.bl import runtime
C = bpy.context


def test_edit_of_the_other_object_after_a_jump():
    """A and B in Edit Mode, A active; B is edited, the user jumps back on A, leaves Edit Mode, then goes back and
    forward again on B: his edit must be there."""
    H.fresh()
    a, b = H.make_mesh(200, "A"), H.make_mesh(200, "B")
    for o in (a, b):
        H.enter(o, "SCULPT")
        for seed in (1, 2):
            H.fake_stroke(o, seed)
            H.commit(o)
        H.enter(o, "OBJECT")
    for o in (a, b):
        o.select_set(True)
    C.view_layer.objects.active = a
    runtime.check_mode_transition()
    bpy.ops.object.mode_set(mode="EDIT")
    runtime.check_mode_transition()
    assert a.mode == b.mode == "EDIT"
    bm = bmesh.from_edit_mesh(b.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.x = 50.0
    bmesh.update_edit_mesh(b.data)
    runtime.goto(C, 1)
    runtime.check_mode_transition()
    if a.mode == "EDIT":
        bpy.ops.object.mode_set(mode="OBJECT")
    runtime.check_mode_transition()
    h = runtime.history_of(b)
    print(f"RED4 jump after leaving Edit Mode: x={b.data.vertices[0].co.x} steps={len(h.entries)} cursor={h.cursor}")
    C.view_layer.objects.active = b
    runtime.check_mode_transition()
    runtime.goto(C, 1)
    print(f"RED4 jump B at 1: x={b.data.vertices[0].co.x} steps={len(h.entries)} cursor={h.cursor}")
    runtime.goto(C, len(h.entries))
    x = b.data.vertices[0].co.x
    print(f"RED4 jump B at the end: x={x} steps={len(h.entries)} cursor={h.cursor}")
    assert x == 50.0, f"the edit of B is lost: x={x}, {len(h.entries)} steps"


if __name__ == "__main__":
    H.run(test_edit_of_the_other_object_after_a_jump)
    H.finish()
