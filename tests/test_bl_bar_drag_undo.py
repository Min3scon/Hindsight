import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#578: a drag of the timeline bar that takes an added object away and makes it anew goes onto Blender's undo, once, at
its release. Without that entry the next Ctrl+Z ended the real Blender. The drag is the bar's own, the undo is real."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from tests.test_bl_evening_rest import bar, look
from tests.t1_real_undo import RealUndo
from hindsight.bl import datarec, prefs, runtime

C = bpy.context


def ids():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def played(path, want, wide=True):
    """a cube is added and moved twice, the bar is dragged along path: want entries on Blender's undo, no step made or cut;
    Ctrl+Z puts back what stood before the drag"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    C.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    C.scene.hindsight.use_global = wide
    u = RealUndo()
    try:
        u.op("add cube", lambda: T.add_primitive("cube", (0, -5, 0)).run())
        for z in (1, 2):
            u.op("move cube", lambda: T.translate("Cube", (0, 0, z)).run())
        n, before, stack, scene = runtime.scrub_info(C)["len"], ids(), len(u.stack), L.snap()
        end = n if path[-1] == "end" else path[-1]
        bar([n if p == "end" else p for p in path])
        assert runtime.scrub_info(C)["pos"] == end, "the drag did not land"
        assert len(u.stack) - stack == want, f"{len(u.stack) - stack} entries on Blender's undo, not {want}"
        assert ids() == before, "the drag made or cut a step"
        if want:
            label, problems = u.move("undo")
            assert not problems, f"undo to '{label}': {problems}"
            assert L.snap() == scene and runtime.scrub_info(C)["pos"] == n, "Ctrl+Z did not put back what stood before the drag"
            label, problems = u.move("redo")
            assert not problems and runtime.scrub_info(C)["pos"] == end, f"redo to '{label}': {problems}"
            assert ids() == before, "undo and redo made or cut a step"
    finally:
        u.close()


def test_there_and_back():
    played([0, "end"], 1)


def test_to_the_start():
    played([1, 0], 1)


def test_one_step_back():
    for wide in (True, False):
        played([1], 1, wide)


def test_there_and_back_over_moves_is_no_entry():
    played([2, "end"], 0)


if __name__ == "__main__":
    for t in (test_there_and_back, test_to_the_start, test_one_step_back, test_there_and_back_over_moves_is_no_entry):
        H.run(t)
    H.finish()
