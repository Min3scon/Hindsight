import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#538: a file recorded in Blender 4.2 and opened in this one, which has other settings. No slider cuts a step or makes
one, through save and open, and a new change is one step. The files are really 4.2's
(tests/fixtures/older-blender/make_older_blender.py)."""
import shutil
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "older-blender")
TMP = tempfile.mkdtemp(prefix="hindsight_older_blender_")


def steps():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def look():
    datarec.tick(flush=True)
    for x in (*bpy.data.objects, *bpy.data.scenes, *bpy.data.materials):
        x.update_tag()
    bpy.context.view_layer.update()
    datarec.tick(flush=True)


def values():
    o, sc = bpy.data.objects["O"], bpy.data.scenes[0]
    la, red = bpy.data.lights.get("Lamp"), bpy.data.materials.get("Red")
    return (tuple(o.location), [(m.name, getattr(m, "width", None), getattr(m, "levels", None)) for m in o.modifiers],
            [m and m.name for m in o.data.materials], sc.render.resolution_x, sc.view_settings.exposure, sc.render.engine,
            sc.view_layers[0].use_pass_z, "Lamp" in sc.objects and (la.energy, tuple(la.color)),
            red and red.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value,
            [round(v.co.z, 5) for v in o.data.vertices],
            "Arm" in sc.objects and (tuple(sc.objects["Arm"].location), len(sc.objects["Arm"].pose.bones)))


def goto(tl, end):
    if tl == "global":
        runtime.global_goto(bpy.context, len(runtime._groups(runtime._visible_uids())) if end else 0)
    else:
        for h in list(runtime.reg().histories.values()):
            if h.entries:
                runtime._goto_history(h, len(h.entries) if end else 0, True)
                look()
    look()


def change(f):
    was = steps()
    f()
    look()
    datarec.finish_operation("mine")
    now = steps()
    assert all(now[u][:len(v)] == v for u, v in was.items()), ("a new change cut steps", was, now)
    assert sum(map(len, now.values())) == sum(map(len, was.values())) + 1, ("the change isn't one step", was, now)


def run(name):
    for tl in ("own", "global"):
        blend = os.path.join(TMP, f"{name}_{tl}.blend")
        shutil.copy(os.path.join(FIX, f"{name}_{tl}.blend"), blend)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        for r in range(2):
            bpy.ops.wm.open_mainfile(filepath=blend)
            look()
            want, end = steps(), values()
            goto(tl, False)
            assert steps() == want, (name, tl, r, "slider to 0", want, steps())
            zero = values()
            assert zero != end, (name, tl, r, "nothing went back")
            bpy.ops.wm.save_as_mainfile(filepath=blend)
            assert steps() == want, (name, tl, r, "save", want, steps())
            bpy.ops.wm.open_mainfile(filepath=blend)
            look()
            assert steps() == want, (name, tl, r, "open", want, steps())
            assert values() == zero, (name, tl, r, "0 after save and open", zero, values())
            goto(tl, True)
            assert steps() == want, (name, tl, r, "slider to the end", want, steps())
            # the last value is the armature: that it comes back after 0, save and open is kinds-saved's
            assert values()[:-1] == end[:-1], (name, tl, r, "the end", end, values())
            change(lambda: setattr(bpy.data.objects["O"], "location", (9, 9, r)))
            if name == "light" and hasattr(bpy.types.Light, "exposure"):    # a setting 4.2 doesn't have
                goto(tl, False)
                goto(tl, True)
                change(lambda: setattr(bpy.data.lights["Lamp"], "exposure", 1.0 + r))
            bpy.ops.wm.save_as_mainfile(filepath=blend)


def test_moves():
    run("moves")


def test_materials():
    run("materials")


def test_modifiers():
    run("modifiers")


def test_light():
    run("light")


def test_scene():
    run("scene")


def test_sculpt():
    run("sculpt")


def test_armature():
    run("armature")


if __name__ == "__main__":
    try:
        for t in (test_moves, test_materials, test_modifiers, test_light, test_scene, test_sculpt, test_armature):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
