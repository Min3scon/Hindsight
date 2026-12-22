"""No Python thread of ours beside Blender's operators on Python 3.11 (Blender 4.2 to 5.0).

There an operator called from Python lets go of the interpreter's lock, and Blender's own check whether it holds it
says yes while another thread does: it goes on without the lock and crashes. One plain Python thread is enough,
without Hindsight. A crash here ends the process, which the runner counts as red.
"""
import sys
import threading
import time

import bpy

import tests.harness as H
from hindsight.bl import persistence

SECONDS = 20.0


def _ours():
    return sorted(t.name for t in threading.enumerate() if t is not threading.main_thread() and t.is_alive())


def _setup():
    H.fresh()
    ob = H.make_mesh(600, name="T")
    H.enter(ob, "SCULPT")
    return bpy.data.objects["T"]


def test_no_thread_of_ours_is_alive_after_strokes():
    big, persistence.BIG_RECORD[0] = persistence.BIG_RECORD[0], 0      # every record the way of a big step
    try:
        ob = _setup()
        for s in range(4):
            H.fake_stroke(ob, s, n=40)
            assert H.commit(ob) is not None
        left = _ours()
        if sys.version_info < (3, 12):
            assert not left, f"Python threads beside Blender on {sys.version.split()[0]}: {left}"
    finally:
        persistence.BIG_RECORD[0] = big


def test_operators_while_steps_are_recorded_do_not_crash():
    big, persistence.BIG_RECORD[0] = persistence.BIG_RECORD[0], 0
    try:
        ob = _setup()
        end, n = time.time() + SECONDS, 0
        while time.time() < end:
            H.fake_stroke(ob, n, n=40)
            H.commit(ob)
            for _ in range(20):
                with bpy.context.temp_override(object=ob, selected_objects=[ob]):
                    bpy.ops.paint.mask_flood_fill(mode="VALUE", value=0.0)
            n += 1
        assert n > 10, n
        print("rounds", n, "threads", _ours(), flush=True)
    finally:
        persistence.BIG_RECORD[0] = big


for fn in (test_no_thread_of_ours_is_alive_after_strokes, test_operators_while_steps_are_recorded_do_not_crash):
    H.run(fn)
H.finish()
