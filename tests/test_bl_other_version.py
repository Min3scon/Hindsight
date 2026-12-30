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


# What the slider may not take for Blender's own (in 4.2 the file is of the same version, elsewhere of another)
def test_a_change_just_before_a_slider_move_is_recorded():
    """No timer between, but Blender knows of the change: its main loop updates before a person can reach the slider.
    A limit: a script that changes something and moves the slider with no update between loses that change."""
    def bevel():
        return bpy.data.objects["O"].modifiers.get("Bevel")
    things = {"colour": (lambda: bpy.data.materials["Paint"].diffuse_color[1], lambda v: setattr(bpy.data.materials["Paint"], "diffuse_color", (0.0, v, 0.0, 1.0))),
              "place": (lambda: bpy.data.objects["O"].location.z, lambda v: setattr(bpy.data.objects["O"].location, "z", v)),
              "light": (lambda: bpy.data.lights["Its light"].energy, lambda v: setattr(bpy.data.lights["Its light"], "energy", v)),
              "modifier": (lambda: bevel() and bevel().width, lambda v: setattr(bevel(), "width", v))}
    for name, (get, put) in things.items():
        for middle in (False, True):
            open_file(copied())
            end = runtime.scrub_info(bpy.context)["len"]
            if middle:
                runtime.goto(bpy.context, 6)
                tick()
            held = steps()
            put(0.875)
            bpy.context.view_layer.update()
            runtime.goto(bpy.context, end if middle else 0)
            tick()
            assert set(held) < set(steps()), (name, middle, "no step was made, or one was cut")
            seen = []
            for q in range(runtime.scrub_info(bpy.context)["len"] + 1):
                runtime.goto(bpy.context, q)
                tick()
                seen.append(get())
            assert any(v is not None and abs(v - 0.875) < 1e-5 for v in seen), (name, middle, "the change is lost", seen)
            walk()


def made(n=1):
    """What was changed is a step now (it waits till it settles, or till the slider is moved)"""
    held = len(steps())
    datarec.finish_operation("Step")
    tick()
    assert len(steps()) >= held + n, "no step was made"


def driven(idb, path, text, source=None):
    f = idb.driver_add(path)
    if source:
        v = f.driver.variables.new()
        v.name, v.type = "far", "TRANSFORMS"
        v.targets[0].id, v.targets[0].transform_type = source, "LOC_X"
    f.driver.expression = text
    bpy.context.view_layer.update()
    made()


def rough():
    return next(n for n in bpy.data.materials["Paint"].node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Roughness"]


def test_a_driver_that_writes_makes_no_step_and_stays():
    open_file(copied())
    driven(rough(), "default_value", "0.4")
    driven(bpy.data.lights["Its light"], "energy", "20 + 2")
    driven(bpy.data.materials["Flat"], "roughness", "0.3")       # (Blender 5 gives this one its nodes)
    walk()
    assert abs(bpy.data.materials["Flat"].roughness - 0.3) < 1e-5, bpy.data.materials["Flat"].roughness
    assert abs(rough().default_value - 0.4) < 1e-5 and bpy.data.lights["Its light"].energy == 22.0, (rough().default_value, shown())


def test_a_driver_whose_source_comes_back_plays_again():
    open_file(copied())
    bpy.data.objects["Sun"].location.x = 5.0
    bpy.context.view_layer.update()
    made()
    driven(rough(), "default_value", "far * 0.125", bpy.data.objects["Sun"])
    driven(bpy.data.lights["Its light"], "energy", "far * 2", bpy.data.objects["Sun"])
    driven(bpy.data.materials["Flat"], "roughness", "far * 0.1", bpy.data.objects["Sun"])
    there = runtime.scrub_info(bpy.context)["len"]
    bpy.data.objects.remove(bpy.data.objects["Sun"])
    bpy.context.view_layer.update()
    made()
    for _ in range(2):
        walk()
        runtime.goto(bpy.context, there)
        tick()
        assert abs(bpy.data.materials["Flat"].roughness - 0.5) < 1e-5, bpy.data.materials["Flat"].roughness
        assert abs(rough().default_value - 0.625) < 1e-5 and bpy.data.lights["Its light"].energy == 10.0, (rough().default_value, shown())


if __name__ == "__main__":
    for t in (test_a_file_as_it_was_saved_gets_no_step, test_a_change_without_hindsight_is_a_step,
              test_a_change_just_before_a_slider_move_is_recorded, test_a_driver_that_writes_makes_no_step_and_stays,
              test_a_driver_whose_source_comes_back_plays_again):
        H.run(t)
    H.finish()
