"""#1095: a brush is a tool, not part of the model: no step for one, whoever changes it, and no move of the slider makes, removes
or changes one. A file from before that, whose steps hold brushes, keeps every step."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bpy
import tests.harness as H
from tests import test_bl_jump_silent_change as S
from hindsight.bl import datarec, log, prefs, runtime
from hindsight.bl.adapters import loose

D = bpy.data


def _steps():
    return sorted((e.seq, repr(e.meta)) for h in runtime.reg().histories.values() for e in h.entries)


def _begin():
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    S.L.track_all()
    datarec.set_file_tracked(True)
    runtime.set_global(bpy.context, True)
    S.look()


def _move(x):
    def move():
        next(o for o in D.objects if o.type == "MESH").location.x = x
    S.act(move)


def _x():
    return next(o for o in D.objects if o.type == "MESH").location.x


def _changes():
    """What a person does with brushes: makes two, changes one, deletes the other."""
    def new():
        for n in ("Mine", "Gone"):
            D.brushes.new(n, mode="SCULPT").use_fake_user = True
    def change():
        D.brushes["Mine"].size, D.brushes["Mine"]["k"] = 77, 3
    def delete():
        D.brushes.remove(D.brushes["Gone"])
    for f in (new, change, delete):
        S.act(f)


def _walk(was):
    top = S.end()
    for to in (0, top, *range(top, -1, -1), top):
        runtime.global_goto(bpy.context, to)
        S.look()
        b = D.brushes["Mine"]
        assert (b.size, b["k"], "Gone" in D.brushes) == (77, 3, False), (to, b.size, D.brushes.keys())
        assert _steps() == was, (to, len(was), _steps())


def test_no_step_and_no_jump_touches_a_brush():
    _begin()
    _move(1.0)
    _move(2.0)
    was = _steps()
    _changes()
    assert _steps() == was, (was, _steps())
    _walk(was)
    _move(3.0)
    assert len(_steps()) == len(was) + 1, _steps()


def test_a_file_whose_steps_hold_brushes():
    """Recorded as every version before did it (the kinds with brushes among them), saved, opened with brushes left out."""
    kinds = loose._SNAP_COLLS, loose._PROP_COLLS, loose.tools
    _begin()
    try:
        loose._SNAP_COLLS, loose._PROP_COLLS, loose.tools = ("brushes", *kinds[0]), ("brushes", *kinds[1]), lambda _values: set()
        S.look()
        _move(1.0)
        n = len(_steps())
        _changes()
        assert len(_steps()) > n, "the old way made no brush step: the test tests nothing"
        _move(2.0)
        path = os.path.join(tempfile.mkdtemp(), "old.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
    finally:
        loose._SNAP_COLLS, loose._PROP_COLLS, loose.tools = kinds
    was = _steps()
    for _again in range(2):
        bpy.ops.wm.open_mainfile(filepath=path)
        S.look()
        assert _steps() == was, (was, _steps())
        _walk(was)
        assert _x() == 2.0 + _again, _x()
        _move(3.0 + _again)
        assert len(_steps()) == len(was) + 1, (was, _steps())
        was = _steps()
        bpy.ops.wm.save_mainfile()


def test_the_texture_of_a_brush():
    """It is recorded, the brush that uses it isn't: before its making the brush keeps it, without a message at every jump."""
    _begin()
    D.brushes.new("Mine", mode="SCULPT").use_fake_user = True
    _move(1.0)

    def texture():
        D.brushes["Mine"].texture = D.textures.new("Tex", "CLOUDS")
    S.act(texture)
    _move(2.0)

    def scale():
        D.textures["Tex"].noise_scale = 0.75
    S.act(scale)
    was, top, said, real = _steps(), S.end(), [], log.warn
    assert len(was) == 4, was
    log.warn = said.append
    try:
        for to in (0, top, *range(top, -1, -1), top):
            runtime.global_goto(bpy.context, to)
            S.look()
            assert _steps() == was and D.brushes["Mine"].texture == D.textures["Tex"], (to, _steps())
        assert D.textures["Tex"].noise_scale == 0.75
        runtime.global_goto(bpy.context, 1)
        S.look()
        _move(3.0)
    finally:
        log.warn = real
    assert not said, said
    assert S.end() == 4, _steps()      # (the steps of the texture stay)


if __name__ == "__main__":
    H.run(test_no_step_and_no_jump_touches_a_brush)
    H.run(test_a_file_whose_steps_hold_brushes)
    H.run(test_the_texture_of_a_brush)
    H.finish()
