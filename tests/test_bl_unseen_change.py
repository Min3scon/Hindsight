"""A custom property that a script sets without telling Blender (no update_tag) is a step at the latest when the file is
saved. Else the save took it as known: changed again without Hindsight, the slider at 1 cut that step and lost the property."""
import os
import tempfile

import tests.harness as H
import bpy
from hindsight.bl import datarec, prefs, runtime

END = 10 ** 6
HOLDERS = {"object": lambda: bpy.data.objects["Cube"], "mesh": lambda: bpy.data.objects["Cube"].data,
           "bone": lambda: bpy.data.objects["Armature"].pose.bones[0], "scene": lambda: bpy.context.scene}


def tick():
    for _ in range(2):
        bpy.context.view_layer.update()
        runtime._tick_once()
        datarec.tick(flush=True)


def steps():
    """Which steps there are, not how many."""
    return {(h.uid, str(e.meta.get("seq")), str(e.meta.get("label"))) for h in runtime.reg().histories.values() for e in h.entries}


def start():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.context.scene.hindsight.use_global = True
    f = os.path.join(tempfile.mkdtemp(), "unseen.blend")
    bpy.ops.wm.save_as_mainfile(filepath=f)
    bpy.ops.wm.open_mainfile(filepath=f)
    tick()
    bpy.ops.mesh.primitive_cube_add()
    tick()
    bpy.ops.object.armature_add()
    tick()
    return f


def test_a_silent_change_is_a_step_when_saved():
    for name, get in HOLDERS.items():
        f = start()
        get()["note"] = "a"
        tick()

        @bpy.app.handlers.persistent
        def without_hindsight(*_a):
            get()["note"] = "b"
        bpy.ops.wm.save_as_mainfile(filepath=f)
        bpy.app.handlers.load_post.insert(0, without_hindsight)
        bpy.ops.wm.open_mainfile(filepath=f)
        bpy.app.handlers.load_post.remove(without_hindsight)
        tick()
        was = steps()
        for at in (0, 1, END):
            runtime.global_goto(bpy.context, at)
            tick()
            assert steps() == was, (name, at, was ^ steps())
        assert get()["note"] == "b", name


def test_a_save_with_steps_ahead_cuts_none():
    f = start()
    bpy.data.objects["Cube"]["note"] = "a"
    bpy.data.objects["Cube"].update_tag()
    tick()
    was = steps()
    runtime.global_goto(bpy.context, 2)
    tick()
    bpy.data.objects["Cube"]["other"] = 1
    bpy.ops.wm.save_as_mainfile(filepath=f)
    assert steps() == was, was ^ steps()


if __name__ == "__main__":
    H.run(test_a_silent_change_is_a_step_when_saved)
    H.run(test_a_save_with_steps_ahead_cuts_none)
    H.finish()
