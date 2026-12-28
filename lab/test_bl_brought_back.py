"""#500: an object a jump brings back over its Delete. Its own history can stand at another step by now, so it gets that
step's values; but what it was deleted with and no step has (changed while nothing was recorded for it) is never written
over, and no recorded step is cut for it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib

import bpy

import tests.harness as H
from hindsight.bl import datarec, filtering, idmap, runtime
from tests.test_bl_position_true import C, Desk, delete


@contextlib.contextmanager
def desk(*names):
    d = Desk(names or ("Ball",), everywhere=True)
    try:
        yield d
    finally:
        d.close()


@contextlib.contextmanager
def left_out(name):
    """Collection Filtering, Blacklist, with the object in a listed collection"""
    c = bpy.data.collections.new("Out")
    C.scene.collection.children.link(c)
    c.objects.link(bpy.data.objects[name])
    datarec.finish_operation("Collection")
    was, filtering.listed_collections = filtering.listed_collections, lambda scene: [c]
    C.scene.hindsight.filter_mode = 'BLACKLIST'
    try:
        assert runtime.is_excluded(bpy.data.objects[name])
        yield
    finally:
        C.scene.hindsight.filter_mode = 'NONE'
        filtering.listed_collections = was


def resize(name="Ball"):
    bpy.data.objects[name].scale[0] = 3
    C.view_layer.update()
    bpy.ops.ed.undo_push(message="Resize")
    datarec.finish_operation("Resize")


def size():
    return len(runtime._groups(runtime._visible_uids()))


def steps():
    return {u: [e.seq for e in h.entries] for u, h in runtime._REG.histories.items()}


def go(p, final=False):
    """One place of the slider, and what the timer does after it"""
    before = steps()
    runtime.global_goto(C, p, final)
    C.view_layer.update()
    datarec.flush_pending()
    now = steps()
    cut = {u: [s for s in ids if s not in now.get(u, ())] for u, ids in before.items()}
    assert not any(cut.values()), f"position {p} cut the steps {cut}"


def scale(name="Ball"):
    return bpy.data.objects[name].scale[0]


def test_changed_while_left_out_then_deleted():
    with desk() as d:
        d.change("location")
        with left_out("Ball"):
            resize()
        delete("Ball")
        go(size() - 1, True)
        assert scale() == 3, f"scale {scale()}"


def test_changed_while_left_out_then_deleted_and_the_slider_dragged_twice():
    """The global slider as a person moves it (runtime.goto): the size no step has yet becomes one, the next jump writes over it"""
    with desk() as d:
        C.scene.hindsight.use_global = True
        d.change("location")
        with left_out("Ball"):
            resize()
        delete("Ball")
        for back in (1, 2):
            runtime.goto(C, size() - back)
            C.view_layer.update()
            datarec.flush_pending()
        h = d.hist("Ball")
        assert any(3 in map(float, c[1]) for i in range(len(h.entries)) for r in h.step(i).records
                   for k, c in r.changes.items() if k == "scale"), f"the size is in no step, on screen {scale()}"


def test_deleted_while_left_out():
    with desk() as d:
        d.change("location")
        with left_out("Ball"):
            resize()
            delete("Ball")
        go(size() - 1, True)
        assert scale() == 3, f"scale {scale()}"


def test_no_step_is_cut_for_what_no_step_has():
    """The slider clicked far back, or Blender's undo in between: the cursor of its history isn't at the end"""
    with desk() as d:
        d.change("location")
        d.change("location")
        with left_out("Ball"):
            resize()
        delete("Ball")
        end = size()
        runtime.begin_drag()
        for p in (1, end, 0, end - 1):
            go(p)
        h = d.hist("Ball")
        assert scale() == 3 or any(3 in map(float, c[1]) for i in range(len(h.entries)) for r in h.step(i).records
                                   for k, c in r.changes.items() if k == "scale"), "the size is in no step"


def test_two_objects_brought_back_at_once():
    """Deleted together at their step 1, step 2 of both back by Blender's undo, one new step each"""
    with desk("Ball", "Cube") as d:
        for kind in ("location", "scale"):
            for name in d.names:
                d.change(kind, name)
        runtime.global_goto(C, 2, True)
        for o in C.view_layer.objects:
            o.select_set(True)
        bpy.ops.object.delete()
        bpy.ops.ed.undo_push(message="Delete")
        datarec.finish_operation("Delete")
        d.native("undo", 5)
        d.native("redo", 2)
        d.change("location", "Cube")
        d.change("location", "Ball")
        end = size()
        for p in (*range(end, -1, -1), *range(end + 1)):
            go(p)


def test_the_others_on_the_timeline_are_put_back_after_a_marked_one():
    """Two objects on one timeline: Ball is left as it came back, Cube still gets its recorded values"""
    with desk("Ball", "Cube") as d:
        for name in d.names:
            d.change("location", name)
        ball, cube = (bpy.data.objects[n] for n in d.names)
        was = cube.location.x
        for ob in (ball, cube):
            ob.location.x += 5
        C.view_layer.update()
        h, b, c = runtime.history_of(ball), idmap.uid_of(ball), idmap.uid_of(cube)
        h.off = {b: datarec._state(b).values, c: datarec.capture(cube)}
        moved = ball.location.x
        datarec.put_back(h)
        assert ball.location.x == moved, f"Ball {ball.location.x}"
        assert cube.location.x == was, f"Cube {cube.location.x}, recorded {was}"
        assert list(h.off) == [b]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
