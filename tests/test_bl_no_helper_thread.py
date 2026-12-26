import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#481: up to Blender 5.0 (Python 3.11) any other Python thread that runs beside an operator under temp_override
crashes Blender. There Hindsight has no thread: the journal is written and old steps are packed on the main thread."""
import threading
import time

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
        n = store.WAITING_MAX + 24
        for i in range(n):
            H.fake_stroke(ob, 10 + i, n=80)
            assert H.commit(ob) is not None
            assert not OLD or runtime.packer.pending() <= store.WAITING_MAX, "unpacked steps pile up"
        want = [e.to_bytes("auto") for e in runtime.history_of(ob).entries]
        ours = [t.name for t in threading.enumerate() if t.name.lower().startswith("hindsight")]
        assert bool(ours) != OLD, ours
        runtime.packer._last_submit = time.monotonic() - 1.0
        for _ in range(n if OLD else 0):
            runtime._maybe_pack()               # what Blender's timer does while nothing is being recorded
        runtime.packer.drain(20)
        es = runtime.history_of(ob).entries
        assert len(es) == n and all(e.is_packed() for e in es[:-2]) and not any(e.is_packed() for e in es[-2:])
        assert not runtime.packer.errors and [e.to_bytes("auto") for e in es] == want
    finally:
        SETTINGS.raw_steps, persistence.BIG_RECORD[0] = was, persistence.BIG_RECORD_DEFAULT


if __name__ == "__main__":
    H.run(test_no_thread_up_to_5_0_and_steps_are_packed_all_the_same)
    H.finish()
