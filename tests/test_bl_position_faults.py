"""#500: a step lost after a Ctrl+Z over a step back (a material, a scene and other kinds),
a Multires that can't be subdivided, a drag without its last move."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import faulthandler
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl

C = bpy.context


def start():
    H.fresh()
    datarec.push_undo = lambda message="Hindsight jump": bool(bpy.ops.ed.undo_push(message=message))
    datarec.PUSH_IN_BACKGROUND[0] = True
    for i, name in enumerate(("Ball", "Cube")):
        H.make_mesh(60, name, (3 * i, 0, 0))
    datarec.set_file_tracked(True)
    done("Add")


def done(msg):
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=msg)
    datarec.finish_operation(msg)
    runtime._tick_once()


def active():
    return C.view_layer.objects.active


def history():
    return runtime.history_of(active())


def names():
    return [str(e.meta.get("label") or e.kind) for e in history().entries]


def step(*ways):
    for way in ways:
        getattr(bpy.ops.hindsight, "step_" + way)()
        runtime._tick_once()


def lift(z):
    active().data.vertices[0].co.z = z
    active().data.update()
    done("Mesh")


def test_a_mesh_change_after_an_undone_step_back_over_a_material_stays():
    start()
    active().data.materials.append(bpy.data.materials.new("Paint"))
    done("Material")
    step("back")
    bpy.ops.ed.undo()
    runtime._tick_once()
    assert len(active().data.materials) == 1 and history().cursor == 1, history().cursor      # the step back is undone
    lift(9.0)
    was = names()
    assert was[-1] == "Mesh" and len(was) == 2, was
    for _ in range(2):
        step("back", "back", "forward", "forward")
        assert names() == was, (was, names())
        assert history().cursor == 2 and active().data.vertices[0].co.z == 9.0 and len(active().data.materials) == 1, \
            (history().cursor, active().data.vertices[0].co.z, len(active().data.materials))


def test_a_multires_on_a_mesh_without_faces_ends():
    start()
    m = active().modifiers.new("Multires", "MULTIRES")
    for _ in range(2):
        bpy.ops.object.multires_subdivide(modifier=m.name, mode="CATMULL_CLARK")
    done("Multires")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.delete(type="ONLY_FACE")
    bpy.ops.object.mode_set(mode="OBJECT")
    done("Delete")
    was = names()
    faulthandler.dump_traceback_later(60, exit=True)         # an endless loop fails here, not at the runner's hour
    runtime.goto(C, 0)
    runtime.goto(C, len(was))
    faulthandler.cancel_dump_traceback_later()
    assert names() == was and history().cursor == len(was) and not active().data.polygons, (was, names())


def left_drag(leave):
    start()
    for x in (1.0, 2.0):
        active().location.x = x
        done("Move")
    lift(9.0)
    runtime.begin_drag()
    for p in (0, 3, 2):
        runtime.goto(C, p, final=False)
    leave()
    n = history().cursor
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.ed.undo_push(message="Edit Mode")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.transform.translate(value=(0, 0, 5))
    bpy.ops.ed.undo_push(message="Edit")
    step("back")
    if active().mode == "EDIT":
        bpy.ops.object.mode_set(mode="OBJECT")
    assert len(history().entries) == n + 1, (n, names())
    step("forward", "forward")           # the edit became a step first, so the step back went two
    assert abs(active().data.vertices[0].co.z) >= 4.0, active().data.vertices[0].co.z


def test_an_edit_after_a_drag_without_its_last_move_is_a_step():
    left_drag(lambda: None)


def test_opening_a_file_ends_a_drag():
    p = os.path.join(tempfile.mkdtemp(), "d.blend")

    def reopen():
        bpy.ops.wm.save_as_mainfile(filepath=p)
        bpy.ops.wm.open_mainfile(filepath=p)
        assert runtime._DRAGGED is None
    left_drag(reopen)


def everywhere():
    return {e.seq: str(e.meta.get("label") or e.kind) for h in runtime._REG.histories.values() for e in h.entries}


def a_step_back_undone(there, *changes):
    """Each change is a step; Step Back over all of them, Ctrl+Z over the last of those, another change, back twice,
    forward twice: every step is in the list and there() is true again."""
    start()
    C.scene.hindsight.use_global = True
    try:
        for i, change in enumerate(changes):
            was = everywhere()
            change()
            done(f"Change {i}")
            assert len(everywhere()) > len(was), f"change {i} was not recorded"
        for _ in changes:
            step("back")
        bpy.ops.ed.undo()
        runtime._tick_once()
        lift(9.0)
        was = everywhere()
        for _ in range(2):
            step("back", "back", "forward", "forward")
            assert everywhere() == was, (was, everywhere())
        runtime.global_goto(C, 0)
        runtime.global_goto(C, globaltl.global_length(runtime.reg(), runtime._visible_uids()))
        assert everywhere() == was, (was, everywhere())
        assert there() and active().data.vertices[0].co.z == 9.0, (there(), active().data.vertices[0].co.z)
    finally:
        C.scene.hindsight.use_global = False


def test_a_collection_after_an_undone_step_back():
    def make():
        c = bpy.data.collections.new("Box")
        C.scene.collection.children.link(c)
        c.objects.link(active())
    a_step_back_undone(lambda: active().name in bpy.data.collections["Box"].objects, make)


def test_a_collection_made_again_after_an_undone_step_back():
    def make():
        C.scene.collection.children.link(bpy.data.collections.new("Box"))

    def delete():
        bpy.data.collections.remove(bpy.data.collections["Box"])
    a_step_back_undone(lambda: "Box" not in bpy.data.collections or not bpy.data.collections["Box"].users, make, delete)


def test_a_scene_after_an_undone_step_back():
    a_step_back_undone(lambda: "Second" in bpy.data.scenes, lambda: bpy.data.scenes.new("Second"))


def test_a_changed_scene_after_an_undone_step_back():
    a_step_back_undone(lambda: bpy.data.scenes["Second"].frame_end == 77, lambda: bpy.data.scenes.new("Second"),
                       lambda: setattr(bpy.data.scenes["Second"], "frame_end", 77))


def test_a_world_after_an_undone_step_back():
    a_step_back_undone(lambda: C.scene.world is not None and C.scene.world.name == "Sky",
                       lambda: setattr(C.scene, "world", bpy.data.worlds.new("Sky")))


def test_keyframes_after_an_undone_step_back():
    a_step_back_undone(lambda: active().animation_data is not None and active().animation_data.action is not None,
                       lambda: active().keyframe_insert("location", frame=1))


def test_a_deleted_object_after_an_undone_step_back():
    a_step_back_undone(lambda: "Ball" not in C.scene.objects, lambda: bpy.data.objects.remove(bpy.data.objects["Ball"]))


def test_a_new_object_after_an_undone_step_back():
    def add():
        ob = active()
        H.make_mesh(60, "Third", (9, 0, 0))
        C.view_layer.objects.active = ob
    a_step_back_undone(lambda: "Third" in C.scene.objects and len(C.scene.objects["Third"].data.vertices) > 9, add)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    H.finish()
