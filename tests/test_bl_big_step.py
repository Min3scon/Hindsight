"""One act on thousands of objects is a step like any other: it is saved, in the crash record, and crossed by the slider,
and so is what is done after it. HEADER1_N=3300: past the limit with copies too, some minutes; the join is past it always."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil, tempfile, time
from unittest import mock

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from hindsight.bl import joinsep, persistence, runtime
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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and name[5:] in os.environ.get("HEADER1_T", name[5:]).split(","):
            H.run(fn)
    H.finish()
