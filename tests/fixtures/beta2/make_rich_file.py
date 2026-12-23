"""Make rich/scene.blend, which tests/test_bl_beta2_jump.py opens (#569): a file really saved by beta 2, of objects
with what beta 2 didn't record (modifier, material slot, UV map, shape key, weights, a light's settings).

    python make_rich_file.py BUILD OUT.blend [MOVES]        with Blender 4.2's bpy module

BUILD holds the public beta 2 zip unpacked as hindsight/ and tests/ of the tag v1.0.0-beta.2.
"""
import sys

sys.path.insert(0, sys.argv[1])
import bpy

import hindsight
import tests.harness as H          # beta 2's own test helpers
from hindsight.bl import datarec, runtime
from hindsight.core.types import SETTINGS

MOVES = int(sys.argv[3]) if len(sys.argv) > 3 else 4
print("beta 2:", hindsight.__file__, bpy.app.version_string)
H.fresh()
SETTINGS.save_mode = "EMBED"
assert datarec.scope_everything
datarec.scope_everything = lambda: True     # "Record: Everything", without the installed add-on's preferences
rich = H.make_mesh(60, name="Rich")
rich.modifiers.new("Bevel", "BEVEL").width = 0.25
rich.data.materials.append(bpy.data.materials.new("Paint"))
if not rich.data.uv_layers:
    rich.data.uv_layers.new(name="UV")
rich.shape_key_add(name="Basis")
rich.shape_key_add(name="Key").value = 0.5
rich.vertex_groups.new(name="Group").add([0, 1, 2], 0.5, "REPLACE")
lamp = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
bpy.context.scene.collection.objects.link(lamp)
for ob in (rich, lamp):
    datarec.set_tracked(ob, True)
datarec.finish_operation("baseline")
for ob, n in ((rich, MOVES), (lamp, 3)):
    for _ in range(n):
        ob.location.x += 1.0
        bpy.context.view_layer.update()
        datarec.finish_operation("Move")
    assert len(runtime.history_of(ob).entries) == n, (ob.name, len(runtime.history_of(ob).entries))
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[2], compress=True)
print("GENERATED")
