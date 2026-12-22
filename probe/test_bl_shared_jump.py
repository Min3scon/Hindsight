"""Two objects share a mesh, one leaves it (a copy of its own) and comes back: every jump must give both the shape they
had at that position (tests.oracle.Shapes reads it from Blender, not through Hindsight), or stop and say so."""
import itertools
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import oracle as O, t1_gate_lib as L
from hindsight.bl import idmap, runtime
from hindsight.core import globaltl

C = bpy.context
OPS = {"e": "move a vertex of E", "f": "move a vertex of F", "L": "E gets a copy of its own", "B": "E goes back to F's mesh"}


def scripts(n: int) -> list:
    """Every order of up to n of OPS in which E leaves before it comes back"""
    out = []
    for k in range(1, n + 1):
        for s in itertools.product(OPS, repeat=k):
            s, sw = "".join(s), "".join(c for c in s if c in "LB")
            if sw and sw == ("LB" * k)[:len(sw)]:
                out.append(s)
    return out


def do(op: str, i: int) -> None:
    e, f = bpy.data.objects["E"], bpy.data.objects["F"]
    if op == "L":
        e.data = e.data.copy()
        e.data.use_fake_user = True
    elif op == "B":
        e.data = f.data
    else:
        me = (e if op == "e" else f).data
        me.vertices[i].co.x += 0.25
        me.update()


def length() -> int:
    return globaltl.global_length(runtime.reg(), runtime._visible_uids())


def build(script: str):
    L.fresh_scene()
    C.scene.collection.objects.link(bpy.data.objects.new("F", bpy.data.objects["E"].data))
    L.track_all()
    shapes, pos = O.Shapes(), [length()]
    shapes.note(pos[0])
    for i, op in enumerate(script):
        do(op, i)
        L.tick_like(f"op{i}")
        pos.append(length())
        shapes.note(pos[-1])
    return shapes, pos


def wrong_jumps(script: str) -> list:
    """Every direct jump between two positions, on the global timeline"""
    shapes, pos = build(script)
    n, bad = pos[-1], []
    for a, b in itertools.permutations(sorted(set(pos)), 2):
        for p in (a, b):
            runtime.global_goto(C, p)
            L.tick_like("tick")
            if shapes.wrong(p):
                bad.append((a, b, p, sorted({d.split(".")[0].split("/")[0] if isinstance(d, str) else str(d)[:40]
                                             for d in shapes.wrong(p)})[:3]))
        if length() != n:
            return bad + [("steps", n, length())]
    return bad
