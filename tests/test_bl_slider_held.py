"""#500 with #643: the slider on a history that has a step ahead no build can read, where Blender's own undo or a value it
refuses meets the move: no step made or cut, the refused move is said, and the next change goes after all the steps. So does
a stroke on another mesh, where the slider refuses the steps ahead."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
from unittest import mock

import bpy

import tests.harness as H
from hindsight.bl import adapters, datarec, prefs, runtime
from tests import t1_gate_lib as L
from tests.f5_unknown import as_encoding
from tests.test_bl_linked_mesh import C, ball, damaged, linked, look, stroke, tick


def move(ob):
    ob.location.x += 1
    bpy.ops.ed.undo_push(message="Move")
    L.tick_like("Move")


def unknown(e, step):
    return runtime.Entry(blob=as_encoding(runtime.step_to_bytes(step, runtime.JOURNAL_CODEC, 0)), meta=e.meta)


def held_history(kind):
    """Stroke, move, stroke, move, stroke, move; the fifth can't be read; the slider at 4, before it."""
    H.fresh()
    ob = ball()
    datarec.set_tracked(ob, True)
    tick("On")
    for i in range(3):
        stroke(ob, i)
        move(ob)
    h = runtime.history_of(ob)
    assert len(h.entries) == 6, [e.meta.get("label") for e in h.entries]
    seen = {}
    for pos in range(4, -1, -1):
        to(pos)
        seen[pos] = state()
    h.entries[4] = {"damaged": damaged, "unknown": unknown}[kind](h.entries[4], h.step(4))
    h.unknown += kind == "unknown"
    to(4)
    if kind == "damaged":
        to(6)                                   # only found when it is played
    assert h.held() and h.cursor == 4, (h.held(), h.cursor)
    return h, seen


def state():
    ob = bpy.data.objects["A"]
    return look(ob), tuple(ob.location)


def to(pos):
    """One slider move and Blender's timer after it; the sentence that was said."""
    runtime._TOLD[:] = "", 0.0, False
    runtime.goto(C, pos)
    tick("Slider")
    return runtime._TOLD[0]


def slide(h, seen, seqs, why):
    for pos in (3, 1, 2, 0, 4, 2, 6, 3, 4):
        said = to(pos)
        want = min(pos, 4)
        assert [e.seq for e in h.entries] == seqs, (why, pos, "a step was made or cut", len(h.entries))
        assert h.cursor == want and state() == seen[want], (why, pos, h.cursor)
        assert pos <= 4 or said, (why, "refused without a sentence")


def change_after(kind, act):
    h, seen = held_history(kind)
    seqs, why = [e.seq for e in h.entries], f"{kind}, {act.__name__}"
    slide(h, seen, seqs, why)
    runtime._TOLD[:] = "", 0.0, False
    act(bpy.data.objects["A"], *([9] if act is stroke else []))
    now, end = [e.seq for e in h.entries], state()
    assert now[:6] == seqs and len(now) == 8 and h.cursor == 8, (why, "the change", len(now), h.cursor)
    assert "recorded after them" in runtime._TOLD[0], (why, runtime._TOLD[0])
    for _ in range(4 if act is stroke else 2):  # the mode changes of a stroke are undo steps too
        bpy.ops.ed.undo()
        runtime._tick_once()
        if state() == seen[4]:
            break
    h = runtime.history_of(bpy.data.objects["A"])
    assert state() == seen[4], (why, "Ctrl+Z doesn't take the change back")
    assert [e.seq for e in h.entries] == now, (why, "Ctrl+Z made or cut a step", len(h.entries))
    to(8)
    assert [e.seq for e in h.entries] == now and h.cursor == 8 and state() == end, (why, "forward again", h.cursor)


def not_kept(kind, how):
    """Blender can't have what the slider asks for: a value it refuses, or another file's mesh on the object."""
    h, seen = held_history(kind)
    seqs, why, ob = [e.seq for e in h.entries], f"{kind}, {how}", bpy.data.objects["A"]
    if how == "value":
        cls = type(adapters.ADAPTERS["rna"])
        real = cls.write

        def write(self, idb, vals, *r, **k):
            real(self, idb, {p: v for p, v in vals.items() if p != "location"}, *r, **k)
            if "location" in vals:
                adapters.REFUSED.append("location")
        said = []
        with mock.patch.object(cls, "write", write), mock.patch.object(runtime.log, "warn", said.append):
            for pos in (3, 1, 0, 4, 2):
                to(pos)
                assert [e.seq for e in h.entries] == seqs, (why, pos, "a step was made or cut", len(h.entries))
        assert any("Could not show" in s for s in said), (why, "nothing said", said)
        assert h.cursor == 2 and look(ob) == seen[2][0], (why, h.cursor)
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        ob.data = linked("mesh", folder)
        bpy.ops.ed.undo_push(message="Mesh")
        L.tick_like("Mesh")                     # the person's change: recorded after all the steps, before the slider moves
        now = [e.seq for e in h.entries]
        assert now[:6] == seqs and "recorded after them" in runtime._TOLD[0], (why, "the pick", len(now), runtime._TOLD[0])
        seqs, was = now, state()
        for pos in (3, 0, 4, 6, 8):
            said = to(pos)
            assert [e.seq for e in h.entries] == seqs and state() == was, (why, pos, len(h.entries))
            assert said or pos == h.cursor, (why, pos, "refused without a sentence")
        H.fresh()


def picked(everywhere, asked):
    """Four strokes, the slider at 2, another mesh in the object's mesh menu (a copy that was changed), a stroke."""
    H.fresh()
    prefs.FORCE["record_scope"] = "SCULPT"      # Record everything off: the pick itself is no step
    try:
        ob = ball()
        runtime.set_global(C, everywhere)
        for i in range(4):
            stroke(ob, i)
        h = runtime.history_of(ob)
        seqs = [e.seq for e in h.entries]
        assert len(seqs) == 4, len(seqs)
        to(2)
        mesh = ob.data.copy()
        mesh.vertices[0].co.z += 2
        ob.data.use_fake_user = mesh.use_fake_user = True
        ob.data = mesh
        tick("Mesh")
        if asked:
            to(4)
        runtime._TOLD[:] = "", 0.0, False
        stroke(ob, 9)
        now, shape = [e.seq for e in h.entries], look(ob)
        assert now[:4] == seqs, ("steps cut", len(set(seqs) - set(now)))
        assert len(now) > 4 and h.cursor == len(now), ("the stroke is no step", len(now), h.cursor)
        assert asked or "recorded after" in runtime._TOLD[0], ("not said", runtime._TOLD[0])     # asked: the slider has said it
        assert to(3) and look(ob) == shape and [e.seq for e in h.entries] == now, "the slider wrote into the other mesh"
    finally:
        del prefs.FORCE["record_scope"]
        runtime.set_global(C, False)
        H.fresh()


def every(rows):
    bad = []
    datarec.PUSH_IN_BACKGROUND[0] = True        # the slider's own undo entries, as with a window
    for f, *row in rows:
        try:
            f(*row)
        except Exception as e:
            bad.append(f"{f.__name__} {[getattr(r, '__name__', r) for r in row]}: {type(e).__name__} {e}"[:260])
    datarec.PUSH_IN_BACKGROUND[0] = False
    print(f"RESULT held {len(rows) - len(bad)} of {len(rows)}", *bad, sep="\nRESULT ")
    assert not bad, f"{len(bad)} of {len(rows)} wrong"


def test_a_change_after_the_slider_on_a_history_that_cannot_be_read_to_its_end():
    every([(change_after, k, act) for k in ("unknown", "damaged") for act in (move, stroke)])


def test_what_blender_cannot_keep_is_no_step_there():
    every([(not_kept, k, how) for k in ("unknown", "damaged") for how in ("value", "mesh")])


def test_a_stroke_on_another_mesh_cuts_no_step_the_slider_refuses():
    every([(picked, everywhere, asked) for everywhere in (False, True) for asked in (False, True)])


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            H.run(test)
    H.finish()
