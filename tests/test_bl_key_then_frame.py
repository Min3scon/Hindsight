"""#888: a key or a value set right before the frame changes, with no update in between, is a step; playback, scrubbing and
a render make none, and a frame change with nothing waiting costs next to nothing."""
import os, sys, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, prefs, runtime

C, D = bpy.context, bpy.data


def settle():
    C.view_layer.update()
    datarec._DIRTY.update(dict.fromkeys(datarec._DIRTY, 0.0))       # long enough ago for the timer
    runtime._tick_once(); datarec.tick()


def steps():
    return sum(len(h.entries) for h in runtime.reg().all())


def keys(idb):
    ad = idb.animation_data
    return sum(len(f.keyframe_points) for f in adapters._fcurves(ad.action, getattr(ad, "action_slot", None))) if ad and ad.action else 0


def start():
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
    ob = D.objects.new("Lamp", D.lights.new("Lamp", "POINT")); C.scene.collection.objects.link(ob)
    C.view_layer.objects.active = ob; C.view_layer.update(); runtime._tick_once(); datarec.finish_operation("Add"); settle()
    ob.data.energy = 10; settle()
    ob.data.keyframe_insert("energy", frame=1); ob.keyframe_insert("location", frame=1); settle()
    assert steps() and datarec.tracked_uids(), "nothing is recorded"
    return ob


def test_set_then_frame():
    for what in ("light key", "object key", "value"):
        ob = start(); C.scene.frame_set(10); settle(); n = steps()
        idb = ob if what == "object key" else ob.data
        if what == "value": idb.color = (1, 0, 0)
        else: idb.keyframe_insert("location" if idb is ob else "energy")
        was = lambda: (keys(idb), tuple(ob.data.color))
        now = was(); C.scene.frame_set(11); settle()
        assert steps() == n + 1, (what, steps() - n)
        h = runtime.history_of(ob); c = h.cursor
        runtime.goto(C, c - 1); assert was() != now, what
        runtime.goto(C, c); assert was() == now, (what, was(), now)


def test_frames_alone_make_no_step():
    ob = start(); f = ob.driver_add("scale", 0).driver; f.expression = "1 + frame / 50"
    bpy.ops.mesh.primitive_cube_add(); bpy.ops.rigidbody.object_add(); settle(); settle(); n = steps()
    for i in range(1, 101): C.scene.frame_set(i); datarec.tick()
    settle(); assert steps() == n, steps() - n
    t = time.perf_counter()
    for _ in range(1000): runtime.on_frame_change(C.scene)
    ms = time.perf_counter() - t; print(f"RESULT a frame change with nothing waiting: {ms:.4f} ms"); assert ms < 0.5, ms


if __name__ == "__main__":
    H.run(test_set_then_frame)
    H.run(test_frames_alone_make_no_step)
    H.finish()
