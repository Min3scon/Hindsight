"""Histories with steps of one mesh go to the same time together, Global history off (acts 20 and 21)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime, warnings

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


def in_turn():
    """E takes b; E, B, E, B stroke it. Gives E's place before its first stroke."""
    start(E="e", B="b")
    bpy.data.objects["E"].data = bpy.data.meshes["b"]
    C.view_layer.objects.active = bpy.data.objects["E"]
    C.view_layer.update()
    datarec.finish_operation("Change Mesh")
    first = len(hist("E").entries)
    for i, n in enumerate("EBEB"):
        put(n, (i + 1) / 10)
    assert z("b") == 0.4 and len(hist("E").entries) == first + 2, (z("b"), first, [e.target for e in hist("E").entries])
    return first


def test_both_go_to_the_same_time():
    first = in_turn()
    was, b_end = ids(), len(hist("B").entries)
    assert any("goes along: it uses the same mesh" in t for _k, t in warnings.evaluate(C, bpy.data.objects["E"])) if hasattr(warnings, "evaluate") \
        else runtime.kin_names(hist("E")) == ["B"]
    # place of E -> what b was right before E's next step
    for pos, want in ((first + 1, 0.2), (first, 0.0), (first + 1, 0.2), (first + 2, 0.4), (first, 0.0), (first + 2, 0.4)):
        go("E", pos)
        assert z("b") == want and hist("E").cursor == pos, (pos, want, z("b"))
        assert b_end - hist("B").cursor == {0.4: 0, 0.2: 1, 0.0: 2}[want], (pos, hist("B").cursor, b_end)
        assert ids() == was, (pos, "a step was made or cut")


def test_a_stroke_on_the_other_one_while_both_are_back():
    first = in_turn()
    was, n_e, n_b = ids(), len(hist("E").entries), len(hist("B").entries)
    go("E", first)
    put("B", 0.9)
    tick()
    assert was <= ids(), "a step was cut"
    assert z("b") == 0.9 and (len(hist("E").entries), len(hist("B").entries)) == (n_e + 1, n_b + 2), (
        z("b"), [e.label for e in hist("E").entries], [e.label for e in hist("B").entries])
    now = ids()
    for pos, want in ((n_b + 1, 0.0), (n_b, 0.4), (n_b + 2, 0.9)):
        go("B", pos)
        assert z("b") == want and ids() == now, (pos, want, z("b"))


def test_a_chain_and_a_history_without_steps_of_the_mesh():
    first = in_turn()
    obj("D", bpy.data.meshes["b"])          # a linked duplicate that never had a step
    obj("X", mesh("x"))
    tick()
    b, me = bpy.data.objects["B"], mesh("c")
    obj("C", me)
    tick()
    put("C", 0.5)
    b.data = me
    C.view_layer.objects.active = b
    C.view_layer.update()
    datarec.finish_operation("Change Mesh")
    put("B", 0.6)
    put("C", 0.7)
    was, x_at = ids(), hist("X") and hist("X").cursor
    go("E", first)
    assert (z("b"), z("c")) == (0.0, 0.0), (z("b"), z("c"))
    assert ids() == was and (hist("X") and hist("X").cursor) == x_at
    go("E", len(hist("E").entries))
    assert (z("b"), z("c")) == (0.4, 0.7) and ids() == was, (z("b"), z("c"))
    assert all(h.cursor == len(h.entries) for h in runtime.reg().histories.values())


def test_movie_mode_takes_both():
    first = in_turn()
    was = ids()
    C.view_layer.objects.active = bpy.data.objects["E"]
    runtime.goto._movie = runtime.IN_HANDLER[0] = True
    try:
        for pos, want in ((first, 0.0), (first + 1, 0.2), (first + 2, 0.4)):
            runtime.goto(C, pos, final=False)
            assert z("b") == want, (pos, z("b"))
    finally:
        runtime.goto._movie = runtime.IN_HANDLER[0] = False
    tick()
    assert ids() == was


def test_saved_in_the_middle_and_opened():
    first = in_turn()
    was = ids()
    go("E", first + 1)
    path = os.path.join(tempfile.mkdtemp(), "kin.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    tick()
    assert z("b") == 0.2 and ids() == was, (z("b"), len(ids()), len(was))
    for pos, want in ((first, 0.0), (first + 2, 0.4)):
        go("E", pos)
        assert z("b") == want and ids() == was, (pos, z("b"))


def test_blenders_undo_of_such_a_jump():
    first = in_turn()
    was, b_end = ids(), hist("B").cursor
    bpy.ops.ed.undo_push(message="before")
    go("E", first)
    for back, want in (("undo", 0.4), ("redo", 0.0)):
        getattr(bpy.ops.ed, back)()
        tick()
        assert z("b") == want and ids() == was, (back, z("b"))
        assert (hist("B").cursor == b_end) == (want == 0.4), (back, hist("B").cursor)


if __name__ == "__main__":
    for t in (test_both_go_to_the_same_time, test_a_stroke_on_the_other_one_while_both_are_back,
              test_a_chain_and_a_history_without_steps_of_the_mesh, test_movie_mode_takes_both,
              test_saved_in_the_middle_and_opened, test_blenders_undo_of_such_a_jump):
        H.run(t)
    H.finish()
