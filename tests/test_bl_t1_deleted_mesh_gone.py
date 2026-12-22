"""#244: an operator that deletes a mesh object and removes its mesh in the same run (Bool Tool's Auto
Difference does so with its cutter) leaves no mesh to read when the step is recorded; going back must
still bring the object back with its shape, and going forward must delete it again."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

C = bpy.context


def shape(name):
    ob = bpy.data.objects.get(name)
    if ob is None:
        return None
    me = ob.data
    return (ob.type, len(me.vertices), len(me.polygons),
            tuple(round(c, 4) for v in me.vertices for c in v.co))


def test_object_comes_back_after_the_operator_removed_its_mesh():
    L.fresh_scene()
    bpy.ops.mesh.primitive_cube_add(location=(0, 0, 0))
    a = C.active_object
    a.name = "Target"
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, location=(0.5, 0, 0))
    b = C.active_object
    b.name = "Cutter"
    b.data.vertices[0].co.z += 0.25
    L.track_all()
    L.tick_like("baseline")
    want = shape("Cutter")
    me = b.data
    bpy.data.objects.remove(b)                 # as Bool Tool removes its cutter: the object, then its mesh
    bpy.data.meshes.remove(me)
    L.tick_like("Auto Difference")
    assert bpy.data.objects.get("Cutter") is None
    h = runtime.history_of(C.scene)
    runtime._goto_history(h, h.cursor - 1, True)
    assert shape("Cutter") == want, (shape("Cutter"), want)
    assert shape("Target") is not None
    runtime._goto_history(h, h.cursor + 1, True)
    assert bpy.data.objects.get("Cutter") is None


if __name__ == "__main__":
    H.run(test_object_comes_back_after_the_operator_removed_its_mesh)
    H.finish()
