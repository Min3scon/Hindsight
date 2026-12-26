import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#868: data with only a fake user that Blender gives back a little different is compared at every opening: Blender lives
through 20 of them in one process, no step appears, nothing of the comparing stays, and no file of ours names temp_data."""
import glob, tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, look, move, seeded, steps
from hindsight.bl import datarec, prefs
from hindsight.bl.adapters import loose

D, FILE, M = bpy.data, os.path.join(tempfile.mkdtemp(prefix="hindsight_reads_"), "a.blend"), ("M", "M.001", "M-x")
KINDS = [k for k in dir(D) if k != "all_ids" and isinstance(getattr(D, k), bpy.types.bpy_prop_collection)]
there = lambda: {k: sorted(d.name for d in getattr(D, k) if d.name[0] != ".") for k in KINDS}      # (not Hindsight's text)
seen = lambda: [tuple(d.texspace_location) for d in (*(D.meshes[n] for n in M), D.curves["T"])]    # a load clears that note
differs, same, with_dna = [], loose._same_as_recorded, loose._with_dna
loose._with_dna = lambda *a: differs.append(1) or with_dna(*a)      # asked for only where the bytes differ


def compare(*a):
    before = there(), D.is_dirty
    out = same(*a)
    assert (there(), D.is_dirty) == before, "the comparing left something behind"
    return out


def test_read_again_is_no_step():
    loose._same_as_recorded = compare
    H.fresh(); seeded(0); prefs.FORCE["record_scope"] = "EVERYTHING"
    D.objects.new("O", D.meshes.new("Used")); bpy.context.scene.collection.objects.link(D.objects["O"])
    for d in (*map(D.meshes.new, M), D.curves.new("T", "FONT"), D.brushes.new("B"), D.particles.new("P"), D.materials.new("F")):
        d.use_fake_user = True
    seen(); L.track_all(); datarec.finish_operation("start"); bpy.context.scene.hindsight.use_global = True
    act(move); act(move)
    for k in range(20):
        was = seen() and (steps(), there())
        bpy.ops.wm.save_as_mainfile(filepath=FILE); bpy.ops.wm.open_mainfile(filepath=FILE); look(); look()
        assert (steps(), there()) == was, (k, was, steps(), there())
    assert differs, "nothing here reads differently any more: the test needs other data"
    for f in glob.glob(os.path.dirname(loose.__file__) + "/../../**/*.py", recursive=True):
        assert "temp_data" not in open(f, encoding="utf-8").read(), f
    print("RESULT read again", len(differs))


if __name__ == "__main__":
    H.run(test_read_again_is_no_step)
    H.finish()
