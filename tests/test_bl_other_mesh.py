"""A deleted object comes back by the slider over a change of mesh: never with positions that belong to the other mesh."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.bl.meshio import POSITION_KEY
from tests.test_bl_position_cases import Desk, _id, delete_ball

C = bpy.context


def right(d, what):
    ob, h = bpy.data.objects.get("Ball"), d.hist("Ball")
    if ob is None:
        return          # the undone Delete stays on the slider after an edit: at its place there is nothing to compare
    co = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", co)
    assert np.isfinite(co).all(), f"{what}: positions that aren't finite"
    assert d.look("Ball") == d.truth[("Ball", _id(h, h.cursor))], f"{what}: not what position {h.cursor} looked like"
    st = runtime._STATES[runtime.obj_uid(ob)]
    now = runtime.read_mesh_snapshot(ob).arrays
    bad = [k for k, a in now.items() if k in st.arrays and not np.array_equal(st.arrays[k], a)]
    assert not bad, f"{what}: the next step would be made from another mesh's {bad}"


def back_by_slider(kinds, first, edit):
    """Edits, a delete, the slider to the start, one Ctrl+Z (it is deleted again), the slider to first and everywhere"""
    d = Desk(("Ball",), everywhere=True)
    try:
        for k in kinds:
            d.change(k)
        delete_ball()
        runtime.global_goto(C, 0, True)
        bpy.ops.ed.undo()
        assert bpy.data.objects.get("Ball") is None
        n = len(kinds)
        runtime.global_goto(C, first, True)
        assert bpy.data.objects.get("Ball") is not None, f"{kinds}: not brought back at {first}"
        right(d, f"{kinds}, brought back at {first}")
        if edit:
            d.change("mesh")
            assert np.isfinite(runtime.read_mesh_snapshot(bpy.data.objects["Ball"]).arrays[POSITION_KEY]).all()
            n = first + 1
        for g in (*range(n, -1, -1), *range(n + 1)):
            runtime.global_goto(C, g, True)
            right(d, f"{kinds}, brought back at {first}, {'edited, ' if edit else ''}slider {g}")
    finally:
        d.close()


def every(kinds):
    bad = []
    for first in range(len(kinds), -1, -1):
        for edit in (False, True):
            try:
                back_by_slider(kinds, first, edit)
            except (AssertionError, ValueError) as e:
                bad.append(str(e)[:200])
    assert not bad, f"{len(bad)} wrong: " + " | ".join(bad)


def test_edited_mesh_after_a_swap():
    every(("mesh", "swap", "mesh"))


def test_values_after_a_swap():
    every(("mesh", "swap", "mesh", "scale"))



def apply_scale_after_the_slider(everywhere):
    """#499: Object > Apply > Scale straight after the slider went back over a change of mesh, nothing in between"""
    d = Desk(("Ball",), everywhere=everywhere)
    try:
        for k in ("scale", "mesh", "swap", "mesh"):
            d.change(k)
        ob = bpy.data.objects["Ball"]
        C.view_layer.objects.active = ob
        ob.select_set(True)
        go = (lambda p: runtime.global_goto(C, p, True)) if everywhere else (lambda p: runtime.goto(C, p, True))
        go(2)
        h, at = d.hist("Ball"), d.hist("Ball").cursor
        before = d.look("Ball")
        assert bpy.ops.object.transform_apply(location=False, rotation=False, scale=True) == {"FINISHED"}
        bpy.ops.ed.undo_push(message="Apply Scale")
        datarec.finish_operation("Apply Scale")
        after = d.look("Ball")
        assert after != before and h.cursor == len(h.entries) == at + 1, f"at {at}: now {h.cursor} of {len(h.entries)}"
        go(2)
        assert d.look("Ball") == before, "back over it: not what it was"
        go(3)
        assert d.look("Ball") == after, "the step doesn't hold the applied scale"
    finally:
        d.close()


def test_apply_scale_right_after_the_global_slider_is_a_step():
    apply_scale_after_the_slider(True)


def test_apply_scale_right_after_the_objects_own_slider_is_a_step():
    apply_scale_after_the_slider(False)


if __name__ == "__main__":
    H.run(test_apply_scale_right_after_the_global_slider_is_a_step)
    H.run(test_apply_scale_right_after_the_objects_own_slider_is_a_step)
    H.run(test_edited_mesh_after_a_swap)
    H.run(test_values_after_a_swap)
    H.finish()
