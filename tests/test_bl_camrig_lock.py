"""Movie Mode locks Blender's interface for renders and gives the user's setting back.

A render plays the steps in its own thread; with Lock Interface off the window draws objects while a
step replaces them, and Blender can crash. So the setting is on while Movie Mode is on: after a render
that ended, failed or was stopped too, and it is the user's own again when Movie Mode goes off, after
saving and reopening, and after Remove Hindsight data. It is never a step.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile
import threading
import time

import bpy

import tests.harness as H
from hindsight.bl import camrig, datarec, guard, movie, runtime

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hs_lock_")


def scene(lock):
    H.fresh()
    ob = H.make_mesh(400, "Model")
    H.enter(ob, "SCULPT")
    for k in (1, 2):
        H.fake_stroke(ob, k)
        assert H.commit(ob)
    runtime.set_global(C, True)
    C.scene.render.use_lock_interface = lock
    datarec.finish_operation("set up")
    return C.scene


def tick():
    camrig._LAST[0] = 0.0
    camrig.tick()


def steps():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def test_on_and_off():
    for lock in (False, True):
        sc = scene(lock)
        before = steps()
        for _ in range(2):
            assert bpy.ops.hindsight.create_time_lapse() == {'FINISHED'}
            assert sc.render.use_lock_interface
            datarec.finish_operation("on")
            sc.hindsight.movie_mode = False
            assert sc.render.use_lock_interface == lock
            datarec.finish_operation("off")
        assert steps() == before


def test_the_user_turns_it_on_later():
    sc = scene(False)
    sc.hindsight.movie_mode = True
    sc.render.use_lock_interface = False        # a step from before, or the user: back on before a render
    tick()
    assert sc.render.use_lock_interface
    sc.render.use_lock_interface = False
    sc.hindsight.movie_mode = False
    assert not sc.render.use_lock_interface
    sc.render.use_lock_interface = True         # the user's own now
    sc.hindsight.movie_mode = True
    sc.hindsight.movie_mode = False
    assert sc.render.use_lock_interface


def test_after_a_render_that_ends_fails_or_is_stopped():
    for how in ("ends", "fails", "stopped"):
        sc = scene(False)
        bpy.ops.hindsight.create_time_lapse()
        before = steps()
        r = sc.render
        r.engine, sc.cycles.samples = "CYCLES", 1
        r.resolution_x = r.resolution_y = 8
        r.filepath = os.path.join(TMP, how, "f")
        sc.frame_end = sc.frame_start + 2

        def stop(*_a):
            raise KeyboardInterrupt
        if how == "fails":
            open(os.path.join(TMP, "fails"), "w").close()       # a file where the folder should be
        if how == "stopped":
            bpy.app.handlers.render_pre.append(stop)
        try:
            bpy.ops.render.render(animation=True)
        except (RuntimeError, KeyboardInterrupt):
            pass
        finally:
            if stop in bpy.app.handlers.render_pre:
                bpy.app.handlers.render_pre.remove(stop)
        assert r.use_lock_interface, how
        sc.hindsight.movie_mode = False
        assert not r.use_lock_interface, how
        assert steps() == before, how


def test_save_and_reopen():
    sc = scene(False)
    sc.hindsight.movie_mode = True
    path = os.path.join(TMP, "on.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    sc = bpy.context.scene
    assert sc.render.use_lock_interface
    sc.hindsight.movie_mode = False
    assert not sc.render.use_lock_interface


def test_remove_hindsight_data():
    for lock in (False, True):
        sc = scene(lock)
        sc.hindsight.movie_mode = True
        camrig.remove(sc)
        assert sc.render.use_lock_interface == lock


def test_the_main_thread_shows_the_frames_of_a_render():
    sc = scene(False)
    sc.hindsight.movie_mode = True
    sc.hindsight.movie_step = 1
    seen, real, wait = [], movie._apply, movie.WAIT

    def frame(main_thread_lives):
        t = threading.Thread(target=movie.on_frame_change, args=(sc,), daemon=True)
        t.start()
        end = time.monotonic() + 10
        while t.is_alive() and time.monotonic() < end:
            if main_thread_lives:
                camrig._timer()
            time.sleep(0.005)
        assert not t.is_alive() and movie._ASKED == []

    def broken(_context, _value):
        raise ValueError("planted")
    try:
        movie._apply = lambda _context, value: seen.append((threading.current_thread(), value))
        frame(True)
        assert seen == [(threading.main_thread(), 1)], seen
        movie.WAIT = 0.1
        frame(False)                # the main thread waits for the render: the render goes on, and it is told
        camrig._timer()
        assert len(seen) == 1 and runtime._TOLD[0] == movie.LATE_TEXT.format(sc.frame_current), seen
        movie.WAIT = wait
        busy, camrig._render_running = camrig._render_running, lambda: True
        try:
            assert camrig._timer() == 0.0       # no pause between the frames of a render
            for n in (3, 4):                    # two pictures, each with motion blur around its frame
                movie.on_render_pre(sc)
                sc.frame_set(n)
                seen.clear()
                frame(True)
                assert len(seen) == 1, (n, seen)
                for at, sub in ((n - 2, 0.5), (n + 1, 0.0), (n, 0.0)):
                    sc.frame_set(at, subframe=sub)
                    seen.clear()
                    t0 = time.monotonic()
                    frame(False)                # EEVEE: the main thread waits for the picture, so nobody asks it
                    assert not seen and time.monotonic() - t0 < 1.0, (n, at, sub, seen)
        finally:
            camrig._render_running = busy
        runtime._TOLD[0] = ""
        movie._LATE[:] = ["3", "7"]
        camrig._timer()                         # the render ended: the late frames are told again, once
        assert runtime._TOLD[0] == movie.LATE_TEXT.format("3, 7") and movie._PICTURE == [None], runtime._TOLD
        runtime._TOLD[0] = ""
        camrig._timer()
        assert runtime._TOLD[0] == "", runtime._TOLD
        movie._apply = broken
        frame(True)
        assert [f[0] for f in guard.failed()] == ["movie"]
    finally:
        movie._apply, movie.WAIT = real, wait
        guard.reset("movie")
        sc.hindsight.movie_mode = False


for f in [test_on_and_off, test_the_user_turns_it_on_later, test_after_a_render_that_ends_fails_or_is_stopped,
          test_save_and_reopen, test_remove_hindsight_data,
          test_the_main_thread_shows_the_frames_of_a_render]:
    H.run(f)
shutil.rmtree(TMP, ignore_errors=True)
H.finish()
