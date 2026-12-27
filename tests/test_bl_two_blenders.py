"""The same file open in two Blenders (#496, #333): the crash record a living Blender writes is left alone by the other
one, and comes back once that Blender is killed. Each Blender keeps a record of its own.

Real processes: this one is the person's second Blender, the children are the others."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import glob
import shutil
import signal
import subprocess
import time

import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime, selfcheck
from hindsight.core import journal
from tests import test_bl_recovery as R

TMP = R.TMP


def wait_for(name, process=None, seconds=90):
    """A file the other process writes when it is done with something."""
    end = time.monotonic() + seconds
    while not os.path.exists(name):
        assert process is None or process.poll() is None, f"the other Blender ended early: {process.returncode}"
        assert time.monotonic() < end, f"{os.path.basename(name)} never came"
        time.sleep(0.05)


def say(name):
    with open(name, "w"):
        pass


def child(role, path):
    """first: saves two steps, makes three more, and one more when asked. second: opens the file and makes one."""
    H.fresh()
    R.SETTINGS.crash_recovery = "INTERRUPTED"
    if role == "second":
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 2, R.seqs(ob)
        H.enter(ob, "SCULPT")
        R.stroke(ob, 70, {})
    else:
        ob = H.make_mesh(1500, name=R.NAME)
        H.enter(ob, "SCULPT")
        for s in range(2):
            R.stroke(ob, 10 + s, {})
        runtime.set_global(bpy.context, role == "first_global")
        R.save(ob, path)
        for s in range(3):
            R.stroke(ob, 20 + s, {})
        say(path + ".ready")
        wait_for(path + ".more")
        R.stroke(ob, 30, {})
    persistence.current_journal().flush()
    say(path + "." + role)
    time.sleep(100)                  # killed long before; never left behind


def python(script, *args):
    exe = bpy.app.binary_path        # empty in the bpy module
    if exe:
        return subprocess.Popen([exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", script, "--", *args])
    # the python.exe of a venv on Windows only starts the real one, which then outlives kill() for a moment and still
    # holds the crash record: start the real one, as multiprocessing does
    return subprocess.Popen([getattr(sys, "_base_executable", sys.executable) if os.name == "nt" else sys.executable,
                             script, *args], env={**os.environ, "__PYVENV_LAUNCHER__": sys.executable})


def start(role, path):
    return python(os.path.abspath(__file__), "child", role, path)


def forget(path):
    """Windows holds a file of a killed process a moment longer (WinError 32)."""
    for left in range(50, -1, -1):
        try:
            return os.remove(path)
        except FileNotFoundError:
            return None
        except PermissionError:
            if not left:
                raise
            time.sleep(0.1)


def kill(process, path=None):
    process.kill()
    process.wait(60)
    ours = persistence.current_journal()
    if path and ours and os.path.samefile(ours.path, persistence.journal_path(path, False)):
        return          # this process holds it, not the dead one
    end = time.monotonic() + 30
    while path and journal.held(persistence.journal_path(path, False)):      # Windows frees a dead process's lock a moment later
        assert time.monotonic() < end, "the record is still held"
        time.sleep(0.01)


def record(path):
    with open(persistence.journal_path(path), "rb") as fh:
        return fh.read()


def two_blenders(role):
    R.setup()
    path = os.path.join(TMP, role + ".blend")
    first = start(role, path)
    second = None
    try:
        wait_for(path + ".ready", first)
        was = record(path)
        # the first one lives: nothing of its unsaved work here, nothing about a crash, its record as it was
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 2, ("steps of a living Blender", R.seqs(ob))
        assert not R.notes(), R.notes()
        assert record(path) == was
        H.fresh()
        # another one works in the file and is killed: its step comes back, still nothing of the first one's
        second = start("second", path)
        wait_for(path + ".second", second)
        kill(second)
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 3, ("the killed one's step", R.seqs(ob))
        H.enter(ob, "SCULPT")
        R.stroke(ob, 71, {})
        H.fresh()
        assert record(path) == was
        # the first one goes on, and is killed: all of its steps come back, the one made after that too
        say(path + ".more")
        wait_for(path + "." + role, first)
        kill(first)
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 6, ("the first one's steps", R.seqs(ob))
        # saved: every record is let go, the next opening has nothing to say
        R.save(ob, path)
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 6 and not R.notes(), (R.seqs(ob), R.notes())
    finally:
        for process in (first, second):
            if process is not None:
                process.kill()


def frozen(role):
    """The first Blender hangs or shows its crash dialog: it lives, and does nothing any more. The person goes on in a
    second one, saves there, and ends the first one after that."""
    R.setup()
    path = os.path.join(TMP, "frozen_" + role + ".blend")
    first = start(role, path)
    said, info = [], runtime.log.info
    runtime.log.info = lambda text, *a: (said.append(text), info(text, *a))
    elsewhere = lambda: [t for t in said if "another Blender" in t]
    try:
        wait_for(path + ".ready", first)
        if hasattr(signal, "SIGSTOP"):
            first.send_signal(signal.SIGSTOP)
        was = record(path)
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 2, R.seqs(ob)
        assert elsewhere() == [persistence.ELSEWHERE_TEXT.format(n=3, s="s", them="them")], said
        assert not R.notes(), ("a lasting note", R.notes())
        shutil.copyfile(path, path + ".before")
        H.enter(ob, "SCULPT")
        R.stroke(ob, 70, {})
        R.save(ob, path)
        assert record(path) == was, "the second one's save touched the first one's record"
        # opened again while the first one still hangs: its steps fit the save before, closing it brings nothing back
        said.clear()
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 3 and not elsewhere() and not R.notes(), (R.seqs(ob), said, R.notes())
        assert record(path) == was
        kill(first)
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 3, R.seqs(ob)
        assert [t for t in R.notes() if persistence.OTHER_SAVE_TEXT in t], R.notes()
        kept = aside(path)
        assert len(kept) == 1, kept
        with open(kept[0], "rb") as fh:
            assert fh.read() == was, "the record is not as the first one left it"
        # said once; and with the save it belongs to back in its place, its steps are back too
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 3 and not R.notes(), (R.seqs(ob), R.notes())
        H.fresh()
        shutil.copyfile(path + ".before", path)
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 5, ("the kept steps", R.seqs(ob))
    finally:
        runtime.log.info = info
        first.kill()


def aside(path):
    return glob.glob(glob.escape(persistence.journal_path(path)[:-4]) + "-kept*.hsj")


@contextlib.contextmanager
def status_bar():
    """What the status bar is told, and for how many seconds, by a Blender with a window."""
    class Over:
        def __init__(self, under, **over):
            self.__dict__.update(over, under=under)

        def __getattr__(self, name):
            return getattr(self.under, name)
    said = []
    real = persistence.bpy, selfcheck.flash_status, runtime.flash_status
    persistence.bpy = Over(bpy, app=Over(bpy.app, background=False))
    selfcheck.flash_status = runtime.flash_status = lambda text, seconds=12.0: said.append((text, seconds))
    try:
        yield said
    finally:
        persistence.bpy, selfcheck.flash_status, runtime.flash_status = real


def two_saves(tag):
    """Saved twice, a step after the second save, killed; then the first save is put back under the file's name. The
    second one is path + ".after"."""
    R.setup()
    ob, after, path = R.start(tag, 2)
    R.save(ob, path)
    shutil.copyfile(path, path + ".before")
    R.save(ob, path)
    R.stroke(ob, 20, after)
    persistence._close_journal()                  # killed
    H.fresh()
    shutil.copyfile(path, path + ".after")
    shutil.copyfile(path + ".before", path)
    return path


def test_the_status_bar_says_that_steps_are_kept_and_that_they_are_back():
    """Both messages where a person looks, as long as the others. Without the second one the next stroke replaces the
    steps that came back, and nobody knew of them."""
    path = two_saves("bar")
    with status_bar() as said:
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 2 and len(aside(path)) == 1, (R.seqs(ob), aside(path))
        assert said == [("Hindsight: " + persistence.OTHER_SAVE_TEXT, 15.0)], said
        H.fresh()
        shutil.copyfile(path + ".after", path)
        said.clear()
        ob = R.interrupt(path)
        back = runtime.FOUND_TEXT.format("1 unsaved step of this file was", "it")
        h = runtime.history_of(ob)
        assert (len(h.entries), h.cursor) == (3, 2), (len(h.entries), h.cursor)
        assert said == [(back, 15.0)] and R.notes() == [back], (said, R.notes())
        # the Blender they came back in is killed: from here on it is known who wrote the record
        persistence._close_journal()
        H.fresh()
        said.clear()
        shown, runtime.show_recovered = runtime.show_recovered, said.append
        try:
            ob = R.interrupt(path)
        finally:
            runtime.show_recovered = shown
        assert len(R.seqs(ob)) == 3 and len(said) == 1 and len(said[0]) == 1, (R.seqs(ob), said)


def test_steps_set_aside_are_told_when_a_later_session_of_the_save_comes_first():
    """An older Hindsight couldn't read a crash record and set it aside, and somebody worked on there (#637): those steps
    come back, and a note says once where the first ones are."""
    R.setup()
    ob, after, path = R.start("first_session", 2)
    R.save(ob, path)
    R.stroke(ob, 20, after)
    persistence._close_journal()                  # killed
    persistence._set_aside(path, persistence.journal_path(path))
    H.fresh()
    R.SETTINGS.crash_recovery = "LAST_SAVED"           # goes on from the file, in a record of its own
    ob = R.interrupt(path)
    H.enter(ob, "SCULPT")
    R.stroke(ob, 70, {})
    persistence._close_journal()                  # killed
    R.setup()
    ob = R.interrupt(path)
    assert len(R.seqs(ob)) == 3 and R.notes().count(persistence.TWO_LEFT_TEXT) == 1, (R.seqs(ob), R.notes())
    persistence._close_journal()                  # killed
    H.fresh()
    ob = R.interrupt(path)
    assert len(R.seqs(ob)) == 3 and len(aside(path)) == 1, (R.seqs(ob), aside(path))
    assert persistence.TWO_LEFT_TEXT not in R.notes(), "told twice"


def test_a_second_blender_is_told_of_steps_in_a_record_that_came_back():
    """The kept steps are back in one Blender, which goes on with them: a second one hears of it as of any other."""
    path = two_saves("told")
    R.interrupt(path)
    H.fresh()
    shutil.copyfile(path + ".after", path)
    ob = R.interrupt(path)
    H.enter(ob, "SCULPT")
    runtime.goto(bpy.context, 3)
    R.stroke(ob, 70, {})
    persistence.current_journal().flush()
    first, sid = dict(persistence._J), persistence._J["sid"]
    assert first["journal"].path == aside(path)[0], first["journal"].path
    with open(aside(path)[0], "rb") as fh:
        was = fh.read()
    said, info = [], runtime.log.info
    runtime.log.info = lambda text, *a: (said.append(text), info(text, *a))
    # its lock is held on, so for whoever opens the file now it is another living Blender
    persistence._J.update(journal=None, path=None, hold=None, sure=False, sid="second")
    try:
        ob = R.interrupt(path)
        with open(aside(path)[0], "rb") as fh:
            assert len(R.seqs(ob)) == 2 and fh.read() == was, R.seqs(ob)
        assert [t for t in said if "another Blender" in t] == [
            persistence.ELSEWHERE_TEXT.format(n=2, s="s", them="them")], said
    finally:
        runtime.log.info = info
        persistence._close_journal()
        first["journal"].close()
        os.close(first["hold"])
        persistence._J["sid"] = sid


def test_two_blenders_never_keep_a_record_under_the_same_name():
    """Another Blender takes the name in the moment after this one found it free: both records are there afterwards."""
    path = two_saves("same_name")
    was = record(path)
    other = persistence.journal_path(path)[:-4] + "-kept1.hsj"
    with open(other, "wb") as fh:
        fh.write(b"steps of the other one")
    real = os.path.exists
    os.path.exists = lambda p: p != other and real(p)
    try:
        R.interrupt(path)
    finally:
        os.path.exists = real
    kept = []
    for p in sorted(aside(path)):
        with open(p, "rb") as fh:
            kept.append(fh.read())
    assert kept == [b"steps of the other one", was], [len(k) for k in kept]


def test_a_record_that_cannot_be_renamed_is_left_as_it_is():
    """Steps of another save, and another program (a virus scanner) holds the record: not one byte of it goes."""
    R.setup()
    ob, after, path = R.start("no_rename", 2)
    R.save(ob, path)
    shutil.copyfile(path, path + ".before")
    R.save(ob, path)
    R.stroke(ob, 20, after)
    persistence._close_journal()                  # killed
    was = record(path)
    H.fresh()
    shutil.copyfile(path, path + ".after")
    shutil.copyfile(path + ".before", path)
    real = os.rename, os.replace

    def rename(a, b):
        raise PermissionError(13, "used by another program", a)
    os.rename = os.replace = rename
    try:
        ob = R.interrupt(path)
    finally:
        os.rename, os.replace = real
    assert not aside(path), "an empty record was left behind"
    assert len(R.seqs(ob)) == 2 and persistence.OTHER_SAVE_TEXT in R.notes(), (R.seqs(ob), R.notes())
    assert record(path) == was, "the record was not left as it was"
    H.enter(ob, "SCULPT")
    R.stroke(ob, 70, {})
    assert record(path) == was, "a new step went into it"
    H.fresh()
    shutil.copyfile(path + ".after", path)
    ob = R.interrupt(path)
    assert len(R.seqs(ob)) == 3, ("the steps with their save back in its place", R.seqs(ob))


def test_save_as_away_and_back_keeps_the_first_ones_record():
    """The second Blender saves under another name, the first one ends, the second one saves over the first name."""
    R.setup()
    path = os.path.join(TMP, "back.blend")
    first = start("first", path)
    try:
        wait_for(path + ".ready", first)
        was = record(path)
        ob = R.interrupt(path)
        R.save(ob, path + "2.blend")
        kill(first)
        R.save(ob, path)
        assert record(path) == was, "saving over the file touched the first one's record"
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 2 and persistence.OTHER_SAVE_TEXT in R.notes(), (R.seqs(ob), R.notes())
        assert len(aside(path)) == 1
        with open(aside(path)[0], "rb") as fh:
            assert fh.read() == was
    finally:
        first.kill()


def test_save_as_away_and_back_alone_says_nothing():
    """One Blender: its own steps are in the file it saved. The file it left by Save As was not left by a crash."""
    R.setup()
    ob, after, path = R.start("alone", 2)
    R.save(ob, path)
    R.stroke(ob, 20, after)
    R.save(ob, path + "2.blend")
    shutil.copyfile(path, path + "3.blend")
    recs = persistence.journal.headers(persistence.journal_path(path))
    assert persistence._was_left(recs), ("the file left by Save As looks like a crash", recs[-1])
    R.save(ob, path)
    ob = R.interrupt(path)
    assert len(R.seqs(ob)) == 3 and not R.notes() and not aside(path), (R.seqs(ob), R.notes(), aside(path))


def test_a_frozen_blender_keeps_its_steps_and_the_second_one_is_told():
    frozen("first")


def test_a_frozen_blender_keeps_its_steps_and_the_second_one_is_told_with_global_history():
    frozen("first_global")


def test_second_blender_leaves_the_first_ones_record_alone():
    two_blenders("first")


def test_second_blender_leaves_the_first_ones_record_alone_with_global_history():
    two_blenders("first_global")


def test_record_nobody_can_vouch_for_says_nothing_of_a_crash():
    """No lock on this file system, or a record another computer wrote (synced folder): the steps come back as they
    always did and are announced, without a word about a crash that may not have happened."""
    for how in ("no locks", "other computer"):
        R.setup()
        ob, after, path = R.start(how.replace(" ", "_"), 2)
        R.save(ob, path)
        R.stroke(ob, 20, after)
        persistence._close_journal()              # no "left": a crash, or a Blender that still writes it
        lock = persistence.journal_path(path) + ".lock"
        assert os.path.getsize(lock)
        real = persistence.journal._lock
        if how == "no locks":
            persistence.journal._lock = lambda fd: None
        else:
            with open(lock, "w") as fh:
                fh.write("another computer")
        try:
            with status_bar():
                ob = R.interrupt(path)
        finally:
            persistence.journal._lock = real
        assert len(R.seqs(ob)) == 3, (how, R.seqs(ob))
        assert persistence._J["sure"] is False, how
        assert R.notes() == [runtime.FOUND_TEXT.format("1 unsaved step of this file was", "it")], (how, R.notes())


if __name__ == "__main__":
    if "child" in sys.argv:
        shutil.rmtree(TMP, ignore_errors=True)
        child(sys.argv[-2], sys.argv[-1])
        sys.exit()
    try:
        for f in (test_second_blender_leaves_the_first_ones_record_alone,
                  test_second_blender_leaves_the_first_ones_record_alone_with_global_history,
                  test_a_frozen_blender_keeps_its_steps_and_the_second_one_is_told,
                  test_a_frozen_blender_keeps_its_steps_and_the_second_one_is_told_with_global_history,
                  test_the_status_bar_says_that_steps_are_kept_and_that_they_are_back,
                  test_steps_set_aside_are_told_when_a_later_session_of_the_save_comes_first,
                  test_a_second_blender_is_told_of_steps_in_a_record_that_came_back,
                  test_two_blenders_never_keep_a_record_under_the_same_name,
                  test_a_record_that_cannot_be_renamed_is_left_as_it_is,
                  test_save_as_away_and_back_keeps_the_first_ones_record,
                  test_save_as_away_and_back_alone_says_nothing,
                  test_record_nobody_can_vouch_for_says_nothing_of_a_crash):
            H.run(f)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
