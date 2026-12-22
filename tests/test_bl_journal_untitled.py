"""#402: a file that was never saved, brought back with Blender's File > Recover > Auto Save or Last Session: its steps
come back from the crash journal, each at its shape."""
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
import tests.test_bl_journal_sessions as S
from hindsight.bl import persistence, runtime
from hindsight.core.types import SETTINGS

C = bpy.context


def autosave(path):
    """What Blender's autosave and quit.blend hold: the session as it is, written with no save handler run."""
    hl = bpy.app.handlers
    held = [(lst, list(lst)) for lst in (hl.save_pre, hl.save_post)]
    for lst, _f in held:
        lst.clear()
    try:
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    finally:
        for lst, fns in held:
            lst.extend(fns)


def child(folder, saved_at, how):
    """A new file, five strokes and an autosave after stroke `saved_at` ("5e": before Hindsight recorded stroke 5)."""
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    ob = H.make_mesh(400, name="A")
    shapes = [S.co(ob)]
    auto = os.path.join(folder, "quit.blend" if how == "quit" else f"{os.getpid()}_autosave.blend")
    seed = os.getpid() * 10          # two Blenders make different strokes
    for i in range(1, 6):
        if saved_at == f"{i}e":
            H.fake_stroke(ob, seed + i, n=40)
            shapes.append(S.co(ob))
            autosave(auto)
            assert H.commit(ob) is not None
        else:
            S.stroke(ob, seed + i, shapes)
        if saved_at == str(i):
            autosave(auto)
    persistence.drain_journal_writer()
    np.save(os.path.join(folder, "tmp.npy"), np.array(shapes))
    with open(os.path.join(folder, "pid"), "w") as f:
        f.write(f"{os.getpid()} {auto}")
    os.replace(os.path.join(folder, "tmp.npy"), os.path.join(folder, "shapes.npy"))
    if how == "quit":
        S.obj_mode()
        persistence.unregister()        # as Blender does when it quits
        sys.exit()
    time.sleep(600)


class Untitled:
    """Another Blender with five strokes in a file it never saved."""

    def __init__(self, saved_at="5", how="kill"):
        folder = tempfile.mkdtemp(dir=S.TMP)
        exe, me = bpy.app.binary_path, os.path.abspath(__file__)
        cmd = [exe, "-b", "--factory-startup", "--python", me, "--"] if exe else [sys.executable, me, "--"]
        self.proc = subprocess.Popen([*cmd, "child", folder, saved_at, how], stdout=subprocess.DEVNULL)
        end, done = time.time() + 120, os.path.join(folder, "shapes.npy")
        while not os.path.exists(done):
            if self.proc.poll() is not None or time.time() > end:
                self.proc.kill()
                raise AssertionError(f"the other Blender made no strokes ({self.proc.returncode})")
            time.sleep(0.05)
        self.shapes = list(np.load(done))
        with open(os.path.join(folder, "pid")) as f:
            pid, self.auto = f.read().split(" ", 1)
        self.pid = int(pid)
        if how == "quit":
            self.proc.wait()

    def kill(self):
        if self.proc.poll() is None:
            os.kill(self.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        self.proc.wait()
        return self


def recovered(auto, shapes, at, steps=5):
    """Recover `auto`: the file opens at the shape of step `at`, with `steps` steps, each at its shape."""
    bpy.ops.wm.recover_auto_save(filepath=auto)
    said = [t for _s, t in runtime.load_notes]
    ob = bpy.data.objects["A"]
    assert np.array_equal(S.co(ob), shapes[at]), f"the file did not open at the shape of step {at}"
    h = runtime.history_of(ob)
    n = len(h.entries) if h is not None else 0
    assert n == steps, f"{n} of {steps} steps came back; said {said}"
    assert h.cursor == at, f"the history stands at step {h.cursor}, the file at {at}"
    assert S.play(shapes) == steps


def fresh():
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"


def test_recover_auto_save_after_a_kill():
    fresh()
    o = Untitled().kill()
    recovered(o.auto, o.shapes, 5)


def test_recover_last_session_after_quitting():
    fresh()
    o = Untitled(how="quit")
    recovered(o.auto, o.shapes, 5)


def test_an_autosave_older_than_the_last_strokes():
    fresh()
    o = Untitled("3").kill()
    recovered(o.auto, o.shapes, 3)


def test_an_autosave_just_before_the_stroke_was_recorded():
    """Blender holds its autosave back while a stroke runs and writes it 10 ms after, often before Hindsight's step."""
    fresh()
    for at in (3, 5):
        o = Untitled(f"{at}e").kill()
        recovered(o.auto, o.shapes, at)


def test_two_blenders_get_their_own_steps():
    fresh()
    a, b = Untitled().kill(), Untitled()
    try:
        recovered(a.auto, a.shapes, 5)
        recovered(b.auto, b.shapes, 5)        # b still runs
    finally:
        b.kill()
    recovered(b.auto, b.shapes, 5)            # and it kept its own


def test_a_second_crash_brings_all_steps_back():
    fresh()
    o = Untitled().kill()
    recovered(o.auto, o.shapes, 5)
    shapes, ob = list(o.shapes), bpy.data.objects["A"]
    S.stroke(ob, 7, shapes)
    auto = os.path.join(os.path.dirname(o.auto), f"{os.getpid()}_autosave.blend")
    autosave(auto)
    S.crash()
    fresh()
    recovered(auto, shapes, 6, steps=6)


def test_a_history_that_is_gone_is_said():
    """The user started a new file and threw this one away: its steps stay away (#335), and one note says so."""
    fresh()
    ob = H.make_mesh(400, name="A")
    shapes = [S.co(ob)]
    S.stroke(ob, 1, shapes)
    auto = os.path.join(tempfile.mkdtemp(dir=S.TMP), f"{os.getpid()}_autosave.blend")
    autosave(auto)
    S.obj_mode()
    bpy.ops.wm.read_homefile(use_empty=True)
    persistence.wait_removals()
    bpy.ops.wm.recover_auto_save(filepath=auto)
    assert runtime.history_of(bpy.data.objects["A"]) is None
    assert len(runtime.load_notes) == 1, runtime.load_notes


if __name__ == "__main__":
    if "child" in sys.argv:
        child(*sys.argv[sys.argv.index("child") + 1:])
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(S.TMP, ignore_errors=True)
    H.finish()
