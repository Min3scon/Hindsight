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


def four_and_back(ob):
    """Four strokes with Record everything, off again, the slider at 2. Returns the history and the four looks"""
    datarec.set_tracked(ob, True)
    looks = []
    for i in range(4):
        stroke(ob, i)
        looks.append(look(ob))
    datarec.set_tracked(ob, False)
    tick("Off")
    runtime.goto(C, 2)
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
        if how == "object":
            b.objects = ["Lender"]
        else:
            b.meshes = ["Lent"]
    me = bpy.data.objects["Lender"].data if how == "object" else bpy.data.meshes["Lent"]
    return me.override_create() if how == "override" else me


def lent_row(how, everywhere, slide):
    H.fresh()
    C.scene.hindsight.use_global = everywhere
    ob, other = ball(), ball("B")
    stroke(other, 1)
    stroke(other, 2)
    h, _looks = four_and_back(ob) if not slide else (None, None)
    if slide:
        h, _looks = four_and_back(ob)
    runtime.turn_off(C, other)
    stroke(other, 3)
    C.view_layer.objects.active = ob
    at = h.cursor
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        ob.data = linked(how, folder)
        tick("Mesh")
        was = look(ob)
        with mock.patch.object(runtime, "tell") as told:
            if slide:
                runtime.goto(C, at - 1)
                assert "another mesh" in str(told.call_args), "refused without its sentence"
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


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
