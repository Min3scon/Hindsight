"""min_b.py TREE: two objects, nothing recorded for the file. Stroke on A, Link Object Data (A gets Z's mesh), slider to the
start and back to the end. Z must have its own shape at the end, after Ctrl+Z, and in the saved file."""
import os, sys, tempfile, zlib
W = sys.argv[1]; sys.path[:0] = [W, W + "/tests"]
import bpy, numpy as np, hindsight, tests.harness as H
from hindsight.bl import datarec, prefs, runtime as rt
C = bpy.context; rt.DEBOUNCE = 0; datarec._settle_time = lambda: 0
print("RESULT", hindsight.__file__, bpy.app.version_string)
def tick(label=None):
    if label: bpy.ops.ed.undo_push(message=label)
    C.view_layer.update(); rt.tick(); rt.tick()
def z():
    me = bpy.data.objects["Z"].data; a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a)
    return f"{len(me.vertices)} vertices {zlib.crc32(a.tobytes()):08x}"
tell = rt.tell
for scope in ("EVERYTHING", "OBJECT"):
  for on in (True, False):
    for way in ("two clicks more", "Ctrl+Z after"):
        H.fresh(); prefs.FORCE["record_scope"] = scope; said = []
        rt.tell = lambda w: (said.append(w), tell(w))[1]
        try:
            H.make_mesh(200 if "same" in sys.argv else 120, name="Z", location=(0, 5, 0)).data.transform(__import__("mathutils").Matrix.Scale(2, 4)); a = H.make_mesh(200, name="A")
            rt.set_global(C, on); datarec.set_file_tracked(False)
            H.enter(a, "SCULPT"); tick("Mode"); H.fake_stroke(a, 5, n=40); tick("Stroke"); H.enter(a, "OBJECT"); tick("Mode")
            own = z(); q = bpy.data.objects["Z"]
            for o in C.view_layer.objects: o.select_set(True)
            C.view_layer.objects.active = q; tick("Select")
            bpy.ops.object.make_links_data("EXEC_DEFAULT", True, type="OBDATA"); tick(); linked = z()
            C.view_layer.objects.active = bpy.data.objects["A"]; tick("Select")
            go = rt.global_goto if rt.use_global(C) else rt.goto
            go(C, 0); tick("Slider"); start = z()
            if way[0] == "C": bpy.ops.ed.undo(); tick()
            else: go(C, (rt.scrub_info(C) or {"len": 0})["len"]); tick("Slider")
            end = z()
            p = os.path.join(tempfile.mkdtemp(), "m.blend"); bpy.ops.wm.save_as_mainfile(filepath=p); bpy.ops.wm.open_mainfile(filepath=p); saved = z()
            print("RESULT", scope, "Global", on, way, "| own", own, "| after link same:", linked == own, "| slider at 0:", start, "| then:", end, "OK" if end == own else "LOST",
                  "| saved file:", "OK" if saved == own else "LOST", "| said:", said[:2])
        except Exception as e: print("RESULT", scope, on, way, "ERR", repr(e)[:250])
