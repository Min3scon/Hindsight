"""One error in any part of the recorder's tick: it is said, the recording goes on, and nothing done meanwhile is lost."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock
import bpy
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
    getattr(guard, "hurry", int)()       # (not in the version before)
    runtime._tick_once()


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
            for _ in range(50):
                runtime._tick_once()
        assert tries.call_count <= 1, "tried again at every tick"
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
    assert steps(ob) == n + 1 and not runtime._LEAVING, (steps(ob), n, runtime._LEAVING)


def test_a_kind_that_fails_for_one_object_goes_on_for_the_others():
    obs = scene("Bad", "Good")
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for ob in obs:
        H.enter(ob, "OBJECT")
        datarec.set_tracked(ob, True)
    bad, good = obs
    n, real = [steps(o) for o in obs], adapters.ADAPTERS["rna"].capture

    def op():
        bpy.context.view_layer.update()
        datarec.finish_operation("Move")

    with mock.patch.object(adapters.ADAPTERS["rna"], "capture", lambda o: boom() if o == bad else real(o)):
        for x in (1, 2):
            bad.location.y = good.location.y = x
            op()
        assert [steps(o) for o in obs] == [n[0], n[1] + 2], [steps(o) for o in obs]
        if hasattr(guard, "waiting"):
            assert runtime.commit_waiting() and "'Bad'" in runtime._TOLD[0], "the jump goes over it"
    runtime.commit_waiting()
    assert steps(bad) == n[0] + 1, "its move is lost"


for fn in (test_a_kind_that_fails_for_one_object_goes_on_for_the_others, test_an_error_in_each_part_once, test_the_object_that_always_fails_is_named_and_the_other_recorded,
           test_edit_mode_visit_is_recorded_at_the_next_try):
    H.run(fn)
print("PRODUCT", guard.__file__)
H.finish()
