"""D104: linked duplicates (Alt+D) share one mesh, so they share one history.

Before, with recording on for sculpting only, each object got a history of its own over the one mesh:
going back in A's history put the mesh back to before A's stroke and wiped B's stroke too, and going
back in B's played B's steps onto a mesh A had changed. Now a stroke on either is a step of the one
history, every position is a real state of the shared mesh, and both objects show that history.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core import topopack

C = bpy.context


def stroke(ob, seed, states):
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, seed, n=60)
    assert runtime.commit(ob) is not None, f"no step for {ob.name} stroke {seed}"
    states.append(H.snapshot(ob))


def linked_dup(a, name="B"):
    H.enter(a, "OBJECT")
    for o in C.view_layer.objects:
        o.select_set(o == a)
    C.view_layer.objects.active = a
    bpy.ops.object.duplicate(linked=True)
    b = C.active_object
    b.name = name
    return b


def check_every_position(ob, states):
    h = runtime.history_of(ob)
    for i in list(range(len(h.entries) + 1)) + list(range(len(h.entries), -1, -1)):
        runtime._goto_history(h, i, True)
        H.assert_same(H.snapshot(ob), states[i], f"{ob.name} at {i}")


def test_strokes_on_both_are_one_history():
    H.fresh()
    a = H.make_mesh(1500, name="A")
    states = [H.snapshot(a)]
    stroke(a, 1, states)
    b = linked_dup(a)
    assert a.data == b.data
    stroke(b, 2, states)
    stroke(a, 3, states)
    stroke(b, 4, states)
    ha, hb = runtime.history_of(a), runtime.history_of(b)
    assert ha is hb and len(ha.entries) == 4, (ha, hb, ha and len(ha.entries))
    for ob in (a, b):
        H.enter(ob, "OBJECT")
        C.view_layer.objects.active = ob
        check_every_position(ob, states)
    # scrubbed back in B's slider, a stroke on A replaces what came after, as on one object
    H.enter(b, "SCULPT")
    runtime.goto(C, 2)
    assert ha.cursor == 2
    H.enter(a, "SCULPT")
    H.fake_stroke(a, 9, n=60)
    assert runtime.commit(a) is not None
    assert len(ha.entries) == 3 and ha.cursor == 3, (len(ha.entries), ha.cursor)


def test_b_sculpted_first():
    H.fresh()
    a = H.make_mesh(1500, name="A")
    b = linked_dup(a)
    states = [H.snapshot(a)]
    stroke(b, 5, states)
    stroke(a, 6, states)
    assert runtime.history_of(a) is runtime.history_of(b)
    check_every_position(a, states)


def test_make_single_user_leaves_the_shared_history():
    H.fresh()
    a = H.make_mesh(1500, name="A")
    states = [H.snapshot(a)]
    stroke(a, 1, states)
    b = linked_dup(a)
    stroke(b, 2, states)
    H.enter(b, "OBJECT")
    b.data = b.data.copy()                        # Make Single User > Object Data
    b_start = H.snapshot(b)
    H.enter(b, "SCULPT")
    H.fake_stroke(b, 3, n=60)
    assert runtime.commit(b) is not None
    hb = runtime.history_of(b)
    ha = runtime.history_of(a)
    assert hb is not ha and len(hb.entries) == 1, "B's own mesh has a history of its own"
    runtime._goto_history(hb, 0, True)
    H.assert_same(H.snapshot(b), b_start, "B back to where its own mesh started")
    check_every_position(a, states)


def test_each_object_keeps_its_own_values():
    """#500: after a stroke through the copy both objects had one table of values, so the next step of each took the
    other's name, and the slider renamed them: the first object looked deleted."""
    H.fresh()
    a = H.make_mesh(1500, name="A")
    stroke(a, 1, [])
    b = linked_dup(a)
    for ob in (a, b):
        datarec.baseline(ob, refresh=True)
    for k, ob in enumerate((b, a, b)):
        stroke(ob, 2 + k, [])
        for o in (a, b):
            got = runtime._STATES[runtime.obj_uid(o)].values[("rna", "name")]
            assert got == o.name, f"after a stroke on {ob.name}, {o.name} is recorded as {got}"


def test_a_jump_leaves_another_mesh_alone():
    """#753: an undo gave the object a mesh with another number of points: a slider move raised. It goes on, that mesh
    keeps its shape and every step stays."""
    H.fresh()
    a, other = H.make_mesh(1500, name="A"), H.make_mesh(300, name="Other").data
    stroke(a, 1, [])
    stroke(a, 2, [])
    h, was = runtime.history_of(a), [tuple(v.co) for v in other.vertices]
    seqs = [e.seq for e in h.entries]
    with runtime.suspended():
        a.data = other
    for pos in (0, 1, len(seqs)):
        runtime.goto(bpy.context, pos, True)
        assert a.data == other and [tuple(v.co) for v in other.vertices] == was, f"at {pos}: the other mesh was written"
        assert [e.seq for e in h.entries] == seqs, f"at {pos}: a step was made or cut"


def test_the_copy_takes_its_owners_mesh_and_keeps_its_own_values():
    """#500: also while the owner's topology is packed, and when the owner has no state yet (the first look after a
    file load)."""
    H.fresh()
    a = H.make_mesh(1500, name="A")
    stroke(a, 1, [])
    b = linked_dup(a)
    for ob in (a, b):
        datarec.baseline(ob, refresh=True)
    ua, ub, S = runtime.obj_uid(a), runtime.obj_uid(b), runtime._STATES
    job = S[ua].pack_job()
    assert S[ua].finish_pack(job, {k: topopack.pack_array(v) for k, v in job.items()})
    stroke(b, 2, [])
    assert S[ua].is_packed(), "the owner's topology was unpacked: this proves nothing"
    assert S[ub].all_keys() == S[ua].all_keys(), f"the copy's state has no {S[ua].all_keys() - S[ub].all_keys()}"
    del S[ua]
    H.fake_stroke(b, 3, n=60)
    runtime.commit(b)
    assert S[ub].values[("rna", "name")] == "B", "the copy is recorded under its owner's name"


def timer():
    for _ in range(2):
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick()


def delete(ob, then):
    H.enter(ob, "OBJECT")
    for o in C.view_layer.objects:
        o.select_set(o == ob)
    C.view_layer.objects.active = ob
    bpy.ops.object.delete()
    C.view_layer.objects.active = then
    timer()


def steps_of(h):
    return [(e.seq, e.target, [(d.key, d.idx.tobytes(), d.vals.tobytes()) for d in getattr(h.step(i), "deltas", None) or ()])
            for i, e in enumerate(h.entries)]


def check_places(ob, places):
    """places: how many steps -> the shape then. The timer runs after every jump, and no step comes, goes or changes."""
    h = runtime.history_of(ob)
    was = steps_of(h)
    for i in sorted(places) + sorted(places, reverse=True) + sorted(places)[-1:]:
        runtime.goto(C, i)
        timer()
        assert h.cursor == i and steps_of(h) == was, (ob.name, i, h.cursor, [x[0] for x in was], [x[0] for x in steps_of(h)])
        H.assert_same(H.snapshot(ob), places[i], f"{ob.name} at {i}")


def copies(names, everything):
    H.fresh()
    a = H.make_mesh(1500, name="A")
    obs = [a]
    for n in ("",) + tuple(names):
        if n:
            obs.append(linked_dup(a, n))
        if everything:
            datarec.set_tracked(obs[-1], True)
        timer()
        stroke(obs[-1], len(obs), [])
        H.enter(obs[-1], "OBJECT")
        timer()
    stroke(a, 5, [])             # the deleted one made the last: a copy's own state is older than the mesh
    H.enter(a, "OBJECT")
    timer()
    return obs


def count_steps():
    return sum(e.meta.get("kind") != datarec.DATA for h in runtime.reg().all() for e in h.entries)


def test_strokes_on_the_copies_of_a_deleted_object():
    """#1099: two copies of a deleted object named each other as the mesh's recorder: no stroke was a step."""
    for everything in (False, True):
        a, b, c = copies("BC", everything)
        old = [x[0] for x in steps_of(runtime.history_of(b))]
        delete(a, b)
        places = {len(runtime.history_of(b).entries): H.snapshot(b)}
        for i, ob in enumerate((c, b, c, b)):
            n = count_steps()
            H.enter(ob, "SCULPT")
            timer()
            H.fake_stroke(ob, 10 + i, n=60)
            assert runtime.commit(ob) is not None, f"no step for {ob.name}, Record everything {everything}"
            timer()
            H.enter(ob, "OBJECT")
            timer()
            assert count_steps() == n + 1, (count_steps(), n, everything)
            places[len(runtime.history_of(b).entries)] = H.snapshot(ob)
        assert runtime.history_of(b) is runtime.history_of(c)
        assert [x[0] for x in steps_of(runtime.history_of(b))][:len(old)] == old, "the steps made before are gone"
        for ob in (b, c):
            C.view_layer.objects.active = ob
            check_places(ob, places)
        # Edit Mode: one step too
        if everything:
            continue             # there no copy's Edit Mode is a step, nor with the first object alive
        n = count_steps()
        C.view_layer.objects.active = c
        H.enter(c, "EDIT")
        timer()
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.translate(value=(0, 0, 1))
        H.enter(c, "OBJECT")
        timer()
        assert count_steps() == n + 1, (count_steps(), n, everything)


def test_the_stand_in_is_deleted_too():
    """#1099: the next copy goes on from the mesh as the deleted one recorded it: its step holds its own stroke only."""
    for everything in (False, True):
        a, b, c, d = copies("BCD", everything)
        delete(a, b)
        for i, ob in enumerate((c, b)):
            stroke(ob, 10 + i, [])
            H.enter(ob, "OBJECT")
            timer()
        delete(b, c)
        places = {len(runtime.history_of(c).entries): H.snapshot(c)}
        for i, ob in enumerate((d, c)):
            stroke(ob, 20 + i, [])
            H.enter(ob, "OBJECT")
            timer()
            places[len(runtime.history_of(c).entries)] = H.snapshot(ob)
        C.view_layer.objects.active = c
        check_places(c, places)


def test_first_stroke_after_the_delete_is_a_step():
    """#1100: with Record everything the copy left alone read the mesh again after its first stroke: no step."""
    for everything in (False, True):
        a, b = copies("B", everything)
        delete(a, b)
        n, states = count_steps(), [H.snapshot(b)]
        for seed in (10, 11):
            H.enter(b, "SCULPT")
            timer()
            stroke(b, seed, states)
            timer()
        H.enter(b, "OBJECT")
        timer()
        assert count_steps() == n + 2, (count_steps(), n, everything)
        end = len(runtime.history_of(b).entries)
        check_places(b, {end - 2 + i: s for i, s in enumerate(states)})


if __name__ == "__main__":
    for t in (test_strokes_on_both_are_one_history, test_b_sculpted_first,
              test_make_single_user_leaves_the_shared_history, test_each_object_keeps_its_own_values, test_a_jump_leaves_another_mesh_alone,
              test_the_copy_takes_its_owners_mesh_and_keeps_its_own_values, test_strokes_on_the_copies_of_a_deleted_object,
              test_the_stand_in_is_deleted_too, test_first_stroke_after_the_delete_is_a_step):
        H.run(t)
    H.finish()
