import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#481: up to Blender 5.0 (Python 3.11) any other Python thread that runs beside an operator under temp_override
crashes Blender. There Hindsight has no thread: the journal is written and old steps are packed on the main thread."""
import tempfile
import threading

import bpy

import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core import store
from hindsight.core.types import SETTINGS

OLD = bpy.app.version < (5, 1, 0)


def test_no_thread_up_to_5_0_and_steps_are_packed_all_the_same():
    H.fresh()
    SETTINGS.crash_recovery, persistence.BIG_RECORD[0] = "INTERRUPTED", 0
    was, SETTINGS.raw_steps = SETTINGS.raw_steps, 2
    try:
        runtime.packer.stop()
        runtime.packer = store.Packer(threaded=not runtime.NO_THREADS)
        ob = H.make_mesh(1500, name="W")
        H.enter(ob, "SCULPT")
        n = 40
        for i in range(n):
            H.fake_stroke(ob, 10 + i, n=80)
            assert H.commit(ob) is not None
            runtime._maybe_pack()
        assert not OLD or (runtime.packer.packed == 0 and runtime.packer.pending() == n - 2), "packed while working"
        want = [e.to_bytes("auto") for e in runtime.history_of(ob).entries]
        ours = [t.name for t in threading.enumerate() if t.name.lower().startswith("hindsight")]
        assert bool(ours) != OLD, ours
        if OLD:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "w.blend"))
            assert runtime.packer.packed == 0, "a save packed the waiting steps"
            for i in range(n - 2):              # what Blender's timer does while nobody touches anything
                runtime.commit_waiting()        # the timer looks at what changed first
                runtime._maybe_pack()
                runtime._REST[1] -= 3.0         # as if that was 3 s ago
                runtime._maybe_pack()
                assert runtime.packer.packed == i + 1, ("one step at a time", i, runtime.packer.packed, dict(runtime._DIRTY), runtime.packer.last_error)
                bpy.context.scene.frame_set(i + 2)       # somebody does something: the wait starts again
        runtime.packer.drain(20)
        es = runtime.history_of(ob).entries
        assert len(es) == n and all(e.is_packed() for e in es[:-2]) and not any(e.is_packed() for e in es[-2:])
        assert not runtime.packer.errors and [e.to_bytes("auto") for e in es] == want
    finally:
        SETTINGS.raw_steps, persistence.BIG_RECORD[0] = was, persistence.BIG_RECORD_DEFAULT


def test_waiting_steps_have_a_limit_in_bytes():
    H.fresh()
    p, was = store.Packer(threaded=False), store.WAITING_MAX[0]
    ob = H.make_mesh(1500, name="L")
    H.enter(ob, "SCULPT")
    for i in range(12):
        H.fake_stroke(ob, 10 + i, n=80)
        assert H.commit(ob) is not None
    es = runtime.history_of(ob).entries
    assert not any(e.is_packed() for e in es)
    try:
        store.WAITING_MAX[0] = 4 * max(e.nbytes() for e in es)
        for e in es:
            p.submit(e, "auto")
            assert p._waiting <= store.WAITING_MAX[0]
        assert es[0].is_packed() and not es[-1].is_packed() and p.pending() >= 4
        p.drain()
        assert p._waiting == 0 and all(e.is_packed() for e in es) and not p.errors
    finally:
        store.WAITING_MAX[0] = was


if __name__ == "__main__":
    H.run(test_waiting_steps_have_a_limit_in_bytes)
    H.run(test_no_thread_up_to_5_0_and_steps_are_packed_all_the_same)
    H.finish()
