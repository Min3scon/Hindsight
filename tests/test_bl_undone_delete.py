"""#532: an undone Delete stays in the list, and the slider back over it cuts recorded steps."""
import contextlib, os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy

import tests.harness as H
from hindsight.bl import datarec, runtime
from tests.test_bl_brought_back import go, size, steps
from tests.test_bl_position_true import C, Desk, another_mesh, join_other, multires_visit


@contextlib.contextmanager
def desk(*names):
    d = Desk(names or ("Ball",), everywhere=True)
    C.scene.hindsight.use_global = True
    try:
        yield d
    finally:
        d.close()


def back_by_undo(d, names, second="scale", undos=3):
    """Every object deleted at its step 1, its step 2 back by Blender's undo, one new step"""
    for kind in ("location", second):
        for name in names:
            d.change(kind, name)
    runtime.global_goto(C, len(names), True)
    for o in C.view_layer.objects:
        o.select_set(o.name in names)
    bpy.ops.object.delete()
    bpy.ops.ed.undo_push(message="Delete")
    datarec.finish_operation("Delete")
    d.native("undo", undos)
    d.native("redo")
    d.change("location", names[0])


def both_ways(d, names):
    bad, end = [], size()
    runtime.begin_drag()
    for p in (*range(end, -1, -1), *range(end + 1)):
        go(p)
        for n in names:
            h = d.hist(n)
            if h is not None and d.look(n) != d.truth.get((n, h._id(h.cursor))):
                bad.append(f"{n} at {p}, its step {h.cursor}")
    assert not bad, bad


def test_one_object_brought_back():
    for undos in (2, 3):
        with desk() as d:
            back_by_undo(d, ("Ball",), undos=undos)
            both_ways(d, ("Ball",))


def strayed(special):
    """A step after its Delete can't be crossed on the states alone: its state stays at that step, the cursor doesn't"""
    with desk() as d:
        back_by_undo(d, ("Ball",))
        special(bpy.data.objects["Ball"], d)
        C.view_layer.update()
        bpy.ops.ed.undo_push(message="Special")
        datarec.finish_operation("Special")
        d.learn()
        both_ways(d, ("Ball",))


def test_strayed_after_another_mesh():
    strayed(another_mesh)


def test_strayed_after_a_join():
    strayed(join_other)


def test_strayed_after_multires():
    strayed(multires_visit)


def last_is_the_screen(d):
    """The marker is at the end, and the slider shows there what is on screen now; no step cut on the way"""
    names, end = [o.name for o in bpy.data.objects if o.type == "MESH"], size()
    now = {n: d.look(n) for n in names}
    at = runtime._gpos(runtime._visible_uids(), runtime._groups(runtime._visible_uids()))
    assert at == end, f"the marker is at {at} of {end}"
    for p in (*range(end, -1, -1), *range(end + 1)):
        go(p, True)
    left = {n: d.look(n) for n in now if n in bpy.data.objects}
    assert left == now, f"at the end {[n for n in now if left.get(n) != now[n]]} not as on screen"


def operator(d, names, run, label):
    for o in C.view_layer.objects:
        o.select_set(o.name in names)
    C.view_layer.objects.active = bpy.data.objects[names[0]]
    run()
    C.view_layer.update()
    bpy.ops.ed.undo_push(message=label)
    datarec.finish_operation(label)


def deleted(d, *names):
    operator(d, names, bpy.ops.object.delete, "Delete")


def test_the_recipe():
    with desk() as d:
        d.change("location")
        n = size()
        deleted(d, "Ball")
        d.native("undo")
        d.change("location")
        assert size() == n + 1, f"{size()} positions: the undone Delete is still there"
        last_is_the_screen(d)


def test_a_stroke_after_an_undone_delete():
    with desk() as d:
        d.change("location")
        n = size()
        deleted(d, "Ball")
        d.native("undo")
        d.change("stroke")
        assert size() == n + 1
        last_is_the_screen(d)


def test_redo_instead_of_a_change_cuts_nothing():
    with desk() as d:
        d.change("location")
        deleted(d, "Ball")
        was = steps()
        d.native("undo")
        bpy.ops.ed.redo()
        assert steps() == was and "Ball" not in C.scene.objects
        go(size() - 1, True)
        assert "Ball" in C.scene.objects


def test_duplicate_undone_and_the_original_changed():
    with desk() as d:
        d.change("location")
        operator(d, ("Ball",), bpy.ops.object.duplicate, "Duplicate")
        d.native("undo")
        was = steps()
        d.change("location")
        nothing_lost(was)
        last_is_the_screen(d)


def nothing_lost(was):
    lost = {u: ids for u, ids in was.items() if not set(ids) <= set(steps().get(u, ()))}
    assert not lost, f"steps lost: {lost}"


def test_two_objects_deleted_and_one_changed():
    with desk("Ball", "Head") as d:
        d.change("location", "Ball")
        d.change("location", "Head")
        deleted(d, "Ball", "Head")
        d.native("undo")
        was = steps()
        d.change("location", "Ball")
        nothing_lost(was)
        last_is_the_screen(d)


def test_only_the_other_object_was_undone():
    """#573, by Blender's undo and by the slider"""
    for kind in ("location", "mesh"):
        for by_slider in (False, True):
            with desk("Ball", "Head") as d:
                d.change("location", "Ball")
                n = size()
                d.change(kind, "Head")
                d.change(kind, "Head")
                if by_slider:
                    go(n, True)
                else:
                    d.native("undo", 2)
                was = steps()
                d.change("location", "Ball")
                nothing_lost(was)
                assert size() == n + 3, size()
                last_is_the_screen(d)


def test_after_save_and_reopen():
    with desk("Ball", "Head") as d:
        d.change("location", "Ball")
        d.change("location", "Head")
        deleted(d, "Ball")
        d.native("undo", 2)
        d.change("location", "Ball")
        path = os.path.join(tempfile.mkdtemp(), "undone.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        last_is_the_screen(d)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
