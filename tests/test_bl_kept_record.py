"""#1095: a datablock Blender's undo of a jump brings back keeps the record it had. On 4.2 to 5.0 an action nothing uses comes back
with other bytes and the same content: read as another one, the jump wasn't seen as undone, and the next jump made a step."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bpy
import tests.harness as H
from tests import test_bl_jump_silent_change as S
from tests.t1_real_undo import RealUndo
from hindsight.bl import datarec, prefs, runtime

D = bpy.data


def _steps():
    return sorted((h.uid, e.seq, repr(e.meta)) for h in runtime.reg().histories.values() for e in h.entries)


def _box():
    return next(o for o in D.objects if o.type == "MESH")


def group():
    D.node_groups.new("G", "ShaderNodeTree").nodes.new("ShaderNodeValue")


def key():
    D.node_groups["G"].nodes[0].outputs[0].keyframe_insert("default_value", frame=1)


def drop():
    D.node_groups.remove(D.node_groups["G"])


def test_undo_and_redo_of_a_jump_with_an_unused_action():
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    S.L.track_all()
    datarec.set_file_tracked(True)
    runtime.set_global(bpy.context, True)
    S.look()
    u = RealUndo()
    seen = {S.end(): _box().location.x}

    def do(f):
        n, was = S.end(), _steps()
        S.act(f)
        u.push(f.__name__)
        assert S.end() == n + 1 and [s for s in was if s not in _steps()] == [], (f.__name__, n, S.end())
        seen[S.end()] = _box().location.x

    def move():
        _box().location.x += 1.0

    def goto(n):
        runtime.global_goto(bpy.context, n)
        S.look()
        assert _steps() == was, (n, len(was), len(_steps()))
    try:
        for f in (group, key, drop, move):
            do(f)
        assert len(D.actions) == 1 and not D.actions[0].users, "no unused action: the test tests nothing"
        was, top = _steps(), S.end()
        goto(0)
        assert not D.actions, "the action is there before its key"
        for back in (bpy.ops.ed.undo, bpy.ops.ed.redo):
            back()
            S.look()
            assert _steps() == was, (back, len(was), len(_steps()))
        goto(top)
        assert len(D.actions) == 1 and _box().location.x == seen[top], (len(D.actions), _box().location.x)
        do(move)
        do(move)
        was, top = _steps(), S.end()
        for n in (*range(top, -1, -1), top):
            goto(n)
            assert n not in seen or _box().location.x == seen[n], (n, _box().location.x, seen)
    finally:
        u.close()


def test_a_scene_ctrl_z_brought_back_beside_an_unused_action():
    """the same leftover action, and a scene deleted and brought back by Ctrl+Z: the slider makes no step, both stay"""
    H.fresh()
    bpy.ops.mesh.primitive_cube_add()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    S.L.track_all()
    datarec.set_file_tracked(True)
    runtime.set_global(bpy.context, True)
    S.look()

    def scene():
        D.scenes.new("A").frame_end = 99

    def unscene():
        D.scenes.remove(D.scenes["A"])

    def frame_end():
        D.scenes["A"].frame_end += 1

    def same(what):
        S.look()
        assert _steps() == was, (what, set(_steps()) ^ set(was))
    u = RealUndo()
    try:
        for f in (scene, group, key, drop, unscene):
            n = S.end()
            S.act(f)
            u.push(f.__name__)
            assert S.end() == n + 1, (f.__name__, n, S.end())
        assert len(D.actions) == 1 and not D.actions[0].users, "no unused action: the test tests nothing"
        was = _steps()
        for back, there in ((bpy.ops.ed.undo, True), (bpy.ops.ed.redo, False), (bpy.ops.ed.undo, True)):
            back()
            same(back)
            assert ("A" in D.scenes) == there and len(D.actions) == 1, (back, there, D.scenes.keys(), len(D.actions))
        for _ in "12":          # work in the scene that came back
            old = set(_steps())
            S.act(frame_end)
            assert old < set(_steps()), "the edit is no step, or it cut one"
        was, top = _steps(), S.end()
        for n in (0, top, *range(top, -1, -1), top):
            runtime.global_goto(bpy.context, n)
            same(n)
        assert "A" in D.scenes and D.scenes["A"].frame_end == 101 and len(D.actions) == 1, (D.scenes.keys(), len(D.actions))
    finally:
        u.close()


if __name__ == "__main__":
    H.run(test_undo_and_redo_of_a_jump_with_an_unused_action)
    H.run(test_a_scene_ctrl_z_brought_back_beside_an_unused_action)
    H.finish()
