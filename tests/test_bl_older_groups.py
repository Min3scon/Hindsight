import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Files older builds saved, with panels in their node groups (tests/fixtures/older_groups, its generator says what is
in them): opening one makes no step, and a walk back onto the old records and one more move make just that step.

Run: blender -b --factory-startup --python tests/test_bl_older_groups.py (or tests/run_tests.py).
"""
import bpy

import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime
from tests import t1_gate_lib as L

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "older_groups")


def _steps():
    return {o.name: len(runtime.history_of(o).entries) for o in bpy.data.objects if runtime.history_of(o)}


def _last():
    """The last step of each history, for a red to say what was recorded."""
    out = []
    for o in (bpy.context.scene, *bpy.data.objects):
        h = runtime.history_of(o)
        if h and h.entries:
            e = h.entries[-1]
            out.append((o.name, e.seq, e.meta.get("label"), [(r.adapter, p, str(c)[:300]) for r in getattr(e.load(), "records", ()) for p, c in r.changes.items()][:6]))
    return out


def _open(name):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.open_mainfile(filepath=os.path.join(FIX, name))
    scene = runtime.history_of(bpy.context.scene)
    assert _steps() == {"O": 2, "P": 1} and not (scene and scene.entries), (_steps(), _last())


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


def _opened_after(owner, edit):
    """Open land.blend with one recorded value of owner other than the file's: it was changed without Hindsight."""
    real = runtime.check_outside_changes

    def check(saved):
        rows = [r for u, rec in saved.items() if (o := idmap.find(u)) is not None and o.name == owner for r in rec["values"]]
        assert any([edit(r[1], r[2]) for r in rows]), ("nothing to change", [r[:2] for r in rows])
        real(saved)
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    runtime.check_outside_changes = check
    try:
        bpy.ops.wm.open_mainfile(filepath=os.path.join(FIX, "land.blend"))
    finally:
        runtime.check_outside_changes = real
    scene = runtime.history_of(bpy.context.scene)
    return _steps(), len(scene.entries) if scene else 0


def _move(p, v):
    if p == "location":
        v[0] += 1.0
        return True


def _input(p, v):
    """The first number among the inputs of a modifier, wherever the record keeps them."""
    if isinstance(v, dict):
        for q, x in v.items():
            if q == "custom" and isinstance(x, dict):
                for name, n in x.items():
                    if isinstance(n, (int, float)) and not isinstance(n, bool):
                        x[name] = n + 1
                        return True
            if _input(p, x):
                return True
    return isinstance(v, list) and any(_input(p, x) for x in v)


def _resolution(p, v):
    if p == "settings":
        v["render"]["resolution_x"] += 1
        return True


def _layer(p, v):
    if p == "settings":
        v["view_layers"]["Removed"] = dict(v["view_layers"]["ViewLayer"])
        return True


def test_a_change_made_outside_is_still_a_step():
    for owner, edit in (("O", _move), ("O", _input), ("Scene", _resolution), ("Scene", _layer)):
        got = _opened_after(owner, edit)
        assert got == (({"O": 3, "P": 1}, 0) if owner == "O" else ({"O": 2, "P": 1}, 1)), (edit.__name__, got, _last())


H.run(test_a_file_of_the_default_branch); H.run(test_a_file_of_land_rust); H.run(test_a_change_made_outside_is_still_a_step); H.finish()
