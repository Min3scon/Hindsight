"""Histories with steps of one mesh go to the same time together, Global history off (acts 20 and 21)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import tempfile
import bpy
import bmesh
import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime, warnings

C = bpy.context


def mesh(name, n=4):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(i, 0, 0) for i in range(n)], [(i, i + 1) for i in range(n - 1)], [])
    return me


def obj(name, me):
    o = bpy.data.objects.new(name, me)
    C.scene.collection.objects.link(o)
    return o


def tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()


def put(name, z):
    """One change of the shape on this object, as an operator makes it."""
    o = bpy.data.objects[name]
    C.view_layer.objects.active = o
    o.data.vertices[0].co.z = z
    o.data.update()
    C.view_layer.update()
    return datarec.finish_operation("Move Vertex")


def alone(name, z):
    """put while only this one of E and B is recorded: the step goes into its own list."""
    for n in "EB":
        datarec.set_tracked(bpy.data.objects[n], n == name)
    put(name, z)
    for n in "EB":
        datarec.set_tracked(bpy.data.objects[n], True)


def hist(name):
    return runtime.history_of(bpy.data.objects[name])


def z(me):
    return round(bpy.data.meshes[me].vertices[0].co.z, 3)


def go(name, pos):
    C.view_layer.objects.active = bpy.data.objects[name]
    runtime.goto(C, pos)
    tick()


def ids():
    return {(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries}


def start(**objs):
    """Objects by name on meshes by name; every one has a step of its own first, so each has a history."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    runtime.set_global(C, False)
    for n, me in objs.items():
        obj(n, bpy.data.meshes.get(me) or mesh(me))
    datarec.set_file_tracked(True)
    for n in objs:
        C.view_layer.objects.active = bpy.data.objects[n]
        bpy.data.objects[n].location.y = 1.0
        C.view_layer.update()
        datarec.finish_operation("Move")


SHAPE, FIRST = {}, {}       # (mesh, step number) -> its shape with that step; mesh -> its shape before any


def of(e):
    """The meshes whose shape this step holds."""
    return {u for u in (e.of if e.kind != datarec.DATA else None, *((e.meta.get("extra") or {}).get("bodies") or ())) if u}


def shapes():
    return {idmap.uid_of(m): round(m.vertices[0].co.z, 3) for m in bpy.data.meshes if idmap.uid_of(m)}


def act(f, *a):
    """One act of a person: no step goes; its new steps are the shapes there were before it, the last one of a mesh its new one."""
    old, before = ids(), shapes()
    f(*a)
    tick()
    now, last = shapes(), {}
    assert old <= ids(), (f.__name__, a, "a step was cut")
    new = sorted((e.seq, h.uid, e) for h in runtime.reg().histories.values() for e in h.entries if (h.uid, e.seq) not in old)
    for n, _h, e in new:
        last.update(dict.fromkeys(of(e), n))
    for n, _h, e in new:
        SHAPE.update({(u, n): now[u] if last[u] == n else before[u] for u in of(e)})
    for u, v in now.items():
        FIRST.setdefault(u, before.get(u, v))
    return len(new)


def right(where, was):
    """Every mesh has one shape it had: the applied steps of it, in whatever lists, are its first ones, and it shows the last of them."""
    assert ids() == was, (where, "a step was made or cut")
    steps, now = {}, shapes()
    for h in runtime.reg().histories.values():
        for i, e in enumerate(h.entries):
            for u in of(e):
                steps.setdefault(u, []).append((e.seq, i < h.cursor))
    for u, all_ in steps.items():
        on = [n for n, applied in sorted(all_) if applied]
        assert on == sorted(n for n, _a in all_)[:len(on)], (where, "not one time", sorted(all_))
        want = SHAPE[u, on[-1]] if on else FIRST[u]
        assert u not in now or now[u] == want, (where, want, now[u])


def walk(names="EB"):
    """Every place of every list, down, up and across."""
    was, end = ids(), shapes()
    for n in names:
        top = len(hist(n).entries)
        for p in (*range(top, -1, -1), *range(top + 1), 0, top, top // 2, top):
            go(n, p)
            assert hist(n).cursor == p, (n, p, hist(n).cursor)
            right((n, p), was)
        assert {u: s for u, s in shapes().items() if u in end} == end, (n, "not all came back", end, shapes())     # (a mesh nobody used isn't in an opened file)


def change(name, me):
    bpy.data.objects[name].data = bpy.data.meshes[me]
    C.view_layer.objects.active = bpy.data.objects[name]
    C.view_layer.update()
    datarec.finish_operation("Change Mesh")


def in_turn():
    """E takes b; E, B, E, B stroke it: each stroke is one step, in the list of its object. Gives a list with a stroke of it, and its place before the first."""
    SHAPE.clear()
    FIRST.clear()
    start(E="e", B="b")
    FIRST.update(shapes())
    act(change, "E", "b")
    for i, n in enumerate("EBEB"):
        assert act(alone, n, (i + 1) / 10) == 1, (i, n)
    b = idmap.uid_of(bpy.data.meshes["b"])
    lists = {n: sum(b in of(e) for e in hist(n).entries) for n in "EB"}
    assert min(lists.values()) >= 2, ("not two lists", lists)
    return min((e.seq, n, i) for n in "EB" for i, e in enumerate(hist(n).entries) if b in of(e))[1:]


def test_every_place_of_both():
    in_turn()
    walk()


def test_both_go_to_the_same_time():
    n, first = in_turn()
    if all(any(of(e) for e in hist(x).entries) for x in "EB"):
        other = "B" if n == "E" else "E"
        assert warnings.TXT_KIN.format(names=repr(other), go="goes", use="it uses") in [t for _k, t in warnings.everything_notes(C, bpy.data.objects[n])]
    for pos, want in ((first, 0.0), (len(hist(n).entries), 0.4), (first, 0.0)):
        go(n, pos)
        assert z("b") == want, (pos, want, z("b"))


def test_a_stroke_on_the_other_one_while_both_are_back():
    for n in "EB":
        go(*in_turn())
        act(put, n, 0.9)
        assert z("b") == 0.9, (n, z("b"))
        walk()


def test_a_chain_and_a_history_without_steps_of_the_mesh():
    at = in_turn()
    obj("D", bpy.data.meshes["b"])          # a linked duplicate that never had a step
    obj("X", mesh("x"))
    obj("C", mesh("c"))
    tick()
    act(put, "C", 0.5)
    act(change, "B", "c")
    act(put, "B", 0.6)
    act(put, "C", 0.7)
    x_at = hist("X") and hist("X").cursor
    walk("EBC")
    go(*at)
    assert z("b") == 0.0 and (hist("X") and hist("X").cursor) == x_at, (z("b"), x_at)


def test_movie_mode_takes_both():
    n, first = in_turn()
    was = ids()
    C.view_layer.objects.active = bpy.data.objects[n]
    runtime.goto._movie = runtime.IN_HANDLER[0] = True
    try:
        for pos in (first, *range(first, len(hist(n).entries) + 1)):
            runtime.goto(C, pos, final=False)
            right(pos, was)
    finally:
        runtime.goto._movie = runtime.IN_HANDLER[0] = False
    tick()
    right("after", was)


def test_saved_in_the_middle_and_opened():
    n, first = in_turn()
    was = ids()
    go(n, first + 1)
    path = os.path.join(tempfile.mkdtemp(), "kin.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    tick()
    right("opened", was)
    for x in "EB":
        go(x, len(hist(x).entries))
    walk()


@contextlib.contextmanager
def real_undo():
    """Every jump goes onto Blender's own undo stack, as in a window."""
    push = datarec.push_undo
    datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = lambda message="": bool(bpy.ops.ed.undo_push(message=message)), True
    try:
        bpy.ops.ed.undo_push(message="before")
        yield
    finally:
        datarec.push_undo, datarec.PUSH_IN_BACKGROUND[0] = push, False


def blenders(back):
    getattr(bpy.ops.ed, back)()
    tick()


def test_blenders_undo_of_such_a_jump():
    n, first = in_turn()
    was = ids()
    with real_undo():
        go(n, first)
        for back, want in (("undo", 0.4), ("redo", 0.0), ("undo", 0.4)):
            blenders(back)
            right(back, was)
            assert z("b") == want, (back, z("b"))


def nothing_seen(names):
    """b goes to 0.5 and back to 0.0, by one history or by two; the place of the one to jump to, before both."""
    start(**dict.fromkeys(names, "b"), C="c")
    one = put if names == "E" else alone
    one("E", 0.5)
    one(names[-1], 0.0)
    return len(hist("E").entries) - (2 if names == "E" else 1)


def cursors(names):
    return [hist(n).cursor for n in names]


def undone_after(names, mode):
    """The shape is the same at both ends of the jump: Ctrl+Z of C's stroke after it isn't taken for the jump's, the jump's own is."""
    first = nothing_seen(names)
    far, was = cursors(names), ids()
    with real_undo():
        push = datarec.push_undo            # a text says which side of the jump Blender stands on
        datarec.push_undo = lambda message="": (bpy.data.texts.new("jump"), push(message))[1]
        go("E", first)
        near = cursors(names)
        assert all(n < f for n, f in zip(near, far)) and z("b") == 0.0, (near, far, z("b"))
        c = C.view_layer.objects.active = bpy.data.objects["C"]
        if mode == "OBJECT":
            put("C", 0.3)
        else:
            bpy.ops.object.mode_set(mode=mode)
            bpy.ops.ed.undo_push(message="mode")
        if mode == "EDIT":
            bm = bmesh.from_edit_mesh(c.data)
            bm.verts.ensure_lookup_table()
            bm.verts[0].co.z = 0.3
            bmesh.update_edit_mesh(c.data)
        if mode == "SCULPT":
            assert bpy.ops.sculpt.mesh_filter(type="RANDOM", strength=1.0) == {"FINISHED"}
        else:
            bpy.ops.ed.undo_push(message="stroke")
        tick()
        assert cursors(names) == near, ("stroke", cursors(names), near)
        steps = ids()
        assert was <= steps, "a step was cut"

        def step(back):
            blenders(back)
            got, want = cursors(names), near if "jump" in bpy.data.texts else far
            assert (got, z("b"), was <= ids()) == (want, 0.0, True), (names, mode, back, "stand at", got, "not", want, z("b"))
        n = 0
        while "jump" in bpy.data.texts:
            step("undo")
            n += 1
        assert n > 1, "the first Ctrl+Z takes the stroke alone"
        for back in ["redo"] * n + ["undo"] * n + ["redo"] * n:
            step(back)
        bpy.ops.object.mode_set(mode="OBJECT")
    tick()
    put("E", 0.7)                       # and they go on working there
    assert z("b") == 0.7 and hist("E").cursor == len(hist("E").entries), (z("b"), cursors(names))


def test_a_stroke_undone_after_a_jump_that_changed_nothing():
    undone_after("EB", "OBJECT")


def test_the_same_with_one_history():
    undone_after("E", "OBJECT")


def test_the_same_in_edit_mode():
    for names in ("E", "EB"):
        undone_after(names, "EDIT")


def test_the_same_in_sculpt_mode():
    for names in ("E", "EB"):
        undone_after(names, "SCULPT")


def test_blenders_undo_of_a_deleted_objects_step():
    """Global on: the jump moves only the step of an object that is gone, on a mesh still in use."""
    start(E="b", B="b", C="c")
    alone("E", 0.5)
    alone("B", 0.9)
    gone = hist("B")
    bpy.data.objects.remove(bpy.data.objects["B"])
    datarec.finish_operation("Delete")
    tick()
    runtime.set_global(C, True)
    was = ids()
    vis = runtime._visible_uids()
    top = runtime._gpos(vis, runtime._groups(vis))
    with real_undo():
        places = {}
        for g in range(top, -1, -1):
            runtime.global_goto(C, g)
            tick()
            places[g] = z("b"), gone.cursor, hist("E").cursor if "E" in bpy.data.objects and hist("E") else None
            if places[g][0] == 0.5:
                break
        assert g < top and places[g][1] < places[top][1], places
        for back, at in (("undo", g + 1), ("redo", g), ("undo", g + 1)):
            blenders(back)
            now = z("b"), gone.cursor, hist("E").cursor
            assert now == places[at] and ids() == was, (back, at, now, places)
    runtime.set_global(C, False)


def test_blenders_undo_of_a_drag():
    """The bar's drag over both, there and on, is one entry of Blender's undo."""
    n, first = in_turn()
    was, far = ids(), cursors("EB")
    with real_undo():
        C.view_layer.objects.active = bpy.data.objects[n]
        drag = []
        for p in range(hist(n).cursor - 1, first - 1, -1):
            runtime.goto(C, p, False, drag)
        runtime.push_drag(C)
        tick()
        near = cursors("EB")
        assert near != far and z("b") == 0.0, (near, far, z("b"))
        for back, want, at in (("undo", 0.4, far), ("redo", 0.0, near), ("undo", 0.4, far)):
            blenders(back)
            right(back, was)
            assert (z("b"), cursors("EB")) == (want, at), (back, z("b"), cursors("EB"), want, at)


if __name__ == "__main__":
    for t in (test_every_place_of_both, test_both_go_to_the_same_time, test_a_stroke_on_the_other_one_while_both_are_back,
              test_a_chain_and_a_history_without_steps_of_the_mesh, test_movie_mode_takes_both,
              test_saved_in_the_middle_and_opened, test_blenders_undo_of_such_a_jump,
              test_a_stroke_undone_after_a_jump_that_changed_nothing, test_the_same_with_one_history,
              test_the_same_in_edit_mode, test_the_same_in_sculpt_mode,
              test_blenders_undo_of_a_deleted_objects_step, test_blenders_undo_of_a_drag):
        H.run(t)
    H.finish()
