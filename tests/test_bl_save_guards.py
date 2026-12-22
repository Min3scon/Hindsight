"""What protects a saved history is let go only once the thing it protects against is over: another file really
opened, the history really stored, the session's own file really saved."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import shutil
import tempfile

import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core import persist
from hindsight.core.types import SETTINGS

TMP = tempfile.mkdtemp(prefix="hindsight_save_guards_")


def setup():
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    ob = H.make_mesh(1500, name="W")
    H.enter(ob, "SCULPT")
    stroke(1)
    return ob


def stroke(seed):
    ob = bpy.data.objects["W"]
    if ob.mode != "SCULPT":
        H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 10 + seed, n=80)
    assert H.commit(ob) is not None


def at(name):
    return os.path.join(TMP, name)


def save(path, **kw):
    bpy.ops.wm.save_as_mainfile(filepath=path, **kw)


def steps():
    return sum(len(h.entries) for h in runtime.reg().all())


def notes():
    return [n[1] for n in runtime.load_notes]


def after_crash(path, name):
    """The steps the next Blender finds: the file and its journal as they are on disk now, opened under a new name."""
    persistence.drain_journal_writer()
    other, journal = at(name), persistence.journal_path(path)
    shutil.copyfile(path, other)
    if os.path.isfile(journal):
        shutil.copyfile(journal, persistence.journal_path(other))
    bpy.ops.wm.open_mainfile(filepath=other)
    return steps()


def refused_open(src):
    """Blender runs load_pre, refuses the file and keeps the open one."""
    broken = at("broken.blend")
    with open(src, "rb") as f:
        data = f.read()
    with open(broken, "wb") as f:
        f.write(data[:len(data) // 2])
    try:
        bpy.ops.wm.open_mainfile(filepath=broken)
    except RuntimeError:
        return
    raise AssertionError("Blender opened half a file")


@contextlib.contextmanager
def fails(owner, name):
    real = getattr(owner, name)

    def boom(*_a, **_k):
        raise RuntimeError("injected")
    setattr(owner, name, boom)
    try:
        yield
    finally:
        setattr(owner, name, real)


def test_a_refused_open_keeps_a_newer_history_protected():
    setup()
    src, out = at("newer.blend"), at("newer_out.blend")
    save(src)
    real = persist.registry_from_format5

    def newer(*_a, **_k):           # stands in for a file saved by a newer Hindsight
        e = persist.NewerFormatError.__new__(persist.NewerFormatError)
        e.found = 99
        raise e
    persist.registry_from_format5 = newer
    try:
        bpy.ops.wm.open_mainfile(filepath=src)
    finally:
        persist.registry_from_format5 = real
    said = notes()
    assert persistence._PROTECT["embed"] and said, "the newer history isn't protected to begin with"
    refused_open(src)
    assert notes() == said, f"the message about the newer history went: {notes()}"
    save(out)
    bpy.ops.wm.open_mainfile(filepath=out)
    assert steps() == 1, f"the save after a refused open left {steps()} of 1 step of the newer history"
    assert not persistence._PROTECT["embed"], "another file was opened: its history is not a newer one"


def test_a_refused_open_keeps_an_unsaved_sessions_journal():
    setup()
    save(at("some.blend"))
    setup()
    persistence.drain_journal_writer()
    journal = persistence.journal_path("")
    before = os.path.getsize(journal)
    refused_open(at("some.blend"))
    assert os.path.isfile(journal) and os.path.getsize(journal) >= before, "the unsaved session's journal went"


def _save_with(owner, name, file):
    """1 step saved, a 2nd recorded, then a save in which `name` fails: the notes, and the steps found after a crash."""
    setup()
    path = at(file + ".blend")
    save(path)
    stroke(2)
    with fails(owner, name):
        save(path)
    said = notes()
    assert steps() == 2, f"{name}: the session itself holds {steps()} of 2 steps"
    found = after_crash(path, file + "_crash.blend")
    assert persistence.NO_PARTS_TEXT not in notes(), f"{name}: the user is told it was an autosave"
    return said, found


def test_an_error_before_the_history_is_built_still_saves_every_step():
    for i, (owner, name, change) in enumerate((
            (runtime.multires, "flush", True), (runtime, "end_paused", True), (persistence, "_bridge_paused", True),
            (runtime, "drop_unused_uids", False), (persistence, "drop_default_settings", False))):
        said, found = _save_with(owner, name, f"early{i}")
        assert found == 2, f"{name}: {found} of 2 steps on disk"
        assert (persistence.MISSED_TEXT in said) == change, f"{name}: the notes say {said}"


def test_an_error_before_the_text_is_reached_keeps_the_last_saves_history():
    setup()
    path = at("late.blend")
    save(path)
    with fails(persistence, "_drain_packer"):
        save(path)
    assert persistence.KEPT_LAST_SAVE_TEXT in notes(), notes()
    found = after_crash(path, "late_crash.blend")
    assert found == 1, f"{found} of 1 step on disk; notes {notes()}"


def test_a_failed_way_back_to_the_last_save_is_said():
    setup()
    path = at("noway.blend")
    save(path)
    with fails(persist, "registry_to_format5"), fails(persistence, "_keep_last_saved"):
        save(path)
    assert persistence.NOT_STORED_TEXT in notes(), f"the .blend has no history and the notes say {notes()}"
    save(path)
    assert not notes(), f"the next save stored it: {notes()}"
    assert after_crash(path, "noway_crash.blend") == 1


def test_an_error_after_the_save_leaves_the_next_save_whole():
    setup()
    path = at("post.blend")
    with fails(persistence, "_folder_message"):
        save(path)
    stroke(2)
    save(path)
    found = after_crash(path, "post_crash.blend")
    assert found == 2, f"{found} of 2 steps on disk"


def test_an_ended_multires_visit_waits_for_a_step_that_failed():
    ob = setup()
    mr, uid = runtime.multires, runtime.obj_uid(ob)
    bpy.ops.object.mode_set(mode="OBJECT")
    real, mr.active = mr.active, lambda _ob: True
    mr._ENDING.add(uid)
    try:
        with fails(mr, "end_visit"), contextlib.suppress(RuntimeError):
            mr.flush()
        assert uid in mr._ENDING, "the visit was forgotten before its step was taken"
    finally:
        mr.active = real
        mr._ENDING.discard(uid)


def test_a_copy_never_takes_over_the_open_files_journal():
    for titled in (True, False):
        setup()
        if titled:
            save(at("own.blend"))
        own, copy = persistence.journal_path(bpy.data.filepath), at(f"copy_{titled}.blend")
        save(copy, copy=True)
        assert persistence._J["path"] == own, f"titled={titled}: the session's journal goes on under the copy's path"
        stroke(2)
        found = after_crash(copy, f"copy_{titled}_crash.blend")
        assert found == 1, f"titled={titled}: the copy was saved with 1 step and opens with {found}"


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
