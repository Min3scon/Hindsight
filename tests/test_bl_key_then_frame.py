"""#888: a key or a value set right before the frame changes, with no update in between, is a step; playback, scrubbing and
a render make none, and a frame change with nothing waiting costs next to nothing."""
import os, sys, tempfile, threading, time, types; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy, hindsight
import tests.harness as H
from hindsight.bl import adapters, datarec, guard, prefs, runtime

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
    C.view_layer.objects.active = ob; ob.data.energy = 10; datarec.set_file_tracked(True); settle(); n = steps()
    ob.data.keyframe_insert("energy", frame=1); ob.keyframe_insert("location", frame=1); settle()
    assert steps() > n, "nothing is recorded"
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


def writes(ob, where, first=False):
    """An add-on's own handler that writes a value on every frame."""
    def w(s, *_a): ob.location.y = s.frame_current * 0.1
    hl = getattr(bpy.app.handlers, where); hl.insert(0 if first else len(hl), w)
    return lambda: hl.remove(w)


def counted(fn):
    """How often the scene is evaluated and told of in fn."""
    n = []; hl = bpy.app.handlers.depsgraph_update_post; f = lambda *_a: n.append(threading.get_ident()); hl.append(f)
    try: fn()
    finally: hl.remove(f)
    return len(n)


def frames(a, b):
    for i in range(a, b): C.scene.frame_set(i)


def test_what_an_add_on_writes_is_no_step():
    ob = start(); other = D.objects.new("Other", None); C.scene.collection.objects.link(other); settle(); settle(); n = steps()
    off = writes(other, "frame_change_pre", first=True)
    try:
        c = counted(lambda: frames(2, 12)); settle()
        assert (steps() - n, c) == (0, 0), (steps() - n, c)
        assert bpy.app.handlers.frame_change_pre[0] is runtime.on_frame_change, "not first again"
        ob.data.color = (1, 0, 0); C.scene.frame_set(20); settle()
        assert steps() == n + 1, ("beside it a person's value", steps() - n)
    finally: off()


def test_a_frame_change_of_another_depsgraph():
    """An export (or a render without a job) goes through the frames in a depsgraph of its own."""
    ob = start(); other = D.objects.new("Other", None); C.scene.collection.objects.link(other); settle(); settle()
    off = writes(other, "frame_change_post"); path = os.path.join(tempfile.mkdtemp(), "x.abc")
    try: c = counted(lambda: bpy.ops.wm.alembic_export(filepath=path, start=1, end=10))
    finally: off()
    assert c <= 2, ("evaluated", c)
    settle(); n = steps(); ob.data.color = (0, 1, 0); C.scene.frame_set(30); settle()
    assert steps() == n + 1, ("a person's value after it", steps() - n)


def test_another_thread_touches_nothing():
    ob = start(); ob.data.color = (0, 0, 1); n = []
    def job(): n.append(counted(lambda: runtime.on_frame_change(C.scene, None)))
    t = threading.Thread(target=job); t.start(); t.join(); assert n == [0], n


def test_nothing_waiting_evaluates_nothing():
    """Blender tells nobody of an update with nothing waiting: the calls themselves are counted."""
    ob = start(); settle(); n = []; real = runtime.bpy
    layer = types.SimpleNamespace(depsgraph=C.view_layer.depsgraph, update=lambda: n.append(1))
    runtime.bpy = types.SimpleNamespace(**{**vars(bpy), "context": types.SimpleNamespace(view_layer=layer, screen=None)})
    try:
        frames(2, 12); assert not n, ("evaluated with nothing waiting", len(n))
        ob.data.color = (1, 0, 0); runtime.on_frame_change(C.scene); assert len(n) == 1, ("with a value waiting", len(n))
    finally: runtime.bpy = real


def test_each_handler_stands_once():
    start(); path = os.path.join(tempfile.mkdtemp(), "x.blend")
    def stand(want, when):
        n = {l: sum((g.__module__, g.__name__) == (f.__module__, f.__name__) for g in getattr(bpy.app.handlers, l)) for l, f in runtime._HANDLERS}
        assert set(n.values()) == {want}, (when, n)
    runtime.ensure_handlers(); stand(1, "asked again")
    hindsight.unregister(); stand(0, "off"); hindsight.register(); stand(1, "on")
    bpy.ops.wm.save_as_mainfile(filepath=path); bpy.ops.wm.open_mainfile(filepath=path); stand(1, "file opened")


def test_an_add_on_that_sets_the_frame_in_its_update_handler():
    """Our own update calls that handler again: once, not until Python's limit (333 times)."""
    for frames_set in (1, 3):
        ob = start(); settle(); n = steps(); k = []; hl = bpy.app.handlers.depsgraph_update_post
        def again(s, *_a):
            k.append(1)
            for _ in range(frames_set): s.frame_set(s.frame_current)
        hl.append(again)
        try: ob.data.color = (1, 0, 0); C.view_layer.update()
        finally: hl.remove(again)
        settle(); assert (len(k) <= 2, steps() - n, tuple(ob.data.color)) == (True, 1, (1, 0, 0)), (len(k), steps() - n, tuple(ob.data.color))


def test_an_error_leaves_the_recording_on():
    def bad(*_a): raise RuntimeError("somebody's handler")
    ob = start(); hl = bpy.app.handlers.depsgraph_update_post; hl.insert(0, bad); n = steps()
    try: ob.data.color = (1, 0, 0); C.scene.frame_set(20)
    finally: hl.remove(bad)
    settle(); assert steps() == n + 1 and not guard.failed(), (steps() - n, guard.failed())
    real = runtime.bpy; layer = types.SimpleNamespace(depsgraph=C.view_layer.depsgraph, update=bad)
    runtime.bpy = types.SimpleNamespace(**{**vars(bpy), "context": types.SimpleNamespace(view_layer=layer, screen=None)})
    try: ob.data.color = (0, 1, 0); runtime.on_frame_change(C.scene); runtime.on_frame_change(C.scene)
    finally: runtime.bpy = real
    said = [f[0] for f in guard.failed()]; guard.reset(); assert said == ["frame_change"], said
    n = steps(); ob.scale.x = 2; C.scene.frame_set(21); settle(); assert steps() > n, ("after an error", steps() - n)


if __name__ == "__main__":
    H.run(test_set_then_frame)
    H.run(test_frames_alone_make_no_step)
    H.run(test_what_an_add_on_writes_is_no_step)
    H.run(test_a_frame_change_of_another_depsgraph)
    H.run(test_another_thread_touches_nothing)
    H.run(test_nothing_waiting_evaluates_nothing)
    H.run(test_each_handler_stands_once)
    H.run(test_an_add_on_that_sets_the_frame_in_its_update_handler)
    H.run(test_an_error_leaves_the_recording_on)
    H.finish()
