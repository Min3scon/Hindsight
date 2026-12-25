"""The harness makes a new object in every mode. Blender 5.2 and later add a primitive to the sculpted mesh in Sculpt Mode,
and end with an access violation when nothing is on Blender's undo yet (only in the background, also without Hindsight)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H


def test_a_mesh_made_in_sculpt_mode_is_an_object_of_its_own():
    H.fresh()
    a = H.make_mesh(300, name="A")
    n = len(a.data.vertices)
    H.enter(a, "SCULPT")
    b = H.make_mesh(300, name="B")
    assert b is not a and bpy.data.objects["A"] == a and len(a.data.vertices) == n, (b.name, len(a.data.vertices), n)


if __name__ == "__main__":
    H.run(test_a_mesh_made_in_sculpt_mode_is_an_object_of_its_own)
    H.finish()
