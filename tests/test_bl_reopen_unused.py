import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#868: data nothing uses and no step names is not in the saved file: that it is missing on opening is no step and moves no
slider, however long the save may read steps. What a step names comes back when the slider goes there."""
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded, steps
from hindsight.bl import datarec, persistence, prefs, runtime

D, C = bpy.data, bpy.context
FILE = os.path.join(tempfile.mkdtemp(prefix="hindsight_unused_"), "a.blend")
KINDS = {"action": lambda: D.actions.new("Un"), "image": lambda: D.images.new("Un", 4, 4), "brush": lambda: D.brushes.new("Un"),
         "pencil": lambda: getattr(D, "annotations", D.grease_pencils).new("Un"), "palette": lambda: D.palettes.new("Un"),
         "material": lambda: D.materials.new("Un"), "group": lambda: D.node_groups.new("Un", "ShaderNodeTree")}
place = lambda: tuple(int(runtime.scrub_info(C)[k]) for k in ("pos", "len"))


def case(kind, back, read_s, seed=0):
    H.fresh()
    seeded(seed)
    persistence.READ_S = read_s         # 10: a save always reads all steps; 0: none
    prefs.FORCE["record_scope"] = "EVERYTHING"
    D.objects.new("O", D.meshes.new("M"))
    C.scene.collection.objects.link(D.objects["O"])
    D.objects["O"].data.materials.append(D.materials.new("Used"))
    un = KINDS[kind]()
    un["mine"], un.use_fake_user = 1, False
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    for f in (move, move, lambda: D.objects["O"].data.materials.__setitem__(0, None), lambda: C.scene.render.__setattr__("fps", 30)):
        act(f)
    end = place()[1]
    goto("global", end - back)
    was = steps(), place()
    bpy.ops.wm.save_as_mainfile(filepath=FILE)
    bpy.ops.wm.open_mainfile(filepath=FILE)
    look()
    assert was[1] == (end - back, end) and (steps(), place()) == was, (kind, back, read_s, seed, was, steps(), place())
    for k in (end - 2, end, end - 2):   # the slot's material: unused in the file, but a step names it
        goto("global", k)
    assert D.objects["O"].material_slots[0].material == D.materials["Used"] and place() == (end - 2, end), (kind, back, read_s)


if __name__ == "__main__":
    for c in [(k, back, s) for k in KINDS for back in (0, 1, 3) for s in (10, 0)]:
        case(*c)
    H.finish()
