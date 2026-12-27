"""Choice 19: no step is ever replaced. What is made after going back comes after the last step, every later step stays,
and every place shows what was there when its step was made."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import random
import bpy
import tests.harness as H
from hindsight.bl import datarec, joinsep, runtime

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
            go(2 if not turn else rnd.randrange(len(had)))
            H.fake_stroke(ob, 900 + turn, n=60)
            assert runtime.commit(ob) is not None
            shown.append(H.snapshot(ob))
            assert ids(h)[:-1] == had, (seed, turn, had, ids(h))
            for pos in [*range(len(had), -1, -1), len(had) + 1]:
                go(pos)
                H.assert_same(H.snapshot(ob), shown[pos], f"seed {seed} turn {turn} place {pos}")
            assert ids(h)[:-1] == had, "the slider made or cut a step"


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
    assert ids(h)[:-1] == had, (had, ids(h))
    for pos, want in ((4, (4, 0)), (5, (2, 7)), (1, (1, 0)), (5, (2, 7))):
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


if __name__ == "__main__":
    for t in (test_strokes, test_value, test_join):
        H.run(t)
    H.finish()
