"""Choice 19: no step is ever replaced. What is made after going back comes after the last step, every later step stays,
and every place shows what was there when its step was made."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import random
from unittest import mock
import bpy
import tests.harness as H
from hindsight.bl import datarec, joinsep, runtime
from hindsight.core import globaltl, step
from hindsight.core.types import DATA, Step

C = bpy.context


def tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick()


def go(pos):
    runtime.goto(C, pos)
    tick()


def ids(h):
    return [e.seq for e in h.entries]


def is_back(e):
    return e.meta["label"].startswith("Back to ") and globaltl.back_number(e) is not None


def test_strokes():
    for seed in range(5):
        rnd = random.Random(seed)
        H.fresh()
        ob = H.make_mesh(400, name="A")
        H.enter(ob, "SCULPT")
        shown = [H.snapshot(ob)]
        for s in range(5):
            H.fake_stroke(ob, seed * 10 + s, n=60)
            assert runtime.commit(ob) is not None
            shown.append(H.snapshot(ob))
        h = runtime.history_of(ob)
        for turn in range(3):
            had = ids(h)
            to = 2 if not turn else rnd.randrange(len(had))
            go(to)
            H.fake_stroke(ob, 900 + turn, n=60)
            assert runtime.commit(ob) is not None
            shown += [shown[to], H.snapshot(ob)]        # "Back to step": a place that shows where the stroke began
            assert ids(h)[:-2] == had and is_back(h.entries[-2]), (seed, turn, had, ids(h))
            for pos in [*range(len(had) + 1, -1, -1), len(had) + 2]:
                go(pos)
                H.assert_same(H.snapshot(ob), shown[pos], f"seed {seed} turn {turn} place {pos}")
            assert ids(h)[:-2] == had, "the slider made or cut a step"


def tracked(name):
    ob = H.make_mesh(100, name=name)
    datarec.set_tracked(ob, True)
    tick()
    return ob


def test_value():
    H.fresh()
    ob = tracked("A")
    for x in range(1, 5):
        ob.location.x = x
        C.view_layer.update()
        assert datarec.commit("Move", [runtime.obj_uid(ob)])
    h = runtime.history_of(ob)
    had = ids(h)
    go(2)
    assert ob.location.x == 2 and ids(h) == had
    ob.location.y = 7
    C.view_layer.update()
    datarec.commit("Move", [runtime.obj_uid(ob)])
    assert ids(h)[:-2] == had and is_back(h.entries[-2]), (had, ids(h))
    for pos, want in ((4, (4, 0)), (5, (2, 0)), (6, (2, 7)), (1, (1, 0)), (5, (2, 0)), (6, (2, 7))):
        go(pos)
        assert tuple(ob.location[:2]) == want, (pos, want, tuple(ob.location))


def test_join():
    H.fresh()
    a, b = H.make_mesh(200, name="A"), H.make_mesh(200, name="B")
    for ob in (a, b):
        H.enter(ob, "SCULPT")
        for s in range(4):
            H.fake_stroke(ob, s, n=40)
            assert runtime.commit(ob) is not None
        bpy.ops.object.mode_set(mode="OBJECT")
    ha, hb = runtime.history_of(a), runtime.history_of(b)
    had = set(ids(ha) + ids(hb))
    C.view_layer.objects.active = a
    go(1)
    for ob in (a, b):
        ob.select_set(True)
    assert joinsep.join_with_history(C)
    h = runtime.history_of(C.view_layer.objects.active)
    assert had <= set(ids(h)), ("cut", sorted(had - set(ids(h))))
    assert [e.meta["label"] for e in h.entries[-2:]] == ["Back to step 1", "Join"], [e.meta["label"] for e in h.entries]


def whole_tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick(flush=True)
    runtime.note_op()


def test_f9():
    """Adjust Last Operation is one step however often the number changes, also after going back; an undo by hand and a
    new act are two. Blender's own ed.undo_redo needs a window (it ends the bpy module): here its undo is played, then
    the operator again, and the operator Blender keeps is said by hand."""
    op = [0, 0]
    for back in (0, 2):
        H.fresh()
        ob = tracked("A")
        C.view_layer.objects.active = ob
        ob.select_set(True)
        for x in range(1, 5):
            ob.location.y = x
            C.view_layer.update()
            assert datarec.commit("Move", [runtime.obj_uid(ob)])
        h = runtime.history_of(ob)
        if back:
            go(back)
        bpy.ops.ed.undo_push(message="before")
        had, first = ids(h), 2 if back else 1       # first: how many steps the first act after going back makes
        with mock.patch.object(runtime, "_last_op", lambda: tuple(op)):
            op[:] = op[0] + 1, 1
            bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(1, 0, 0))
            whole_tick()
            assert ids(h)[:-first] == had, (back, had, ids(h))
            for x in (2, 3, 4, 5, 3, 6):
                op[1] = x
                bpy.ops.ed.undo()
                bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(x, 0, 0))
                whole_tick()
                ob, h = bpy.data.objects["A"], runtime.history_of(bpy.data.objects["A"])
                assert ob.location.x == x and ids(h)[:-first] == had, (back, x, tuple(ob.location), had, ids(h))
            had = ids(h)
            bpy.ops.ed.undo()
            whole_tick()
            assert ids(h) == had, ("Blender's undo", had, ids(h))
            op[:] = op[0] + 1, 1
            bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(0, 0, 9))
            whole_tick()
        h = runtime.history_of(bpy.data.objects["A"])
        assert ids(h)[:-2] == had and is_back(h.entries[-2]), ("a new act after an undo", had, ids(h))
        for pos, want in ((len(had), (6, back or 4, 0)), (len(had) + 1, (0, back or 4, 0)), (len(had) + 2, (0, back or 4, 9)),
                          (len(had) - 1, (0, back or 4, 0)), (1, (0, 1, 0))):
            go(pos)
            assert tuple(bpy.data.objects["A"].location) == want, (pos, want, tuple(bpy.data.objects["A"].location))


def test_push_in_front_of_a_person():
    """A path that forgot to go to the end: an error in the tests, never in front of a person; nothing is cut."""
    H.fresh()
    ob = tracked("A")
    for x in range(1, 5):
        ob.location.x = x
        C.view_layer.update()
        datarec.commit("Move", [runtime.obj_uid(ob)])
    h = runtime.history_of(ob)
    go(2)
    had = ids(h)
    ob.location.x = 9
    C.view_layer.update()
    new = Step(seq=0, label="Move", mode="OBJECT", target=runtime.obj_uid(ob), kind=DATA)
    was, step.VERIFY = step.VERIFY, True
    try:
        h.push(new)
        raise AssertionError("no error in the tests")
    except ValueError:
        assert ids(h) == had
    finally:
        step.VERIFY = False
    try:
        assert h.push(new) is False
    finally:
        step.VERIFY = was
    assert ids(h)[:-2] == had and is_back(h.entries[-2]) and h.cursor == len(had) + 2, (had, ids(h))
    for pos, x in ((4, 4), (5, 2), (6, 9), (2, 2), (5, 2), (6, 9)):
        go(pos)
        assert ob.location.x == x, (pos, tuple(ob.location))
    # nothing changed on screen: no "Back to step" that nobody made
    go(2)
    had = ids(h)
    step.VERIFY = False
    try:
        h.push(Step(seq=0, label="Move", mode="OBJECT", target=runtime.obj_uid(ob), kind=DATA))
    finally:
        step.VERIFY = was
    assert ids(h) == had and ob.location.x == 2, ("a step nobody made", had, ids(h))


if __name__ == "__main__":
    for t in (test_strokes, test_value, test_join, test_f9, test_push_in_front_of_a_person):
        H.run(t)
    H.finish()
