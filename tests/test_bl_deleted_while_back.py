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


def _noted(other_mesh):
    """The step the delete of X notes beside its mesh; other_mesh: X's mesh isn't the one its history stands at"""
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5)
    ob = bpy.context.object
    ob.name = "X"
    L.tick_like("new"); look()
    for v in list(ob.data.vertices)[:9]:
        v.co.y = 4
    ob.data.update(); ob.update_tag()
    L.tick_like("stroke"); look()
    if other_mesh:          # as Ctrl+Z and Ctrl+Shift+Z with the slider back can leave it: nothing says it changed
        ob.data.vertices[0].co.y = 9
    bpy.ops.object.delete(); L.tick_like("delete"); look()
    bodies = [o for h in runtime.reg().histories.values() for i in range(len(h.entries)) for r in h.step(i).records
              for k, (o, n) in r.changes.items() if k.startswith("body:") and isinstance(o, dict)]
    assert len(bodies) == 1, len(bodies)
    return bodies[0].get("at")


def test_only_a_true_pair_is_noted():
    assert _noted(False), "the delete doesn't note the step of its mesh"
    assert _noted(True) is None, "a step noted beside the mesh of another one"


if __name__ == "__main__":
    H.run(test_deleted_while_the_slider_stands_back)
    H.run(test_only_a_true_pair_is_noted)
    H.finish()
