"""Two objects share a mesh, one leaves it (a copy of its own) and comes back: every jump must give both the shape they
had at that position (tests.oracle.Shapes reads it from Blender, not through Hindsight), or stop and say so."""
import itertools
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
import tests.harness as H
from tests import oracle as O, t1_gate_lib as L
from hindsight.bl import runtime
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


def sel(*names) -> None:
    for o in C.view_layer.objects:
        o.select_set(o.name in names)
    C.view_layer.objects.active = bpy.data.objects[names[-1]]


def do_menu(op: str, i: int) -> None:
    """As do, with Blender's own commands and no fake user: the copy E leaves has no user until a jump brings it back"""
    if op == "L":
        sel("E")
        bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True)
    elif op == "B":
        sel("E", "F")
        bpy.ops.object.make_links_data(type="OBDATA")
    else:
        do(op, i)


def do_topo(op: str, i: int) -> None:
    """s, t: E, F subdivided in Edit Mode. A: E gets a copy by assignment, which nothing else keeps. k: a stroke on E.
    m: F moves. The rest as do_menu"""
    e, f = bpy.data.objects["E"], bpy.data.objects.get("F")
    if op in "st":
        sel("E" if op == "s" else "F")
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.subdivide()
        bpy.ops.object.mode_set(mode="OBJECT")
    elif op == "A":
        e.data = e.data.copy()
    elif op == "k":
        H.enter(e, "SCULPT")
        H.fake_stroke(e, i + 1, n=4)
        runtime.commit(e)
        H.enter(e, "OBJECT")
    elif op == "m":
        f.location.z += 1.0
    else:
        do_menu(op, i)


def build(script: str, do=do, alone: bool = False):
    L.fresh_scene()
    if not alone:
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


def wrong_jumps(script: str, do=do, alone: bool = False) -> tuple:
    """From the end to a, then to b, on the global timeline, each pair on a scene made again: the jumps that left a
    wrong shape as (from, to, objects), and the steps a jump recorded as (from, to, what)"""
    ends = sorted(set(build(script, do, alone)[1]))
    bad, steps = set(), set()
    for a, b in itertools.permutations(ends, 2):
        shapes, pos = build(script, do, alone)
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


def test_back_and_then_forward_past_the_copy_without_a_fake_user():
    """Make Single User and Link Object Data, the copy without a fake user: from the end to 1, then forward to 4 or to
    3, past the step where E got its own mesh. Both have the shape of each position and no jump records or drops a
    step (a step recorded at 3 drops the undone ones after it)"""
    bad = []
    seqs = lambda: sorted(e.seq for h in runtime.reg().histories.values() for e in h.entries)
    orders = ("eLfe", "fLfe", "eLef", "fLef", "eLefBe", "eLBL", "eLfB", "fLBL", "fLfB")
    for script, to in itertools.product(orders, (4, 3)):
        shapes, pos = build(script, do_menu)
        first = seqs()
        for p in (1, to):
            runtime.global_goto(C, p)
            L.tick_like("tick")
            wrong = sorted({d.split("/")[1].split(":")[0] for d in shapes.wrong(p)})
            if wrong or seqs() != first:
                bad.append((script, p, wrong, len(set(seqs()) - set(first)), len(set(first) - set(seqs()))))
    assert not bad, f"(order, jump to, wrong objects, steps recorded, steps dropped): {bad}"


def test_a_mesh_made_single_user_between_subdivisions():
    """#363: both subdivided through E, E gets its own mesh (Make Single User, or a copy assigned), F's mesh and E's
    are subdivided again: every jump gives both their mesh of that position, and none records a step (the tick after a
    wrong jump recorded what it found, which dropped the undone steps: a history of 4 became 2)"""
    bad = {s: r for s in ("sLts", "sAts", "sAtsm") if any(r := wrong_jumps(s, do_topo))}
    assert not bad, f"order: (from, to, wrong objects), (from, to, steps recorded): {str(bad)[:1500]}"


def test_an_object_alone_swaps_its_mesh_for_a_copy():
    """One object, no other user: changes, its mesh swapped for a copy by assignment, changes: every jump over the
    swap gives the shape of that position"""
    bad = {s: r for s in ("kkAkk", "eeAee", "sAs") if any(r := wrong_jumps(s, do_topo, alone=True))}
    assert not bad, f"order: (from, to, wrong objects), (from, to, steps recorded): {str(bad)[:1500]}"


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
    H.run(test_back_and_then_forward_past_the_copy_without_a_fake_user)
    H.run(test_a_mesh_made_single_user_between_subdivisions)
    H.run(test_an_object_alone_swaps_its_mesh_for_a_copy)
    H.run(test_an_open_edit_is_kept_before_the_jump_is_planned)
    H.finish()
