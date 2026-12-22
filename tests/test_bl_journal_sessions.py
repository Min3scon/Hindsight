"""Whose journal is it? Two Blenders with one file open, an older copy opened in between, a file renamed or moved, or
opened with other upper and lower case: after a crash every unsaved step comes back, or the user is told where it is."""
import errno
import glob
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core.native import ENGINE as _N
from hindsight.core.types import SETTINGS

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hindsight_sessions_")


def co(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a


def obj_mode():
    ob = C.view_layer.objects.active
    if ob is not None and ob.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def stroke(ob, seed, shapes):
    if C.view_layer.objects.active is not ob:
        obj_mode()
        C.view_layer.objects.active = ob
    if ob.mode != "SCULPT":
        H.enter(ob, "SCULPT")
    H.fake_stroke(ob, seed, n=40)
    shapes.append(co(ob))
    assert H.commit(ob) is not None


def start(names=("A",)):
    """A saved file, one stroke on each object: its path and the shapes of each object."""
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    shapes = {}
    for i, name in enumerate(names):
        obj_mode()
        ob = H.make_mesh(400, name=name)
        shapes[name] = [co(ob)]
        stroke(ob, 1 + i, shapes[name])
    path = os.path.join(tempfile.mkdtemp(dir=TMP), "a.blend")
    save(path)
    return path, shapes


def save(path):
    obj_mode()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    persistence.wait_removals()


def crash():
    """The session ends without a save: only what the journal holds is left."""
    obj_mode()
    persistence.drain_journal_writer()
    persistence._close_journal()


def opened(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    return [t for _s, t in runtime.load_notes]


def play(shapes, name="A"):
    """The object's number of steps, after playing every position against the shapes the user had."""
    obj_mode()
    ob = bpy.data.objects[name]
    C.view_layer.objects.active = ob
    h = runtime.history_of(ob)
    n = len(h.entries) if h is not None else 0
    assert n < len(shapes), f"{n} steps, only {len(shapes) - 1} were made"
    for i in [*range(n, -1, -1), n]:
        runtime.goto(C, i)
        assert np.array_equal(co(ob), shapes[i]), f"position {i} of {n} is not the shape the user had there"
    return n


# ------------------------------------------------------------------------------------- the other Blender
def child(path, name, seeds, how="kill"):
    """Opens the file, makes the strokes, and waits to be killed, or quits without saving."""
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    bpy.ops.wm.open_mainfile(filepath=path)
    ob, shapes = bpy.data.objects[name], []
    for seed in seeds.split(","):
        stroke(ob, int(seed), shapes)
    persistence.drain_journal_writer()
    with open(path + ".pid", "w") as f:
        f.write(str(os.getpid()))
    np.save(path + ".tmp.npy", np.array(shapes))
    os.replace(path + ".tmp.npy", path + ".npy")
    if how == "quit":
        obj_mode()
        persistence.unregister()        # as Blender does when it quits
        sys.exit()
    time.sleep(600)


class OtherBlender:
    """Another Blender with strokes on `name` that it never saves; killed at the end of the block."""

    def __init__(self, path, shapes, name="A", seeds="101,102", how="kill"):
        crash()
        H.fresh()
        exe, me = bpy.app.binary_path, os.path.abspath(__file__)
        cmd = [exe, "-b", "--factory-startup", "--python", me, "--"] if exe else [sys.executable, me, "--"]
        self.proc = subprocess.Popen([*cmd, "child", path, name, seeds, how], stdout=subprocess.DEVNULL)
        end = time.time() + 120
        while not os.path.exists(path + ".npy"):
            if self.proc.poll() is not None or time.time() > end:
                self.proc.kill()
                raise AssertionError(f"the other Blender made no strokes ({self.proc.returncode})")
            time.sleep(0.05)
        self.shapes = shapes[name] + list(np.load(path + ".npy"))
        os.remove(path + ".npy")
        with open(path + ".pid") as f:
            self.pid = int(f.read())

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        # a venv's python.exe only starts the real one, which would outlive it for a moment, holding its journal
        if self.proc.poll() is None:
            os.kill(self.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        self.proc.wait()


def test_another_blender_that_only_looks_takes_no_step():
    path, shapes = start()
    with OtherBlender(path, shapes) as other:
        opened(path)
        assert play(shapes["A"]) == 1
        crash()
    said = opened(path)
    n = play(other.shapes)
    assert n == 3, f"the killed Blender had 3 steps, {n} came back; said {said}"


def test_another_blender_that_saves_leaves_the_steps_with_the_save_before():
    path, shapes = start()
    with OtherBlender(path, shapes) as other:
        opened(path)
        save(path)
        crash()
    said = opened(path)
    assert play(shapes["A"]) == 1
    assert persistence.OTHER_SAVE_TEXT in said, said
    crash()
    assert persistence.OTHER_SAVE_TEXT not in opened(path), "said again at the next opening"
    crash()
    said = opened(path + "1")
    n = play(other.shapes)
    assert n == 3, f"the save before had 3 steps in the killed Blender, {n} came back; said {said}"


def test_steps_of_two_blenders_on_different_objects_are_joined():
    path, shapes = start(("A", "B"))
    with OtherBlender(path, shapes, "B") as other:
        opened(path)
        for seed in (11, 12, 13):
            stroke(bpy.data.objects["A"], seed, shapes["A"])
        crash()
    for time_ in ("first", "second"):        # the joined session can be cut too
        said = opened(path)
        got = play(shapes["A"]), play(other.shapes, "B")
        assert got == (4, 3) and not said, f"{time_} opening: {got} of (4, 3) steps; said {said}"
        crash()


def test_steps_of_two_blenders_on_one_object_are_both_kept():
    path, shapes = start()
    with OtherBlender(path, shapes) as other:
        opened(path)
        stroke(bpy.data.objects["A"], 11, shapes["A"])
        crash()
    said = opened(path)
    n = play(shapes["A"])
    assert n == 2 and persistence.BOTH_TEXT in said, f"{n} of 2 steps; said {said}"
    save(path)
    crash()
    said = opened(path + "1")
    n = play(other.shapes)
    assert n == 3, f"the other Blender had 3 steps, {n} came back; said {said}"


# ------------------------------------------------------------------------------------- the file's own id
def test_an_older_copy_opened_between_keeps_the_newer_steps():
    path, shapes = start()
    shutil.copyfile(path, path + ".old")
    sh = shapes["A"]
    stroke(bpy.data.objects["A"], 2, sh)
    save(path)
    stroke(bpy.data.objects["A"], 3, sh)
    stroke(bpy.data.objects["A"], 4, sh)
    crash()
    shutil.copyfile(path, path + ".new")
    shutil.copyfile(path + ".old", path)
    said = opened(path)
    assert play(sh) == 1
    assert persistence.OTHER_SAVE_TEXT in said, said
    crash()
    shutil.copyfile(path + ".new", path)
    said = opened(path)
    n = play(sh)
    assert n == 4, f"{n} of 4 steps; said {said}"


def test_a_copy_without_a_history_opened_between_keeps_the_steps():
    path, shapes = start()
    stroke(bpy.data.objects["A"], 2, shapes["A"])
    crash()
    shutil.copyfile(path, path + ".new")
    bpy.data.texts.remove(bpy.data.texts[persistence.TEXT_NAME])
    persistence.unregister()
    bpy.ops.wm.save_as_mainfile(filepath=path + ".bare", copy=True)
    persistence.register()
    shutil.copyfile(path + ".bare", path)
    said = opened(path)
    assert persistence.OTHER_SAVE_TEXT in said, said
    crash()
    shutil.copyfile(path + ".new", path)
    said = opened(path)
    n = play(shapes["A"])
    assert n == 2, f"{n} of 2 steps; said {said}"


def _moved(move):
    path, shapes = start()
    stroke(bpy.data.objects["A"], 2, shapes["A"])
    crash()
    new = move(path)
    for time_ in ("first", "second"):
        said = opened(new)
        n = play(shapes["A"])
        assert n == 2, f"{time_} opening: {n} of 2 steps; said {said}"
        crash()


def test_renamed_after_a_crash():
    _moved(lambda p: shutil.move(p, p.replace("a.blend", "b.blend")))


def test_folder_moved_after_a_crash():
    _moved(lambda p: os.path.join(shutil.move(os.path.dirname(p), os.path.dirname(p) + "_moved"), "a.blend"))


def test_a_copy_opened_first_leaves_the_steps_of_the_original():
    path, shapes = start()
    stroke(bpy.data.objects["A"], 2, shapes["A"])
    crash()
    copy = shutil.copyfile(path, path.replace("a.blend", "copy.blend"))
    opened(copy)
    assert play(shapes["A"]) == 2
    save(copy)
    crash()
    said = opened(path)
    n = play(shapes["A"])
    assert n == 2, f"{n} of 2 steps in the original; said {said}"


def copies():
    """Two copies of one file, each with a step of its own that was never saved: (b, c, shapes of b, shapes of c)."""
    path, shapes = start()
    crash()
    b, c = (os.path.join(os.path.dirname(path), n) for n in ("b.blend", "c.blend"))
    for p in (b, c):
        shutil.copyfile(path, p)
        opened(p)
        crash()
    out = []
    for p, seed in ((b, 11), (c, 12)):
        opened(p)
        s = list(shapes["A"])
        stroke(bpy.data.objects["A"], seed, s)
        crash()
        out.append(s)
    return b, c, *out


def test_renamed_with_two_journals_takes_its_own():
    b, _c, sb, _sc = copies()
    os.replace(b, b + "d.blend")
    said = opened(b + "d.blend")
    assert play(sb) == 2 and not said, said


def test_renamed_with_two_journals_that_fit_says_so():
    b, c, _sb, sc = copies()
    os.replace(b, b + "d.blend")
    os.remove(c)
    said = opened(b + "d.blend")
    assert play(sc) == 2
    assert [t for t in said if "more than one session" in t] == said and len(said) == 1, said


def test_a_full_disk_is_said_once_and_the_steps_before_it_come_back():
    path, shapes = start()
    for after in ("a crash", "a save and a crash"):
        ob, a = bpy.data.objects["A"], shapes["A"]
        stroke(ob, 11, a)
        _N.journal_fault("write", 1, errno.ENOSPC)      # one record; the disk has room again after it
        try:
            for seed in (12, 13, 14):
                stroke(ob, seed, a)
            persistence.drain_journal_writer()
        finally:
            _N.journal_fault(None)
        told = [t for _s, t in runtime.load_notes if "not protected" in t]
        assert len(told) == 1, f"told {told} while the disk was full"
        if after == "a crash":
            crash()
            said = opened(path)
            assert play(a) == 2 and len([t for t in said if "disk full" in t]) == 1, said
            crash()
            assert not opened(path), "said again at the next opening"
            assert play(a) == 2
            del a[3:]
        else:
            save(path)
            assert not [t for _s, t in runtime.load_notes if "not protected" in t], "still told after the save"
            stroke(bpy.data.objects["A"], 15, a)
            crash()
            said = opened(path)
            assert play(a) == len(a) - 1 == 7 and not said, said


def test_killed_at_the_end_of_a_save_says_nothing():
    path, shapes = start()
    stroke(bpy.data.objects["A"], 11, shapes["A"])
    post = bpy.app.handlers.save_post
    post.remove(persistence.on_save_post)               # the file is in place, Blender ends before this
    try:
        save(path)
    finally:
        post.append(persistence.on_save_post)
    crash()
    said = opened(path)
    assert play(shapes["A"]) == 2 and not said, said


def test_path_in_other_case_after_a_crash():
    if os.name == "nt":
        _moved(lambda p: p.swapcase())


def test_a_journal_named_by_an_earlier_version_is_read():
    """Until 0.26 the name came from the path as it was typed, upper and lower case and all."""
    import hashlib

    def name(p):
        return os.path.join(persistence.journal_dir(), hashlib.sha1(p.encode()).hexdigest()[:16] + ".hsj")
    path, shapes = start()
    stroke(bpy.data.objects["A"], 2, shapes["A"])
    crash()
    old = name(os.path.abspath(path))
    if not os.path.isfile(old):
        os.replace(persistence.journal_path(path), old)
    said = opened(path)
    n = play(shapes["A"])
    assert n == 2, f"{n} of 2 steps; said {said}"


# --------------------------------------------------------------- a step missing in the journal (a write that failed)
def lose(path, which):
    """Take one step's record out of the journal, as when only its write failed."""
    f = persistence.journal_path(path)
    with persistence.Journal(f, keep=True) as j:
        recs = [(t, dict(h), bytes(p)) for t, h, p in j.read()]
    del recs[[i for i, r in enumerate(recs) if r[0] == "STEP"][which]]
    with persistence.Journal(f, discard=True) as j:
        for r in recs:
            j.append(*r)


def missing_step(path, shapes, which, back):
    crash()
    lose(path, which)
    H.fresh()
    said = opened(path)
    n = play(shapes)
    assert n in back, f"{n} steps came back; said {said}"
    assert len(said) == 1 and "kept for 90 days" in said[0], said
    assert glob.glob(os.path.join(persistence.journal_dir(), "kept*.hsj")), "the steps behind the gap are gone"
    del shapes[n + 1:]
    stroke(bpy.data.objects["A"], 60, shapes)
    crash()
    H.fresh()
    said = opened(path)
    assert play(shapes) == n + 1, "the stroke after the recovery is lost"
    assert said == [], f"said again: {said}"


def test_no_step_comes_back_behind_a_missing_one():
    path, shapes = start()
    for seed in (50, 51, 52):
        stroke(bpy.data.objects["A"], seed, shapes["A"])
    missing_step(path, shapes["A"], 1, (2,))


def test_no_step_comes_back_behind_a_missing_one_that_replaced_another():
    """The step after the missing one has the number that fits, but the step before it is the one that was replaced."""
    path, shapes = start()
    for seed in (50, 51):
        stroke(bpy.data.objects["A"], seed, shapes["A"])
    obj_mode()
    runtime.goto(C, 2)
    new = []
    for seed in (52, 53):
        stroke(bpy.data.objects["A"], seed, new)
    missing_step(path, shapes["A"], 2, (2, 3))


# ------------------------------------------------------------- #335: thrown away on purpose, or lost in a crash
def leave(path, how):
    """Two unsaved strokes, then the user leaves the file; the number of steps when it is opened again."""
    stroke(bpy.data.objects["A"], 70, [])
    stroke(bpy.data.objects["A"], 71, [])
    obj_mode()
    how()
    said = opened(path)
    assert said == [], said
    h = runtime.history_of(bpy.data.objects["A"])
    return len(h.entries)


def test_strokes_thrown_away_with_new_file_stay_away():
    path, shapes = start()
    n = leave(path, lambda: bpy.ops.wm.read_homefile(use_empty=True))
    assert n == 1, f"{n - 1} strokes the user threw away came back"
    stroke(bpy.data.objects["A"], 72, shapes["A"])
    crash()
    H.fresh()
    opened(path)
    assert play(shapes["A"]) == 2, "after a crash the strokes made since come back"


def test_strokes_thrown_away_by_opening_the_file_again_stay_away():
    path, _shapes = start()
    n = leave(path, lambda: bpy.ops.wm.open_mainfile(filepath=path))
    assert n == 1, f"{n - 1} strokes the user threw away came back"


def test_strokes_come_back_after_a_crash():
    path, _shapes = start()
    assert leave(path, crash) == 3


def test_strokes_not_saved_at_a_quit_are_kept_for_recover_last_session():
    path, shapes = start()
    with OtherBlender(path, shapes, how="quit") as other:
        assert other.proc.wait(120) is not None
    H.fresh()
    said = opened(path)
    assert play(other.shapes) == 3, "quitting without saving lost strokes that Recover Last Session needs"
    assert said == [], said


def test_a_file_that_cannot_be_opened_throws_no_stroke_away():
    path, shapes = start()
    stroke(bpy.data.objects["A"], 70, shapes["A"])
    obj_mode()
    bad = path[:-len("a.blend")] + "bad.blend"
    with open(path, "rb") as f, open(bad, "wb") as g:
        g.write(f.read(3000))
    try:
        bpy.ops.wm.open_mainfile(filepath=bad)
    except RuntimeError:
        pass
    assert "A" in bpy.data.objects, "the test needs a file Blender refuses"
    stroke(bpy.data.objects["A"], 71, shapes["A"])
    crash()
    H.fresh()
    opened(path)
    assert play(shapes["A"]) == 3


def test_what_a_save_and_an_opening_cost():
    path, shapes = start()
    for n in (0, 200):
        for i in range(n):
            with open(os.path.join(persistence.journal_dir(), f"kept{time.time_ns():020d}{i}.hsj"), "wb") as f:
                f.write(b"HSJ1")
        for _ in range(3):
            stroke(bpy.data.objects["A"], 5, shapes["A"])
            t = time.perf_counter()
            save(path)
            t1 = time.perf_counter()
            opened(path)
            print(f"{n} kept journals: save {1000 * (t1 - t):.1f} ms, open {1000 * (time.perf_counter() - t1):.1f} ms")
    for f in glob.glob(os.path.join(persistence.journal_dir(), "kept*")):
        os.remove(f)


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
