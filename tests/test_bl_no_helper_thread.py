import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#481: up to Blender 5.0 (Python 3.11) any other Python thread that runs beside an operator under temp_override
crashes Blender. There Hindsight starts none: the engine's own threads make the blobs, the timer takes them in."""
import tempfile
import threading
import time
import traceback

import bpy

import tests.harness as H
from hindsight.bl import guard, persistence, runtime
from hindsight.core import step as stepmod, store
from hindsight.core.step import Made
from hindsight.core.types import SETTINGS

OLD = bpy.app.version < (5, 1, 0)
stepmod.VERIFY = False       # HINDSIGHT_VERIFY makes every blob in the call: the engine's threads would not run


def test_no_thread_up_to_5_0_and_steps_are_packed_all_the_same():
    """Every start of a thread is caught, so none can be missed between two looks."""
    started, start = [], threading.Thread.start

    def seen(t):
        stack = "".join(traceback.format_stack())
        if "hindsight" in stack and "_encode_raw" not in stack:      # a save's own threads: the main thread waits for them
            started.append(t.name)
        start(t)
    H.fresh()
    was = SETTINGS.raw_steps
    threading.Thread.start = seen
    try:
        SETTINGS.crash_recovery, persistence.BIG_RECORD[0], SETTINGS.raw_steps = "INTERRUPTED", 0, 2
        runtime.packer.stop()
        runtime.packer = store.Packer(threaded=not runtime.NO_THREADS)
        ob = H.make_mesh(1500, name="W")
        H.enter(ob, "SCULPT")
        n = 60
        for i in range(n):
            H.fake_stroke(ob, 10 + i, n=80)
            assert H.commit(ob) is not None
            runtime.tick()
        es = runtime.history_of(ob).entries
        want = [e.to_bytes("auto") for e in es]
        runtime.packer.drain(20)
        assert len(es) == n and all(e.is_packed() for e in es[:-2]) and not any(e.is_packed() for e in es[-2:])
        assert not runtime.packer.errors and [e.to_bytes("auto") for e in es] == want
        path = os.path.join(tempfile.mkdtemp(), "w.blend")
        runtime.goto(bpy.context, n // 2)
        runtime.tick()
        bpy.ops.wm.save_as_mainfile(filepath=path)
        assert not persistence._JW["jobs"], "a save left records waiting"
        bpy.ops.wm.open_mainfile(filepath=path)
        runtime.tick()
        assert len(runtime.history_of(bpy.data.objects["W"]).entries) == n
        assert bool(started) != OLD, started
    finally:
        threading.Thread.start = start
        SETTINGS.raw_steps, persistence.BIG_RECORD[0] = was, persistence.BIG_RECORD_DEFAULT


def test_waiting_records_keep_their_order_and_an_error_loses_none():
    class Late(Made):
        ready = False

        def done(self):
            return self.ready

        def result(self):
            if self._blob is None:
                raise MemoryError
            return self._blob

    class Kept(list):
        closed = False

        def append(self, *a):
            super().append(a[2])

        def flush(self, fsync):
            pass
    H.fresh()
    j, a, b = Kept(), Late(b"a"), Late(None)
    jobs = persistence._JW["jobs"]
    assert not jobs
    jobs.extend((j, "STEP", {}, job, fn) for job, fn in ((a, None), (Made(b"small"), None), (b, lambda: b"b again")))
    persistence.write_ready()
    assert j == [] and len(jobs) == 3, "written before the first was ready"
    a.ready = True
    persistence.write_ready()
    assert j == [b"a", b"small"] and len(jobs) == 1, list(j)
    persistence.drain_journal_writer()
    assert j == [b"a", b"small", b"b again"] and not jobs, list(j)


def test_a_big_record_that_could_not_be_written_is_told_and_noted_as_lost():
    """Like a small one (#644): the person hears of it, and the next record says where, so a recovery stops before it."""
    class Disk(list):
        closed, full = False, True

        def append(self, rtype, header, payload=b""):
            if self.full:
                raise OSError("No space left on device")
            super().append(repr(header))        # (as a file: what it holds stays)

        def flush(self, fsync):
            pass

        def last(self, *a):
            pass
    H.fresh()
    disk, jobs, lost = Disk(), persistence._JW["jobs"], persistence._J["lost"]
    assert not jobs and not lost and not runtime.UNWRITTEN["fails"]
    head = {"s": 1, "hist": 7, "at": 3, "no": 1}
    jobs.append((disk, "STEP", head, Made(b"big"), None))
    persistence.write_ready()
    assert lost == {7: 3} and runtime.UNWRITTEN["fails"], (lost, runtime.UNWRITTEN)
    disk.full = False
    jobs.append((disk, "STEP", dict(head, at=4, no=2), Made(b"next"), None))
    persistence.write_ready()
    assert "{7: 3}" in disk[-1] and not lost and not runtime.UNWRITTEN["fails"], (disk, lost, runtime.UNWRITTEN)


def test_a_step_packed_while_its_job_waits_stays_as_it_is():
    H.fresh()
    ob = H.make_mesh(1500, name="P")
    H.enter(ob, "SCULPT")
    for i in range(4):
        H.fake_stroke(ob, 10 + i, n=80)
        assert H.commit(ob) is not None
    es, p = runtime.history_of(ob).entries, store.Packer(threaded=False)
    assert not any(e.is_packed() for e in es)
    for e in es:
        p.submit(e, "auto")
    es[0].pack("auto")
    blob = es[0]._bc[0]
    p.drain()
    assert es[0]._bc[0] is blob and all(e.is_packed() for e in es) and p.pending() == 0 and p.packed == 3 and not p.errors


def test_an_error_in_the_tick_leaves_no_big_step_out_of_the_crash_record():
    H.fresh()
    SETTINGS.crash_recovery, real = "INTERRUPTED", runtime._commit_dirty
    ob = H.make_mesh(300000, name="Big")
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 10, n=290000)

    def once(_wait):
        assert H.commit(ob) is not None and bool(persistence._JW["jobs"]) == OLD
        raise RuntimeError("one planted error after the commit")
    runtime._commit_dirty = once
    try:
        runtime.tick()
        runtime._commit_dirty = real
        assert not guard.ok("recorder")
        for _ in range(5):
            time.sleep(0.2)
            wait = runtime.tick()
        q = persistence._JW["q"]          # from 5.1 on the helper thread writes it
        if q is not None:
            q.join()
        steps = [r for r in persistence._J["journal"].read() if r[0] == "STEP"]
        assert len(steps) == len(runtime.history_of(ob).entries) == 1, len(steps)
        assert wait == 0.1, f"nothing waits, the next tick comes in {wait} s"
    finally:
        runtime._commit_dirty = real
        guard.reset()


def test_a_small_step_never_overtakes_a_big_one_in_the_crash_record():
    H.fresh()
    SETTINGS.crash_recovery, persistence.BIG_RECORD[0] = "INTERRUPTED", 10000
    try:
        ob = H.make_mesh(1500, name="O")
        H.enter(ob, "SCULPT")
        for i, n in enumerate((1400, 80)):
            H.fake_stroke(ob, 10 + i, n=n)
            assert H.commit(ob) is not None
        assert len(persistence._JW["jobs"]) == 2 * OLD, "the small step didn't wait behind the big one"
        persistence.drain_journal_writer()
        sizes = [len(r[2]) for r in persistence._J["journal"].read() if r[0] == "STEP"]
        assert len(sizes) == 2 and sizes[0] > sizes[1], sizes
    finally:
        persistence.BIG_RECORD[0] = persistence.BIG_RECORD_DEFAULT


if __name__ == "__main__":
    H.run(test_a_small_step_never_overtakes_a_big_one_in_the_crash_record)
    H.run(test_waiting_records_keep_their_order_and_an_error_loses_none)
    H.run(test_a_big_record_that_could_not_be_written_is_told_and_noted_as_lost)
    H.run(test_a_step_packed_while_its_job_waits_stays_as_it_is)
    H.run(test_an_error_in_the_tick_leaves_no_big_step_out_of_the_crash_record)
    H.run(test_no_thread_up_to_5_0_and_steps_are_packed_all_the_same)
    H.finish()
