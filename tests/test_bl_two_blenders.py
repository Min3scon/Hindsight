"""The same file open in two Blenders (#496, #333): the crash record a living Blender writes is left alone by the other
one, and comes back once that Blender is killed. Each Blender keeps a record of its own.

Real processes: this one is the person's second Blender, the children are the others."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import subprocess
import time

import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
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


def start(role, path):
    exe = bpy.app.binary_path        # empty in the bpy module
    cmd = [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", os.path.abspath(__file__), "--"] \
        if exe else [sys.executable, os.path.abspath(__file__)]
    return subprocess.Popen([*cmd, "child", role, path])


def kill(process):
    process.kill()
    process.wait(60)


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
        assert R.notes() == [persistence.ALSO_OPEN_TEXT], R.notes()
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
        assert persistence.ALSO_OPEN_TEXT not in R.notes(), R.notes()
        # saved: every record is let go, the next opening has nothing to say
        R.save(ob, path)
        ob = R.interrupt(path)
        assert len(R.seqs(ob)) == 6 and not R.notes(), (R.seqs(ob), R.notes())
    finally:
        for process in (first, second):
            if process is not None:
                process.kill()


def test_second_blender_leaves_the_first_ones_record_alone():
    two_blenders("first")


def test_second_blender_leaves_the_first_ones_record_alone_with_global_history():
    two_blenders("first_global")


def test_record_nobody_can_vouch_for_says_nothing_of_a_crash():
    """No lock on this file system, or a record another computer wrote (synced folder): the steps come back as they
    always did, and nothing is said about a crash that may not have happened."""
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
            ob = R.interrupt(path)
        finally:
            persistence.journal._lock = real
        assert len(R.seqs(ob)) == 3, (how, R.seqs(ob))
        assert persistence._J["sure"] is False, how
        assert not R.notes(), (how, R.notes())


if __name__ == "__main__":
    if "child" in sys.argv:
        shutil.rmtree(TMP, ignore_errors=True)
        child(sys.argv[-2], sys.argv[-1])
        sys.exit()
    try:
        for f in (test_second_blender_leaves_the_first_ones_record_alone,
                  test_second_blender_leaves_the_first_ones_record_alone_with_global_history,
                  test_record_nobody_can_vouch_for_says_nothing_of_a_crash):
            H.run(f)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
