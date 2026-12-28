"""D104: linked duplicates (Alt+D) share one mesh, so they share one history.

Before, with recording on for sculpting only, each object got a history of its own over the one mesh:
going back in A's history put the mesh back to before A's stroke and wiped B's stroke too, and going
back in B's played B's steps onto a mesh A had changed. Now a stroke on either is a step of the one
history, every position is a real state of the shared mesh, and both objects show that history.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
import tests.t1_gate_lib as L
from hindsight.bl import datarec, prefs, runtime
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


def test_a_first_stroke_on_the_copy_is_recorded_once():
    """Neither object has a history yet: the stroke on the copy is its own step. The next operation compared the original
    with its older state and recorded the same stroke again, so the start showed a shape nobody made. What else that
    operation changed on the mesh is still recorded, and both objects show every place as it was."""
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for change in (False, True):
        H.fresh()
        a = H.make_mesh(1500, name="O")
        b = linked_dup(a)
        L.track_all()
        datarec.finish_operation("Duplicate Linked")
        start = H.snapshot(a)
        C.view_layer.objects.active = b
        stroke(b, 1, [])
        H.enter(b, "OBJECT")
        if change:
            b.data.vertices[7].co.z += 1.0
        b.data.update()
        C.view_layer.update()
        end = H.snapshot(a)
        datarec.finish_operation("Move")
        assert not datarec.mesh_owned_elsewhere(b), "the original still counts as the one that records the mesh"
        assert datarec._MESH_OWNER, "nobody records the mesh: this proves nothing"
        n = sum(e.meta.get("kind") != "DATA" for h in runtime.reg().histories.values() for e in h.entries)
        assert n == 1 + change, f"{n} mesh steps for one stroke" + " and one change" * change
        ha = runtime.reg().history_for(runtime.obj_uid(b))
        runtime.goto(C, 0)
        H.assert_same(H.snapshot(a), start, "the start isn't the mesh from before the stroke")
        runtime.goto(C, len(ha.entries))
        H.assert_same(H.snapshot(a), end, "the end isn't the mesh that was there")


def test_a_change_before_the_copys_first_stroke_is_recorded():
    """An attribute changed on the shared mesh, no operation ended yet, then the first stroke on the copy: a stroke's step holds
    no attribute, so the mark that the mesh changed goes to the copy with the mesh. Without it the change got no step."""
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.fresh()
    a = H.make_mesh(1500, name="O")
    a.data.attributes.new("mark", "FLOAT", "POINT")
    b = linked_dup(a)
    L.track_all()
    datarec.finish_operation("Duplicate Linked")
    a.data.attributes["mark"].data[3].value = 5.0
    a.data.update()
    C.view_layer.update()
    au, bu = runtime.obj_uid(a), runtime.obj_uid(b)
    assert au in datarec._MESH_DIRTY, "the change isn't marked: this proves nothing"
    C.view_layer.objects.active = b
    H.enter(b, "SCULPT")
    H.fake_stroke(b, 1, n=5)
    assert runtime.commit(b) is not None, "the stroke has no step"
    assert bu in datarec._MESH_DIRTY and au not in datarec._MESH_DIRTY, "the mark didn't go to the copy"
    H.enter(b, "OBJECT")
    datarec.finish_operation("Move")
    runtime.goto(C, 0)
    assert a.data.attributes["mark"].data[3].value == 0.0, "the change has no step: the start still holds it"
    runtime.goto(C, len(runtime.reg().history_for(bu).entries))
    assert a.data.attributes["mark"].data[3].value == 5.0, "the end lost the change"


def test_linked_again_the_way_back_shows_the_shapes_from_before():
    """The copy is made single user, both get strokes, then they are linked again: two histories, one mesh. The one that records
    the mesh stays the same. When the copy took it over, a jump back took strokes off a state that had not followed the
    mesh, and every place from before, down to the start, showed a shape nobody made."""
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.fresh()
    a = H.make_mesh(1500, name="O")
    b = linked_dup(a)
    L.track_all()
    datarec.finish_operation("Duplicate Linked")
    places = lambda: len(runtime._groups(runtime._visible_uids()))
    was = {places(): (H.snapshot(a), H.snapshot(b))}

    def draw(o, seed):
        C.view_layer.objects.active = o
        stroke(o, seed, [])
        H.enter(o, "OBJECT")
        done("Sculpt")

    def link(me, name):
        b.data = me
        done(name)

    def done(name):
        C.view_layer.update()
        datarec.finish_operation(name)
        was[places()] = H.snapshot(a), H.snapshot(b)

    draw(b, 1)
    link(b.data.copy(), "Make Single User")
    draw(a, 2)
    link(a.data, "Link Object Data")
    before = places()
    draw(b, 3)
    draw(a, 4)
    link(b.data.copy(), "Make Single User")
    draw(b, 5)
    draw(a, 6)
    steps = lambda: [(h.uid, e.seq) for h in runtime.reg().histories.values() for e in h.entries]
    all_steps = steps()
    for i in range(places() - 1, -1, -1):
        runtime.global_goto(C, i)
        runtime._tick_once()
        datarec.tick()
        assert steps() == all_steps, f"the slider at place {i} made or cut a step"
        if i <= before and i in was:
            for o, shape in zip((a, b), was[i]):
                H.assert_same(H.snapshot(o), shape, f"place {i}: {o.name} isn't the mesh that was there")


if __name__ == "__main__":
    for t in (test_strokes_on_both_are_one_history, test_b_sculpted_first,
              test_make_single_user_leaves_the_shared_history, test_each_object_keeps_its_own_values, test_a_jump_leaves_another_mesh_alone,
              test_the_copy_takes_its_owners_mesh_and_keeps_its_own_values, test_a_first_stroke_on_the_copy_is_recorded_once,
              test_a_change_before_the_copys_first_stroke_is_recorded,
              test_linked_again_the_way_back_shows_the_shapes_from_before):
        H.run(t)
    H.finish()
