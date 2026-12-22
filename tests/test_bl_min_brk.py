import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Smallest scenes for the suspects of the attack (tests/brk_cases.py), one test each."""
import bpy

import tests.harness as H
from tests import brk
from tests import brk_cases as B
from tests.brk import cube, edit, ob, on, sel

C, O_, move = bpy.context, bpy.ops, B.move


def two_cubes():
    cube("A"); cube("Z", (5, 0, 0))


def case(name, setup, ops):
    def fn():
        brk.Attack(name, reopen=False).run(setup, ops)
    fn.__name__ = "min_" + name
    H.run(fn)


def two_scenes():
    two_cubes(); one = C.scene; one.name = "One"
    bpy.data.scenes.new("Two").collection.objects.link(ob("A"))


def with_cam():
    two_cubes(); O_.object.camera_add(); C.active_object.name = "Cam"; C.scene.camera = ob("Cam")


def loose():
    two_cubes(); me = bpy.data.meshes.new("Loose"); me.from_pydata([(i, 0, 0) for i in range(20)], [], [])
    C.collection.objects.link(bpy.data.objects.new("Loose", me))


def keyed():
    two_cubes(); sel("A"); O_.object.shape_key_add(from_mix=False); O_.object.shape_key_add(from_mix=False)


def shared():
    two_cubes(); ob("Z").data = ob("A").data


def text():
    two_cubes(); O_.object.text_add(); C.active_object.name = "T"


def drive():
    d = ob("A").data.shape_keys.key_blocks[1].driver_add("value").driver; d.expression = "0.5"


def link_lib():
    import tests.brk_cases as b
    b.linked()[0]()


case("unlink_from_other_scene", two_scenes, [move("A"), ("Unlink A from Two", lambda: bpy.data.scenes["Two"].collection.objects.unlink(ob("A"))), move("Z")])
case("delete_used_mesh", two_cubes, [move("A"), ("Delete the mesh of A", lambda: bpy.data.meshes.remove(ob("A").data)), move("Z")])
case("delete_scene_camera", with_cam, [move("A"), ("Delete Cam", on(["Cam"], lambda: O_.object.delete())), move("Z")])
case("text_to_mesh", text, [move("T"), ("Convert", on(["T"], lambda: O_.object.convert(target="MESH"))), move("Z")])
case("nan_location", two_cubes, [move("A"), ("NaN location", lambda: setattr(ob("A"), "location", (float("nan"), 0, 0))), ("Location back", lambda: setattr(ob("A"), "location", (1, 2, 3))), move("Z")])
case("delete_all_points", loose, [move("Loose"), ("Delete every point", lambda: edit("Loose", lambda: O_.mesh.delete(type="VERT"))), move("Z")])
case("key_driver", keyed, [move("A"), ("Driver on a key", drive), move("Z")])
case("key_remove_all", keyed, [move("A"), ("Remove all keys", on(["A"], lambda: O_.object.shape_key_remove(all=True))), move("Z")])
case("single_user_owner", shared, [("Edit A", lambda: edit("A", lambda: O_.mesh.subdivide())), ("Single user A", on(["A"], lambda: O_.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True))), ("Edit A 2", lambda: edit("A", lambda: O_.mesh.subdivide())), move("Z")])
case("linked_collection", link_lib, B.linked()[1][3:6])
case("control_plain", two_cubes, [move("A"), ("Edit A", lambda: edit("A", lambda: O_.mesh.subdivide())), ("Delete A", on(["A"], lambda: O_.object.delete())), move("Z")])
H.finish()
