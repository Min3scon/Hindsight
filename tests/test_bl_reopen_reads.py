import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#868: a file's data with only a fake user, which Blender gives back a little different, is compared with its record at every
opening: Blender lives through 20 of them in one process, no step appears, and nothing of the comparing stays in the file."""
import glob, tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, look, move, seeded, steps
from hindsight.bl import datarec, prefs
from hindsight.bl.adapters import loose

D, C = bpy.data, bpy.context
FILE = os.path.join(tempfile.mkdtemp(prefix="hindsight_reads_"), "a.blend")
KINDS = [k for k in dir(D) if k != "all_ids" and isinstance(getattr(D, k), bpy.types.bpy_prop_collection)]
there = lambda: {k: sorted(d.name for d in getattr(D, k) if d.name[0] != ".") for k in KINDS}      # (not Hindsight's own text)
count, same, with_dna = [0], loose._same_as_recorded, loose._with_dna


def dna(*a):        # asked for where the bytes differ
    count[0] += 1
    return with_dna(*a)


def compare(*a):
    before = there(), D.is_dirty
    out = same(*a)
    assert (there(), D.is_dirty) == before, "the comparing left something behind"
    return out


def make():
    D.objects.new("O", D.meshes.new("Used"))
    C.scene.collection.objects.link(D.objects["O"])
    for n in ("M", "M.001", "M-x"):
        D.meshes.new(n).from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 2)], [], [(0, 1, 2)])
        D.meshes[n].materials.append(D.materials.new(n))
    for d in (*(D.meshes[n] for n in ("M", "M.001", "M-x")), D.brushes.new("B"), D.particles.new("P"), D.palettes.new("L"),
              D.curves.new("T", "FONT"), D.materials.new("F"), D.images.new("I", 4, 4), D.armatures.new("A"), D.textures.new("X", "CLOUDS")):
        d.use_fake_user = True
        if isinstance(d, (bpy.types.Mesh, bpy.types.Curve)):
            tuple(d.texspace_location)      # a load clears the note that it is computed


if __name__ == "__main__":
    loose._same_as_recorded, loose._with_dna = compare, dna
    H.fresh(); seeded(0); prefs.FORCE["record_scope"] = "EVERYTHING"; make(); L.track_all()
    datarec.finish_operation("start"); C.scene.hindsight.use_global = True
    act(move); act(move)
    for k in range(20):
        was = steps(), there()
        bpy.ops.wm.save_as_mainfile(filepath=FILE); bpy.ops.wm.open_mainfile(filepath=FILE)
        look(); look()
        now = steps(), there()
        assert now == was, (k, was[0], now[0], [(c, was[1][c], n) for c, n in now[1].items() if n != was[1][c]])
        for n in ("M", "M.001", "M-x"):
            tuple(D.meshes[n].texspace_location)
    print("RESULT read again", count[0])
    assert count[0], "nothing here reads differently any more: the test needs other data"
    for f in glob.glob(os.path.join(os.path.dirname(loose.__file__), "..", "..", "**", "*.py"), recursive=True):
        assert "temp_data(" not in open(f, encoding="utf-8").read(), f
    H.finish()
