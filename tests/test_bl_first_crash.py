"""#592: a crash in a file that was saved without any step. Such a file holds nothing of Hindsight's (D29), no ids and
no save id, and its steps come back all the same, onto that very file only.

Real processes: the children are the person's Blender and are killed; this one opens the file afterwards."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import glob
import pickle
import shutil
import subprocess
import time

import bpy
import tests.harness as H
from hindsight.bl import datarec, persistence, runtime
from hindsight.core.types import SETTINGS
from tests import test_bl_recovery as R
from tests.test_bl_two_blenders import kill, say, wait_for

TMP = R.TMP
PLAIN = """import sys, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
for name in "Other", %r:
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=38, y_subdivisions=38)
    bpy.context.object.name = name
if "linked" in sys.argv[-1]:
    lib = sys.argv[-1] + ".lib.blend"
    bpy.data.libraries.write(lib, {bpy.context.object})
    with bpy.data.libraries.load(lib, link=True) as (_there, here):
        here.objects = [name]
    bpy.context.collection.objects.link(here.objects[0])
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
""" % R.NAME
AGAIN = """import sys, bpy
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1])
bpy.data.objects[%r].location.x = 5
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1] + ".again", copy=True)
""" % R.NAME


# ------------------------------------------------------------------ the person's Blender
def child(role, path, n):
    """Opens path or, if it isn't there, saves a new file as it; then n strokes, and waits to be killed."""
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    if os.path.exists(path):
        ob = R.interrupt(path)
    else:
        ob = H.make_mesh(1500, name=R.NAME)
        runtime.set_global(bpy.context, True)       # a record of the file while it has no name
        runtime.set_global(bpy.context, False)
        R.save(ob, path)
    if role == "global":
        runtime.set_global(bpy.context, True)
    elif role == "one":
        datarec.set_tracked(ob, True)
    elif role == "renamed":
        ob.name = "Another name"
    elif role == "swapped":
        other = bpy.data.objects["Other"]
        ob.name = "for now"
        other.name = R.NAME
        ob.name = "Other"
    elif role == "replaced":
        bpy.data.objects.remove(ob)
        ob = H.make_mesh(1500, name=R.NAME)
    elif role == "more":
        ob = bpy.data.objects["Other"]
    H.enter(ob, "SCULPT")
    after = {"file": H.snapshot(ob)}
    for s in range(int(n)):
        R.stroke(ob, 20 + s, after)
    if int(n):
        with open(path + ".shapes", "wb") as fh:
            pickle.dump(after, fh)
        persistence.current_journal().flush()
    if role == "autosave":          # as Blender writes it: this file's path in it, and no add-on is asked
        for handlers in (bpy.app.handlers.save_pre, bpy.app.handlers.save_post):
            handlers.clear()
        bpy.ops.wm.save_as_mainfile(filepath=path[:-6] + "_1_autosave.blend", copy=True)
    say(path + ".ready")
    time.sleep(100)                  # killed long before; never left behind


def python(script, *args):
    exe = bpy.app.binary_path        # empty in the bpy module
    return subprocess.Popen([exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", script, "--", *args]
                            if exe else [sys.executable, script, *args])


def session(path, n, role="plain"):
    """A Blender that has made n strokes in path and still runs."""
    if os.path.exists(path + ".ready"):
        os.remove(path + ".ready")
    p = python(os.path.abspath(__file__), "child", role, path, str(n))
    wait_for(path + ".ready", p)
    return p


def crash(path, n, role="plain"):
    kill(session(path, n, role))


# ------------------------------------------------------------------ this one, afterwards
def new(tag, without_hindsight=False):
    R.setup()
    path = os.path.join(TMP, f"{tag}.blend")
    if without_hindsight:
        plain(PLAIN, path)
        assert os.path.exists(path)
    return path


def plain(code, path):
    """A Blender without Hindsight."""
    script = os.path.join(TMP, "plain.py")
    with open(script, "w") as fh:
        fh.write(code)
    assert python(script, path).wait(90) == 0


def steps_in_records(path):
    return [len(persistence._made_since_save(persistence._read_record(p)))
            for p in glob.glob(glob.escape(persistence.journal_path(path, False)[:-4]) + "*.hsj")]


def set_aside(path):
    ob = R.interrupt(path)
    assert count(ob) == 0, "steps of another file"
    assert len(kept(path)) == 1, "the record isn't set aside"
    assert persistence.OTHER_SAVE_TEXT in R.notes(), R.notes()


def count(ob):
    h = runtime.history_of(ob)
    return len(h.entries) if h is not None else 0


def back(path, n):
    """The file, opened again, has the n steps, each with the shape it had."""
    before = open(path, "rb").read()
    ob = R.interrupt(path)
    assert count(ob) == n, f"{count(ob)} of {n} steps came back"
    with open(path + ".shapes", "rb") as fh:
        after = pickle.load(fh)
    R.check(ob, after, after["file"])
    assert open(path, "rb").read() == before, "opening the file wrote into it"
    return ob


def kept(path):
    return glob.glob(glob.escape(persistence.journal_path(path, False)[:-4]) + "-kept*.hsj")


def test_a_file_from_before_hindsight():
    for n in (1, 3, 50):
        path = new(f"old{n}", without_hindsight=True)
        crash(path, n)
        back(path, n)


def test_a_new_file_saved_once():
    path = new("new")
    crash(path, 3)
    back(path, 3)


def test_one_object_recorded_global_history_and_another_name():
    for role in ("one", "global", "renamed"):
        path = new(role, without_hindsight=True)
        crash(path, 3, role)
        back(path, 3)


def test_a_second_crash_before_anything_was_done():
    path = new("twice")
    crash(path, 3)
    crash(path, 0)
    back(path, 3)


def test_another_file_at_the_same_path_gets_none():
    path, other = new("mine"), new("other", without_hindsight=True)
    crash(path, 3)
    shutil.copy2(path, path + ".mine")
    shutil.copy2(other, path)
    set_aside(path)
    shutil.copy2(path + ".mine", path)          # the file they belong to is back
    back(path, 3)


def test_the_file_saved_again_without_hindsight_gets_none():
    for same_time in (False, True):
        path = new(f"again{same_time}", without_hindsight=True)
        crash(path, 3)
        shutil.copy2(path, path + ".mine")
        plain(AGAIN, path)
        with open(path + ".again", "rb") as fh:
            data = fh.read()
        t = os.stat(path)
        assert len(data) <= t.st_size, "can't be made the same size"
        with open(path, "wb") as fh:
            fh.write(data.ljust(t.st_size, b"\0"))
        if same_time:
            os.utime(path, ns=(t.st_mtime_ns, t.st_mtime_ns))
        set_aside(path)
        shutil.copy2(path + ".mine", path)
        back(path, 3)


def test_a_disk_that_keeps_the_time_in_steps_of_two_seconds():
    path = new("fat")
    crash(path, 3)
    t = os.stat(path).st_mtime_ns // 2_000_000_000 * 2_000_000_000
    os.utime(path, ns=(t, t))
    back(path, 3)


def test_steps_stay_with_the_object_of_the_file():
    for role in ("swapped", "linked"):
        path = new(role, without_hindsight=True)
        crash(path, 3, role)
        back(path, 3)
        assert count(bpy.data.objects["Other"]) == 0
    path = new("replaced", without_hindsight=True)
    crash(path, 3, "replaced")          # by a new object of the same name, which isn't in the file
    assert count(R.interrupt(path)) == 0, "steps of another object"
    assert sum(len(h.entries) for h in runtime.reg().all()) == 3, "steps dropped"


def test_a_second_crash_after_steps_on_another_object():
    path = new("more", without_hindsight=True)
    crash(path, 3)
    crash(path, 2, "more")
    assert count(R.interrupt(path)) == 3
    assert count(bpy.data.objects["Other"]) == 2


def test_a_copy_in_another_folder_gets_none_and_the_file_keeps_them():
    path = new("copied")
    crash(path, 3)
    os.makedirs(os.path.join(TMP, "elsewhere"), exist_ok=True)
    copy = shutil.copy2(path, os.path.join(TMP, "elsewhere", "copied.blend"))
    assert count(R.interrupt(copy)) == 0
    back(path, 3)


def test_blenders_autosave_gets_none_and_the_file_keeps_them():
    path = new("autosaved")
    crash(path, 0)                              # saved once more, so that the file knows its name
    crash(path, 3, "autosave")
    shutil.copy2(path, path + ".mine")
    bpy.ops.wm.recover_auto_save(filepath=path[:-6] + "_1_autosave.blend")
    assert os.path.normcase(bpy.data.filepath) == os.path.normcase(path), bpy.data.filepath
    assert count(bpy.data.objects[R.NAME]) == 0, "played onto the autosave's mesh"
    assert persistence.NO_PARTS_TEXT in R.notes(), R.notes()
    back(path, 3)
    bpy.ops.wm.recover_auto_save(filepath=path[:-6] + "_1_autosave.blend")
    ob = bpy.data.objects[R.NAME]
    H.enter(ob, "SCULPT")
    R.stroke(ob, 9, {})
    R.save(ob, path)                            # the person goes on from the autosave
    assert 3 in steps_in_records(path), "the steps after the last save are gone"
    shutil.copy2(path + ".mine", path)
    back(path, 3)


def test_two_blenders():
    path = new("both", without_hindsight=True)
    theirs = session(path, 3)
    try:
        assert count(R.interrupt(path)) == 0, "steps of a living Blender"
    finally:
        kill(theirs)
    back(path, 3)


def test_a_save_without_steps_starts_the_record_again():
    path = new("again")
    ob = H.make_mesh(1500, name=R.NAME)
    R.save(ob, path)
    H.enter(ob, "SCULPT")
    R.stroke(ob, 1, {})
    runtime.reg().histories.clear()             # nothing left to keep: the save is one without steps
    runtime.reg().by_object.clear()
    file_state = R.save(ob, path)
    after = {}
    R.stroke(ob, 2, after)
    ob = R.interrupt(path)
    assert count(ob) == 1, count(ob)
    R.check(ob, after, file_state)


if __name__ == "__main__":
    if "child" in sys.argv:
        child(*sys.argv[sys.argv.index("child") + 1:])
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
