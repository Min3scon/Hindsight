"""#1125: recording has just begun and the very first act is a new scene. It is one step, and so is each thing done in it;
the start itself is none; every place of the slider shows what it was, and work goes on after it.

Run: blender -b --factory-startup --python tests/test_bl_first_scene.py (or tests/run_tests.py).
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime

C = bpy.context


def tick():
    runtime._tick_once(); C.view_layer.update(); datarec.tick(); runtime._tick_once(); datarec.tick()


def shown():
    C.view_layer.update()
    return sorted((s.name, sorted((o.name, tuple(round(v, 3) for v in o.location)) for o in s.collection.all_objects)) for s in bpy.data.scenes)


def steps():
    return {e.seq: (e.meta.get("label"), e.kind, repr(e.meta.get("extra"))) for h in runtime.reg().all() for e in h.entries}


def place():
    i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
    return i["pos"], i["len"]


def new_scene(): bpy.data.scenes.new("T1").hindsight.use_global = True
def add_cube(): bpy.data.scenes["T1"].collection.objects.link(bpy.data.objects.new("TB", bpy.data.objects["TB0"].data.copy()))
def move_cube(): bpy.data.objects["TB"].location.x += 2
def move_first(): C.scene.objects[0].location.y += 1


def everything(): L.track_all()


def swap(ticks=4):
    """Record on for one object, off again, on for the scene: as much is recorded as before."""
    ob = bpy.data.objects["TB0"]
    datarec.set_file_tracked(False)
    for x, on in ((ob, True), (ob, False), (C.scene, True)):
        datarec.set_tracked(x, on)
        for _ in range(ticks): tick()


def swap_within_a_tick(): swap(0)


def on_again_after_a_scene_was_made():
    """The scene's Record on, off, a scene made, on again: that scene was there when recording began again."""
    datarec.set_file_tracked(False)
    for on in (True, False, True):
        datarec.set_tracked(C.scene, on)
        for _ in range(4): tick()
        if not on: bpy.data.scenes.new("T0").hindsight.use_global = True
    L.tick_like("x")


def first_acts(record, ticks=4):
    L.fresh_scene(); C.scene.hindsight.use_global = True; H.make_mesh(8, "TB0")
    record()
    for _ in range(ticks): tick()
    assert not steps(), steps()
    want = {0: shown()}

    def act(f):
        was, n = steps(), place()[1]
        f(); C.view_layer.update(); L.tick_like(f.__name__); tick()
        assert place() == (n + 1, n + 1), (f.__name__, n, place())
        assert {k: v for k, v in steps().items() if k in was} == was, f.__name__
        want[n + 1] = shown()

    def walk():
        was, n = steps(), place()[1]
        for p in (*range(n, -1, -1), *range(n + 1), 0, n):
            runtime.goto(C, p, final=True); tick()
            assert shown() == want[p], (p, shown(), want[p])
            assert steps() == was, p

    act(new_scene); act(add_cube); act(move_cube)
    walk()
    act(move_cube)
    if record is everything: act(move_first)
    walk()
    if record is not everything:        # that object isn't recorded: no step, of nobody
        was = steps(); move_first(); C.view_layer.update(); L.tick_like("move_first"); tick()
        assert steps() == was, {k: v for k, v in steps().items() if k not in was}


def test_a_new_scene_as_the_first_act_is_recorded_with_what_is_done_in_it(): first_acts(everything)
def test_a_new_scene_after_recording_went_from_an_object_to_the_scene(): first_acts(swap)
def test_a_new_scene_before_the_first_tick_after_that(): first_acts(swap_within_a_tick, 0)
def test_a_scene_made_while_recording_was_off_is_no_step_when_it_goes_on(): first_acts(on_again_after_a_scene_was_made)


H.run(test_a_new_scene_as_the_first_act_is_recorded_with_what_is_done_in_it)
H.run(test_a_new_scene_after_recording_went_from_an_object_to_the_scene)
H.run(test_a_new_scene_before_the_first_tick_after_that)
H.run(test_a_scene_made_while_recording_was_off_is_no_step_when_it_goes_on)
H.finish()
