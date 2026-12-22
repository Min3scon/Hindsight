"""#489, #465: an error in recording never switches recording off. The object or kind of data that raised
is left out, tried again, and recorded when it works; the person reads it; a lasting error stays cheap."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import adapters, datarec, dupsep, guard, idmap, log, runtime


def boom(*_a, **_k):
    raise RuntimeError("planted")


def hist(name):
    ob = bpy.data.objects.get(name)
    return runtime.reg().history_for(idmap.uid_of(ob)) if ob else None


def count(name):
    h = hist(name)
    return len(h.entries) if h else 0


def scene_count():
    h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene))
    return len(h.entries) if h else 0


def setup():
    guard.reset()
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")


def move(name, x):
    bpy.data.objects[name].location.x = x
    L.tick_like("Move")


def with_fault(owner, attr, fn, fault=boom):
    real = getattr(owner, attr)
    setattr(owner, attr, fault)
    try:
        fn()
    finally:
        setattr(owner, attr, real)


def back_to(name, pos):
    runtime._goto_history(hist(name), pos, True)
    return bpy.data.objects[name].location.x


def test_once_in_each_part_then_nothing_is_missing():
    rna = adapters.ADAPTERS["rna"]
    for owner, attr in ((rna, "capture"), (rna, "changed"), (datarec, "_owner_moves"),
                        (runtime, "step_payload"), (datarec, "_commit")):
        setup()
        x = bpy.data.objects["A"].location.x
        with_fault(owner, attr, lambda: move("A", 5.0))
        move("B", 7.0)
        L.tick_like("Later")
        assert {n for n, *_ in guard.failed()} <= {"saving"}, (attr, guard.failed())
        assert count("A") == 1 and count("B") == 1, (attr, count("A"), count("B"))
        assert abs(back_to("A", 0) - x) < 1e-6 and abs(back_to("A", 1) - 5.0) < 1e-6, attr


def test_one_object_raises_for_ever_the_others_are_recorded():
    setup()
    real = adapters.ADAPTERS["rna"].capture
    calls = [0]

    def only_a(idb):
        if idb.name == "A":
            calls[0] += 1
            boom()
        return real(idb)
    said = []
    orig = log.error_once
    log.error_once = lambda key, *a, **k: (said.append(key), orig(key, *a, **k))

    def work():
        for i in range(60):
            bpy.data.objects["A"].location.x = 100 + i
            move("B", 10.0 + i)
        assert count("B") == 60 and count("A") == 0, (count("A"), count("B"))
        assert "Not recorded right now" in guard.notice(), guard.notice()
        assert calls[0] <= 9, f"tried {calls[0]} times in 60 changes"
    try:
        with_fault(adapters.ADAPTERS["rna"], "capture", work, only_a)
    finally:
        log.error_once = orig
    assert len(set(said)) == 1, said
    guard.RETRY_MAX_S = 0.0                 # its five seconds are over
    try:
        L.tick_like("Later")
    finally:
        guard.RETRY_MAX_S = 5.0
    assert count("A") == 1 and not guard.failed()
    assert abs(bpy.data.objects["A"].location.x - 159) < 1e-6


def test_first_read_fails_is_no_step_that_makes_the_scene():
    guard.reset()
    L.fresh_scene()

    def start():
        L.track_all()
        L.tick_like("baseline")
    with_fault(adapters.ADAPTERS["scene"], "capture", start)
    L.tick_like("Later")
    assert scene_count() == 0, "what was there already is no change"
    n = len(bpy.data.objects)
    bpy.ops.mesh.primitive_cube_add()
    L.tick_like("Add Cube")
    assert scene_count() == 1 and len(bpy.data.objects) == n + 1


def test_a_jump_that_could_not_write_makes_no_step():
    setup()
    move("A", 5.0)
    move("A", 6.0)
    with_fault(adapters.ADAPTERS["rna"], "write", lambda: runtime._goto_history(hist("A"), 0, True))
    assert guard.failed()
    L.tick_like("Later")
    assert count("A") == 2, "the steps ahead stay and none is added"


def test_undo_sync_and_duplicates_are_tried_again():
    setup()
    with_fault(runtime, "_after_native_undo", runtime.on_undo)
    assert guard.failed()
    runtime._tick_once()
    assert not guard.failed(), guard.failed()
    bpy.ops.mesh.primitive_cube_add()
    dupsep._LAST_COUNT[0] = -1
    with_fault(dupsep, "fix_uids", lambda: dupsep._on_depsgraph(None))
    assert dupsep._LAST_COUNT[0] == -1 and guard.failed()
    dupsep._on_depsgraph(None)
    assert not guard.failed()


def test_a_stroke_that_raised_is_recorded():
    guard.reset()
    H.fresh()
    ob = H.make_mesh(400, name="Blob")
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, 1)
    H.commit(ob)
    h = runtime.reg().history_for(runtime.obj_uid(ob))
    H.fake_stroke(ob, 2)
    runtime._DIRTY[runtime.obj_uid(ob)] = 0.0
    with_fault(runtime, "_observe", runtime._tick_once)
    assert len(h.entries) == 1 and guard.failed()
    runtime._DIRTY[runtime.obj_uid(ob)] = 0.0
    runtime._tick_once()
    assert len(h.entries) == 2 and not guard.failed(), guard.failed()


def test_an_addons_property_that_raises():
    """#465: Magic UV's vector on the Scene, whose getter raises without a UV editor."""
    def getter(_self):
        raise AttributeError("'NoneType' object has no attribute 'cursor_location'")
    bpy.types.Scene.muv_like = bpy.props.FloatVectorProperty(size=2, get=getter)
    try:
        setup()
        bpy.ops.mesh.primitive_cube_add()
        L.tick_like("Add Cube")
        assert scene_count() == 1 and not guard.failed(), guard.failed()
    finally:
        del bpy.types.Scene.muv_like


def test_an_error_around_the_whole_commit():
    """finish_operation runs inside the timer's guard: the operation is compared when it works again."""
    setup()
    bpy.data.objects["A"].location.x = 5.0
    datarec._DIRTY[idmap.uid_of(bpy.data.objects["A"])] = 0.0
    with_fault(datarec, "refresh_mesh_users", datarec.tick)
    assert guard.failed()
    for _ in range(3):
        datarec.tick(flush=True)
    assert count("A") == 1 and not guard.failed(), (count("A"), guard.failed())


for fn in [f for n, f in list(globals().items()) if n.startswith("test_")]:
    H.run(fn)
H.finish()
