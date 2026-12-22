# SPDX-License-Identifier: GPL-3.0-or-later
"""Attack on files (KEY brk-files): a history must survive whatever happens to its .blend.

The oracle is independent of Hindsight: vertex coordinates read with foreach_get before each save or kill,
kept in .npy files. A case fails when a step is missing or plays back another shape and no note says so.
Child processes (`-- child ...`) are real second Blenders, killed for real.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import contextlib
import glob
import json
import random
import shutil
import stat
import subprocess
import tempfile
import time
import traceback

import bpy
import numpy as np

import tests.harness as H
import tests.runner as R
from hindsight.bl import guard, persistence, runtime
from hindsight.core.types import SETTINGS

C = bpy.context
summary = []                                    # printed last: the log's tail holds every result
SEED = int(os.environ.get("BRK_SEED", "1"))


def co(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a


def obj_mode():
    ob = C.view_layer.objects.active
    if ob is not None and ob.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def stroke(ob, seed, shapes, log=None):
    """One stroke; the shape after it goes to `shapes`, and to disk before the step is recorded (a kill
    in between leaves one shape too many, never one too few)."""
    if ob.mode != "SCULPT":
        H.enter(ob, "SCULPT")
    H.fake_stroke(ob, seed, n=40)
    shapes.append(co(ob))
    if log:
        with open(os.path.join(log, f"{len(shapes) - 1:04d}.npy"), "wb") as fh:
            np.save(fh, shapes[-1])
            fh.flush()
            os.fsync(fh.fileno())
    assert H.commit(ob) is not None


def start(name="A", n=400):
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    ob = H.make_mesh(n, name=name)
    return ob, [co(ob)]


def save(path, **kw):
    obj_mode()
    return bpy.ops.wm.save_as_mainfile(filepath=path, **kw)


def crash():
    """The session ends without a save: only what the journal already holds is left."""
    obj_mode()
    persistence.drain_journal_writer()
    persistence._close_journal()


def opened(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    return [t for _s, t in runtime.load_notes]


def steps(name="A"):
    h = runtime.history_of(bpy.data.objects[name])
    return len(h.entries) if h is not None else 0


def play(shapes, name="A"):
    """The number of steps, after playing every position against the oracle's shapes."""
    obj_mode()
    ob = bpy.data.objects[name]
    C.view_layer.objects.active = ob
    n = steps(name)
    assert n < len(shapes), f"{n} steps, only {len(shapes) - 1} were made"
    for i in list(range(n, -1, -1)) + [n]:
        runtime.goto(C, i)
        assert np.array_equal(co(ob), shapes[i]), f"position {i} of {n} is not the shape the user had there"
    return n


def tmp():
    return tempfile.mkdtemp(prefix="hs_brk_")


# ------------------------------------------------------------------------------- one session
def test_save_copy_of_an_unsaved_session_holds_only_its_own_steps():
    d = tmp()
    ob, sh = start()
    stroke(ob, 1, sh)
    save(os.path.join(d, "copy.blend"), copy=True)
    stroke(ob, 2, sh)
    stroke(ob, 3, sh)
    save(os.path.join(d, "main.blend"))
    said = opened(os.path.join(d, "copy.blend"))
    n = play(sh)
    assert n == 1, f"the copy was saved with 1 step and opens with {n}; notes {said}"


def test_older_copy_opened_between_keeps_the_unsaved_steps():
    d = tmp()
    p = os.path.join(d, "a.blend")
    ob, sh = start()
    stroke(ob, 1, sh)
    save(p)
    old = os.path.join(d, "old")
    shutil.copyfile(p, old)
    stroke(ob, 2, sh)
    save(p)
    stroke(ob, 3, sh)
    stroke(ob, 4, sh)
    crash()
    new = os.path.join(d, "new")
    shutil.copyfile(p, new)
    shutil.copyfile(old, p)                     # git checkout of the older version, looked at, and back
    said_old = opened(p)
    assert play(sh) == 1
    persistence._close_journal()
    shutil.copyfile(new, p)
    said = opened(p)
    n = play(sh)
    assert n == 4, f"4 steps before, {n} after; older copy said {said_old}; newer one back said {said}"


def moved(rename):
    d = tmp()
    p = os.path.join(d, "a.blend")
    ob, sh = start()
    stroke(ob, 1, sh)
    save(p)
    stroke(ob, 2, sh)
    crash()
    said = opened(rename(p))
    n = play(sh)
    assert n == 2 or said, f"{n} of 2 steps came back and nothing was said"


def test_renamed_after_a_crash():
    moved(lambda p: shutil.move(p, p.replace("a.blend", "b.blend")))


def test_folder_moved_after_a_crash():
    def go(p):
        d = os.path.dirname(p)
        shutil.move(d, d + "_moved")
        return os.path.join(d + "_moved", "a.blend")
    moved(go)


def test_path_in_other_case_after_a_crash():
    if os.name != "nt":
        raise R.Skip("Windows paths only")
    moved(lambda p: p.swapcase())


def test_save_as_over_a_file_with_its_own_history():
    d = tmp()
    b = os.path.join(d, "b.blend")
    ob, sb = start()
    for s in (11, 12, 13):
        stroke(ob, s, sb)
    save(b)
    stroke(ob, 14, sb)
    crash()
    ob, sa = start()
    stroke(ob, 1, sa)
    save(os.path.join(d, "a.blend"))
    stroke(ob, 2, sa)
    save(b)
    stroke(ob, 3, sa)
    crash()
    assert opened(b) == [] and play(sa) == 3
    crash()
    opened(b + "1")                             # Blender's own backup is the overwritten file
    assert play(sb) == 3


def test_append_and_link_from_a_file_of_the_same_origin():
    d = tmp()
    a, b = os.path.join(d, "a.blend"), os.path.join(d, "b.blend")
    ob, sa = start()
    stroke(ob, 1, sa)
    save(a)
    sb = list(sa)
    save(b)
    stroke(ob, 22, sb)
    stroke(ob, 23, sb)
    save(b)
    opened(a)
    stroke(bpy.data.objects["A"], 2, sa)
    save(a)
    opened(b)
    for link in (False, True):
        with bpy.data.libraries.load(a, link=link) as (src, dst):
            dst.objects = ["A"]
        got = dst.objects[0]
        C.scene.collection.objects.link(got)
        assert np.array_equal(co(got), sa[2])
    # the appended copy is a new object: a stroke on the file's own A still goes to A's history
    own = next(o for o in bpy.data.objects if o.library is None and np.array_equal(co(o), sb[3]))
    name = own.name
    stroke(own, 24, sb)
    save(b)
    said = opened(b)
    n = play(sb, name)
    assert n == 4, f"4 steps made, {n} there; notes {said}"


def test_append_everything_from_an_unrelated_file_with_history():
    d = tmp()
    a, b = os.path.join(d, "a.blend"), os.path.join(d, "b.blend")
    ob, sa = start("A", 300)
    for s in (1, 2):
        stroke(ob, s, sa)
    save(a)
    ob, sb = start("B", 500)
    stroke(ob, 11, sb)
    save(b)
    stroke(ob, 12, sb)
    obj_mode()
    with bpy.data.libraries.load(a) as (src, dst):      # Hindsight's own Text comes along too
        dst.objects, dst.scenes, dst.texts = list(src.objects), list(src.scenes), list(src.texts)
    got = next(o for o in dst.objects if o.name.startswith("A"))
    if C.scene.collection.objects.get(got.name) is None:
        C.scene.collection.objects.link(got)
    name, sa = got.name, [co(got)]
    for how in ("save", "crash"):
        for nm, sh, s in (("B", sb, 13), (name, sa, 3)):
            obj_mode()
            C.view_layer.objects.active = bpy.data.objects[nm]
            stroke(bpy.data.objects[nm], s + 50 * (how == "crash"), sh)
        if how == "save":
            save(b)
        else:
            crash()
        said = opened(b)
        n = play(sb, "B"), play(sa, name)
        assert n == (len(sb) - 1, len(sa) - 1) and said == [], (how, n, len(sb) - 1, len(sa) - 1, said)


def test_compression_switched_between_saves():
    p = os.path.join(tmp(), "a.blend")
    ob, sh = start()
    for i in range(4):
        stroke(ob, i, sh)
        save(p, compress=bool(i % 2))
    stroke(ob, 9, sh)
    crash()
    assert opened(p) == [] and play(sh) == 5


def odd_path(folder, name):
    d = os.path.join(tmp(), folder)
    os.makedirs(d)
    p = os.path.join(d, name)
    ob, sh = start()
    stroke(ob, 1, sh)
    try:
        save(p)
    except RuntimeError as e:
        raise R.Skip(f"Blender itself can't save there: {e}") from None
    stroke(ob, 2, sh)
    save(p)
    stroke(ob, 3, sh)
    crash()
    said = opened(p)
    n = play(sh)
    assert n == 3 and said == [], (n, said)


def test_path_with_spaces_and_emoji():
    odd_path("my \u00e9t\u00e9 \U0001F98A files", "f\u00f6x \U0001F98A two.blend")


def test_path_over_250_characters():
    odd_path(os.path.join("d" * 100, "e" * 100), "f" * 60 + ".blend")


def flip_result(q, d, hindsight):
    """What a Blender of its own says about a flipped file (None: it crashed). d holds the oracle's shapes."""
    out = os.path.join(d, "out.json")
    if os.path.exists(out):
        os.remove(out)
    with open(os.path.join(d, "err.txt"), "wb") as err:
        child("flip", q, d, hindsight, err=err).wait(timeout=120)
    if not os.path.exists(out):
        return None
    with open(out, encoding="utf-8") as fh:
        return json.load(fh)


def run_flip(q, d, hindsight):
    H.fresh(register=hindsight == "on")
    got = {"mesh": False, "n": 0, "said": [], "error": ""}
    sh = [np.load(f) for f in sorted(glob.glob(os.path.join(d, "*.npy")))]
    try:
        said = opened(q)
        got["mesh"] = "A" in bpy.data.objects and np.array_equal(co(bpy.data.objects["A"]), sh[-1])
    except RuntimeError:
        said = []
    if got["mesh"] and hindsight == "on":
        got["said"] = said
        try:
            got["n"] = n = steps()
            # steps dropped with a note are the oldest: what is left ends at the saved shape
            play(sh[len(sh) - 1 - n:] if said else sh)
        except Exception as e:
            got["error"] = f"{type(e).__name__}: {e}"
    with open(os.path.join(d, "out.tmp"), "w", encoding="utf-8") as fh:
        json.dump(got, fh)
    os.replace(os.path.join(d, "out.tmp"), os.path.join(d, "out.json"))
    os._exit(0)


def test_flipped_bytes_never_change_a_step_silently():
    d = tmp()
    p, q = os.path.join(d, "a.blend"), os.path.join(d, "q.blend")
    ob, sh = start()
    for i in range(6):
        stroke(ob, i, sh)
    save(p, compress=False)
    with open(p, "rb") as fh:
        raw = fh.read()
    at0 = raw.find(b"hindsight_parts")
    rng, bad, opened_n = random.Random(SEED), [], 0
    for i, a in enumerate(sh):
        np.save(os.path.join(d, f"{i:04d}.npy"), a)
    with open(q, "wb") as fh:
        fh.write(raw)
    whole = flip_result(q, d, "on")
    assert whole and whole["n"] == 6 and not whole["said"] and not whole["error"], f"not flipped at all: {whole}"
    for k in range(40):
        at = rng.randrange(at0, len(raw) - 200) if k % 3 else rng.randrange(200, len(raw))
        data = bytearray(raw)
        data[at] ^= 1 << rng.randrange(8)
        with open(q, "wb") as fh:
            fh.write(data)
        got = flip_result(q, d, "on")
        if got is None and flip_result(q, d, "off") is not None:
            flip_result(q, d, "on")
            with open(os.path.join(d, "err.txt"), encoding="utf-8", errors="replace") as fh:
                bad.append((at, "Blender crashes on it with Hindsight on, not with it off: " + fh.read()[:350]))
        if not got or not got["mesh"]:
            continue                            # Blender crashes or won't open it, or the flip hit the mesh itself
        opened_n += 1
        if got["error"]:
            bad.append((at, f"{got['n']} of 6 steps, {got['error']}; notes {got['said']}"))
        elif got["n"] != 6 and not got["said"]:
            bad.append((at, f"{got['n']} of 6 steps, nothing said"))
    print(f"  {opened_n} flipped files opened with their mesh intact")
    assert opened_n and not bad, bad


def run_cut(p, q, log):
    """Unsaved steps on p, then the cut file q is opened; the session on p must come through it."""
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    got = {"opened": False, "n": 0, "said": [], "error": "", "back": -1}
    try:
        opened(p)
        sh = on_disk(log)
        stroke(bpy.data.objects["A"], 101, sh)
        obj_mode()
        try:
            got["said"] = opened(q)
            got["opened"] = True
        except RuntimeError:
            stroke(bpy.data.objects["A"], 102, sh)
            crash()
            got["said"] = opened(p)
        got["n"] = play(sh)
        got["back"] = 1 if got["opened"] else len(sh) - 1       # the cut file itself was saved with one step
    except Exception as e:
        got["error"] = f"{type(e).__name__}: {e}"
    with open(os.path.join(log, "out.json"), "w", encoding="utf-8") as fh:
        json.dump(got, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os._exit(0)


def truncated(compress):
    """A .blend cut short (a copy that stopped, a full stick, a power cut) opened over a session with unsaved steps."""
    p, log = base()
    raw_p = os.path.join(os.path.dirname(p), "whole.blend")
    opened(p)
    save(raw_p, compress=compress)
    crash()
    H.fresh()
    with open(raw_p, "rb") as fh:
        raw = fh.read()
    bad = []
    for cut in (0, 7, len(raw) // 3, 2 * len(raw) // 3, len(raw) - 2000, len(raw) - 30):
        q = os.path.join(os.path.dirname(p), f"cut{cut}.blend")
        with open(q, "wb") as fh:
            fh.write(raw[:cut])
        out = os.path.join(log, "out.json")
        if os.path.exists(out):
            os.remove(out)
        mine = os.path.join(os.path.dirname(p), f"mine{cut}.blend")    # a path, so a journal, of its own
        shutil.copyfile(p, mine)
        code = child("cut", mine, q, log).wait(timeout=120)
        if not os.path.exists(out):
            bad.append((cut, f"Blender ended ({code})"))
            continue
        with open(out, encoding="utf-8") as fh:
            got = json.load(fh)
        summary.append(f"BRK note cut at {cut} of {len(raw)}: {got}")
        if got["error"] or not (got["n"] == got["back"] or got["said"]):
            bad.append((cut, got))
    assert not bad, bad


def test_truncated_file():
    truncated(False)


def test_truncated_compressed_file():
    truncated(True)


def refused(make_ro, undo_ro, d):
    """A save Blender refuses must leave the session, the file and the journal whole."""
    p = os.path.join(d, "a.blend")
    ob, sh = start()
    stroke(ob, 1, sh)
    save(p)
    stroke(ob, 2, sh)
    make_ro(p)
    try:
        try:
            save(p)
            refused_it = False
        except RuntimeError:
            refused_it = True
        print("  Blender refused the save:", refused_it)
        assert play(sh) == 2
        stroke(bpy.data.objects["A"], 3, sh)
        crash()
    finally:
        undo_ro(p)
    said = opened(p)
    n = play(sh)
    assert n == 3, f"{n} of 3; {said}"


def test_read_only_file():
    refused(lambda p: os.chmod(p, stat.S_IREAD), lambda p: os.chmod(p, stat.S_IREAD | stat.S_IWRITE), tmp())


def test_read_only_folder():
    if os.name == "nt" or os.geteuid() == 0:
        raise R.Skip("needs POSIX permissions and an ordinary user")
    refused(lambda p: os.chmod(os.path.dirname(p), 0o555), lambda p: os.chmod(os.path.dirname(p), 0o755), tmp())


@contextlib.contextmanager
def small_disk():
    """A 6 MB disk of its own; full(path) leaves no room on it, room(path) gives it back."""
    d = tmp()
    if os.name == "nt" or subprocess.run(["sudo", "-n", "mount", "-t", "tmpfs", "-o", "size=6m", "tmpfs", d],
                                         stderr=subprocess.DEVNULL).returncode:
        raise R.Skip("needs a small tmpfs (sudo)")
    fill = os.path.join(d, "fill")

    def full(_p=None):
        with open(fill, "wb", buffering=0) as fh:
            try:
                while fh.write(b"x" * 4096) == 4096:
                    pass
            except OSError:
                pass
    try:
        yield d, full, lambda _p=None: os.remove(fill)
    finally:
        subprocess.run(["sudo", "-n", "umount", "-l", d])


def test_disk_full():
    with small_disk() as (d, full, room):
        refused(full, room, d)


def journal_disk_full(save_after):
    """Only the crash journal's disk is full: the session goes on, and what a crash then loses is said."""
    p = os.path.join(tmp(), "a.blend")
    where = persistence.journal_dir
    with small_disk() as (jd, full, room):
        ob, sh = start()
        failed = guard.failed()
        persistence._close_journal()
        persistence.journal_dir = lambda: jd
        try:
            stroke(ob, 1, sh)
            save(p)
            stroke(ob, 2, sh)
            full()
            for i in range(20):                 # more than the slack of the journal's last block
                stroke(ob, 10 + i, sh)
            persistence.drain_journal_writer()
            told = [t for _s, t in runtime.load_notes] + [f[:3] for f in guard.failed() if f not in failed]
            assert play(sh) == 22
            room()
            if save_after:
                save(p)
                stroke(bpy.data.objects["A"], 50, sh)
            crash()
            said = opened(p)
            n = play(sh)
            summary.append(f"BRK note journal's disk full: {n} of {len(sh) - 1} came back; told while it was "
                           f"full: {told}; on opening: {said}")
            assert n == len(sh) - 1 or (said and not save_after), \
                f"{n} of {len(sh) - 1} came back; told while it was full: {told}; on opening: {said}"
        finally:
            persistence._close_journal()
            persistence.journal_dir = where


def test_journal_disk_full_then_a_crash():
    journal_disk_full(False)


def test_journal_disk_full_then_a_save_and_a_crash():
    journal_disk_full(True)


# ------------------------------------------------------------------------------- real processes
def child(*args, err=subprocess.DEVNULL):
    exe = bpy.app.binary_path
    me = os.path.abspath(__file__)
    cmd = [exe, "-b", "--factory-startup", "--python", me, "--"] if exe else [sys.executable, me, "--"]
    return subprocess.Popen(cmd + ["child", *map(str, args)], stdout=subprocess.DEVNULL, stderr=err,
                            env=dict(os.environ, PYTHONFAULTHANDLER="1"))


def wait_for(path, proc, secs=90):
    end = time.time() + secs
    while not os.path.exists(path):
        assert proc.poll() is None, f"the second Blender ended ({proc.returncode}) before {os.path.basename(path)}"
        assert time.time() < end, f"no {os.path.basename(path)} after {secs} s"
        time.sleep(0.02)


def touch(path):
    open(path, "w").close()


def run_child(what, path, log):
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects["A"]
    shapes = [np.load(f) for f in sorted(glob.glob(os.path.join(log, "*.npy")))]
    if what == "live":                  # strokes, waits for the other Blender, strokes, waits to be killed
        stroke(ob, 101, shapes, log)
        touch(os.path.join(log, "ready"))
        while not os.path.exists(os.path.join(log, "go")):
            time.sleep(0.02)
        stroke(ob, 102, shapes, log)
        persistence.drain_journal_writer()
        touch(os.path.join(log, "done"))
        time.sleep(600)
    k = 0
    while True:                         # "loop": strokes and saves until it is killed
        k += 1
        stroke(ob, 1000 + k, shapes, log)
        if what == "saves" or k % 5 == 0:
            obj_mode()
            bpy.ops.wm.save_mainfile()
            touch(os.path.join(log, f"saved{len(shapes) - 1:04d}"))
        touch(os.path.join(log, "ready"))


def base(n=400):
    d = tmp()
    p, log = os.path.join(d, "a.blend"), os.path.join(d, "log")
    os.mkdir(log)
    ob, sh = start(n=n)
    np.save(os.path.join(log, "0000.npy"), sh[0])
    stroke(ob, 1, sh, log)
    save(p)
    crash()
    H.fresh()
    return p, log


def on_disk(log):
    return [np.load(f) for f in sorted(glob.glob(os.path.join(log, "*.npy")))]


def two_blenders(other_saves):
    """This Blender opens a file whose last strokes another, still running Blender has not saved."""
    p, log = base()
    proc = child("live", p, log)
    try:
        wait_for(os.path.join(log, "ready"), proc)
        said_here = opened(p)
        here = steps()
        if other_saves:
            save(p)
        touch(os.path.join(log, "go"))
        wait_for(os.path.join(log, "done"), proc)
    finally:
        proc.kill()
        proc.wait()
    crash()
    said = opened(p)
    sh = on_disk(log)                   # base, 1 saved, 2 strokes of the killed Blender
    n = play(sh)
    assert n == 3 or said, (f"the killed Blender had 3 steps, {n} came back and nothing was said "
                            f"(this one had opened the file with {here} steps, notes {said_here})")


def test_two_blenders_the_other_only_looks():
    two_blenders(False)


def test_two_blenders_the_other_saves():
    two_blenders(True)


def killed(what, rounds, n):
    rng, bad = random.Random(SEED), []
    for r in range(rounds):
        p, log = base(n)
        proc = child(what, p, log)
        try:
            wait_for(os.path.join(log, "ready"), proc)
            time.sleep(rng.uniform(0.0, 0.8))
        finally:
            proc.kill()
            proc.wait()
        sh = on_disk_whole(log)
        saved = max([int(os.path.basename(f)[5:]) for f in glob.glob(os.path.join(log, "saved*"))] or [1])
        try:
            if not os.path.exists(p):
                # killed between Blender's two renames: the user puts the backup back, its journal still fits it
                os.rename(p + "1", p)
                saved = 1
            said = opened(p)
            got = play(sh)
            made = len(sh) - 1
            if got < saved or got < made - 1:
                bad.append((r, f"{got} steps back, {saved} saved, {made} made; notes {said}"))
            elif said:
                bad.append((r, f"nothing lost ({got} of {made}) but it says {said}"))
        except (AssertionError, RuntimeError) as e:
            bad.append((r, str(e)[:300]))
    assert not bad, f"{len(bad)} of {rounds} kills: {bad[:6]}"


def on_disk_whole(log):
    out = []
    for f in sorted(glob.glob(os.path.join(log, "*.npy"))):
        try:
            out.append(np.load(f))
        except (ValueError, EOFError):      # the kill hit the oracle's own file: the stroke wasn't recorded
            break
    return out


def test_killed_while_saving():
    killed("saves", 12, 60000)


def test_killed_while_stroking():
    killed("strokes", 8, 60000)


if __name__ == "__main__":
    if "child" in sys.argv:
        if "flip" in sys.argv:
            run_flip(*sys.argv[sys.argv.index("flip") + 1:])
        if "cut" in sys.argv:
            run_cut(*sys.argv[sys.argv.index("cut") + 1:])
        run_child(*sys.argv[sys.argv.index("child") + 1:])
    for fn_name, fn in list(globals().items()):
        if fn_name.startswith("test_"):
            print("---", fn_name, flush=True)
            try:
                fn()
                summary.append(f"BRK held {fn_name}")
                print("PASS", fn_name)
            except R.Skip as e:
                summary.append(f"BRK skip {fn_name}: {e}")
            except Exception as e:
                traceback.print_exc()
                print("FAIL", fn_name)
                R.failures.append(fn_name)
                summary.append(f"BRK BROKE {fn_name}: {type(e).__name__}: {e}"[:900].replace("\n", " "))
    # run_tests.py shows the last 30 lines, standard error after standard output: every result goes there
    held = [x[9:] for x in summary if x.startswith("BRK held")]
    print("BRK held:", " ".join(held), file=sys.stderr)
    print("\n".join(x for x in summary if not x.startswith("BRK held")), file=sys.stderr)
    R.finish()
