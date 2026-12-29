"""#1107: a mesh, Alt+D, a stroke on the copy, previews drawn, the first save"""
import os, sys, tempfile
import bpy, hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, persistence, prefs, runtime
D, C = bpy.data, bpy.context
draw = sys.argv[1] == "drawn"
H.fresh(); persistence.READ_S = 10
prefs.FORCE["record_scope"] = "EVERYTHING"


def look():
    for _ in range(4): C.view_layer.update(); runtime._tick_once(); datarec.tick()


def steps(): return {(h.uid, e.seq): e.meta.get("label") for h in runtime.reg().histories.values() for e in h.entries}


ma = D.materials.new("Ma"); ma.use_nodes = True
im = D.images.new("Pic", 4, 4); im.pack()
n = ma.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=8); a = C.object; a.data.materials.append(ma)
L.track_all(); datarec.finish_operation("start"); look()
bpy.ops.object.duplicate_move_linked(); b = C.object
C.view_layer.update(); datarec.finish_operation("Alt+D"); look()
bpy.ops.object.mode_set(mode="SCULPT"); look()
b.data.vertices[3].co.z += .3; b.data.update()
C.view_layer.update(); datarec.finish_operation("stroke"); look()
bpy.ops.object.mode_set(mode="OBJECT"); look()
if draw:
    for x in (*D.materials, *D.images, *D.textures, *D.brushes): x.preview_ensure()
    im.pixels[0]; im.asset_generate_preview()
    look()
had = steps()
bpy.ops.wm.save_as_mainfile(filepath=tempfile.mkdtemp() + "/a.blend"); look()
now = steps()
new = [k for k in now if k not in had]
out = []
for h in runtime.reg().histories.values():
    for i, e in enumerate(h.entries):
        if (h.uid, e.seq) in new: out.append((e.meta.get("label"), [(r.adapter, [str(k)[:60] for k in r.changes]) for r in h.step(i).records]))
print("RESULT", sys.argv[1], os.path.dirname(hindsight.__file__)[-32:], bpy.app.version_string, "steps", sorted(map(str, had.values())), "->", len(now), str(out)[:500], flush=True)
H.finish()
