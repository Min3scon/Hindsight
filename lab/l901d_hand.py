"""By hand: the places, kind by kind; and what Blender reports for an ocean's path."""
import tests.harness as H
import bpy
import tests.test_bl_other_slashes as T
for kind, (make, get, name, near, value) in T.KINDS.items():
    T.fresh(); make(); setattr(get(), name, "/x/y"); T.tick(); bpy.context.scene.frame_end = 77; T.tick()
    setattr(get(), name, "/x\\y")
    if kind != "render": bpy.data.objects["Cube"].update_tag()
    T.tick(); s = T.steps(); there = []
    for at in range(5):
        T.slider(at); there.append(ascii(getattr(get(), name)) if kind == "render" or "Cube" in bpy.data.objects else "-")
    print("RESULT", kind, [x[1:] for x in s], there, T.steps() == s, flush=True)
seen = []
bpy.app.handlers.depsgraph_update_post.append(lambda s, d: seen.extend(u.id.name for u in d.updates))
for what, v in (("filepath", "/x\\y"), ("filepath", "/x/z"), ("random_seed", 9), ("foam_layer_name", "foam")):
    T.fresh(); T.modifier("OCEAN"); T.held().filepath = "/x/y"; T.tick(); was = T.steps(); seen.clear()
    setattr(T.held(), what, v); bpy.context.view_layer.update(); told = sorted(set(seen)); T.tick(); a = len(set(T.steps()) - set(was))
    T.held().depth = 33; T.tick(); b = len(set(T.steps()) - set(was)); T.slider(0); T.slider(T.END)
    print("RESULT ocean", what, ascii(v), "Blender reports", told, "steps", a, "after the next change", b, "slider back and to the end:", ascii(getattr(T.held(), what)), flush=True)
import os, tempfile
for own in (True, False):       # a new scene saved over a file that has steps
    f = os.path.join(tempfile.mkdtemp(), "x.blend"); n = []
    for r in range(3):
        H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"; g = f.replace("x.b", f"x{r}.b") if own else f
        for _ in range(2): bpy.ops.wm.save_as_mainfile(filepath=g); bpy.ops.wm.open_mainfile(filepath=g); T.tick(); n.append(len(T.steps())); bpy.context.scene.frame_end = 77 + r; T.tick(); bpy.ops.wm.save_as_mainfile(filepath=g)
    print("RESULT saved over", "own file" if own else "the same file", n, sorted(os.listdir(os.path.dirname(f))), flush=True)
H.finish()
