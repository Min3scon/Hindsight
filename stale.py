"""No Hindsight: a script keeps a scene's settings group over a file load and writes to it. Args: read|write"""
import os, sys, tempfile, bpy
class PG(bpy.types.PropertyGroup):
    on: bpy.props.BoolProperty()
    n: bpy.props.IntProperty()
bpy.utils.register_class(PG)
bpy.types.Scene.plain = bpy.props.PointerProperty(type=PG)
p = os.path.join(tempfile.mkdtemp(), "a.blend")
held = bpy.context.scene.plain
held.on = True
bpy.ops.wm.save_as_mainfile(filepath=p)
bpy.ops.wm.open_mainfile(filepath=p)
print("STALE", bpy.app.version_string, "loaded", flush=True)
try:
    for i in range(2000):
        held.n = i
        held.on = False
    print("STALE survived, scene says", bpy.context.scene.plain.on, bpy.context.scene.plain.n, flush=True)
except ReferenceError as e:
    print("STALE clean ReferenceError", e, flush=True)
