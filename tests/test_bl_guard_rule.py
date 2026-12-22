"""#489, #465: an error in recording never switches recording off. The object or kind of data that raised
is left out, tried again, and recorded when it works; the person reads it; a lasting error stays cheap."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import statistics
import tempfile
import time

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.reference import persist as v1_persist
from hindsight.bl import adapters, datarec, dupsep, guard, idmap, log, multires, persistence, runtime
from hindsight.core import persist, step
from hindsight.core.journal import Journal
from hindsight.core.registry import Registry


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


def test_objects_are_recorded_while_the_scene_raises_for_ever():
    guard.reset()
    L.fresh_scene()

    def work():
        L.track_all()
        L.tick_like("baseline")
        for i in range(3):
            bpy.ops.mesh.primitive_cube_add()
            L.tick_like("Add Cube")
        assert scene_count() == 3 and "adding and deleting objects" in guard.notice(), (scene_count(), guard.notice())
    with_fault(adapters.ADAPTERS["scene"], "capture", work)
    n = len(bpy.data.objects)
    h = runtime.reg().history_for(idmap.uid_of(bpy.context.scene))
    runtime._goto_history(h, 0, True)
    assert len(bpy.data.objects) == n - 3
    runtime._goto_history(h, 3, True)
    assert len(bpy.data.objects) == n


def test_a_scene_made_while_scenes_cannot_be_read():
    setup()
    made = []

    def make():
        made.append(bpy.data.scenes.new("Second"))
        L.tick_like("New Scene")
    with_fault(adapters.ADAPTERS["scene"], "capture", make)
    uid = idmap.uid_of(made[0])
    guard.RETRY_MAX_S = 0.0
    try:
        L.tick_like("Later")
        L.tick_like("Later")
    finally:
        guard.RETRY_MAX_S = 5.0
    h = runtime.reg().history_for(uid)
    assert h is not None and len(h.entries) == 1 and not guard.failed(), guard.failed()
    runtime._goto_history(h, 0, True)
    assert "Second" not in bpy.data.scenes
    runtime._goto_history(h, 1, True)
    assert "Second" in bpy.data.scenes


def lasting(owner, attr, change, uid_name, others):
    """`change` 20 times while owner.attr raises, then once more when it works: what was missed is there."""
    calls = [0]

    def fault(*_a, **_k):
        calls[0] += 1
        boom()

    def work():
        for i in range(20):
            change(i)
            others(i)
    before = count(uid_name)
    with_fault(owner, attr, work, fault)
    assert count(uid_name) == before and guard.notice().startswith("Not recorded"), (attr, guard.notice())
    assert calls[0] <= 12, (attr, calls[0])
    guard.RETRY_MAX_S = 0.0
    try:
        L.tick_like("Later")
        L.tick_like("Later")
    finally:
        guard.RETRY_MAX_S = 5.0
    assert count(uid_name) == before + 1 and not guard.failed(), (attr, count(uid_name), before, guard.failed())


def test_object_mode_mesh_raises_for_ever():
    setup()
    me = bpy.data.objects["A"].data

    def change(i):
        me.vertices[0].co.x = 3.0 + i
        me.update()
        datarec._MESH_DIRTY.add(idmap.uid_of(bpy.data.objects["A"]))
        L.tick_like("Change Mesh")
    lasting(datarec, "_mesh_step", change, "A", lambda i: move("B", 10.0 + i))
    assert count("B") == 20 and me.vertices[0].co.x == 22.0


def test_edit_mode_raises_for_ever():
    setup()
    ob = bpy.data.objects["A"]
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    L.tick_like("Enter")
    try:
        def change(i):
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.transform.translate(value=(0.1, 0, 0))
            L.tick_like("Move Vertices")
        lasting(runtime, "commit_edit", change, "A", lambda i: move("B", 10.0 + i))
        assert count("B") == 20
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def test_multires_raises_for_ever_strokes_are_recorded():
    guard.reset()
    H.fresh()
    ob = H.make_mesh(400, name="Blob")
    H.enter(ob, "SCULPT")
    uid = runtime.obj_uid(ob)

    def work():
        for i in range(5):
            H.fake_stroke(ob, i + 1)
            runtime._DIRTY[uid] = 0.0
            runtime._tick_once()
    with_fault(multires, "flush", work)
    assert len(runtime.reg().history_for(uid).entries) == 5 and guard.failed()
    guard.reset()


class FullDisk:
    """The journal's file on a full disk: what is buffered can't be written out."""
    def __init__(self, fh):
        self.close = fh.close

    def flush(self):
        raise OSError(28, "No space left on device")


def with_journal(fn):
    old, hook = dict(persistence._J), runtime.journal_hook
    made = []

    def begin():
        setup()                          # (a new file: it closes the journal there was)
        j = Journal(os.path.join(tempfile.mkdtemp(), "t.hsj"))
        made.append(j)
        persistence._J.update(journal=j, path=persistence.journal_path(persistence._current_blend()), unsaved=False)
        runtime.journal_hook = persistence._on_journal
        persistence._BACKLOG.clear()
        return j
    try:
        fn(begin)
    finally:
        persistence._BACKLOG.clear()
        persistence._J.update(old)
        runtime.journal_hook = hook
        for j in made:
            j.close()
        guard.reset()


def test_the_crash_journal_gets_every_step_when_it_works_again():
    def steps(j):
        return [r[1]["at"] for r in j.read() if r[0] == "STEP"]

    def go(begin):
        for attr, big in (("append", False), ("flush", False), ("step_payload", False), ("append", True)):
            j = begin()
            owner = runtime if attr == "step_payload" else j
            move("A", 1.0)
            persistence.BIG_RECORD[0] = 1 if big else persistence.BIG_RECORD_DEFAULT
            real, tried = getattr(owner, attr), [0]

            def full(*_a, **_k):
                tried[0] += 1
                if attr == "flush":              # the journal's own flush, on a full disk
                    j._fh = FullDisk(j._fh)
                    return real(fsync=False)
                if attr == "step_payload" and tried[0] >= persistence.TRIES:
                    return real(*_a, **_k)       # a step that fails this often is given up (the test below)
                raise OSError(28, "No space left on device")

            def work():
                for i in range(20):
                    move("A", 2.0 + i)
                    persistence.drain_journal_writer()
            with_fault(owner, attr, work, full)
            assert getattr(owner, attr) == real
            if attr != "step_payload":
                assert steps(j) == [0] and "save the file" in guard.notice(), (attr, big, guard.notice())
                assert tried[0] <= 12, tried
            for _ in range(80):                  # the timer alone, nothing more is recorded
                persistence.retry_journal()
                persistence.drain_journal_writer()
            assert steps(j) == list(range(21)), (attr, big, steps(j))
            assert not guard.notice(), guard.notice()
    try:
        with_journal(go)
    finally:
        persistence.BIG_RECORD[0] = persistence.BIG_RECORD_DEFAULT


def test_a_save_ends_the_wait():
    def go(begin):
        j = begin()
        with_fault(j, "append", lambda: move("A", 1.0))
        assert persistence._BACKLOG and guard.notice()
        j.truncate(0)
        persistence._mark_saved(j, "")
        assert not guard.notice() and [r[0] for r in j.read()] == ["SAVE"]
    with_journal(go)


def replayed(j):
    reg = Registry()
    persist.replay(reg, j.read())
    return {uid: len(h.entries) for uid, h in reg.histories.items()}, reg.replay_report["stopped"]


def test_a_step_that_can_never_be_written_is_named_and_the_others_go_on():
    def go(begin):
        for big, error in ((False, ValueError), (True, ValueError), (False, OSError), (True, OSError)):
            j = begin()
            persistence.BIG_RECORD[0] = 1 if big else persistence.BIG_RECORD_DEFAULT
            move("A", 1.0)
            persistence.drain_journal_writer()
            real, bad = step.step_to_bytes, []

            def never(st, *a, **k):
                bad[:] = bad or [st]
                if st is bad[0]:
                    raise error("planted")          # (an encoder's OSError is no full disk)
                return real(st, *a, **k)

            def work():
                move("A", 2.0)
                for i in range(6):
                    move("B", 1.0 + i)
                    move("A", 3.0 + i)
                for _ in range(80):
                    persistence.retry_journal()
                    persistence.drain_journal_writer()
            with_fault(step, "step_to_bytes", work, never)
            assert not persistence._BACKLOG and "steps of A aren't" in guard.notice(), (big, guard.notice())
            assert not guard.waiting("journal", "write") and "B" not in guard.notice(), guard.notice()
            a, b = hist("A").uid, hist("B").uid
            lens, stopped = replayed(j)
            assert lens[b] == 6 and b not in stopped, (big, lens, stopped)
            assert lens[a] == 1 and stopped[a] == 7, (big, lens, stopped)      # never a step on a wrong base
            older = Registry()
            v1_persist.replay(older, j.read())       # an older version reads as much
            read = {uid: len(h.entries) for uid, h in older.histories.items()}
            assert read == lens, (big, error, read, lens, a, b)
            j.truncate(0)
            persistence._mark_saved(j, "")
            assert not guard.notice(), guard.notice()
            move("A", 50.0)
            persistence.drain_journal_writer()
            assert not [r for r in j.read() if r[1].get("lost")] and j.read()[-1][2], "protected again after a save"
    try:
        with_journal(go)
    finally:
        persistence.BIG_RECORD[0] = persistence.BIG_RECORD_DEFAULT


def test_steps_that_wait_have_a_limit():
    def held():
        return sum(getattr(fn, "size", 0) for _t, _h, fn in persistence._BACKLOG)

    def go(begin):
        j = begin()
        move("B", 1.0)
        one = hist("B").entries[-1].nbytes()
        persistence.BACKLOG_MAX[0] = one * 10

        def full(*_a, **_k):
            raise OSError(28, "No space left on device")

        def work():
            for i in range(5):
                move("B", 2.0 + i)
            for i in range(60):
                move("A", 1.0 + i)
        with_fault(j, "append", work, full)
        assert 0 < held() <= one * 10, (held(), one)
        for _ in range(80):
            persistence.retry_journal()
        lens, stopped = replayed(j)
        a, b = hist("A").uid, hist("B").uid
        assert lens[b] == 6 and b not in stopped, (lens, stopped)
        assert 0 < lens[a] < 60 and lens[a] + stopped[a] == 60, (lens, stopped)
        assert "steps of A aren't" in guard.notice(), guard.notice()
    limit = persistence.BACKLOG_MAX[0]
    try:
        with_journal(go)
    finally:
        persistence.BACKLOG_MAX[0] = limit


def test_5000_objects_that_all_raise_cost_no_time():
    guard.reset()
    L.fresh_scene()
    me = bpy.data.meshes.new("shared")
    for i in range(5000):
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(f"M{i}", me))
    L.track_all()
    L.tick_like("baseline")

    def times():
        out = []
        for i in range(15):
            bpy.data.objects["B"].location.x += 1.0
            t = time.perf_counter()
            L.tick_like("Move")
            out.append((time.perf_counter() - t) * 1000)
        return out
    times()
    works = times()
    fails = []
    with_fault(adapters.ADAPTERS["rna"], "capture", lambda: fails.extend(times()))
    print(f"SPEED 5000 objects: works {statistics.median(works):.1f} ms, all raise "
          f"{statistics.median(fails):.1f} ms, the first time {fails[0]:.1f} ms, slowest {max(fails):.1f} ms")
    assert statistics.median(fails) <= statistics.median(works) + 5.0
    guard.reset()


for fn in [f for n, f in list(globals().items()) if n.startswith("test_")]:
    H.run(fn)
H.finish()
