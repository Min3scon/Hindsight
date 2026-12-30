import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A file saved by Blender 4.2 with Hindsight (fixtures/other_version), opened here. A newer Blender changes settings by
itself: no step at the opening and none from the slider. What a person changed without Hindsight is recorded."""
import shutil
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import datarec, persistence, prefs, runtime

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "other_version", "saved_by_42.blend")


def tick():
    for _ in range(2):
        bpy.context.view_layer.update()
        runtime._tick_once()
        datarec.tick()


def open_file(blend):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.open_mainfile(filepath=blend)
    bpy.context.scene.hindsight.use_global = True
    tick()


def copied():
    """A copy of the file, with the private record the save of this very file leaves on this computer"""
    blend = os.path.join(tempfile.mkdtemp(prefix="hindsight_other_"), "scene.blend")
    shutil.copyfile(FIX, blend)
    open_file(blend)
    j = persistence._J["journal"]
    j.truncate(0)
    persistence._J["ours"] = True
    persistence._mark_saved(j, blend, runtime.reg().save_id)
    return blend


def steps():
    return sorted((h.uid, e.seq, str(e.meta.get("label"))) for h in runtime.reg().all() for e in h.entries)


def outside():
    return [s for s in steps() if s[2] == runtime.OUTSIDE_LABEL]


def walk():
    held, n = steps(), runtime.scrub_info(bpy.context)["len"]
    for q in [*range(n, -1, -1), *range(n + 1)] * 2:
        runtime.goto(bpy.context, q)
        tick()
        assert steps() == held, f"at {q}: the slider made or cut a step"
    return n


def shown():
    D = bpy.data
    return (round(D.materials["Paint"].diffuse_color[1], 3), D.lights["Its light"].energy, D.objects["O"].location.z)


def test_a_file_as_it_was_saved_gets_no_step():
    blend = copied()
    for _ in range(2):      # (closed without saving and opened again, too)
        open_file(blend)
        assert len(steps()) >= 14 and not outside(), outside()
        assert walk() >= 14


def test_a_change_without_hindsight_is_a_step():
    for saved_here in (False, True):
        blend = copied()
        if saved_here:
            open_file(blend)
            bpy.ops.wm.save_mainfile(filepath=blend)
        H.fresh(register=False)
        bpy.ops.wm.open_mainfile(filepath=blend)
        D = bpy.data
        D.materials["Paint"].diffuse_color, D.lights["Its light"].energy, D.objects["O"].location.z = (0.0, 0.9, 0.0, 1.0), 77.0, 5.0
        bpy.ops.wm.save_mainfile(filepath=blend)
        open_file(blend)
        made = len(outside())
        assert made == 2 if saved_here else made >= 2, (saved_here, outside())      # the object with its material, the light
        n = walk()
        assert shown() == (0.9, 77.0, 5.0), shown()
        runtime.goto(bpy.context, n - made)
        tick()
        assert shown() == (0.0, 50.0, 0.0), shown()


if __name__ == "__main__":
    for t in (test_a_file_as_it_was_saved_gets_no_step, test_a_change_without_hindsight_is_a_step):
        H.run(t)
    H.finish()
