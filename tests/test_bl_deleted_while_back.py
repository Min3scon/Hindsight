"""#1060: an object deleted while the slider stands back comes back with the shape each step had."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from hindsight.bl import runtime


def _ys():
    ob = bpy.data.objects.get("X")
    return ob and [round(v.co.y, 3) for v in ob.data.vertices]


def test_deleted_while_the_slider_stands_back():
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5)
    bpy.context.object.name = "X"
    L.tick_like("new"); look()
    first = _ys()
    for v in list(bpy.data.objects["X"].data.vertices)[:9]:
        v.co.y = 4
    bpy.data.objects["X"].data.update(); bpy.data.objects["X"].update_tag()
    L.tick_like("stroke"); look()
    second = _ys()

    def places():
        return len(runtime._groups(frozenset(runtime._visible_uids())))

    n = places()
    assert second != first and n == 2, (n, second == first)
    runtime.global_goto(bpy.context, 1, True); look()
    assert _ys() == first
    bpy.ops.object.delete(); L.tick_like("delete"); look()
    assert places() == 3, places()
    seen = []
    for g in (3, 2, 1, 2, 3, 2, 1):
        runtime.global_goto(bpy.context, g, True); look()
        seen.append(_ys())
    assert seen == [None, second, first, second, None, second, first], [s and (s == first, s == second) for s in seen]


if __name__ == "__main__":
    H.run(test_deleted_while_the_slider_stands_back)
    H.finish()
