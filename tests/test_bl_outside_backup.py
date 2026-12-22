"""D107: a mesh changed in a session without Hindsight keeps its history when Blender's backup copy
(<file>.blend1, Save Versions) holds the mesh exactly as Hindsight saved it: the change becomes one
step, every position plays back exactly. Two saves without Hindsight (the backup no longer matches)
still leave the history out, as before (D46)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core.types import SETTINGS

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hs_outside_backup_")
NAME = "Sculpty"


def setup():
    H.fresh()
    SETTINGS.crash_recovery = "LAST_SAVED"
    C.preferences.filepaths.save_version = 1


def outside_session(path, seed):
    H.fresh(register=False)
    C.preferences.filepaths.save_version = 1
    bpy.ops.wm.open_mainfile(filepath=path)
    H.fake_stroke(bpy.data.objects[NAME], seed, n=80)
    bpy.ops.wm.save_mainfile()


def test_backup_bridges_the_change():
    setup()
    ob = H.make_mesh(1500, name=NAME)
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    for s in range(3):
        H.fake_stroke(ob, s, n=80)
        assert runtime.commit(ob) is not None
        states.append(H.snapshot(ob))
    H.enter(ob, "OBJECT")
    path = os.path.join(TMP, "bridge.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    outside_session(path, 99)
    assert os.path.isfile(path + "1")
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects[NAME]
    states.append(H.snapshot(ob))
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 4 and h.cursor == 4, (h and len(h.entries), h and h.cursor)
    assert h.entries[-1].load().label == runtime.OUTSIDE_LABEL
    assert any("goes on" in t for _s, t in runtime.load_notes), runtime.load_notes
    names = sorted(m.name for m in bpy.data.meshes)
    assert names == [ob.data.name], f"what loading the backup brought in is gone: {names}"
    H.enter(ob, "SCULPT")
    for i in [0, 1, 2, 3, 4, 2, 4]:
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), states[i], f"position {i}")


def test_two_outside_saves_still_leave_it_out():
    setup()
    ob = H.make_mesh(1500, name=NAME)
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1, n=80)
    assert runtime.commit(ob) is not None
    H.enter(ob, "OBJECT")
    path = os.path.join(TMP, "twice.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    outside_session(path, 98)
    outside_session(path, 97)
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects[NAME])
    assert h is not None and h.entries[-1].meta["label"] == runtime.OUTSIDE_WALL_LABEL and h.reach()[0] == len(h.entries)
    assert any(f"{NAME} was changed" in t and "stay in the file" in t for _s, t in runtime.load_notes)


def test_saved_with_the_cursor_back_keeps_every_step():
    """Three steps, one back, save; the mesh is changed without Hindsight: no step goes, the later one neither."""
    setup()
    ob = H.make_mesh(1500, name=NAME)
    H.enter(ob, "SCULPT")
    for s in range(3):
        H.fake_stroke(ob, s, n=80)
        assert runtime.commit(ob) is not None
    runtime.goto(C, 2)
    H.enter(ob, "OBJECT")
    h = runtime.history_of(ob)
    made = [e.seq for e in h.entries]
    assert len(made) == 3 and h.cursor == 2, (made, h.cursor)
    path = os.path.join(TMP, "back.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    outside_session(path, 99)
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects[NAME])
    assert h is not None, f"the whole history is gone: {runtime.load_notes}"
    assert [e.seq for e in h.entries][:3] == made, (made, h.entries)
    bpy.ops.wm.save_mainfile()
    kept = [e.seq for h in H.stored_registry(path).histories.values() for e in h.entries]
    assert kept[:3] == made, f"in the file after saving it again: {kept}, made: {made}"


def test_moved_outside_with_the_cursor_back_keeps_every_step():
    """The same for an object that was only moved: recording the move at opening the file would cut the later steps."""
    setup()
    ob = H.make_mesh(200, name=NAME)
    datarec.set_tracked(ob, True)
    for i in range(3):
        ob.location.x = i + 1.0
        datarec.finish_operation("Move")
    h = runtime.history_of(ob)
    runtime.goto(C, len(h.entries) - 1)
    made = [e.seq for e in h.entries]
    assert h.future_count() == 1, h
    path = os.path.join(TMP, "moved.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    bpy.data.objects[NAME].location.x = 50.0
    bpy.ops.wm.save_mainfile()
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects[NAME])
    assert h is not None and [e.seq for e in h.entries][:len(made)] == made, (made, h)
    assert bpy.data.objects[NAME].location.x == 50.0
    bpy.ops.wm.save_mainfile()
    kept = [e.seq for h in H.stored_registry(path).histories.values() for e in h.entries]
    assert kept[:len(made)] == made, f"in the file after saving it again: {kept}, made: {made}"


if __name__ == "__main__":
    try:
        for t in (test_backup_bridges_the_change, test_two_outside_saves_still_leave_it_out,
                  test_saved_with_the_cursor_back_keeps_every_step,
                  test_moved_outside_with_the_cursor_back_keeps_every_step):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
