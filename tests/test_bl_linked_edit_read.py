"""A linked duplicate (Alt+D) in Edit Mode, read through the other object.

obj.mode says OBJECT for the other user of the mesh, but the mesh holds the edit-mode layers then: "position" isn't one
of them. Its state was kept with counts and no positions, and the next jump or undo emptied the mesh before it failed.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.harness as H
from hindsight.bl import datarec, meshio, runtime
from tests.test_bl_linked_dup import linked_dup, stroke


def _pair():
    H.fresh()
    a = H.make_mesh(1500, name="A")
    states = [H.snapshot(a)]
    runtime.ensure_state(a)
    stroke(a, 1, states)
    b = linked_dup(a)
    stroke(b, 2, states)
    H.enter(b, "OBJECT")
    H.enter(b, "EDIT")
    assert a.mode == "OBJECT" and a.data.is_editmode, "the mesh is in Edit Mode through B only"
    return a, b, states


def _whole(ob):
    st = runtime._STATES[runtime.obj_uid(ob)]
    return meshio.POSITION_KEY in st.arrays and len(st.arrays[meshio.POSITION_KEY]) == 3 * st.counts["POINT"]


def test_the_state_read_through_the_other_object_has_positions():
    a, b, states = _pair()
    for read in (lambda: runtime.ensure_state(a, refresh=True), lambda: runtime.refresh_state_any_mode(a),
                 lambda: runtime.commit(a)):
        read()
        assert _whole(a) and _whole(b), "a state with counts and no positions was kept"
    n = len(runtime.history_of(a).entries)
    assert n == len(states) - 1, f"an unfinished edit became a step: {n}"
    H.enter(b, "OBJECT")
    for pos in (0, n):
        runtime._goto_history(runtime.history_of(a), pos, True)
        H.assert_same(H.snapshot(a), states[pos], f"position {pos}")


def test_a_comparison_through_the_other_object_never_drops_the_positions():
    a, _b, _states = _pair()
    st, uid = runtime._STATES[runtime.obj_uid(a)], runtime.obj_uid(a)
    for step in (runtime._observe(a, st, True, "Undo", "OBJECT"), datarec._mesh_step(a, uid, "Shade Smooth")):
        assert step is None, f"an unfinished edit became a step: {[d.key for d in step.deltas]}"
    datarec.on_undo()                      # what Blender's undo calls: the state lost its positions here
    assert _whole(a), "the state has counts and no positions after Blender's undo"


def test_two_copies_that_name_each_other_as_the_owner():
    a, b, _states = _pair()
    H.enter(b, "OBJECT")
    h, ua, ub = runtime.history_of(a), runtime.obj_uid(a), runtime.obj_uid(b)
    owner = h.entries[-1].target
    h.members = [ub, ua] if owner == ua else [ua, ub]      # the first member recorded none of the steps
    for ob in (a, b):
        runtime.commit(ob, full=True)      # was a RecursionError, and recording went off for the session


if __name__ == "__main__":
    for t in (test_the_state_read_through_the_other_object_has_positions,
              test_a_comparison_through_the_other_object_never_drops_the_positions,
              test_two_copies_that_name_each_other_as_the_owner):
        H.run(t)
    H.finish()
