import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Files older builds saved, with panels in their node groups (tests/fixtures/older_groups, its generator says what is
in them): opening one makes no step, and a walk back onto the old records and one more move make just that step.

Run: blender -b --factory-startup --python tests/test_bl_older_groups.py (or tests/run_tests.py).
"""
import bpy

import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
from tests import t1_gate_lib as L

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "older_groups")


def _steps():
    return {o.name: len(runtime.history_of(o).entries) for o in bpy.data.objects if runtime.history_of(o)}


def _open(name):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.open_mainfile(filepath=os.path.join(FIX, name))
    scene = runtime.history_of(bpy.context.scene)
    assert _steps() == {"O": 2, "P": 1} and not (scene and scene.entries), (_steps(), [(e.seq, getattr(e.step, "label", None), sorted(str(c.path) for c in getattr(e.step, "changes", ()))[:6]) for e in scene.entries] if scene else None)


def _walk_and_move(name):
    _open(name)
    o, last = bpy.data.objects["O"], L.max_seq()
    for n in (0, last, 0, last):
        L.goto_after(n)
        datarec.finish_operation("Nothing")
        assert _steps() == {"O": 2, "P": 1}, (n, _steps())
    o.location.y += 1.0
    bpy.context.view_layer.update()
    datarec.finish_operation("Move")
    assert _steps() == {"O": 3, "P": 1}, _steps()
    bpy.data.node_groups["Panels"]["mine"] = 1
    datarec.finish_operation("Property")
    assert _steps() == {"O": 4, "P": 1}, _steps()


def test_a_file_of_the_default_branch():
    _walk_and_move("main.blend")


def test_a_file_of_land_rust():
    _walk_and_move("land.blend")


H.run(test_a_file_of_the_default_branch); H.run(test_a_file_of_land_rust); H.finish()
