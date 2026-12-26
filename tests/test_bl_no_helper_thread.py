import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#481: up to Blender 5.0 (Python 3.11) any other Python thread that runs beside an operator under temp_override
crashes Blender. There Hindsight starts none: the engine's own threads make the blobs, the timer takes them in."""
import tempfile
import threading
import traceback

import bpy

import tests.harness as H
from hindsight.bl import persistence, runtime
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


if __name__ == "__main__":
    H.run(test_waiting_records_keep_their_order_and_an_error_loses_none)
    H.run(test_a_step_packed_while_its_job_waits_stays_as_it_is)
    H.run(test_no_thread_up_to_5_0_and_steps_are_packed_all_the_same)
    H.finish()
