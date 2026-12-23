"""#538: the files test_bl_version_jump.py opens, saved by the Blender this runs in.

Run in each version: blender -b --factory-startup --python tests/fixtures/versions/make_version_files.py -- OUT
writes OUT/<major.minor>_<case>.blend, one per case below.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
import bpy

import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context
CASES = {       # operations, Global history
    "hand": ("paint paint copy move delete", True),
    "local": ("paint paint copy move delete", False),
    "kept": ("paint paint copy move", True),
    "plain": ("move copy move delete", True),
    "moves": ("move move move", True),
}


def paint(ob, n):
    g = ob.vertex_groups.get("Group") or ob.vertex_groups.new(name="Group")
    g.add(list(range(n * 5, n * 5 + 20)), 0.3 + 0.1 * n, "REPLACE")
    ob.data.update()
    datarec.finish_operation("Paint")


def make(path, ops, everything):
    H.fresh()
    ob = H.make_mesh(60, name="Head")
    ob.data.materials.append(bpy.data.materials.new("Skin"))
    light = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
    C.scene.collection.objects.link(light)
    C.view_layer.objects.active = ob
    ob.select_set(True)
    datarec.set_file_tracked(True)
    runtime.set_global(C, everything)
    datarec.prime()
    first = ob
    for n, op in enumerate(ops.split()):
        ob = C.view_layer.objects.active
        if op == "paint":
            paint(ob, n)
        elif op == "copy":
            bpy.ops.object.duplicate()
            datarec.finish_operation("Duplicate Objects")
        elif op == "move":
            ob.location.x += 1.5
            datarec.finish_operation("Move")
        elif op == "delete":
            bpy.data.objects.remove(first)
            datarec.finish_operation("Delete")
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=True)
    print("made", os.path.basename(path), sum(len(h.entries) for h in runtime.reg().histories.values()), "steps")


if __name__ == "__main__":
    out = os.path.abspath(sys.argv[sys.argv.index("--") + 1])
    os.makedirs(out, exist_ok=True)
    for case, (ops, everything) in CASES.items():
        make(os.path.join(out, "%d.%d_%s.blend" % (*bpy.app.version[:2], case)), ops, everything)
