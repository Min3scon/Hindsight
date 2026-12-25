"""#500: a mesh from another file is never recorded or written, and stops no save; a stroke is recorded whatever fails on
the way past the steps ahead of it."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
from unittest import mock

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, runtime
from hindsight.core.history import History

C = bpy.context


def look(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a.tobytes()


def tick(what):
    bpy.ops.ed.undo_push(message=what)
    C.view_layer.update()
    runtime._tick_once()
    runtime._tick_once()


def stroke(ob, seed):
    C.view_layer.objects.active = ob
    H.enter(ob, "SCULPT")
    tick("Mode")
    H.fake_stroke(ob, seed, n=30)
    tick("Stroke")
    H.enter(ob, "OBJECT")
    tick("Mode")


def ball(name="A"):
    ob = H.make_mesh(60, name)
    C.view_layer.objects.active = ob
    tick("Add")
    return ob


def four_and_back(ob, two=2):
    """Four strokes with Record everything, off again, ob at 2 of 4, which is the slider's place two. Returns the history
    and the four looks"""
    datarec.set_tracked(ob, True)
    looks = []
    for i in range(4):
        stroke(ob, i)
        looks.append(look(ob))
    datarec.set_tracked(ob, False)
    tick("Off")
    runtime.goto(C, two)
    return runtime.history_of(ob), looks


def linked(how, folder):
    lib = os.path.join(folder, "lib.blend")
    me = bpy.data.objects["A"].data.copy()      # with the id of A's own mesh in it
    me.name = "Lent"
    if how == "new":
        for k in list(me.keys()):
            del me[k]
    ob = bpy.data.objects.new("Lender", me)
    bpy.data.libraries.write(lib, {ob}, fake_user=True)
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)
    with bpy.data.libraries.load(lib, link=True) as (_a, b):
        if how in ("object", "override"):
            b.objects = ["Lender"]
        else:
            b.meshes = ["Lent"]
    if how == "override":                       # Blender makes none of a mesh before its object, in the scene, has one
        C.scene.collection.objects.link(bpy.data.objects["Lender"])
        return bpy.data.objects["Lender"].override_create().data.override_create()
    return bpy.data.objects["Lender"].data if how == "object" else bpy.data.meshes["Lent"]


def lent_row(how, everywhere, slide):
    H.fresh()
    C.scene.hindsight.use_global = everywhere
    ob, other = ball(), ball("B")
    stroke(other, 1)
    stroke(other, 2)
    h, _looks = four_and_back(ob, 4 if everywhere else 2)       # with Global the two of B are before them
    runtime.turn_off(C, other)
    stroke(other, 3)
    C.view_layer.objects.active = ob
    at = h.cursor
    assert at == 2, at
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        ob.data = linked(how, folder)
        assert ob.data.library or ob.data.override_library, "the row isn't what it says"
        tick("Mesh")
        was = look(ob)
        for to in (1, 99) if slide else ():
            with mock.patch.object(runtime, "tell") as told:
                runtime.goto(C, 3 if to == 1 and everywhere else to)
            assert "another mesh" in str(told.call_args), f"to {to}: refused without its sentence"
        assert (h.cursor, len(h.entries), look(ob)) == (at, 4, was), f"slider: {h.cursor} of {len(h.entries)}"
        path = os.path.join(folder, "saved.blend")
        with mock.patch.object(runtime.log, "error_once") as errors:
            bpy.ops.wm.save_as_mainfile(filepath=path)
        assert not errors.called, str(errors.call_args)[:200]
        bpy.ops.wm.open_mainfile(filepath=path)
        a, b = (runtime.history_of(bpy.data.objects[n]) for n in "AB")
        assert (a.cursor, len(a.entries)) == (at, 4), f"opened: {a.cursor} of {len(a.entries)}"
        assert [e.meta["label"] for e in b.entries][2:] == ["Changes While Off"], [e.meta["label"] for e in b.entries]
        H.fresh()


def test_a_mesh_from_another_file_is_left_alone():
    bad, n = [], 0
    for how in ("mesh", "new", "override", "object"):
        for everywhere in (False, True):
            for slide in (True, False):
                n += 1
                try:
                    lent_row(how, everywhere, slide)
                except Exception as e:
                    bad.append(f"{how} global={everywhere} slide={slide}: {type(e).__name__} {e}"[:200])
    print(f"RESULT linked mesh {n - len(bad)} of {n}", *bad, sep="\nRESULT ")
    assert not bad, f"{len(bad)} of {n} wrong"


def damaged(e, step):
    raw = bytearray(runtime.step_to_bytes(step, runtime.JOURNAL_CODEC, 0))
    raw[len(raw) * 3 // 4] ^= 0x55              # one byte of its body
    return runtime.Entry(blob=bytes(raw), meta=e.meta)


def failed_row(how):
    H.fresh()
    ob = ball()
    h, looks = four_and_back(ob)
    old = [e.seq for e in h.entries]
    if how == "damaged":
        h.entries[3] = damaged(h.entries[3], h.step(3))
    ob.data = ob.data.copy()
    if how == "in mode":
        H.enter(ob, "SCULPT")
    tick("Mesh")
    real, made = History.goto, []

    def short(self, pos, *a, **k):
        if pos > 2:
            raise MemoryError("planted")
        return real(self, pos, *a, **k)
    with mock.patch.object(runtime, "tell") as told:
        for i in range(3):
            with mock.patch.object(History, "goto", short if how == "always" or how != "damaged" and not i else real):
                stroke(ob, 7 + i)
            made.append(look(ob))
        assert told.call_count == 1, f"said {told.call_count} times"
    assert [e.seq for e in h.entries[:4]] == old, "a later step is gone"
    n = len(h.entries)
    seen = {}
    for p in range(n, n - 3, -1):
        runtime.goto(C, p)
        seen[h.cursor] = look(ob)
    assert [seen.get(p) for p in (n - 2, n - 1, n)] == made, f"places {sorted(seen)} of {n} aren't the strokes"


def test_a_stroke_is_a_step_whatever_fails_before_it():
    bad, rows = [], ("once", "always", "in mode", "damaged")
    for how in rows:
        try:
            failed_row(how)
        except Exception as e:
            bad.append(f"{how}: {type(e).__name__} {e}"[:200])
    print(f"RESULT stroke after a failure {len(rows) - len(bad)} of {len(rows)}", *bad, sep="\nRESULT ")
    assert not bad, f"{len(bad)} of {len(rows)} wrong"


def test_the_steps_ahead_stay_after_a_refused_move():
    for everywhere in (False, True):
        for refused in (False, True):
            H.fresh()
            C.scene.hindsight.use_global = everywhere
            other, ob = ball("B"), ball()
            stroke(other, 5)
            h, _looks = four_and_back(ob, 3 if everywhere else 2)
            old = [e.seq for e in h.entries]
            H.enter(ob, "OBJECT")               # the slider with Global left it in Sculpt Mode
            ob.data = other.data
            tick("Mesh")
            found = look(ob)
            with mock.patch.object(runtime, "tell") as told:
                if refused:
                    runtime.goto(C, 99)
                    assert "another mesh" in str(told.call_args), "not refused"
            assert h.cursor == 2, h.cursor
            stroke(ob, 9)
            made, n = look(ob), len(h.entries)
            assert [e.seq for e in h.entries[:4]] == old, f"global={everywhere} refused={refused}: a later step is gone"
            C.scene.hindsight.use_global = False
            seen = []
            for p in (n, n - 1):
                runtime.goto(C, p)
                seen.append(look(ob))
            assert seen == [made, found], f"global={everywhere} refused={refused}: {n} steps"


def test_a_save_goes_on_after_a_history_that_fails():
    H.fresh()
    obs = [ball(n) for n in "ABC"]
    for ob in obs:
        stroke(ob, 1)
        runtime.turn_off(C, ob)
        stroke(ob, 2)
    first, real = runtime.history_of(obs[0]), runtime.commit_paused

    def fails(h, *a, **k):
        if h is first:
            raise ValueError("planted")
        return real(h, *a, **k)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
            mock.patch.object(runtime, "commit_paused", fails), mock.patch.object(runtime.log, "error_once") as errors:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "saved.blend"))
        assert [len(runtime.history_of(ob).entries) for ob in obs] == [1, 2, 2]
        assert errors.call_count == 1 and "'A'" in str(errors.call_args), str(errors.call_args_list)[:300]
        H.fresh()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
