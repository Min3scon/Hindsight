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

T = [1000.0]


class HS_TEST_OT_beside(bpy.types.Operator):
    bl_idname = "hs_test.beside"
    bl_label = "Beside"


def steps():
    return {(h.uid, e.seq): h.step(i).label for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)}


@contextlib.contextmanager
def beside(*names):
    """The product's timer sees these modal operators, and T as its time."""
    real = datarec._operation_running
    fake = NS(types=bpy.types, context=NS(window_manager=NS(windows=[NS(modal_operators=[NS(bl_idname=n) for n in names])])))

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
    for names, more in (((), 1), (("HS_TEST_OT_beside",), 1), (("TRANSFORM_OT_translate",), 0), (("HINDSIGHT_OT_step_back",), 0),
                        (("HS_TEST_OT_beside", "TRANSFORM_OT_translate"), 0)):
        assert all(hasattr(bpy.types, n) for n in names if n[0] == "H"), names
        with beside():
            ob = start()
        for i in range(3):
            T[0] += 5.0             # a change soon after a step continues that step
            was = steps()
            with beside(*names):
                ob.location.x += 1
                look(0.4)
                assert len(steps()) - len(was) == more, (names, i, steps())
            with beside():
                look(5.0)
            assert len(steps()) - len(was) == 1, (names, i, "once in all")


def test_its_drag_is_one_step_when_it_rests():
    with beside():
        ob = start()
    was = steps()
    with beside("HS_TEST_OT_beside"):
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


bpy.utils.register_class(HS_TEST_OT_beside)
for f in [test_what_a_person_changes_beside_it_is_a_step_at_once, test_its_drag_is_one_step_when_it_rests]:
    H.run(f)
H.finish()
