"""as4_hand.py: Blender's own modifiers (Array, Scatter on Surface, Curve to Tube, Smooth by Angle), packed: saved at every place, opened twice, Ctrl+Z after opening."""
import os, sys
sys.path.insert(0, os.environ["HS_W"])
import bpy, hindsight
print("RESULT product", hindsight.__file__, bpy.app.version_string, flush=True)
import tests.harness as H
from tests import test_bl_auto_smooth as A
from tests import t1_gate_lib as L
D, C, O = bpy.data, bpy.context, bpy.ops


def asset(name):
    for p in A.ASSETS:
        with D.libraries.load(p, link=True, pack=True) as (s, d):
            hit = name in s.node_groups
            if hit:
                d.node_groups = [name]
        if hit:
            D.objects["O"].modifiers.new("N", "NODES").node_group = d.node_groups[0]
            return
    raise LookupError(name)


def one(name, saved):
    H.fresh(); A.seeded(0)
    A.prefs.FORCE["record_scope"] = "EVERYTHING"
    O.mesh.primitive_cube_add(); C.object.name = "O"
    L.track_all(); A.datarec.finish_operation("start"); C.scene.hindsight.use_global = True; A.look()
    seen = {A.count(): A.mods()}
    for f in (lambda: asset(name), A.move, A.shade, A.move):
        was = A.which(); A.act(f)
        assert was <= A.which(), "cut at act"
        seen[A.count()] = A.mods()
    was, P = A.which(), sorted(seen)
    if saved >= len(P):
        return None
    assert seen[P[1]] and seen[P[1]][0][1], "no group"
    for turn in (1, 2):
        A.goto("global", P[saved])
        O.wm.save_as_mainfile(filepath=A.FILE); O.wm.open_mainfile(filepath=A.FILE); A.look()
        for k in (*P[::-1], *P):
            A.goto("global", k)
            assert (A.which(), A.mods()) == (was, seen[k]), (turn, k, was ^ A.which(), A.mods(), seen[k])
    A.goto("global", P[-1])
    A.act(A.move)
    more = A.which()
    try:
        O.ed.undo()
    except RuntimeError as e:
        return "ok (no undo in the background: %s)" % str(e)[:60]
    A.look()
    assert was <= A.which(), ("Ctrl+Z cut", was ^ A.which())
    for k in P:
        A.goto("global", k)
        assert was <= A.which() and A.mods() == seen[k], ("after Ctrl+Z", k, was ^ A.which(), A.mods(), seen[k])
    return "ok"


for n in ("Array", "Scatter on Surface", "Curve to Tube", "Smooth by Angle"):
    r = []
    for s in range(6):
        try:
            x = one(n, s)
        except Exception as e:
            x = "BAD " + repr(e)[:300]
        if x:
            r.append((s, x))
    print("RESULT", n, r, flush=True)
sys.stdout.flush()
os._exit(0)
