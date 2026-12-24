"""D104: linked duplicates (Alt+D) share one mesh, so they share one history.

Before, with recording on for sculpting only, each object got a history of its own over the one mesh:
going back in A's history put the mesh back to before A's stroke and wiped B's stroke too, and going
back in B's played B's steps onto a mesh A had changed. Now a stroke on either is a step of the one
history, every position is a real state of the shared mesh, and both objects show that history.
"""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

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


def spike(on="B", glob=True, strokes=1, users=2, mode="SCULPT", reopen=False, multires=False):
    """#597, the clicks: Global history on, a head, Alt+D and move the linked copy away, move it up, one stroke on it
    in Sculpt Mode, back to Object Mode, the slider to every position. All of these are steps. Every position is the
    mesh as it was then, and one stroke is one step."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(300, name="Ball", location=(5, 0, 0))
    a = H.make_mesh(1500, name="A")
    runtime.set_global(C, glob)
    H.enter(a, "SCULPT")                            # Blender 4.2 makes its brush here; a startup file has it
    H.enter(a, "OBJECT")
    datarec.set_file_tracked(True)                  # the scene too: what is added later is recorded (D36)
    datarec.finish_operation("Start")
    states, what, wrong = {}, [], []

    def after(label):
        runtime.check_mode_transition()
        datarec.finish_operation(label)             # what the timer does when an operator has ended
        i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
        assert i["pos"] == i["len"], (label, i)
        what.append((label, i["len"]))
        if C.active_object.mode != "EDIT":          # there the mesh's attributes are the edit-mode layers
            states[i["pos"]] = H.snapshot(C.active_object)
        return sum(len(h.entries) for h in runtime.reg().histories.values())    # the other user's history too
    after("Start")
    for name in ("B", "C")[:users - 1]:
        H.enter(a, "OBJECT")
        for o in C.view_layer.objects:
            o.select_set(o == a)
        n = after("Select")
        bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={"value": (3, 0, 0)})
        C.active_object.name = name
        assert after("Duplicate Linked") > n, f"the copy is a step: {what}"
        n = after("Rename")
        bpy.ops.transform.translate(value=(0, 0, 1))
        assert after("Move") == n + 1, f"the move is a step: {what}"
    if multires:                                    # the copy can't record the stroke then: the head does
        bpy.data.objects["B"].modifiers.new("Multires", "MULTIRES")
        bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
        after("Multires")
    ob = bpy.data.objects[on]
    H.enter(ob, "OBJECT")
    n = after("Select")
    for seed in range(strokes):
        H.enter(ob, mode)
        if after("Mode") != n:
            wrong.append(f"entering {mode} is no step: {what}")
        if mode == "EDIT":
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.transform.vertex_random(offset=0.1, seed=seed)
        else:
            H.fake_stroke(ob, seed, n=60)
            assert runtime.commit(ob) is not None
            after("Stroke")
        bpy.ops.object.mode_set(mode="OBJECT")
        n += 1
        if after("Mode") != n:
            wrong.append(f"one stroke, one step: {what}")
    if reopen:
        path = os.path.join(tempfile.mkdtemp(), "spike.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        ob = bpy.data.objects[on]
    go = runtime.global_goto if glob else runtime.goto
    last, damaged = max(states), []
    for i in list(range(last, -1, -1)) + list(range(last + 1)) + [0, last]:
        go(C, i)
        if i in states:
            assert "A" in bpy.data.objects, f"at {i} the head has lost its name: {[o.name for o in bpy.data.objects]}"
            try:
                H.assert_same(H.snapshot(bpy.data.objects["A"]), states[i])
            except AssertionError as e:
                far = max(abs(x) for v in bpy.data.objects["A"].data.vertices for x in v.co)
                damaged.append(f"at {i}:{e}, farthest coordinate {far:g}")
    assert not damaged, f"{damaged} of {what}"
    assert not wrong, wrong


SPIKES = {
    "global": {}, "own_slider": {"glob": False}, "on_the_original": {"on": "A"}, "two_strokes": {"strokes": 2},
    "three_users": {"users": 3}, "three_users_middle": {"users": 3, "on": "B", "strokes": 2},
    "edit_mode": {"mode": "EDIT"}, "multires_copy": {"on": "A", "multires": True}, "reopened": {"reopen": True}, "own_slider_reopened": {"glob": False, "reopen": True},
}


def spike_test(name):
    def t():
        spike(**SPIKES[name])
    t.__name__ = f"test_stroke_on_a_shared_mesh_{name}"
    return t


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


def test_an_edit_on_the_copy_after_a_stroke_on_the_first():
    """#500: Edit Mode step by step on the copy starts from the mesh as it is, not as it was at the copy's last stroke"""
    def coords(ob):
        return [tuple(round(c, 5) for c in v.co) for v in ob.data.vertices]

    H.fresh()
    a = H.make_mesh(1500, name="A")
    stroke(a, 1, [])
    b = linked_dup(a)
    for k, ob in enumerate((b, a)):
        stroke(ob, 2 + k, [])
    H.enter(a, "OBJECT")
    was = coords(b)
    H.enter(b, "EDIT")
    import bmesh
    bm = bmesh.from_edit_mesh(b.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.x += 1.0
    bmesh.update_edit_mesh(b.data)
    runtime.commit_edit(b, "Move")
    H.enter(b, "OBJECT")
    h = runtime.history_of(b)
    now = coords(b)
    runtime.goto(C, len(h.entries) - 1)
    off = sum(x != y for x, y in zip(coords(b), was))
    assert not off, f"one step back: {off} of {len(was)} points are not where they were before the edit"
    runtime.goto(C, len(h.entries))
    assert coords(b) == now, "the last step is not the edited mesh"


if __name__ == "__main__":
    for t in (test_strokes_on_both_are_one_history, test_b_sculpted_first,
              test_make_single_user_leaves_the_shared_history, test_each_object_keeps_its_own_values,
              test_an_edit_on_the_copy_after_a_stroke_on_the_first,
              *map(spike_test, SPIKES)):
        H.run(t)
    H.finish()
