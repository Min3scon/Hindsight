import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
from types import SimpleNamespace
from unittest import mock
import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import runtime, joinsep
from hindsight.core.types import JOIN

C = bpy.context


def _select(active, others):
    for o in C.selected_objects:
        o.select_set(False)
    for o in [active] + others:
        o.select_set(True)
    C.view_layer.objects.active = active


def _setup(user=False):
    """A1, A2, B1, B2, A3 -> join -> A4. Returns objects, uids and expected states per cursor. user: K uses B's mesh too"""
    H.fresh()
    A = H.make_mesh(1500, name="A", location=(0, 0, 0))
    B = H.make_mesh(1200, name="B", location=(3, 1, 0))
    B.rotation_euler = (0.3, 0.2, 0.1)
    if user:
        C.scene.collection.objects.link(bpy.data.objects.new("K", B.data))
    bpy.context.view_layer.update()
    a_s, b_s = [H.snapshot(A)], [H.snapshot(B)]
    H.enter(A, "SCULPT")
    for seed in (1, 2):
        H.fake_stroke(A, seed)
        assert H.commit(A) is not None
        a_s.append(H.snapshot(A))
    H.enter(B, "SCULPT")
    H.fake_stroke(B, 3)
    assert H.commit(B) is not None
    b_s.append(H.snapshot(B))
    H.fake_stroke(B, 4, channel="mask")
    assert H.commit(B) is not None
    b_s.append(H.snapshot(B))
    H.enter(A, "SCULPT")
    H.fake_stroke(A, 5)
    assert H.commit(A) is not None
    a_s.append(H.snapshot(A))
    H.enter(A, "OBJECT")
    b_matrix = [v for row in B.matrix_world for v in row]
    a_uid, b_uid = runtime.obj_uid(A), runtime.obj_uid(B)
    _select(A, [B])
    assert joinsep.join_with_history(C) is True
    assert bpy.data.objects.get("B") is None and runtime.find_object(b_uid) is None
    h = runtime.history_of(A)
    assert len(h.entries) == 6 and h.cursor == 6, (len(h.entries), h.cursor)
    assert h.members == [a_uid, b_uid], h.members
    assert h.entries[-1].kind == JOIN
    assert [e.target for e in h.entries] == [a_uid, a_uid, b_uid, b_uid, a_uid, a_uid]
    assert runtime.reg().history_for(b_uid) is h
    assert len(runtime.reg().all()) == 1
    assert "_hs_src" not in A.data.attributes
    joined = H.snapshot(A)
    assert len(A.data.vertices) == len(a_s[0]["position|POINT|FLOAT_VECTOR"]) // 3 + \
        len(b_s[0]["position|POINT|FLOAT_VECTOR"]) // 3
    H.enter(A, "SCULPT")
    H.fake_stroke(A, 6)
    assert H.commit(A) is not None
    j4 = H.snapshot(A)
    assert len(h.entries) == 7
    # expected (A state, B state or None) per cursor position
    exp = {0: (a_s[0], b_s[0]), 1: (a_s[1], b_s[0]), 2: (a_s[2], b_s[0]), 3: (a_s[2], b_s[1]),
           4: (a_s[2], b_s[2]), 5: (a_s[3], b_s[2]), 6: (joined, None), 7: (j4, None)}
    return A, a_uid, b_uid, b_matrix, h, exp


def _check(k, a_uid, b_uid, b_matrix, h, exp):
    assert h.cursor == k, (h.cursor, k)
    A = runtime.find_object(a_uid)
    assert A is not None and A.name == "A"
    ea, eb = exp[k]
    H.assert_same(H.snapshot(A), ea, f"A at {k}")
    B = runtime.find_object(b_uid)
    if eb is None:
        assert B is None, f"B must be gone at {k}"
        assert bpy.data.objects.get("B") is None
        assert b_uid not in runtime._STATES
    else:
        assert B is not None, f"B must exist at {k}"
        assert B.name == "B", B.name
        assert B.users_collection and B.name in C.scene.collection.all_objects
        m = [v for row in B.matrix_world for v in row]
        assert np.allclose(m, b_matrix, atol=1e-6), (m, b_matrix)
        H.assert_same(H.snapshot(B), eb, f"B at {k}")
        st = runtime._STATES.get(b_uid)
        assert st is not None
        for key, arr in eb.items():
            assert st.arrays[key].tobytes() == arr.tobytes(), f"B state {key} at {k}"


def test_join_unmerge_remerge():
    A, a_uid, b_uid, b_matrix, h, exp = _setup()
    assert A.mode == "SCULPT"
    for k in (7, 5, 3, 0, 5, 6, 7, 6, 5, 4, 7, 2, 6, 1, 7, 0, 7):
        runtime.goto(C, k)
        _check(k, a_uid, b_uid, b_matrix, h, exp)
        assert runtime.find_object(a_uid).mode == "SCULPT"
    # one step at a time, both directions
    for k in list(range(6, -1, -1)) + list(range(1, 8)):
        assert runtime.step(C, -1 if k < h.cursor else 1)
        _check(k, a_uid, b_uid, b_matrix, h, exp)


def test_unmerge_while_the_mesh_has_another_user():
    """#500: the mesh of B's steps lives on in K, so B comes back with one of its own; no jump writes into K's"""
    A, a_uid, b_uid, b_matrix, h, exp = _setup(user=True)
    K = bpy.data.objects["K"]
    mesh, was = K.data, H.snapshot(K)
    for k in (5, 3, 0, 4, 7, 2, 6, 1, 7):
        runtime.goto(C, k)
        _check(k, a_uid, b_uid, b_matrix, h, exp)
        assert K.data == mesh, f"K uses another mesh at {k}"
        H.assert_same(H.snapshot(K), was, f"K at {k}")


def test_join_packed_entries():
    A, a_uid, b_uid, b_matrix, h, exp = _setup()
    for e in h.entries:
        e.pack("zlib")
    assert all(e.is_packed() for e in h.entries)
    st = h.entries[5].load()
    assert b_uid in st.extra["_snapshots"] and st.extra["members"][0]["name"] == "B"
    for k in (0, 7, 4, 6, 5, 7):
        runtime.goto(C, k)
        _check(k, a_uid, b_uid, b_matrix, h, exp)


def test_unmerged_object_active_remerge():
    A, a_uid, b_uid, b_matrix, h, exp = _setup()
    runtime.goto(C, 3)
    H.enter(runtime.find_object(a_uid), "OBJECT")
    B = runtime.find_object(b_uid)
    _select(B, [])
    assert runtime.history_of(B) is h
    runtime.goto(C, 7)       # scrubbing B's (merged) history past the join removes B
    assert runtime.find_object(b_uid) is None
    assert C.view_layer.objects.active is not None and runtime.obj_uid(C.view_layer.objects.active) == a_uid
    _check(7, a_uid, b_uid, b_matrix, h, exp)
    runtime.goto(C, 2)
    _check(2, a_uid, b_uid, b_matrix, h, exp)


def test_join_materials_restored():
    H.fresh()
    A = H.make_mesh(800, name="A")
    B = H.make_mesh(800, name="B", location=(2, 0, 0))
    mat = bpy.data.materials.new("RedMat")
    B.data.materials.append(mat)
    H.enter(B, "SCULPT")
    H.fake_stroke(B, 1)
    assert H.commit(B) is not None
    H.enter(B, "OBJECT")
    b_uid = runtime.obj_uid(B)
    _select(A, [B])
    assert joinsep.join_with_history(C)
    h = runtime.history_of(A)
    assert len(h.entries) == 2 and h.members[1] == b_uid
    a_mats = [m.name if m else "" for m in A.data.materials]
    runtime.goto(C, 1)
    B = runtime.find_object(b_uid)
    assert [m.name for m in B.data.materials] == ["RedMat"]
    assert [m.name if m else "" for m in A.data.materials] == []
    runtime.goto(C, 0)
    runtime.goto(C, 2)
    assert runtime.find_object(b_uid) is None
    assert [m.name if m else "" for m in A.data.materials] == a_mats


def test_operator_plain_join_and_keymap():
    H.fresh()
    A = H.make_mesh(500, name="P")
    B = H.make_mesh(500, name="Q", location=(2, 0, 0))
    _select(A, [B])
    nv = len(A.data.vertices) + len(B.data.vertices)
    assert bpy.ops.hindsight.join('EXEC_DEFAULT') == {'FINISHED'}
    assert bpy.data.objects.get("Q") is None
    assert len(bpy.data.objects["P"].data.vertices) == nv
    assert runtime.history_of(bpy.data.objects["P"]) is None
    assert len(runtime.reg().all()) == 0
    # with history: EXEC joins and merges
    D = H.make_mesh(500, name="D", location=(0, 3, 0))
    H.enter(D, "SCULPT")
    H.fake_stroke(D, 9)
    assert H.commit(D) is not None
    H.enter(D, "OBJECT")
    P = bpy.data.objects["P"]
    _select(P, [D])
    assert bpy.ops.hindsight.join('EXEC_DEFAULT') == {'FINISHED'}
    h = runtime.history_of(P)
    assert h is not None and len(h.entries) == 2 and h.entries[-1].kind == JOIN
    km = C.window_manager.keyconfigs.addon.keymaps.get("Object Mode")
    ids = [(k.idname, k.type, k.ctrl, k.oskey) for k in km.keymap_items] if km else []
    assert ("hindsight.join", "J", True, False) in ids
    assert ("hindsight.join", "J", False, True) in ids
    assert bpy.types.HINDSIGHT_OT_join.bl_label == "Join"


def test_a_join_blender_refuses_keeps_the_later_steps():
    H.fresh()
    a, b = H.make_mesh(60, "A"), H.make_mesh(60, "B")
    for i, ob in enumerate((a, b, a, b, a)):
        H.enter(ob, "SCULPT")
        H.fake_stroke(ob, i)
        H.commit(ob)
        bpy.ops.object.mode_set(mode="OBJECT")
    for ob in (b, a):
        bpy.context.view_layer.objects.active = ob
        runtime.goto(bpy.context, 1)
    a.select_set(False)                     # active but not selected: Blender doesn't join
    b.select_set(True)
    before = [(h.cursor, [e.seq for e in h.entries]) for h in map(runtime.history_of, (a, b))]
    assert [(at, len(es)) for at, es in before] == [(1, 3), (1, 2)], before
    assert bpy.ops.hindsight.join() == {"CANCELLED"} and "B" in bpy.data.objects, "joined: proves nothing"
    after = [(h.cursor, [e.seq for e in h.entries]) for h in map(runtime.history_of, (a, b))]
    assert after == before, f"{before} before, {after} after"


def _two_far_back(glob=False, n=8):
    """A and B with n strokes each, 2n - 2 later steps (own histories) or 2n - 6 (Global); both selected, A active."""
    H.fresh()
    C.scene.hindsight.use_global = glob
    a, b = H.make_mesh(60, "A"), H.make_mesh(60, "B")
    for k, ob in enumerate((a, b)):
        H.enter(ob, "SCULPT")
        for i in range(n):
            H.fake_stroke(ob, 20 * k + i)
            H.commit(ob)
        bpy.ops.object.mode_set(mode="OBJECT")
    for ob in (a, b)[:1 if glob else 2]:
        bpy.context.view_layer.objects.active = ob
        runtime.goto(bpy.context, 6 if glob else 1)
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    _select(a, [b])
    assert sum(h.future_count() for h in map(runtime.history_of, (a, b))) == (2 * n - 6 if glob else 2 * n - 2)
    return a, b


def _steps(*obs):
    return [(h.cursor, [e.seq for e in h.entries]) for h in map(runtime.history_of, obs)]


def _press():
    """Ctrl+J: the operator's invoke with a window manager that notes the question. Returns the operator, the question."""
    op, said = SimpleNamespace(report=lambda kind, text: said.append(text)), []
    wm = SimpleNamespace(invoke_confirm=lambda op, event, message="": said.append(message) or {"RUNNING_MODAL"})
    c = SimpleNamespace(window_manager=wm, scene=C.scene, view_layer=C.view_layer, selected_objects=C.selected_objects)
    assert joinsep.HINDSIGHT_OT_join.invoke(op, c, None) == {"RUNNING_MODAL"}
    return op, said


def test_a_script_joins_over_many_later_steps():
    """A script is never asked: the join is made and the later steps go, like at any new step."""
    for glob, left in ((False, 3), (True, 7)):
        a, b = _two_far_back(glob)
        with mock.patch.object(runtime, "_ask_truncate", side_effect=AssertionError("asked")):
            assert bpy.ops.hindsight.join() == {"FINISHED"}, f"global {glob}: not joined"
        h = runtime.history_of(a)
        assert "B" not in bpy.data.objects and h.entries[-1].kind == JOIN and len(h.entries) == left, (glob, h.entries)
        assert h.cursor == left and runtime.SETTINGS.truncation_threshold == 10


def test_a_waiting_change_joins_at_the_slider():
    """B was changed and that is no step yet: the join is made of what is seen, the later steps go."""
    a, b = _two_far_back(True, 12)          # 12 later steps of B's own: over the threshold
    assert runtime.history_of(b).future_count() == 12
    for v in b.data.vertices:
        v.co.z += .5
    b.data.update()
    want = sorted(round(v.co.z, 4) for ob in (a, b) for v in ob.data.vertices)
    assert bpy.ops.hindsight.join() == {"FINISHED"}
    assert sorted(round(v.co.z, 4) for v in a.data.vertices) == want, "joined with another shape"
    assert runtime.history_of(a).future_count() == 0 and len(runtime.history_of(a).entries) == 8


def test_a_waiting_change_and_a_refused_join_cut_nothing():
    """A was changed and that is no step yet, and Blender refuses: the change is recorded after the later steps."""
    for glob in (False, True):
        a, b = _two_far_back(glob)
        a.select_set(False)
        before = _steps(a, b)
        for v in a.data.vertices:
            v.co.z += .5
        a.data.update()
        assert bpy.ops.hindsight.join() == {"CANCELLED"} and "B" in bpy.data.objects
        (_, was), (_, now) = before[0], _steps(a)[0]
        assert now[:len(was)] == was and len(now) == len(was) + 1, f"global {glob}: {was} before, {now} after"
        assert [e.seq for e in runtime.history_of(b).entries][:len(before[1][1])] == before[1][1]
        assert runtime.SETTINGS.truncation_threshold == 10


def test_the_steps_a_join_drops_are_written_down_and_their_back_steps_go():
    a, b = _two_far_back()
    want = {h.uid: h.entries[1:] for h in map(runtime.history_of, (a, b))}
    with mock.patch.object(runtime, "_journal", wraps=runtime._journal) as wrote, \
            mock.patch.object(runtime, "drop_back", wraps=runtime.drop_back) as gone:
        assert bpy.ops.hindsight.join() == {"FINISHED"}
    cut = [c.args[1] for c in wrote.call_args_list if c.args[0] == "TRUNC"]
    assert sorted(c["hist"] for c in cut) == sorted(want) and all(c["keep"] == 1 for c in cut), cut
    assert [c.args[0] for c in gone.call_args_list] == list(want.values())


def test_the_joins_question_leaves_out_steps_that_stay():
    for what in ("waits", "stuck", "held"):
        a, b = _two_far_back()
        h = runtime.history_of(b)
        if what == "held":
            h.unknown, h.entries[4].sound = 1, False        # one that can't be read: no jump gets past it
            assert h.held()
        else:
            setattr(h, what, h.entries[1])
        assert "7 later steps" in _press()[1][0], what


def test_an_ok_after_another_active_object_joins_nothing():
    """The same other object and as many later steps, only the active object is another one."""
    a, b = _two_far_back()
    runtime.goto(C, 8)
    if C.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    c = H.make_mesh(60, "C")
    _select(a, [b])
    op, said = _press()
    _select(c, [b])
    assert joinsep.HINDSIGHT_OT_join.execute(op, C) == {"CANCELLED"} and said[-1] == joinsep.CHANGED_TEXT, said
    assert "B" in bpy.data.objects


def test_the_joins_question_says_how_many_later_steps_go():
    a, b = _two_far_back()
    before = _steps(a, b)
    op, said = _press()
    assert len(said) == 1 and "14 later steps" in said[0], said
    assert _steps(a, b) == before and "B" in bpy.data.objects, "changed before the OK"
    assert joinsep.HINDSIGHT_OT_join.execute(op, C) == {"FINISHED"} and len(said) == 1, said
    assert "B" not in bpy.data.objects and len(runtime.history_of(a).entries) == 3
    a, b = _two_far_back()                      # with a light nothing is merged, so none go
    light = bpy.data.objects.new("L", bpy.data.lights.new("L", "POINT"))
    C.collection.objects.link(light)
    light.select_set(True)
    assert _press()[1] == [joinsep.CONFIRM_MESSAGE]


def test_an_ok_after_another_selection_or_scene_joins_nothing():
    for what in ("selection", "active", "scene", "steps"):
        a, b = _two_far_back()
        c = H.make_mesh(60, "C")
        _select(a, [b])
        op, said = _press()
        ctx = C
        if what == "selection":
            c.select_set(True)
        elif what == "active":
            C.view_layer.objects.active = b
        elif what == "steps":
            runtime.goto(C, 3)
        else:                                   # the same objects, active and selected, in a second scene
            sc = bpy.data.scenes.new("Two")
            ctx = SimpleNamespace(scene=sc, view_layer=C.view_layer, selected_objects=C.selected_objects)
        before = _steps(a, b)
        assert joinsep.HINDSIGHT_OT_join.execute(op, ctx) == {"CANCELLED"}, what
        assert said[-1] == joinsep.CHANGED_TEXT and len(said) == 2, (what, said)
        assert _steps(a, b) == before and "B" in bpy.data.objects, what


def test_a_refused_join_with_a_light_keeps_the_later_steps():
    a, b = _two_far_back()
    light = bpy.data.objects.new("L", bpy.data.lights.new("L", "POINT"))
    C.collection.objects.link(light)
    _select(light, [a, b])
    before = _steps(a, b)
    with contextlib.suppress(RuntimeError):     # Blender's own words come as an error
        assert bpy.ops.hindsight.join() == {"CANCELLED"}
    assert _steps(a, b) == before and "B" in bpy.data.objects


def test_an_error_half_way_keeps_the_later_steps():
    a, b = _two_far_back()
    uids = [runtime.obj_uid(o) for o in (a, b)]
    before = _steps(a, b)
    with mock.patch.object(joinsep, "_strip_map_attr", side_effect=ValueError("half way")):
        with contextlib.suppress(RuntimeError):
            assert bpy.ops.hindsight.join() != {"FINISHED"}
    after = [(h.cursor, [e.seq for e in h.entries]) for h in map(runtime.reg().history_for, uids)]
    assert after == before, f"{before} before, {after} after"
    assert runtime.SETTINGS.truncation_threshold == 10


if __name__ == "__main__":
    H.run(test_join_unmerge_remerge)
    H.run(test_unmerge_while_the_mesh_has_another_user)
    H.run(test_join_packed_entries)
    H.run(test_unmerged_object_active_remerge)
    H.run(test_join_materials_restored)
    H.run(test_operator_plain_join_and_keymap)
    H.run(test_a_join_blender_refuses_keeps_the_later_steps)
    H.run(test_a_script_joins_over_many_later_steps)
    H.run(test_a_waiting_change_joins_at_the_slider)
    H.run(test_a_waiting_change_and_a_refused_join_cut_nothing)
    H.run(test_the_steps_a_join_drops_are_written_down_and_their_back_steps_go)
    H.run(test_the_joins_question_leaves_out_steps_that_stay)
    H.run(test_an_ok_after_another_active_object_joins_nothing)
    H.run(test_the_joins_question_says_how_many_later_steps_go)
    H.run(test_an_ok_after_another_selection_or_scene_joins_nothing)
    H.run(test_a_refused_join_with_a_light_keeps_the_later_steps)
    H.run(test_an_error_half_way_keeps_the_later_steps)
    H.finish()
