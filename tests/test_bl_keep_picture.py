"""Global history, the slider back, one act on one object: every later step stays, the picture never jumps."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest import mock

import bpy

from hindsight.bl import datarec, joinsep, runtime
from tests import harness as H
from tests import t1_gate_lib as L

C = bpy.context


def tick():
    C.view_layer.update()
    runtime._tick_once()
    datarec.tick(flush=True)


def picture():
    """What a person sees, read anew: every object's shape, place, materials and their values."""
    C.view_layer.update()
    return {o.name: ([round(c, 4) for v in o.data.vertices for c in v.co], [round(x, 4) for x in o.location],
                     [(m.name, round(m.roughness, 4)) for m in o.data.materials if m]) for o in C.scene.objects}


def ids():
    return {e.seq for h in runtime.reg().all() for e in h.entries}


def go(pos):
    was = ids()
    runtime.goto(C, pos)
    tick()
    made = [(h.uid[:4], e.seq, e.meta["label"], str(h.step(i).extra)[:260])
            for h in runtime.reg().all() for i, e in enumerate(h.entries) if e.seq not in was]
    assert ids() == was, f"the slider to {pos} cut {sorted(was - ids())}, made {made}"


def scene(back):
    """A, B, C with five strokes, moves or values each in turn; the slider to `back`. What each place showed."""
    H.fresh()
    C.scene.hindsight.use_global = True
    obs = [H.make_mesh(120, name=n) for n in "ABC"]
    for o in obs:
        o.data.materials.append(bpy.data.materials.new("M" + o.name))
    L.track_all()
    tick()
    start = (runtime.scrub_info(C) or {"len": 0})["len"]
    shown = {start: picture()}
    for k in range(5):
        for o in obs:
            if k % 2:
                o.location.x += 1 + k
                o.data.materials[0].roughness = 0.1 * k
                tick()
            else:
                H.enter(o, "SCULPT")
                H.fake_stroke(o, k, n=40)
                assert runtime.commit(o, label="Sculpt") is not None
                H.enter(o, "OBJECT")
                tick()
            shown[runtime.scrub_info(C)["len"]] = picture()
    assert len(shown) == 16, sorted(shown)
    if back is not None:
        go(start + back)
        assert picture() == shown[start + back]
    return obs, shown


def stroke(a, b, c):
    H.enter(a, "SCULPT")
    H.fake_stroke(a, 77, n=40)
    assert runtime.commit(a, label="Sculpt") is not None
    H.enter(a, "OBJECT")


def move(a, b, c):
    b.location.y += 5


def join(a, b, c):
    for o in (a, b, c):
        o.select_set(o is not b)
    C.view_layer.objects.active = a
    assert joinsep.join_with_history(C)


def separate(a, b, c):
    for o in (a, b, c):
        o.select_set(o is a)
    C.view_layer.objects.active = a
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    for p in list(a.data.polygons)[:9]:
        p.select = True
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.separate(type="SELECTED")
    bpy.ops.object.mode_set(mode="OBJECT")


def value(a, b, c):
    c.data.materials[0].roughness = 0.93


def add(a, b, c):
    H.make_mesh(60, name="New")


def delete(a, b, c):
    bpy.data.objects.remove(b)


ACTS = (stroke, move, join, separate, value, add, delete)


def play(act, back=6):
    (a, b, c), shown = scene(back)
    before, had, end = picture(), ids(), runtime.scrub_info(C)["len"]
    act(a, b, c)
    after = picture()
    assert after != before, "nothing done: proves nothing"
    for _ in range(3):
        tick()
    assert picture() == after, "the picture jumped"
    for name in before.keys() & after.keys():
        touched = {"stroke": "A", "move": "B", "join": "AC", "separate": "A", "value": "C", "delete": "B"}.get(act.__name__, "")
        assert name in touched or before[name] == after[name], f"{name} is another one"
    assert had <= ids(), ("cut", sorted(had - ids()))
    info = runtime.scrub_info(C)
    assert info["pos"] == info["len"] > end, (info, end)
    wrong = []
    for pos in [*sorted(shown, reverse=True), info["len"], *sorted(shown), info["len"]]:
        go(pos)
        if picture() != (shown.get(pos) if pos <= end else after):
            wrong.append(pos)
    assert not wrong, f"places wrong: {wrong} of {info['len']}"
    assert had <= ids()


def _case(act, back):
    def test():
        play(act, back)
    test.__name__ = f"test_{act.__name__}_after_going_back_to_{back}"
    return test


for _act in ACTS:
    for _back in (6, 13):       # 13: A is at its end but one, 14 and 15 are B's and C's
        globals()[f"test_{_act.__name__}_{_back}"] = _case(_act, _back)


def test_a_failed_join_leaves_no_step():
    (a, b, c), shown = scene(6)
    before, had, info = picture(), ids(), runtime.scrub_info(C)
    with mock.patch.object(joinsep, "_plain_join", return_value=False):
        for o in (a, b, c):
            o.select_set(o is not b)
        C.view_layer.objects.active = a
        assert not joinsep.join_with_history(C)
    for _ in range(3):
        tick()
    assert picture() == before and ids() == had, sorted(ids() ^ had)
    assert runtime.scrub_info(C)["pos"] == info["pos"]
    for pos in sorted(shown):
        go(pos)
        assert picture() == shown[pos], pos


def contents():
    return {e.seq: (e.meta["label"], str([(r.adapter, sorted(r.changes)) for r in getattr(h.step(i), "records", None) or ()]))
            for h in runtime.reg().all() for i, e in enumerate(h.entries)}


def materials():
    return {o.name: [m.name if m else None for m in o.data.materials] for o in bpy.data.objects if o.type == "MESH"}


def test_the_slider_over_a_join_makes_no_step():        # #609
    (a, b, c), shown = scene(None)
    apart = materials()
    join(a, b, c)
    for _ in range(3):
        tick()
    joined, had, end = materials(), contents(), runtime.scrub_info(C)["len"]
    for pos in (end - 1, end - 2, end - 1, end, end - 2, end, 0, end, end - 1, end):
        go(pos)
        tick()
        assert contents() == had, (pos, sorted(contents().items() ^ had.items()))
        assert pos not in (end - 2, end) or materials() == (joined if pos == end else apart), (pos, materials())
    go(end - 2)
    before, had = picture(), ids()
    bpy.data.objects["C"].location.x += 1.0             # go on working in what came back
    C.view_layer.update()
    for _ in range(3):
        tick()
    assert had < ids() and picture() != before
    after, n = picture(), runtime.scrub_info(C)["len"]
    go(end - 2)
    assert picture() == before
    go(n)
    assert picture() == after and materials() == apart, materials()


def test_a_commit_with_500_histories_costs_nothing_more():
    import timeit
    (a, b, c), _ = scene(None)
    R = runtime.reg()
    for i in range(500):
        R.create(f"none{i}")
    was = min(timeit.repeat(runtime.others_behind, number=20, repeat=9)) / 20 * 1000
    print(f"RESULT others_behind with {len(R.all())} histories: {was:.3f} ms")
    assert was < 0.3, was


if __name__ == "__main__":
    for _name, _test in list(globals().items()):
        if _name.startswith("test_"):
            H.run(_test)
    H.finish()
