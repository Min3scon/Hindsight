"""Make one_scene.blend and two_scenes.blend for tests/test_bl_beta2_scenes.py: recorded and saved by the real
1.0.0-beta.2 code with Record everything on, in Blender 4.2, the history inside the file.

    PYTHONPATH=<a checkout of the tag v1.0.0-beta.2> python make_beta2_scenes.py OUT_FOLDER     (a Python with bpy 4.2)

Steps: O is moved twice, the scene loses "Del" and gets "New". Beta 2 records no scene's name, no exposure and no
custom property. The second scene, "Two", holds "T", which no other scene does.
"""
import os
import sys

import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, runtime
from hindsight.core.types import SETTINGS


def bpy_name(h):
    x = idmap.find(h.members[0])
    return x.name if x else "gone"


for name in ("one_scene", "two_scenes"):
    H.fresh()
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    SETTINGS.save_mode = "EMBED"
    datarec.FORCE_SCOPE[0] = "EVERYTHING"
    o = H.make_mesh(8, name="O")
    H.make_mesh(8, name="Del")
    o["note"] = 5
    sc = bpy.context.scene
    sc.view_settings.exposure = 0.25
    sc.render.resolution_x = 777
    if name == "two_scenes":
        two = bpy.data.scenes.new("Two")
        two.view_settings.exposure = 0.5
        two.collection.objects.link(bpy.data.objects.new("T", bpy.data.meshes.new("T")))
    bpy.context.view_layer.update()
    for x in (*bpy.data.objects, *bpy.data.scenes):
        datarec.set_tracked(x, True)
    datarec.finish_operation("set up")

    def step(f):
        f()
        bpy.context.view_layer.update()
        datarec.finish_operation("step")
    step(lambda: setattr(o, "location", (4, 0, 0)))
    step(lambda: bpy.data.objects.remove(bpy.data.objects["Del"]))
    step(lambda: H.make_mesh(8, name="New"))
    step(lambda: setattr(o, "location", (5, 0, 0)))
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(sys.argv[1], name + ".blend"), compress=True)
    print("RESULT", name, [(bpy_name(h), [e.meta.get("label") for e in h.entries], h.cursor) for h in runtime.reg().histories.values()])
sys.stdout.flush()
os._exit(0)
