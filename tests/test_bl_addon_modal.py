"""Another add-on's operator that runs all session (it shows the keys pressed, counts the time) holds no step back;
its drag is one step, once the value rests."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
from types import SimpleNamespace as NS
from unittest import mock

import bpy
import tests.harness as H
import tests.t1_gate_lib as L
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl

T = [1000.0]


class HS_TEST_OT_beside(bpy.types.Operator):
    bl_idname = "hs_test.beside"
    bl_label = "Beside"


class HS_TEST_OT_macro(bpy.types.Macro):
    bl_idname = "hs_test.macro"
    bl_label = "Macro"


def steps():
    return {(h.uid, e.seq): h.step(i).label for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}


@contextlib.contextmanager
def beside(*names):
    """The product's timer sees these modal operators, and T as its time."""
    real = datarec._operation_running
    fake = NS(types=bpy.types, context=NS(window_manager=NS(windows=[NS(modal_operators=[NS(bl_idname=n, as_pointer=lambda n=n: hash(n)) for n in names])])))

    def ask(own=False):
        with mock.patch.object(datarec, "bpy", fake):
            return real(own)
    with mock.patch.object(datarec, "_operation_running", ask), mock.patch.object(datarec, "_now", lambda: T[0]):
        yield


def start():
    H.fresh()
    ob = H.make_mesh(100, name="O")
    L.track_all()
    datarec.finish_operation("start")
    look(5.0)
    return ob


def look(seconds):
    bpy.context.view_layer.update()
    T[0] += seconds
    datarec.tick()


def test_what_a_person_changes_beside_it_is_a_step_at_once():
    for names, more in (((), 1), (("HS_TEST_OT_beside",), 1), (("TRANSFORM_OT_translate",), 0), (("HINDSIGHT_OT_step_back",), 0), (("HS_TEST_OT_macro",), 0),
                        (("HS_TEST_OT_beside", "TRANSFORM_OT_translate"), 0)):
        assert all(hasattr(bpy.types, n) for n in names if n[0] == "H"), names
        with beside():
            ob = start()
        with beside(*names):
            look(0.1)
        with beside(*names[:1] if more else ()):
            ob.location.y += 1      # the first step since the add-on's operator began
            look(5.0)
        for i in range(3):
            T[0] += 5.0             # a change soon after a step continues that step
            was = steps()
            with beside(*names):
                ob.location.x += 1
                look(0.4 if more else 1.5)
                assert len(steps()) - len(was) == more, (names, i, steps())
            with beside(*names[:1] if more else ()):       # it still runs: the same operator
                look(5.0)
            assert len(steps()) - len(was) == 1, (names, i, "once in all")


def test_its_drag_is_one_step_when_it_rests():
    with beside():
        ob = start()
    was = steps()
    with beside("HS_TEST_OT_beside"):
        look(5.0)                   # it runs, the hand hasn't moved yet
        ob.location.x += 0.1
        look(0.6)                   # a slow redraw after the first change
        assert steps() == was, "half a drag is no step"
        for i in range(30):
            ob.location.x += 0.1
            look(0.1)
            if i % 10 == 9:
                look(0.6)           # the hand rests for a moment
            assert steps() == was, (i, "half a drag is no step")
        look(1.1)
        assert len(steps()) - len(was) == 1, steps()
        look(5.0)
        ob.location.x += 1
        look(0.4)
        assert len(steps()) - len(was) == 2, "the next change is its own step, at once"


def test_its_cancelled_drag_leaves_no_step():
    with beside():
        ob = start()
    was, x = steps(), ob.location.x
    with beside("HS_TEST_OT_beside"):
        for i in range(10):
            ob.location.x += 0.1
            look(0.1)
        ob.location.x = x
        look(0.1)
    with beside():
        look(5.0)
        assert steps() == was, steps()
        ob.location.x += 1
        look(0.4)
        assert len(steps()) - len(was) == 1, "the work goes on"


def test_one_that_starts_anew_every_second_is_the_same_helper():
    with beside():
        ob = start()
    with beside("HS_TEST_OT_beside"):
        look(5.0)
        ob.location.y += 1
        look(5.0)
    for i in range(4):
        with beside():
            look(0.2)
        with beside("HS_TEST_OT_beside"):
            look(0.1)
            look(2.0)
            was = steps()
            ob.location.x += 1
            look(0.4)
            assert len(steps()) - len(was) == 1, (i, "a step in time")


def test_operators_it_calls_itself_are_one_drag():
    n = [0]
    with mock.patch.object(datarec, "_ops_marker", lambda: (9, n[0])):
        with beside():
            ob = start()
        was = steps()
        with beside("HS_TEST_OT_beside"):
            look(5.0)
            for i in range(20):
                ob.location.x += 0.1
                n[0] += 1
                look(0.1)
                assert steps() == was, (i, "half a drag is no step")
            look(1.1)
            assert len(steps()) - len(was) == 1, steps()
        with beside("HS_TEST_OT_beside", "TRANSFORM_OT_translate"):      # the person's own G
            ob.location.x += 1
            look(0.1)
        with beside("HS_TEST_OT_beside"):
            n[0] += 1
            look(0.02)
            assert len(steps()) - len(was) == 2, "a step at once"


def test_the_slider_beside_it_makes_and_cuts_no_step():
    """Straight to the start and back to the end while it runs, then the work goes on."""
    def held():
        return {(h.uid, e.seq): repr((s.label, s.kind, s.extra, [vars(r) if hasattr(r, "__dict__") else r.changes for r in s.records or ()], [e.meta]))
                for h in runtime.reg().histories.values() for e in h.entries for s in (e.load(),)}

    def change(x):
        was = held()
        ob.location.x = x
        look(0.4)
        look(5.0)
        now = held()
        assert len(now) == len(was) + 1 and was.items() <= now.items(), (x, len(was), len(now))

    with beside():
        ob = start()
        bpy.context.scene.hindsight.use_global = True
    with beside("HS_TEST_OT_beside"):
        look(5.0)
        for x in (1, 2, 3, 4):
            change(x)
        was, end = held(), globaltl.global_length(runtime.reg(), runtime._visible_uids())
        for to, x in ((0, None), (end, 4), (0, None), (end, 4)):
            runtime.global_goto(bpy.context, to)
            for _ in "123":
                runtime._tick_once()
                look(5.0)
            ob = bpy.data.objects.get("O")
            assert held() == was, (to, "steps made, cut or changed", set(held()) ^ set(was))
            assert x is None or ob.location.x == x, (to, ob.location.x)
        change(5)
        change(6)
        assert was.items() <= held().items() and len(held()) == len(was) + 2


def everything():
    from hindsight.bl import prefs
    ob = start()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    L.track_all()
    bpy.context.scene.hindsight.use_global = True
    datarec.finish_operation("everything")
    look(5.0)
    return ob


def made(f, *seconds):
    """the labels of the steps f made; none may go"""
    was = steps()
    f()
    for s in seconds:
        look(s)
    now = steps()
    assert was.items() <= now.items(), (was, now)
    return sorted(now[k] for k in now if k not in was)


def test_a_scene_switched_off_and_on_beside_it():
    with beside():
        everything()
    with beside("HS_TEST_OT_beside"):
        got = made(lambda: bpy.data.scenes.new("A"), 5.0, 5.0)
        assert set(got) == {"New Scene"}, got       # (its own record and the first scene's: one place)
        sc = bpy.context.window.scene = bpy.data.scenes["A"]      # a person changes the scene the window shows; Blender reports nothing of another one
        look(5.0)
        datarec.set_tracked(sc, False)
        assert made(lambda: setattr(sc, "frame_end", 99), 5.0, 5.0) == [], ("switched off", steps())
        got = made(lambda: datarec.set_tracked(sc, True), 5.0, 5.0)
        assert got == [datarec.CHANGES_WHILE_OFF], got
        for v in (77, 88):
            got = made(lambda: setattr(sc, "frame_end", v), 0.4, 5.0, 5.0)
            assert len(set(got)) == 1, (v, got)


def test_a_script_makes_a_scene_in_the_middle_of_its_drag():
    """the scene is a step at the next tick, the rest of the drag another one: nothing is lost"""
    with beside():
        ob = everything()
    was = steps()
    with beside("HS_TEST_OT_beside"):
        look(5.0)
        for i in range(10):
            ob.location.x += 0.5
            if i == 5:
                bpy.data.scenes.new("M")
            look(0.05)
        look(5.0)
        look(5.0)
        now = steps()
        assert was.items() <= now.items(), "a step went"
        end = globaltl.global_length(runtime.reg(), runtime._visible_uids())
        seen = {}
        for to in (end, end - 1, end - 2, 0, end):
            runtime.global_goto(bpy.context, to)
            for _ in "123":
                runtime._tick_once()
                look(5.0)
            assert steps() == now, (to, "the slider made, cut or changed a step")
            seen[to] = round(bpy.data.objects["O"].location.x, 3) if "O" in bpy.data.objects else None, "M" in bpy.data.scenes
        # the scene with the drag so far, then the rest of the drag
        assert seen[end] == (5.0, True) and seen[end - 1][1] and 0 < seen[end - 1][0] < 5 and seen[end - 2] == (0.0, False), (seen, now)
        for v in (7.0, 8.0):
            assert len(made(lambda: setattr(bpy.data.objects["O"].location, "x", v), 0.4, 5.0, 5.0)) == 1, v


bpy.utils.register_class(HS_TEST_OT_beside)
bpy.utils.register_class(HS_TEST_OT_macro)
for f in [test_what_a_person_changes_beside_it_is_a_step_at_once, test_its_drag_is_one_step_when_it_rests,
          test_its_cancelled_drag_leaves_no_step, test_one_that_starts_anew_every_second_is_the_same_helper,
          test_operators_it_calls_itself_are_one_drag, test_the_slider_beside_it_makes_and_cuts_no_step,
          test_a_scene_switched_off_and_on_beside_it, test_a_script_makes_a_scene_in_the_middle_of_its_drag]:
    H.run(f)
H.finish()
