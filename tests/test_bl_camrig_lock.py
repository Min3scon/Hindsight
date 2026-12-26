"""Movie Mode locks Blender's interface for renders and gives the user's setting back.

A render plays the steps in its own thread; with Lock Interface off the window draws objects while a
step replaces them, and Blender can crash. So the setting is on while Movie Mode is on: after a render
that ended, failed or was stopped too, and it is the user's own again when Movie Mode goes off, after
saving and reopening, and after Remove Hindsight data. It is never a step.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import camrig, datarec, runtime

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


for f in [test_on_and_off, test_the_user_turns_it_on_later, test_after_a_render_that_ends_fails_or_is_stopped,
          test_save_and_reopen, test_remove_hindsight_data]:
    H.run(f)
shutil.rmtree(TMP, ignore_errors=True)
H.finish()
