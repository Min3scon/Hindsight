"""Two objects share a mesh, one leaves it (a copy of its own) and comes back: every jump must give both the shape they
had at that position (tests.oracle.Shapes reads it from Blender, not through Hindsight), or stop and say so."""
import itertools
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bmesh
import bpy
import tests.harness as H
from tests import oracle as O, t1_gate_lib as L
from hindsight.bl import runtime
from hindsight.core import globaltl

C = bpy.context
OPS = {"e": "move a vertex of E", "f": "move a vertex of F", "L": "E gets a copy of its own", "B": "E goes back to F's mesh"}


FAKE = [True]       # L keeps the copy with a fake user (a jump to before it takes it out of the file)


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
        e.data.use_fake_user = FAKE[0]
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


def wrong_jumps(script: str) -> tuple:
    """From the end to a, then to b, on the global timeline, each pair on a scene made again: the jumps that left a
    wrong shape as (from, to, objects), and the steps a jump recorded as (from, to, what)"""
    ends = sorted(set(build(script)[1]))
    bad, steps = set(), set()
    for a, b in itertools.permutations(ends, 2):
        shapes, pos = build(script)
        n = at = pos[-1]
        seqs = {e.seq for h in runtime.reg().histories.values() for e in h.entries}
        for p in (a, b):
            if p == at:
                continue
            runtime.global_goto(C, p)
            L.tick_like("tick")
            wrong = shapes.wrong(p)
            if wrong:
                bad.add((at, p, "".join(sorted({d.split("/")[1].split(":")[0] for d in wrong}))))
            if length() != n:
                new = [e for h in runtime.reg().histories.values() for e in h.entries if e.seq not in seqs]
                steps.add((at, p, str([(e.meta.get("label"), e.meta.get("kind"), (e.meta.get("extra") or {}).get("mesh"))
                                       for e in new])[:160]))
                break                       # the positions after it are other ones
            at = p
    return sorted(bad), sorted(steps)


def test_every_jump_gives_both_objects_their_shape():
    bad = {s: b for s in scripts(4) + ["eLefBe"] if (b := wrong_jumps(s)[0])}
    assert not bad, f"{len(bad)} orders leave a wrong shape (from, to, objects): {list(bad.items())[:6]}"


def test_every_jump_is_right_with_a_copy_nothing_keeps():
    """#375 as filed: the copy has no fake user, so it stays in the file with no user"""
    FAKE[0] = False
    try:
        bad = {s: b for s in scripts(3) + ["LefB", "eLeB", "eLefB", "eLefBe"] if (b := wrong_jumps(s)[0])}
    finally:
        FAKE[0] = True
    assert not bad, f"{len(bad)} orders leave a wrong shape (from, to, objects): {list(bad.items())[:6]}"


def test_an_open_edit_is_kept_before_the_jump_is_planned():
    """#386: an edit in Edit Mode not recorded yet drops the undone steps when a jump records it: planned before that,
    the jump went past the end of the history (IndexError)"""
    build("eeee")
    runtime.global_goto(C, 1)
    L.tick_like("tick")
    e = C.view_layer.objects.active = bpy.data.objects["E"]
    bpy.ops.object.mode_set(mode="EDIT")
    bm = bmesh.from_edit_mesh(e.data)
    bm.verts.ensure_lookup_table()
    bm.verts[7].co.x += 0.5
    bmesh.update_edit_mesh(e.data)
    x = bm.verts[7].co.x
    runtime.global_goto(C, 4)
    bpy.ops.object.mode_set(mode="OBJECT")
    assert length() == 2 and abs(e.data.vertices[7].co.x - x) < 1e-6, (length(), e.data.vertices[7].co.x, x)


if __name__ == "__main__":
    H.run(test_every_jump_gives_both_objects_their_shape)
    H.run(test_every_jump_is_right_with_a_copy_nothing_keeps)
    H.run(test_an_open_edit_is_kept_before_the_jump_is_planned)
    H.finish()
