"""One act on thousands of objects is a step like any other: it is saved, in the crash record, and crossed by the slider,
and so is what is done after it. HEADER1_N=3300: past the limit with copies too, some minutes; the join is past it always."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil, tempfile, time
from unittest import mock

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from hindsight.bl import joinsep, log, persistence, runtime
from hindsight.core import persist, step as core_step, store

D, O = bpy.data, bpy.ops
SIZES = [int(x) for x in os.environ.get("HEADER1_N", "200").split(",")]
TMP = tempfile.mkdtemp(prefix="hs_big_")


def steps():
    return {(e.seq, e.meta["label"], e.meta["kind"]) for h in runtime.reg().histories.values() for e in h.entries}


def places():
    return len(runtime._groups(frozenset(runtime._visible_uids())))


def opened(path):
    O.wm.read_homefile(use_empty=True)
    O.wm.open_mainfile(filepath=path)
    look(); look()


def scene(n, own=False):
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    col = bpy.context.scene.collection
    me = D.meshes.new("M"); me.from_pydata([(0, 0, 0)], [], [])
    for i in range(n):
        col.objects.link(D.objects.new(f"o{i:05d}", me.copy() if own else me))
    col.objects.link(D.objects.new("Mine", me.copy()))
    bpy.context.view_layer.update()
    L.track_all(); look()
    for o in bpy.context.view_layer.objects:
        o.select_set(o.name.startswith("o0"))
    bpy.context.view_layer.objects.active = D.objects["o00000"]
    look()
    path = os.path.join(TMP, f"{n}-{time.time_ns()}.blend")
    O.wm.save_as_mainfile(filepath=path)
    look()
    return path


def after(name, n, path, act):
    """Does `act`, goes on working, plays the slider, and looks for all steps in the crash record and in the saved file."""
    was, at, began = steps(), places(), time.perf_counter()
    act()
    did = time.perf_counter() - began
    O.ed.undo_push(message=name); L.tick_like(name); look()
    took, new = time.perf_counter() - began - did, steps() - was
    print(f"RESULT {name} {n}: Blender {did:.2f} s, Hindsight {took:.2f} s, new steps {len(new)}, places +{places() - at}", flush=True)
    assert new and places() in (at + 1, at + 2), (name, n, len(new), at, places())
    count = len(bpy.context.scene.objects)
    for i in range(3):
        D.objects["Mine"].location.x = i + 1
        was = steps(); O.ed.undo_push(message="Move"); L.tick_like("Move"); look()
        assert len(steps() - was) == 1, (name, n, "change", i, "made no step")
    all_steps, last = steps(), places()
    for g in (at, last):
        runtime.global_goto(bpy.context, g, True); look()
        assert steps() == all_steps, (name, n, g, len(steps() ^ all_steps))
    assert len(bpy.context.scene.objects) == count and D.objects["Mine"].location.x == 3
    copy = path + ".crash.blend"
    shutil.copyfile(path, copy)
    persistence.drain_journal_writer()
    shutil.copyfile(persistence.journal_path(path, False), persistence.journal_path(copy, False))
    O.wm.save_mainfile()
    assert not persist.NOT_ENCODED, (name, n, persist.NOT_ENCODED)
    for f, what in ((path, "saved file"), (copy, "crash record")):
        opened(f)
        gone = all_steps - steps()
        assert not gone, (name, n, what, "lost", len(gone), "of", len(all_steps), runtime.load_notes)
        for g in (at, last):
            runtime.global_goto(bpy.context, g, True); look()
        assert steps() >= all_steps and len(bpy.context.scene.objects) == count and D.objects["Mine"].location.x == 3, (name, n, what)


def test_duplicated_and_deleted():
    for n in SIZES:
        after("Duplicate", n, scene(n), lambda: O.object.duplicate())
        after("Delete", n, scene(n), lambda: O.object.delete())


def test_joined():
    path = scene(400, own=True)
    ob = D.objects["o00000"]
    ob.data.vertices[0].co.z = 1; ob.data.update()
    assert H.commit(ob) is not None         # a join is a step of its own kind when a member has a history
    look()
    O.wm.save_mainfile()
    after("Join", 400, path, lambda: joinsep.join_with_history(bpy.context))
    assert any(e.meta["kind"] == "JOIN" for h in runtime.reg().histories.values() for e in h.entries)


def test_a_step_that_cannot_be_encoded_takes_no_other_with_it():
    path, real = scene(3), core_step.step_to_bytes

    def broken(st, *a, **k):
        if st.label == "Bad" and (st.records or st.deltas):
            raise ValueError("can't be encoded")
        return real(st, *a, **k)
    with mock.patch.object(core_step, "step_to_bytes", broken), mock.patch.object(store, "step_to_bytes", broken):
        for i, name in enumerate(("One", "Bad", "Two", "Three")):
            D.objects["Mine"].location.x = i + 1
            O.ed.undo_push(message=name); L.tick_like(name); look()
        was, copy = steps(), path + ".crash.blend"
        assert runtime.UNWRITTEN["why"]          # the next tick says it
        shutil.copyfile(path, copy)
        persistence.drain_journal_writer()
        shutil.copyfile(persistence.journal_path(path, False), persistence.journal_path(copy, False))
        O.wm.save_mainfile()
        assert steps() == was and any("Bad" in x[1] and x[0] == "ERROR" for x in runtime.load_notes), runtime.load_notes
        for _ in "12":
            O.wm.save_mainfile()
    for f, what in ((path, "saved file"), (copy, "crash record")):
        opened(f)
        assert {x[:2] for x in steps()} == {x[:2] for x in was}, (what, was, steps(), runtime.load_notes)
        D.objects["Mine"].location.x = 9
        O.ed.undo_push(message="Move"); L.tick_like("Move"); look()
        # after a crash the scene is the last save's: no jump crosses the step, and the wall says so
        new = [x[1] for x in sorted(steps())][len(was):]
        assert new == ["Move"] or f == copy and new == [runtime.OUTSIDE_WALL_LABEL, "Move"], (what, new)


def change(name, x):
    D.objects["Mine"].location.x = x
    was = steps(); O.ed.undo_push(message=name); L.tick_like(name); look()
    assert len(steps() - was) == 1, (name, x, len(steps() - was))


def walls():
    return [e.meta["label"] for h in runtime.reg().histories.values() for e in h.entries if core_step.is_wall(bytes(e._bc[0] or b""))]


def test_a_step_that_fails_once_is_whole_the_next_time():
    fails_once()


def test_a_step_that_fails_once_and_waits_for_its_bytes_is_whole_too():
    with mock.patch.object(persistence, "BIG_RECORD", [0]):     # the helper thread; up to 5.0 the engine's jobs
        fails_once()


def test_a_step_that_never_can_be_encoded_is_tried_at_growing_distances():
    scene(3)
    real, tries = core_step.step_to_bytes, []

    def broken(st, *a, **k):
        if st.label == "Bad" and (st.records or st.deltas):
            tries.append(1)
            raise ValueError("never")
        return real(st, *a, **k)
    with mock.patch.object(core_step, "step_to_bytes", broken), mock.patch.object(store.Packer, "submit", lambda *a: None):
        change("Bad", 1)
        first = len(tries)
        for i in range(20):
            change("Move", i + 2)
        persistence.drain_journal_writer()
        assert len(tries) - first == 5, (first, len(tries))         # 1, 2, 4, 8 and 16 steps after it
        O.wm.save_mainfile()
        assert not persistence._J["walls"] and [n for n, _why in persist.NOT_ENCODED] == ["Bad"]


def fails_once():
    path, real, bad = scene(3), core_step.step_to_bytes, [False]

    def broken(st, *a, **k):
        if bad[0] and st.label == "Bad" and (st.records or st.deltas):
            raise ValueError("not now")
        return real(st, *a, **k)
    with mock.patch.object(core_step, "step_to_bytes", broken), mock.patch.object(store.Packer, "submit", lambda *a: None):
        change("One", 1)
        bad[0] = True
        change("Bad", 2); persistence.drain_journal_writer()
        change("Two", 3); persistence.drain_journal_writer()        # tried again, still not
        bad[0] = False
        change("Three", 4)
        was, copy = steps(), path + ".once.blend"
        shutil.copyfile(path, copy)
        persistence.drain_journal_writer()
        shutil.copyfile(persistence.journal_path(path, False), persistence.journal_path(copy, False))
        bad[0] = True
        for _ in "12":                  # said by every save that leaves one out, listed once
            runtime.load_notes.clear() if _ == "1" else None
            O.wm.save_mainfile()
            assert [n for n, _why in persist.NOT_ENCODED] == ["Bad"], persist.NOT_ENCODED
            assert sum("Bad" in x[1] for x in runtime.load_notes) == 1, runtime.load_notes
        bad[0] = False
        O.wm.save_mainfile()
        assert not persist.NOT_ENCODED and not any("Bad" in x[1] for x in runtime.load_notes), runtime.load_notes
    for f, what in ((path, "saved file"), (copy, "crash record")):
        opened(f)
        assert steps() == was and not walls(), (what, walls(), steps() ^ was, runtime.load_notes)
        last = places()
        for i in range(5):
            change("Move", 10 + i)
        runtime.global_goto(bpy.context, last - 2, True); look()
        assert D.objects["Mine"].location.x == 2, (what, D.objects["Mine"].location.x)
        runtime.global_goto(bpy.context, places(), True); look()
        assert D.objects["Mine"].location.x == 14 and len(steps()) == len(was) + 5, what


def test_a_name_with_half_a_character_or_too_long_is_saved():
    path = scene(3)
    change("One", 1)
    for i, name in enumerate(("Half \udc80", "L" * 70000, "\u00e9" * 40000)):
        change("Named", i + 2)
        e = max((e for h in runtime.reg().histories.values() for e in h.entries), key=lambda e: e.seq)
        e.step = core_step.replace(e.load(), label=name)
        e.blob = None
    was = {e.seq for h in runtime.reg().histories.values() for e in h.entries}
    O.wm.save_mainfile()
    assert not persist.NOT_ENCODED, [why for _n, why in persist.NOT_ENCODED]
    opened(path)
    assert {x[0] for x in steps()} == was and not walls(), runtime.load_notes
    change("Move", 9)


def test_a_wall_has_no_records():
    """paths.clean_old and a save ask every packed step for them: no false "keeps the paths in it"."""
    st = core_step.Step(seq=1, label="Bad", mode="OBJECT", target="t", time=0.0, kind="TOPO")
    assert core_step.packed_records(core_step.bare(st, "auto")) == b""


def test_a_length_is_checked_before_it_is_used():
    st = core_step.Step(seq=1, label="x", mode="OBJECT", target="t", time=0.0, kind="TOPO", extra={"a": "b" * 70000})
    real = core_step._long_parts
    assert core_step.step_from_bytes(core_step.step_to_bytes(st)).extra == st.extra

    def other(more):
        def made(*a):
            b = real(*a)
            n = int.from_bytes(b[:4], "little")
            doc = core_step.json.loads(b[4:4 + n]); doc["sizes"] += more; doc = core_step._dumps(doc)
            return len(doc).to_bytes(4, "little") + doc + b[4 + n:]
        return made
    for more in ([9, -9], [1], [2 ** 40], ["9"], [True]):
        with mock.patch.object(core_step, "_long_parts", other(more)):
            try:
                core_step.step_from_bytes(core_step.step_to_bytes(st))
            except core_step.CorruptStep as e:
                assert "(sizes)" in str(e), (more, e)
            else:
                raise AssertionError(f"{more}: read")


def test_the_reason_is_in_the_log_and_the_check_of_the_tests_is_not_hidden():
    scene(3)
    with mock.patch.object(store.Packer, "submit", lambda *a: None):
        change("Seen", 1)
    e = max((e for h in runtime.reg().histories.values() for e in h.entries), key=lambda e: e.seq)
    e.step, e.blob, real = e.load(), None, core_step.step_to_bytes

    def broken(kind):
        def fn(st, *a, **k):
            if st.records or st.deltas:
                raise kind("no")
            return real(st, *a, **k)
        return mock.patch.object(core_step, "step_to_bytes", fn)
    with broken(ValueError), mock.patch.object(log, "error_once") as told:
        assert core_step.is_wall(runtime.step_payload(e)())
        O.wm.save_mainfile()
        said = [c.args[1] for c in told.call_args_list if "could not be encoded" in c.args[1]]
        assert len(said) >= 2 and all("ValueError" in x for x in said) and sum("Seen" in x for x in said) >= 2, said
    with broken(AssertionError):
        for act in (lambda: runtime.step_payload(e)(), lambda: persist.registry_to_format5(runtime.reg())):
            try:
                act()
            except AssertionError as x:
                assert str(x) == "no", x
            else:
                raise RuntimeError("the check of the tests was hidden")


def test_a_late_step_never_stands_in_for_one_after_the_save():
    path, real, bad = scene(3), core_step.step_to_bytes, [True]
    replace = os.replace

    def broken(st, *a, **k):
        if bad[0] and st.label.startswith("Bad") and (st.records or st.deltas):
            raise ValueError("not now")
        return real(st, *a, **k)

    def held(a, b):
        if str(a).endswith(".hsj"):
            raise PermissionError("another program holds it")
        return replace(a, b)
    with mock.patch.object(core_step, "step_to_bytes", broken), mock.patch.object(store.Packer, "submit", lambda *a: None):
        change("Bad old", 1)
        bad[0] = False
        change("Two", 2); persistence.drain_journal_writer()
        j = persistence._J["journal"]
        j._hurt = 1                     # a damaged record that can't be renamed: the save goes behind the old steps
        with mock.patch.object(os, "replace", held):
            O.wm.save_mainfile()
        j._hurt, bad[0] = 0, True
        change("Bad new", 3); change("Three", 4)
        persistence.drain_journal_writer()
        was, copy = steps(), path + ".late.blend"
        shutil.copyfile(path, copy)
        shutil.copyfile(persistence.journal_path(path, False), persistence.journal_path(copy, False))
        assert [h["no"] for t, h, _p in persistence._look(j.path) if t == "STEP"] == [1, 2, 1, 2]
    opened(copy)
    assert {x[:2] for x in steps()} == {x[:2] for x in was} and walls() == ["Bad new"], (walls(), steps() ^ was)
    D.objects["Mine"].location.x = 9
    O.ed.undo_push(message="Move"); L.tick_like("Move"); look()
    for i in range(4):
        change("Move", 10 + i)


def test_the_step_in_its_place_can_always_be_written():
    for field, value in (("mode", "\ud800"), ("target", "\ud800"), ("target", "x" * 70000), ("label", None)):
        path, real, its = scene(3), core_step.step_to_bytes, []

        def broken(st, *a, **k):
            if st.label == "Bad" and (st.records or st.deltas) or any(st is s for s in its):
                its.append(st); setattr(st, field, value)
                raise ValueError("never")
            return real(st, *a, **k)
        with mock.patch.object(core_step, "step_to_bytes", broken), mock.patch.object(store.Packer, "submit", lambda *a: None):
            for i, name in enumerate(("One", "Bad", "Two")):
                change(name, i + 1)
            persistence.drain_journal_writer()
            O.wm.save_mainfile()
            was = {x[0] for x in steps()}
            assert len(persist.NOT_ENCODED) == 1, (field, persist.NOT_ENCODED)
        opened(path)
        assert {x[0] for x in steps()} == was and len(walls()) == 1, (field, was, steps(), walls())
        for i in range(5):
            change("Move", 10 + i)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and name[5:] in os.environ.get("HEADER1_T", name[5:]).split(","):
            H.run(fn)
    H.finish()
