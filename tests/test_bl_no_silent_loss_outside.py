"""#309: a mesh changed in two sessions without Hindsight (no backup copy holds the old state): opening and saving the
file must not drop the object's steps."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import runtime
from tests.test_bl_outside_backup import outside_session, setup, NAME


def test_open_and_save_keeps_the_steps():
    setup()
    ob = H.make_mesh(1500, name=NAME)
    H.enter(ob, "SCULPT")
    for s in range(3):
        H.fake_stroke(ob, s, n=80)
        assert runtime.commit(ob) is not None
    H.enter(ob, "OBJECT")
    path = os.path.join(tempfile.mkdtemp(prefix="hs_loss_"), "twice.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)

    def steps():
        return sum(len(h.entries) for h in H.stored_registry(path).histories.values())
    outside_session(path, 98)
    outside_session(path, 97)
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    before = steps()
    bpy.ops.wm.save_mainfile()
    assert before == 3 and steps() >= 3, f"{before} steps in the file, {steps()} after opening and saving it"


if __name__ == "__main__":
    H.run(test_open_and_save_keeps_the_steps)
    H.finish()
