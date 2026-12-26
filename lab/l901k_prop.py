"""A custom property changed without Hindsight, then the slider: which step is made, and of what (each tree)."""
import tests.harness as H
import bpy, hindsight
import tests.test_bl_other_slashes as T
from hindsight.bl import runtime
print("RESULT", bpy.app.version_string, hindsight.__file__)
def every(): return {(h.uid, str(e.meta.get("seq")), str(e.meta.get("label"))): (h, i) for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}
for SEEN, outside in ((False, True), (True, True), (False, False)):
    for way in ((0, 1, T.END),):
        T.fresh(); bpy.ops.mesh.primitive_cube_add(); T.tick(); cube = lambda: bpy.data.objects["Cube"]
        cube()["note"] = "a"; SEEN and cube().update_tag(); T.tick(); bpy.context.scene.frame_end = 77; T.tick()
        if outside: T.reopen(lambda: cube().__setitem__("note", "b"))
        else: cube()["note"] = "b"; cube().update_tag(); T.tick()
        for h in runtime.reg().histories.values():
            for i, e in enumerate(h.entries):
                for r in getattr(h.step(i), "records", ()):
                    if "idprops" in r.changes: print("RESULT   holds", h.members, i, e.meta.get("label"), ascii(r.changes["idprops"])[:90])
        was, out = every(), []
        for to in way:
            T.slider(to); now = every(); o = bpy.data.objects.get("Cube")
            made = [(k[2], [(r.adapter, ascii(r.changes)[:160]) for r in getattr(h.step(i), "records", ())]) for k, (h, i) in now.items() if k not in was]
            out.append((to, "cut", [k[2] for k in was if k not in now], "made", made, o and o.get("note"))); was = now
        print("RESULT prop", "first value told" if SEEN else "first value silent", "outside" if outside else "by hand", out, flush=True)
H.finish()
