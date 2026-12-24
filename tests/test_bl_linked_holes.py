"""#597: what the guard on linked copies does not hold yet, each with the fewest actions. A mesh step may only be applied to
the exact state it was made against; and no recorded step may get out of reach. 3 and 4 are red until the kept states are saved."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime
from tests.test_bl_linked_dup import linked_dup, stroke

C = bpy.context


def two_lists():
    """Alt+D, both moved, one stroke on the copy, one on the first object: two histories on one mesh."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    c, a = H.make_mesh(1500, name="C", location=(9, 0, 0)), H.make_mesh(1500, name="A")
    runtime.set_global(C, False)
    H.enter(a, "SCULPT")                            # Blender 4.2 makes its brush here
    H.enter(a, "OBJECT")
    datarec.set_file_tracked(True)
    datarec.finish_operation("Start")
    b = linked_dup(a)
    datarec.finish_operation("Duplicate Linked")
    for ob in (b, a):                               # a step of its own each: neither joins the other's history
        select(ob)
        bpy.ops.transform.translate(value=(3, 0, 0))
        datarec.finish_operation("Move")
    shapes = [co(a)]
    for k, ob in enumerate((b, a)):
        stroke(ob, 1 + k, [])
        H.enter(ob, "OBJECT")
        shapes.append(co(ob))
        datarec.finish_operation("Object Mode")
    assert runtime.history_of(a) is not runtime.history_of(b), "the test needs two histories on one mesh"
    return a, b, c, shapes


def co(ob):
    v = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", v)
    return v


def off(ob, shapes):
    """How far ob's mesh is from the nearest shape it really had (0: it is one)."""
    now = co(ob)
    return min(float(np.abs(now - s).max()) if now.shape == s.shape else float("inf") for s in shapes)


def select(active, *others):
    for o in C.view_layer.objects:
        o.select_set(o in (active, *others))
    C.view_layer.objects.active = active


def walk(ob, shapes):
    """The object's slider to every position and back: (position asked for, where it stopped, how far the mesh is off)"""
    h, bad = runtime.history_of(ob), []
    n = len(h.entries)
    for p in [*range(n, -1, -1), *range(n + 1)]:
        runtime._goto_history(h, p, True)
        d = off(ob, shapes)
        if h.cursor != p or d:
            bad.append((p, h.cursor, round(d, 4)))
    return bad


def reopen(name):
    path = os.path.join(tempfile.mkdtemp(), "holes.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    return bpy.data.objects[name]


def test_1_first_object_deleted():
    a, b, _c, shapes = two_lists()
    select(a)
    bpy.ops.object.delete()
    datarec.finish_operation("Delete")
    bad = walk(b, shapes)
    assert not bad, f"(asked, stopped at, mesh off by) {bad}"


def linked_to_another_mesh(who, own_step):
    a, b, c, shapes = two_lists()
    b = {"kept": b, "shown": a}[who]            # the object with the older stroke, or the one with the newest
    if own_step:                                # the other mesh is recorded by its own object
        stroke(c, 3, [])
        H.enter(c, "OBJECT")
        datarec.finish_operation("Object Mode")
    before = co(c)
    select(c, b)
    bpy.ops.object.make_links_data(type="OBDATA")
    datarec.finish_operation("Link Object Data")
    assert b.data == c.data
    bad = walk(b, [*shapes, before])
    d = off(c, [before])
    assert not bad and not d, f"the other object's mesh is off by {d:.4f}; (asked, stopped at, mesh off by) {bad}"


def test_2_linked_to_another_mesh():
    linked_to_another_mesh("kept", False)


def test_2_with_the_newest_stroke():
    linked_to_another_mesh("shown", False)


def test_2_kept_onto_a_recorded_mesh():
    linked_to_another_mesh("kept", True)


def test_2_newest_onto_a_recorded_mesh():
    linked_to_another_mesh("shown", True)


def test_3_a_stroke_on_the_older_one_after_opening():
    _a, _b, _c, shapes = two_lists()
    b = reopen("B")
    n = len(runtime.history_of(b).entries)
    stroke(b, 3, [])
    H.enter(b, "OBJECT")
    shapes.append(co(b))
    datarec.finish_operation("Object Mode")
    h = runtime.history_of(b)
    assert len(h.entries) > n, "the stroke has no step"
    bad = walk(b, shapes)
    assert not bad, f"{h.reach()} of {len(h.entries)} in reach; (asked, stopped at, mesh off by) {bad}"


def test_4_kept_states_are_saved():
    _a, _b, _c, shapes = two_lists()
    bad = walk(reopen("B"), shapes)
    assert not bad, f"(asked, stopped at, mesh off by) {bad}"


def test_5_global_moves_the_others():
    """One history whose start isn't known stays where it is; the jump moves the others and says so once."""
    _a, _b, _c, shapes = two_lists()
    b = reopen("B")
    a, told, tell = bpy.data.objects["A"], [], runtime.tell
    ha, hb = runtime.history_of(a), runtime.history_of(b)
    assert runtime._kept(runtime.obj_uid(b)) and runtime.own_state(runtime.obj_uid(b)) is None, "the test needs a start that isn't known"
    runtime.tell = told.append
    try:
        runtime.global_goto(C, 0)
        at = ha.cursor, hb.cursor, len(set(told))       # runtime.tell says the same text only once
        runtime.global_goto(C, 99)
    finally:
        runtime.tell = tell
    assert at == (0, len(hb.entries), 1), f"A's and B's place, told: {at}, {told}"
    assert ha.cursor == len(ha.entries) and not off(a, shapes[-1:]), (ha.cursor, off(a, shapes[-1:]))


if __name__ == "__main__":
    for t in (test_1_first_object_deleted, test_2_linked_to_another_mesh, test_2_with_the_newest_stroke,
              test_2_kept_onto_a_recorded_mesh, test_2_newest_onto_a_recorded_mesh,
              test_3_a_stroke_on_the_older_one_after_opening, test_4_kept_states_are_saved, test_5_global_moves_the_others):
        H.run(t)
