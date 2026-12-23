"""Makes the files tests/test_bl_old_records.py opens: recorded by an older build's own code, with every setting it did
not record yet at a value of its own. CODE: a folder with that build (git archive), its engine on PYTHONPATH.

blender -b --factory-startup --python make_old_record_files.py -- CODE OUT.blend     (or python, with the bpy module)
"""
import os
import sys

CODE, BLEND = (os.path.abspath(p) for p in sys.argv[sys.argv.index("--") + 1:])
sys.path.insert(0, CODE)
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

H.fresh()
C, D = bpy.context, bpy.data
o = H.make_mesh(50, name="O")
o.use_mesh_mirror_x = o.data.use_mirror_y = True
o.data.name = "Its mesh"
o.display.show_shadows = False
o.modifiers.new("Bevel", "BEVEL").use_pin_to_last = True
o.data.materials.append(D.materials.new("Paint"))
D.materials["Paint"].use_nodes = True
lamp = D.objects.new("Lamp", D.lights.new("Its light", "POINT"))
C.scene.collection.objects.link(lamp)
w = C.scene.world = D.worlds.new("Sky")
w.mist_settings.start, w.light_settings.distance = 7.0, 3.0
C.scene.render.bake.margin = 5
C.view_layer.update()
if hasattr(datarec, "FORCE_SCOPE"):
    datarec.FORCE_SCOPE[0] = "EVERYTHING"       # beta 2
    from hindsight.core.types import SETTINGS
    SETTINGS.save_mode = "EMBED"                # its default is a folder beside the file
else:
    prefs.FORCE["record_scope"] = "EVERYTHING"
for x in (o, lamp, C.scene):
    datarec.set_tracked(x, True)
datarec.finish_operation("baseline")


def step(label, change):
    change()
    C.view_layer.update()
    datarec.finish_operation(label)


step("Move", lambda: setattr(o.location, "x", 1.0))
step("Bevel width", lambda: setattr(o.modifiers["Bevel"], "width", 0.3))
step("Add Modifier", lambda: o.modifiers.new("Solidify", "SOLIDIFY"))
step("Power", lambda: setattr(lamp.data, "energy", 50.0))
step("Remesh size", lambda: setattr(o.data, "remesh_voxel_size", 0.05))
step("Sky", lambda: setattr(w, "color", (0.5, 0.1, 0.1)))
step("Color", lambda: setattr(D.materials["Paint"], "diffuse_color", (1, 0, 0, 1)))
step("Size", lambda: setattr(C.scene.render, "resolution_x", 640))
print("STEPS", {h.uid[:6]: [getattr(e, "label", None) or e.meta.get("label") for e in h.entries]
                for h in runtime.reg().histories.values()})
bpy.ops.wm.save_as_mainfile(filepath=BLEND, compress=True)
print("SAVED", BLEND, os.path.getsize(BLEND))
