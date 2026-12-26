"""A linked object whose paths have the other system's slashes, and a library whose own path has: which steps an opening and the slider make."""
import os
import tests.harness as H
import bpy, hindsight
import tests.test_bl_other_slashes as T
print("RESULT", bpy.app.version_string, hindsight.__file__)
for local in (False, True):
    T.fresh(); D = os.path.dirname(T.F); lib = os.path.join(D, "lib.blend")
    T.modifier("MESH_CACHE"); o = bpy.context.object; o.name = "Linked"
    o.modifiers["m"].filepath = T.PATHS[0]; bpy.data.libraries.write(lib, {o})
    T.fresh(); bpy.ops.wm.save_as_mainfile(filepath=os.path.join(D, "main.blend")); T.F = os.path.join(D, "main.blend")
    with bpy.data.libraries.load(lib, link=True) as (a, b): b.objects = ["Linked"]
    bpy.context.scene.collection.objects.link(b.objects[0]); T.tick()
    if local: bpy.data.libraries[0].filepath = "//" + ".." + T.OTHER + os.path.basename(D) + T.OTHER + "lib.blend"; T.tick()
    bpy.ops.mesh.primitive_cube_add(); T.tick()
    for i in range(6):
        bpy.context.object.location.x += 1; T.tick(); bpy.context.scene.frame_end += 1; T.tick()
    was, bad = T.steps(), []
    for at in (1, 5, T.END):
        T.slider(at); T.reopen()
        if T.steps() != was: bad.append(("opened", at, len(set(T.steps()) - set(was)), len(set(was) - set(T.steps())))); was = T.steps()
    for at in (0, T.END, 1, 6, T.END):
        T.slider(at)
        if T.steps() != was: bad.append(("slider", at)); was = T.steps()
    l = bpy.data.objects.get("Linked")
    print("RESULT lib", "own path turned" if local else "object", len(was), "steps", ascii(bpy.data.libraries[0].filepath), l and ascii(l.modifiers["m"].filepath), bad or "ok", flush=True)
H.finish()
