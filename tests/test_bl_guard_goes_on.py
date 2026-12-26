"""One error in any part of the recorder's tick: it is said, the recording goes on, and nothing done meanwhile is lost."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock
import bpy, bmesh
import tests.harness as H
from hindsight.bl import adapters, datarec, guard, multires, prefs, runtime


def boom(*_a, **_k):
    raise RuntimeError("planted")


def scene(*names):
    H.fresh()
    runtime._TOLD[:] = "", 0.0, False
    obs = [H.make_mesh(400, name=n, location=(3 * i, 0, 0)) for i, n in enumerate(names)]
    for ob in obs:
        H.enter(ob, "SCULPT")
        runtime._tick_once()
    return obs


def steps(ob):
    h = runtime.reg().history_for(runtime.obj_uid(ob))
    return len(h.entries) if h else 0


def stroke(ob, seed):
    H.fake_stroke(ob, seed)
    uid = runtime.obj_uid(ob)
    runtime._DIRTY[uid] = runtime.time.time()
    runtime._STROKE_SEEN.add(uid)
    runtime._tick_once()


def later():
    """The wait after an error is over."""
    runtime.time.sleep(datarec._settle_time() + 0.02)
    getattr(guard, "hurry", int)()       # (not in the version before)
    runtime._tick_once()
    datarec.tick()


def test_an_error_in_each_part_once():
    for where, attr in ((runtime, "check_mode_transition"), (runtime, "_watch_image_paint"), (multires, "flush"),
                        (runtime, "end_paused"), (runtime, "_observe"), (datarec, "on_update")):
        ob, = scene("Blob")
        stroke(ob, 0)
        n = steps(ob)
        if attr == "flush":
            multires._ENDING.add("nobody")
        if attr == "end_paused":
            runtime._PAUSED.add("nobody")
        with mock.patch.object(where, attr, boom):
            stroke(ob, 1)
            if attr == "on_update":
                runtime.on_depsgraph(bpy.context.scene, bpy.context.evaluated_depsgraph_get())
        later()
        assert guard.ok("recorder"), attr
        assert steps(ob) == n + 1, (attr, steps(ob), n)
        stroke(ob, 2)
        assert steps(ob) == n + 2 and not runtime._DIRTY, (attr, steps(ob), n)


def test_the_object_that_always_fails_is_named_and_the_other_recorded():
    bad, good = scene("Bad", "Good")
    bpy.context.view_layer.objects.active = bad           # both in Sculpt Mode at once
    bpy.ops.object.mode_set(mode="SCULPT")
    bpy.context.view_layer.objects.active = good
    runtime._tick_once()
    real = runtime._observe
    with mock.patch.object(runtime, "_observe", lambda ob, *a, **k: boom() if ob == bad else real(ob, *a, **k)):
        H.fake_stroke(bad, 1)
        runtime._DIRTY[runtime.obj_uid(bad)] = 0.0
        for seed in range(3):
            stroke(good, seed)
        assert steps(good) == 3 and steps(bad) == 0, (steps(good), steps(bad))
        assert guard.waiting() == ["Recording 'Bad'"] and "'Bad'" in runtime._TOLD[0], (guard.waiting(), runtime._TOLD)
        tries = mock.Mock(side_effect=boom)
        with mock.patch.object(runtime, "_commit", tries):
            waits = [runtime.tick() for _ in range(50)]
        assert tries.call_count <= 1, "tried again at every tick"
        assert waits[-1] == 0.1, ("the timer runs fast for nothing", waits[-1])
    assert runtime.obj_uid(bad) in runtime._DIRTY, "its change is forgotten"


def test_edit_mode_visit_is_recorded_at_the_next_try():
    ob, = scene("Blob")
    stroke(ob, 0)
    H.enter(ob, "EDIT")
    runtime._tick_once()
    n = steps(ob)
    with mock.patch.object(runtime, "_observe", boom):
        H.enter(ob, "OBJECT")
        ob.data.vertices[0].co.x += 1.0        # what the visit left
        runtime._tick_once()
    later()
    left = getattr(runtime, "_LEAVING", ())            # (not in the version before)
    assert steps(ob) == n + 1 and not left, ("the visit's step", steps(ob), n, left)


def tracked(*names):
    obs = scene(*names)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    datarec.set_tracked(bpy.context.scene, True)
    for ob in obs:
        H.enter(ob, "OBJECT")
        datarec.set_tracked(ob, True)
    op()
    return obs


def op():
    bpy.context.view_layer.update()
    guard.attempt("datarec", datarec.finish_operation, "Change", since=runtime.time.time(), name="datarec")    # as the timer does


def seqs(ob):
    h = runtime.reg().history_for(runtime.obj_uid(ob))
    return {e.seq for e in h.entries} if h else set()


def total():
    return sum(len(h.entries) for h in runtime.reg().all())


def pull(ob):
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(ob.data)
        next(iter(bm.verts)).co.x += 1.0
        bmesh.update_edit_mesh(ob.data)
    else:
        ob.data.vertices[0].co.x += 1.0
        ob.data.update()


def test_each_adapter_fails_once():
    """What is done while it fails, and after it, gives the steps it gives without an error."""
    rows = (("rna", lambda ob: setattr(ob, "location", ob.location * 2 + type(ob.location)((1, 1, 1))), adapters.ADAPTERS["rna"], "capture"),
            ("object", lambda ob: ob.constraints.new("COPY_LOCATION"), adapters.ADAPTERS["object"], "capture"),
            ("scene", lambda ob: bpy.context.collection.objects.link(bpy.data.objects.new("New", None)), adapters.ADAPTERS["scene"], "capture"),
            ("object_mesh", pull, datarec, "_mesh_step"), ("commit", pull, datarec, "_commit"),
            ("edit_steps", pull, runtime, "commit_edit"))
    bad = []
    for name, act, where, attr in rows:
        got = []
        for error in (False, True):
            ob, = tracked("Blob")
            if name == "edit_steps":
                H.enter(ob, "EDIT")
                runtime._tick_once()
            had = total()
            for plant in (error, False):
                act(ob)
                with mock.patch.object(where, attr, boom if plant else getattr(where, attr)):
                    op()
                later()                 # (the timer tries again, nobody else)
            got.append(total() - had)
        if got[0] < 2 or got[0] != got[1]:
            bad.append((name, "steps without and with an error", got))
    assert not bad, bad


def test_a_texture_stroke_and_a_dyntopo_visit():
    ob, = scene("Blob")
    prefs.FORCE.update(record_texture_painting=True, record_dyntopo=False)      # (off: the visit is one step at its end)
    mat = bpy.data.materials.new("Paint")
    mat.use_nodes = True
    ob.data.materials.append(mat)
    img = mat.node_tree.nodes.new("ShaderNodeTexImage").image = bpy.data.images.new("Tex", 32, 32)
    H.enter(ob, "TEXTURE_PAINT")
    runtime._tick_once()
    n = steps(ob)
    with mock.patch.object(runtime, "_image_stroke_running", lambda: True):
        runtime._tick_once()
    img.pixels[0:4] = 1.0, 0.0, 0.0, 1.0
    img.update()
    with mock.patch.object(runtime, "commit", boom):
        runtime._tick_once()
    later()
    assert steps(ob) == n + 1, ("texture stroke", steps(ob), n)
    H.enter(ob, "SCULPT")
    runtime._tick_once()
    n = steps(ob)
    bpy.ops.sculpt.dynamic_topology_toggle()
    H.fake_stroke(ob, 3)
    runtime.commit(ob)
    assert runtime._PAUSED, "no visit"
    bpy.ops.sculpt.dynamic_topology_toggle()
    with mock.patch.object(runtime, "commit", boom):
        runtime._tick_once()
    later()
    assert steps(ob) == n + 1 and not runtime._PAUSED, ("dyntopo visit", steps(ob), n)


def failing_rna(bad):
    real = adapters.ADAPTERS["rna"].capture
    return mock.patch.object(adapters.ADAPTERS["rna"], "capture", lambda o: boom() if getattr(o, "name", "") == bad else real(o))


def test_a_first_read_that_fails_makes_no_step():
    ob, = scene("Bad")
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.enter(ob, "OBJECT")
    with failing_rna("Bad"):
        datarec.set_tracked(ob, True)
        op()
    later()
    n = steps(ob)
    ob.location.y = 2.0
    op()
    assert (n, steps(ob)) == (0, 1), (n, steps(ob))


def test_always_failing_stops_only_its_own_history_and_is_in_the_file():
    bad, good = obs = tracked("Bad", "Good")
    bad.location.y = -1
    op()
    C, n = bpy.context, [steps(o) for o in obs]
    path = os.path.join(tempfile.mkdtemp(), "a.blend")
    with failing_rna("Bad"):
        for x in (1, 2):
            bad.location.y = good.location.y = x
            op()
        assert [steps(o) for o in obs] == [n[0], n[1] + 2], [steps(o) for o in obs]
        for whole in (False, True):
            C.scene.hindsight.use_global = whole
            C.view_layer.objects.active = good
            runtime.goto(C, 0)
            assert (good.location.y, bad.location.y) == (0.0, 2.0), (whole, good.location.y, bad.location.y)
            drag = []
            for pos, final in ((1, False), (2, False), (99, True)):
                runtime.goto(C, min(pos, len(runtime._groups(runtime._visible_uids())) if whole else steps(good)), final, drag)
            assert (good.location.y, bad.location.y) == (2.0, 2.0), (whole, "drag", good.location.y, bad.location.y)
            assert not whole or "'Bad'" in runtime._TOLD[0], runtime._TOLD
        C.scene.hindsight.use_global = False
        C.view_layer.objects.active = bad
        runtime._TOLD[0] = ""
        runtime.goto(C, 0)
        assert bad.location.y == 2.0 and "'Bad'" in runtime._TOLD[0] and "Collection Filtering" in runtime._TOLD[0], runtime._TOLD
        runtime._TOLD[0] = ""
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
        assert "'Bad'" in runtime._TOLD[0], "saved without a word"
    runtime.commit_waiting()
    assert [steps(o) for o in obs] == [n[0] + 1, n[1] + 2], ("its move is lost", [steps(o) for o in obs])
    bpy.ops.wm.open_mainfile(filepath=path)
    for _ in range(3):
        runtime._tick_once()
        datarec.tick()
    op()
    bad = bpy.data.objects["Bad"]
    print("RESULT after opening: y", bad.location.y, "steps", steps(bad), "before", n[0], runtime._TOLD[0])
    assert bad.location.y == 2.0 and steps(bad) == n[0] + 1, (bad.location.y, steps(bad), n[0])
    bpy.context.view_layer.objects.active = bad
    runtime.goto(bpy.context, 0)
    assert bad.location.y == 0.0, ("back over the step made after opening", bad.location.y)


def test_an_error_before_the_first_object_waits_and_stops_a_jump():
    a, = tracked("A")
    for a.location.x in (1, 2, 3): op()
    before, tries = seqs(a), []
    with mock.patch.object(datarec, "_scenes_made", lambda *_: tries.append(runtime.time.time()) or boom()):
        a.scale.x = 7
        bpy.context.view_layer.update()
        while not tries or runtime.time.time() < tries[0] + 4:
            datarec.tick()
            runtime.time.sleep(0.02)
        assert max(q - p for p, q in zip(tries, tries[1:])) > 1.2, ("no growing wait", len(tries))
        runtime.goto(bpy.context, 1)
        assert a.location.x == 3, "jumped over a change that isn't recorded"
    later()
    assert before < seqs(a) and len(seqs(a) - before) == 1 and a.scale.x == 7, (before, seqs(a), a.scale.x)
    assert guard.RETRY_S <= 5


def test_recovered_steps_that_cannot_be_read_stop_only_their_object():
    a, b = tracked("A", "B")
    a.location.x = b.location.x = 1
    op()
    had, ha, real = seqs(b), runtime.reg().history_for(runtime.obj_uid(a)), runtime.after_recovered
    ha.waits = True
    with mock.patch.object(runtime, "after_recovered", lambda h, *r, **k: boom() if h is ha else real(h, *r, **k)):
        a.location.y = b.location.y = 3
        op()
        assert len(seqs(b) - had) == 1 and runtime.obj_uid(a) in guard.failing(), (had, seqs(b), guard.failing())


def test_a_multires_visit_is_one_step_wherever_the_error_is():
    for behind in (True, False):
        ob, = scene("Blob")
        prefs.FORCE["record_multires"], multires.SETTLE[0] = True, 0.0
        H.enter(ob, "OBJECT")
        bpy.ops.object.multires_subdivide(modifier=ob.modifiers.new("M", "MULTIRES").name)
        H.enter(ob, "SCULPT")
        had, x, real = seqs(ob), ob.data.vertices[0].co.x, runtime.commit
        with mock.patch.object(runtime, "commit", lambda *a, **k: (real(*a, **k) if behind else None, boom())):
            ob.data.vertices[0].co.x += 0.5
            H.enter(ob, "OBJECT")
            runtime._tick_once()
        H.enter(ob, "SCULPT")               # behind the step: another visit; before it: the same one goes on
        ob.data.vertices[1].co.x += 0.0 if behind else 0.5
        H.enter(ob, "OBJECT")
        later()
        assert len(seqs(ob) - had) == 1, (behind, seqs(ob))
        runtime.goto(bpy.context, len(had))
        assert abs(ob.data.vertices[0].co.x - x) < 1e-6, (behind, "not the mesh before the visit")


def test_a_stroke_is_one_step_wherever_the_error_is():
    ob, other = scene("Blob", "Other")
    had, real, uid = seqs(ob), runtime._commit, runtime.obj_uid(ob)
    with mock.patch.object(runtime, "_enter", boom):
        H.enter(ob, "SCULPT")
    guard.hurry()
    stroke(ob, 3)                           # before the next try: never read as the start
    later()
    with mock.patch.object(runtime, "_commit", lambda *a, **k: (real(*a, **k), boom())):
        stroke(ob, 1)
    assert len(seqs(ob) - had) == 2 and uid not in runtime._DIRTY, "recorded, and marked again"
    H.fake_stroke(ob, 2)
    runtime._DIRTY[uid] = 1.0
    with mock.patch.object(runtime, "_leave", boom):
        H.enter(ob, "OBJECT")
        runtime._tick_once()
        assert uid in runtime._DIRTY, "the stroke's mark is gone"
    later()
    with mock.patch.object(runtime, "_observe", boom):      # neither the start nor the stroke, and the mode is left
        H.enter(ob, "SCULPT")
        stroke(ob, 4)
        H.enter(other, "SCULPT")          # another object is made active
        runtime._tick_once()
    later()
    assert len(seqs(ob) - had) == 4 and not guard.failed(), (had, seqs(ob), guard.failed())


def test_an_operation_that_told_nobody_is_looked_at_again():
    a, = tracked("A")
    had, datarec._OPS["marker"] = seqs(a), (0, 0)
    a.hide_set(True)
    bpy.context.view_layer.update()
    datarec._DIRTY.clear()
    with mock.patch.object(datarec, "_ops_marker", lambda: (1, 0)):
        with mock.patch.object(datarec, "refresh_mesh_users", boom):
            datarec.tick()
        later()
    assert len(seqs(a) - had) == 1, (had, seqs(a))


def test_a_change_made_while_paused_stops_the_jump_and_is_told():
    """The jump would write over it. The slider only writes such an error to the log: the person is told all the same."""
    a, = tracked("A")
    for x in (1, 2):
        a.location.x = x
        op()
    runtime.turn_off(bpy.context, a)
    a.location.x, had = 7, seqs(a)
    runtime._TOLD[:] = "", 0.0, False
    with mock.patch.object(datarec, "_commit", side_effect=boom):
        try:
            runtime.goto(bpy.context, 0)
        except RuntimeError:
            pass
    assert a.location.x == 7 and seqs(a) == had, (a.location.x, had, seqs(a))
    assert "may not be recorded" in runtime._TOLD[0], runtime._TOLD
    later()
    runtime.goto(bpy.context, 0)
    assert a.location.x != 7 and len(seqs(a) - had) == 1 and had <= seqs(a), (a.location.x, had, seqs(a))
    assert not guard.waiting() and not guard.failed(), (guard.waiting(), guard.failed())
    runtime.goto(bpy.context, len(seqs(a)))
    assert a.location.x == 7, a.location.x


def test_an_error_that_is_over_is_not_named_and_a_shared_mesh_stops_both():
    a, b = tracked("Bad", "B")
    b.data = a.data; op()
    with failing_rna("Bad"):
        a.location.x = 2
        op()
        assert runtime.reg().history_for(runtime.obj_uid(b)) in runtime._stopped()
    later()
    assert not guard.failed() and not guard.waiting(), guard.failed()


def saved(path, copy=False):
    """Save, and say whether the file holds an id of ours."""
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=copy, compress=False)
    runtime._tick_once()
    with open(path, "rb") as f:
        return b"_hindsight_uid" in f.read()


def test_a_first_stroke_that_waits_keeps_its_id_through_a_save():
    path = os.path.join(tempfile.mkdtemp(), "a.blend")
    for copy in (False, True):
        a, b = scene("A", "B")           # B is only looked at in Sculpt Mode
        uid = runtime.obj_uid(a)
        H.enter(a, "SCULPT")
        with mock.patch.object(runtime, "_commit", boom):
            stroke(a, 1)
            H.enter(a, "OBJECT")
            runtime._tick_once()
            assert not saved(path, copy), "an id in a file without steps"
            assert guard.waiting(), "nothing says that A's stroke waits"
        assert runtime.obj_uid(a) == uid and runtime.obj_uid(b) is None, (runtime.obj_uid(a), uid, runtime.obj_uid(b))
        later()
        assert steps(a) == 1 and not guard.waiting() and not guard.failed(), (steps(a), guard.waiting(), guard.failed())


def test_a_first_paint_stroke_in_an_image_editor_waits_through_a_save():
    ob, = scene("Blob")
    prefs.FORCE.update(record_texture_painting=True)
    mat = bpy.data.materials.new("Paint")
    mat.use_nodes = True
    ob.data.materials.append(mat)
    img = mat.node_tree.nodes.new("ShaderNodeTexImage").image = bpy.data.images.new("Tex", 32, 32)
    H.enter(ob, "OBJECT")
    with mock.patch.object(runtime, "_paint_target", lambda: (ob, False)):
        runtime._tick_once()
        with mock.patch.object(runtime, "_image_stroke_running", lambda: True):
            runtime._tick_once()
        img.pixels[0:4] = 1.0, 0.0, 0.0, 1.0
        img.update()
        with mock.patch.object(runtime, "commit", boom):
            runtime._tick_once()
            saved(os.path.join(tempfile.mkdtemp(), "a.blend"))
        later()
        assert steps(ob) == 1, steps(ob)


def test_an_id_whose_change_came_to_nothing_leaves_at_the_next_save():
    path = os.path.join(tempfile.mkdtemp(), "a.blend")
    a, = scene("A")
    uid = runtime.obj_uid(a)
    with mock.patch.object(runtime, "_commit", boom):
        runtime._DIRTY[uid] = runtime.time.time()          # marked, and the mesh is as it was
        runtime._STROKE_SEEN.add(uid)
        runtime._tick_once()
        H.enter(a, "OBJECT")
        runtime._tick_once()
        assert not saved(path) and runtime.obj_uid(a) == uid, runtime.obj_uid(a)
    later()
    assert steps(a) == 0 and not runtime._DIRTY and not runtime._LEAVING, (steps(a), runtime._DIRTY, runtime._LEAVING)
    assert not saved(path) and runtime.obj_uid(a) is None, runtime.obj_uid(a)


for name, fn in list(globals().items()):
    if name.startswith("test_"):
        H.run(fn)
print("PRODUCT", guard.__file__)
H.finish()
