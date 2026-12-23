"""No recorded step ever goes by itself: not by number, size or memory (#468, the owner's rule of 2026-12-22).

10,001 and 25,000 strokes on one object, with every 1,000 of them ten on a second object, so the global history is
longer still. The preferences are those of a beta 2 user (3 steps per object), and the history is past the memory
limit. The first step, the last and random ones in between must be reachable and exact, and every position on the way
must have its checksum: as recorded, after save and reopen, and after the process was killed with half of the steps
only in the crash journal. The expected shapes are kept apart from Hindsight, and in the killed run they come from the
process that died.
Run: <bpy python> tests/test_bl_never_drop.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import zlib  # noqa: E402

import bpy  # noqa: E402
import numpy as np  # noqa: E402
import tests.harness as H  # noqa: E402
from hindsight.bl import prefs, runtime  # noqa: E402
from hindsight.core import globaltl  # noqa: E402
from hindsight.core.types import SETTINGS  # noqa: E402

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hindsight_never_drop_")
BLOCK, OTHER = 1000, 10          # strokes on A, then strokes on B, and again


def read(name):
    a = bpy.data.objects[name].data.attributes["position"].data
    co = np.empty(len(a) * 3, np.float32)
    a.foreach_get("vector", co)
    return co


def checksum(a, b):
    return zlib.crc32(b, zlib.crc32(a))


def record(n, path, save_at=None):
    """n strokes on A and the ones on B between them, through the recorder. Returns the truth: at some global
    positions, (position, A's cursor, B's cursor, A's shape, B's shape); and the checksum of every position. Saves
    once A has `save_at` steps."""
    H.fresh()
    H.beta2_limits()
    SETTINGS.memory_limit_mb = 1     # less than the preferences allow: these small steps don't reach 16 MB
    prefs.FORCE["record_scope"] = "SCULPT"
    obs = {k: H.make_mesh(200, name=k, location=(4 * i, 0, 0)) for i, k in enumerate("AB")}
    shape = {k: read(k) for k in "AB"}
    count = {"A": 0, "B": 0}
    rng = np.random.default_rng(468)
    total = n + (n - 1) // BLOCK * OTHER
    keep = {0, 1, 2, total - 1, total} | {int(g) for g in rng.integers(3, total - 1, 12)}
    truth = [(0, 0, 0, shape["A"].copy(), shape["B"].copy())]
    sums = [checksum(shape["A"], shape["B"])]
    order = [k for a in range(0, n, BLOCK) for k in "A" * min(BLOCK, n - a) + ("B" * OTHER if a + BLOCK < n else "")]
    assert len(order) == total
    now = None
    for g, k in enumerate(order, 1):
        if k != now:
            if now is not None:
                H.enter(obs[now], "OBJECT")
            H.enter(obs[k], "SCULPT")
            now = k
        v = rng.integers(0, len(shape[k]), 6)
        shape[k][v] += rng.normal(0, 0.01, 6).astype(np.float32)
        me = obs[k].data
        me.attributes["position"].data.foreach_set("vector", shape[k])
        me.update()
        assert runtime.commit(obs[k]) is not None, f"stroke {g} on {k} not recorded"
        count[k] += 1
        sums.append(checksum(shape["A"], shape["B"]))
        if g in keep:
            truth.append((g, count["A"], count["B"], shape["A"].copy(), shape["B"].copy()))
        if k == "A" and count["A"] == save_at:
            bpy.ops.wm.save_as_mainfile(filepath=path)
    assert runtime.MEMORY["over"], "the history never passed the memory limit"
    return truth, sums


def check(truth, sums, n, what):
    """Every step is there, every global position has its checksum, and the shapes at the kept positions are the
    recorded ones, by object and globally."""
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    ha, hb = runtime.history_of(a), runtime.history_of(b)
    last = truth[-1]
    assert (len(ha.entries), len(hb.entries)) == (n, last[2]), (what, len(ha.entries), len(hb.entries))
    assert globaltl.global_length(runtime.reg()) == last[0], (what, globaltl.global_length(runtime.reg()))
    runtime.set_preserve_modes(C, False)
    if C.object is not None and C.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    todo = truth[::-1] + truth       # back to the start and forward again
    runtime.set_global(C, True)
    t = time.perf_counter()
    for g in range(last[0], -1, -1):
        runtime.global_goto(C, g)
        assert checksum(read("A"), read("B")) == sums[g], f"{what}: the shapes at global position {g}"
    print(f"  {what}: {last[0]} positions walked in {time.perf_counter() - t:.1f} s")
    for g, at_a, at_b, sa, sb in todo:
        runtime.global_goto(C, g)
        assert (ha.cursor, hb.cursor) == (at_a, at_b), (what, g, ha.cursor, hb.cursor)
        assert read("A").tobytes() == sa.tobytes(), f"{what}: A at global position {g}"
        assert read("B").tobytes() == sb.tobytes(), f"{what}: B at global position {g}"
    runtime.set_global(C, False)
    H.enter(a, "SCULPT")
    for g, at_a, _b, sa, _sb in todo:
        runtime.goto(C, at_a)
        assert ha.cursor == at_a and read("A").tobytes() == sa.tobytes(), f"{what}: A at its step {at_a}"
    H.enter(a, "OBJECT")
    assert not [t for sev, t in runtime.load_notes], (what, runtime.load_notes)


def saved_and_reopened(n):
    path = os.path.join(TMP, f"saved_{n}.blend")
    t = time.perf_counter()
    truth, sums = record(n, path)
    t_rec = time.perf_counter() - t
    assert runtime.memory_stats()["steps"] == truth[-1][0]
    check(truth, sums, n, "as recorded")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    check(truth, sums, n, "after save and reopen")
    print(f"  {n} steps: recorded in {t_rec:.1f} s, all of it {time.perf_counter() - t:.1f} s,"
          f" history {runtime.memory_stats()['total_bytes'] / 2**20:.1f} MB")


def start_child(n):
    """Another process that records n strokes, half of them after its last save, and is killed at the last one."""
    exe = bpy.app.binary_path        # empty in the bpy module
    cmd = [exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", os.path.abspath(__file__), "--"] \
        if exe else [sys.executable, os.path.abspath(__file__)]
    path = os.path.join(TMP, f"killed_{n}.blend")
    return path, subprocess.Popen([*cmd, "child", str(n), path])


def child(n, path):
    truth, sums = record(n, path, save_at=n // 2)
    np.savez(path + ".npz", pos=[t[:3] for t in truth], a=[t[3] for t in truth], b=[t[4] for t in truth],
             sums=sums)
    # no exit handler runs: what a crash or the Task Manager does
    os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))


def killed_and_recovered(n):
    path, process = CHILDREN[n]
    code = process.wait(900)
    assert code == (15 if os.name == "nt" else -9), f"the recording process ended by itself: {code}"
    t = time.perf_counter()
    z = np.load(path + ".npz")
    truth = [(*map(int, p), sa, sb) for p, sa, sb in zip(z["pos"], z["a"], z["b"])]
    H.fresh()
    H.beta2_limits()
    prefs.FORCE["record_scope"] = "SCULPT"
    SETTINGS.crash_recovery = "INTERRUPTED"
    bpy.ops.wm.open_mainfile(filepath=path)
    check(truth, z["sums"].tolist(), n, "after the kill")
    print(f"  {n} steps, recovered and checked: {time.perf_counter() - t:.1f} s")


def test_10001_steps_saved_and_reopened():
    saved_and_reopened(10_001)


def test_25000_steps_saved_and_reopened():
    saved_and_reopened(25_000)


def test_10001_steps_after_a_kill():
    killed_and_recovered(10_001)


def test_25000_steps_after_a_kill():
    killed_and_recovered(25_000)


if __name__ == "__main__":
    if "child" in sys.argv:
        os.rmdir(TMP)
        child(int(sys.argv[-2]), sys.argv[-1])
        sys.exit()
    CHILDREN = {n: start_child(n) for n in (10_001, 25_000)}     # they record while the first tests run
    try:
        for f in (test_10001_steps_saved_and_reopened, test_25000_steps_saved_and_reopened,
                  test_10001_steps_after_a_kill, test_25000_steps_after_a_kill):
            H.run(f)
    finally:
        for _path, process in CHILDREN.values():
            process.kill()           # nothing to do unless it hangs
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
