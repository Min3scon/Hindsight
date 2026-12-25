"""Make the files of tests/test_bl_older_blender.py: recorded and saved with Record everything on in an older Blender,
the history inside the file.

    PYTHONPATH=<this checkout> python make_older_blender.py OUT_FOLDER [NAME ...]     (a Python with bpy 4.2)
"""
import os
import sys

import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
from hindsight.core.types import SETTINGS


def step(f):
    f()
    for x in (*bpy.data.objects, *bpy.data.scenes, *bpy.data.materials):
        x.update_tag()
    bpy.context.view_layer.update()
    datarec.finish_operation("step")


def moves(o, sc):
    for i in range(1, 5):
        step(lambda: setattr(o, "location", (i, 0, 0)))


def materials(o, sc):
    def new(name):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        o.data.materials.append(m)
    step(lambda: new("Red"))
    bsdf = bpy.data.materials["Red"].node_tree.nodes["Principled BSDF"]
    step(lambda: setattr(bsdf.inputs["Base Color"], "default_value", (1, 0, 0, 1)))
    step(lambda: setattr(bsdf.inputs["Roughness"], "default_value", 0.2))
    step(lambda: new("Blue"))


def modifiers(o, sc):
    step(lambda: o.modifiers.new("Bevel", "BEVEL"))
    step(lambda: setattr(o.modifiers["Bevel"], "width", 0.3))
    step(lambda: o.modifiers.new("Subdivision", "SUBSURF"))
    step(lambda: setattr(o.modifiers["Subdivision"], "levels", 2))


def light(o, sc):
    la = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
    step(lambda: sc.collection.objects.link(la))
    step(lambda: setattr(la.data, "energy", 50))
    step(lambda: setattr(la.data, "color", (1, 0.5, 0)))
    step(lambda: setattr(la, "location", (0, 0, 3)))


def scene(o, sc):
    step(lambda: setattr(sc.render, "resolution_x", 777))
    step(lambda: setattr(sc.view_settings, "exposure", 0.5))
    step(lambda: setattr(sc.view_layers[0], "use_pass_z", True))
    step(lambda: setattr(sc.render, "engine", "BLENDER_WORKBENCH"))


def sculpt(o, sc):
    H.enter(o, "SCULPT")
    for i in range(1, 4):
        H.fake_stroke(o, i)
        H.commit(o)
    H.enter(o, "OBJECT")
    step(lambda: setattr(o, "location", (1, 0, 0)))


def armature(o, sc):
    def new():
        arm = bpy.data.objects.new("Arm", bpy.data.armatures.new("Arm"))
        sc.collection.objects.link(arm)
        H.enter(arm, "EDIT")
        arm.data.edit_bones.new("Bone").tail = (0, 0, 1)
        H.enter(arm, "OBJECT")
    step(new)
    step(lambda: setattr(bpy.data.objects["Arm"], "location", (1, 0, 0)))


ALL = {f.__name__: f for f in (moves, materials, modifiers, light, scene, sculpt, armature)}
if __name__ == "__main__":
    for name in sys.argv[2:] or ALL:
        for tl in ("own", "global"):
            H.fresh()
            SETTINGS.save_mode = "EMBED"
            prefs.FORCE["record_scope"] = "EVERYTHING"
            for x in list(bpy.data.objects):
                bpy.data.objects.remove(x)
            ob = H.make_mesh(8, name="O")
            bpy.context.view_layer.update()
            for x in (*bpy.data.objects, *bpy.data.scenes):
                datarec.set_tracked(x, True)
            datarec.finish_operation("set up")
            bpy.context.scene.hindsight.use_global = tl == "global"
            ALL[name](ob, bpy.context.scene)
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(sys.argv[1], f"{name}_{tl}.blend"), compress=True)
            print("RESULT", name, tl, [len(h.entries) for h in runtime.reg().histories.values()], os.path.getsize(os.path.join(sys.argv[1], f"{name}_{tl}.blend")))
    sys.stdout.flush()
    os._exit(0)
