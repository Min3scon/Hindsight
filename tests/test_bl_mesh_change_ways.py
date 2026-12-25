"""#655: ways to change the mesh of an object between strokes, then the slider over them, back and forward, a window's tick
after each move. A jump arrives, with the shapes that place always had, or it is refused: with a message, at the same place,
with the same shapes. No move makes a step or takes one away. Meshes that only this object uses: it must arrive.

    python tests/test_bl_mesh_change_ways.py
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl
from tests import t1_gate_lib as L, test_bl_jump_then_tick as T, test_bl_shared_jump as S

C, ob, settle = T.C, T.ob, T.settle
TOLD = []


def shapes():
    return {o.name: (o.data.name, T.crc(o)) for o in bpy.data.objects if o.type == "MESH"}


def glob():
    v = runtime._visible_uids()
    return runtime._gpos(v, runtime._groups(v)), globaltl.global_length(runtime.reg(), v)


def start(alone=False):
    H.fresh()
    for i, n in enumerate(("Head", "Ball", "Third")):
        H.make_mesh((300, 900, 500)[i], n, (3 * i, 0, 0))
    L.track_all()
    c = ob("Head").copy()
    if alone:
        c.data = c.data.copy()
    c.name = "Copy"
    C.scene.collection.objects.link(c)
    datarec.set_tracked(c, True)
    C.scene.hindsight.use_global = True
    C.view_layer.objects.active = c
    settle()
    return c


def give(o, me):
    o.data = me
    settle()


def active(n):
    H.enter(C.view_layer.objects.active, "OBJECT")
    C.view_layer.objects.active = ob(n)
    settle()


def st(n, seed):
    active(n)
    T.stroke(ob(n), seed)
    H.enter(ob(n), "OBJECT")
    settle()


def walk(low, mode=None, between=None):
    """(faults, how many jumps were refused)"""
    if mode:
        H.enter(C.view_layer.objects.active, mode)
        settle()
    first, (at, n) = T.steps(), glob()
    seen, refused = {at: shapes()}, 0
    for p in [*range(n - 1, low - 1, -1), *range(low + 1, n + 1), low, n, low + 1, n, n - 1, n]:
        at, was = glob()[0], shapes()
        TOLD.clear()
        runtime.global_goto(C, p)
        now, here = shapes(), glob()[0]
        if here != p:
            refused += 1
            if here != at or now != was or not TOLD:
                return [(at, p, "refused, but at", here, "same shapes", now == was, "told", len(TOLD))], refused
        if between:
            between()
        settle()
        if T.steps() != first:
            return [(at, p, "steps", len(first), len(T.steps()))], refused
        if shapes() != now or seen.setdefault(here, now) != now:
            return [(at, p, "shape", [k for k in now if seen[here].get(k) != now[k]])], refused
    return [], refused


def three_meshes():
    c = start(); st("Copy", 1); give(c, ob("Ball").data); st("Copy", 2); give(c, ob("Third").data); st("Copy", 3)
    return walk(4)


def there_and_back_again():
    c = start(); m = c.data; st("Copy", 1); give(c, ob("Ball").data); st("Copy", 2); give(c, m); st("Copy", 3)
    return walk(4)


def two_changes_no_stroke_between():
    c = start(); st("Copy", 1); give(c, ob("Ball").data); give(c, ob("Third").data); st("Copy", 2)
    return walk(4)


def owner_sculpts_between():
    c = start(); st("Copy", 1); give(c, ob("Ball").data); st("Ball", 7); st("Copy", 2); st("Ball", 8)
    return walk(4)


def head_sculpts_after_the_copy_left():
    c = start(); st("Copy", 1); give(c, ob("Ball").data); st("Head", 6); st("Copy", 2)
    return walk(4)


def two_copies_change_together():
    c = start(); d = c.copy(); d.name = "Copy2"; C.scene.collection.objects.link(d); datarec.set_tracked(d, True); settle()
    st("Copy", 1); c.data = ob("Ball").data; give(d, ob("Ball").data); st("Copy2", 2); st("Copy", 3)
    return walk(5)


def another_object_active_while_sliding():
    c = start(); st("Copy", 1); give(c, ob("Ball").data); st("Copy", 2)
    w = iter(["Head", "Ball", "Third", "Copy"] * 40)
    return walk(4, None, lambda: active(next(w)))


def new_stroke_in_the_middle():
    c = start(); st("Copy", 1); give(c, ob("Ball").data); st("Copy", 2)
    runtime.global_goto(C, glob()[1] - 2); settle(); st("Copy", 9)
    return walk(4)


def saved_and_opened():
    c = start(); st("Copy", 1); give(c, ob("Ball").data); st("Copy", 2)
    end, p = shapes(), os.path.join(tempfile.mkdtemp(), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=p)
    bpy.ops.wm.open_mainfile(filepath=p)
    C.view_layer.objects.active = ob("Copy")
    settle()
    return ([("opened", "shape")], 0) if shapes() != end else walk(4)


def single_user_twice_in_sculpt_mode():
    c = start(); T.stroke(c, 1)
    for k in (2, 3):
        give(c, c.data.copy()); H.fake_stroke(c, k); settle()
    return walk(4, "SCULPT")


def _alone(mode, sizes):
    c = start(alone=True); T.stroke(c, 1); H.enter(c, mode); settle()
    for k, n in enumerate(sizes):
        o = H.make_mesh(n, "Other", (0, 9, 0)); me = o.data
        bpy.data.objects.remove(o)
        C.view_layer.objects.active = c
        give(c, me); T.stroke(c, k + 2); H.enter(c, mode); settle()
    return walk(4, mode)


def own_meshes_in_sculpt_mode():
    return _alone("SCULPT", (900, 500))


def own_meshes_in_object_mode():
    return _alone("OBJECT", (900, 500))


def own_meshes_of_one_size():
    return _alone("SCULPT", (300, 300))


def left_and_back_in_sculpt_mode():
    """E gets a mesh of its own, F's is changed, E goes back to it: E's state is of the mesh it left when it lands there"""
    shapes_, pos = S.build("eLfB", S.do_menu, "F")
    C.view_layer.objects.active = ob("E")
    H.enter(ob("E"), "SCULPT"); settle()
    first, ends, refused = T.steps(), sorted(set(pos)), 0
    for i in S.two_jump_walk(len(ends) - 1):
        at, was = glob()[0], shapes()
        TOLD.clear()
        runtime.global_goto(C, ends[i])
        here = glob()[0]
        if here != ends[i]:
            refused += 1
            if here != at or shapes() != was or not TOLD:
                return [(at, ends[i], "refused, but at", here, "told", len(TOLD))], refused
        settle()
        if T.steps() != first:
            return [(at, ends[i], "steps", len(first), len(T.steps()))], refused
        if here == ends[i] and shapes_.wrong(here):
            return [(at, here, "shape")], refused
    return [], refused


ARRIVES = [single_user_twice_in_sculpt_mode, own_meshes_in_sculpt_mode, own_meshes_in_object_mode, own_meshes_of_one_size]
ALL = [three_meshes, there_and_back_again, two_changes_no_stroke_between, owner_sculpts_between, head_sculpts_after_the_copy_left,
       two_copies_change_together, another_object_active_while_sliding, new_stroke_in_the_middle, saved_and_opened,
       left_and_back_in_sculpt_mode] + ARRIVES


def test_a_jump_over_a_change_of_mesh_arrives_or_is_refused_undamaged():
    bad, tell = {}, runtime.tell
    runtime.tell = lambda *a, **k: (TOLD.append(a), tell(*a, **k))[1]
    try:
        for f in ALL:
            try:
                wrong, refused = f()
            except Exception as e:
                wrong, refused = [repr(e)[:150]], 0
            if refused and f in ARRIVES:
                wrong = wrong + [f"{refused} jumps refused"]
            if wrong:
                bad[f.__name__] = wrong
            print("RESULT", f.__name__, "WRONG" if wrong else "right" if not refused else f"right, {refused} refused", wrong, flush=True)
    finally:
        runtime.tell = tell
    assert not bad, bad


if __name__ == "__main__":
    H.run(test_a_jump_over_a_change_of_mesh_arrives_or_is_refused_undamaged)
    H.finish()
