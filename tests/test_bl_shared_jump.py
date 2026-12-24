"""Two objects share a mesh, one leaves it (a copy of its own) and comes back: every jump must give both the shape they
had at that position (tests.oracle.Shapes reads it from Blender, not through Hindsight), or stop and say so."""
import itertools
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
import numpy as np
import tests.harness as H
from tests import oracle as O, t1_gate_lib as L
from hindsight.bl import datarec, runtime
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
        me = bpy.data.objects[op.upper()].data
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
    elif op == "M":
        sel("F")
        bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True)
    elif op == "B":
        sel("E", "F")
        bpy.ops.object.make_links_data(type="OBDATA")
    else:
        do(op, i)


def build(script: str, do=do, names="F"):
    L.fresh_scene()
    for n in names:
        C.scene.collection.objects.link(bpy.data.objects.new(n, bpy.data.objects["E"].data))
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
    assert not bad, f"wrong shapes (from, to, objects): {bad}"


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


def two_jump_walk(n: int) -> list:
    """Positions 0..n to jump to one after the other, from n: every path of two jumps between them is in it, once"""
    left = {(a, b): [c for c in range(n + 1) if c != b] for a in range(n + 1) for b in range(n + 1) if a != b}
    stack, out = [(n, n - 1)], []       # Hierholzer: a jump goes on from where the one before it ended
    while stack:
        if left[stack[-1]]:
            stack.append((stack[-1][1], left[stack[-1]].pop()))
        else:
            out.append(stack.pop()[1])
    return out[::-1]


def test_a_position_has_one_shape_however_it_is_reached():
    """#303: Blender's own commands, no fake user, every order of up to four operations (and two with a third object G,
    M: F gets a copy of its own): one walk through every path of two jumps. Each position has the shapes it was made
    with whatever the path, and no jump records or drops a step. The first fault of an order ends its walk"""
    bad = {}
    seqs = lambda: sorted(e.seq for h in runtime.reg().histories.values() for e in h.entries)
    for script, names in [(s, "F") for s in scripts(4)] + [("eLfMg", "FG"), ("eeLfMg", "FG")]:
        shapes, pos = build(script, do_menu, names)
        ends, first, path = sorted(set(pos)), seqs(), [pos[-1]]
        for i in two_jump_walk(len(ends) - 1):
            path.append(ends[i])
            runtime.global_goto(C, ends[i])
            L.tick_like("tick")
            wrong = "".join(sorted({d.split("/")[1].split(":")[0] for d in shapes.wrong(ends[i])}))
            if wrong or seqs() != first:
                bad[script] = (path[-4:], wrong, len(set(seqs()) - set(first)), len(set(first) - set(seqs())))
                break
    assert not bad, f"{len(bad)} orders (last jumps, wrong objects, steps recorded, steps dropped): {bad}"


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


def every_mesh() -> dict:
    """The shape of every mesh in the file by its name, and which one each object uses"""
    out = {o.name: o.data.name for o in bpy.data.objects if o.type == "MESH"}
    for me in bpy.data.meshes:
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        out["mesh " + me.name] = co
    return out


def differ(is_, was) -> list:
    """What isn't as it was. A mesh made later, or gone since because no object uses it, has nothing to compare"""
    return sorted(k for k in was.keys() & is_.keys() if not np.array_equal(is_[k], was[k]))


def wrong_after(script: str, sizes, everywhere: bool) -> list:
    """Ball strokes (s), gets Head's mesh (D), gets a copy of its own (O); Head strokes (a). Head has no history before.
    Then the slider to every place and to its ends: what is wrong there, and every step made or lost on the way"""
    H.fresh()
    for name, n in zip(("Head", "Ball"), sizes):
        H.make_mesh(n, name)
    datarec.set_file_tracked(True)
    C.scene.hindsight.use_global = everywhere
    C.view_layer.update()
    datarec.finish_operation("Add")
    head, ball = bpy.data.objects["Head"], bpy.data.objects["Ball"]
    C.view_layer.objects.active = ball

    def place():
        if everywhere:
            vis = runtime._visible_uids()
            return runtime._gpos(vis, runtime._groups(vis))
        h = runtime.history_of(ball)
        return h.cursor if h is not None else 0

    def steps():
        return sorted(e.seq for h in runtime.reg().histories.values() for e in h.entries)
    truth = {place(): every_mesh()}
    for i, op in enumerate(script):
        ob = head if op == "a" else ball
        if op in "sa":
            H.fake_stroke(ob, i + 1)
            ob.data.update()
        else:
            ball.data = head.data if op == "D" else ball.data.copy()
        C.view_layer.update()
        if op in "sa":
            H.commit(ob)
        datarec.finish_operation("Stroke" if op in "sa" else "Data")
        truth[place()] = every_mesh()
    made, end, bad = steps(), max(truth), []
    up, drag = sorted(truth), [(p, False) for p in sorted(truth)]
    for p, final in (*((p, True) for p in (*up[::-1], *up, 0, end, 0, end)), *drag[::-1], (0, True), *drag, (end, True)):
        runtime._TOLD[0] = None
        try:
            runtime.goto(C, p, final)
        except Exception as e:
            bad.append((p, repr(e)[:80]))
        C.view_layer.update()
        if final:
            datarec.finish_operation("Select")
        if (d := differ(every_mesh(), truth[p])) or place() != p or steps() != made:
            bad.append((p, d, f"at {place()}", len(steps()) - len(made)))
    return bad


def test_a_mesh_never_gets_the_shape_of_another():
    """#641: Head isn't recorded yet. A stroke on its mesh through Ball, which came from another mesh, was recorded as
    the difference from Ball's old mesh, and going back over it wrote that one's shape into Head's mesh"""
    bad, n = {}, 0
    for script in ("Ds", "sDs", "sDsOs", "DsOs", "sDas", "sDsa", "sDsOa", "sDsOsDs"):
        for sizes in ((60, 30), (60, 60)):
            for everywhere in (True, False)[:1 if "a" in script else 2]:     # Head's steps are not on Ball's own slider
                n += 1
                if (b := wrong_after(script, sizes, everywhere)):
                    bad[script, sizes, "global" if everywhere else "own"] = b
    for k, b in bad.items():
        print("   WRONG", *k, len(b), str(b[0])[:150])
    assert not bad, f"{len(bad)} of {n} sessions"


if __name__ == "__main__":
    H.run(test_every_jump_gives_both_objects_their_shape)
    H.run(test_back_and_then_forward_past_the_copy_without_a_fake_user)
    H.run(test_a_position_has_one_shape_however_it_is_reached)
    H.run(test_an_open_edit_is_kept_before_the_jump_is_planned)
    H.run(test_a_mesh_never_gets_the_shape_of_another)
    H.finish()
