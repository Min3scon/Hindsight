"""Crash recovery (Interrupted session) leaves every history in step with the meshes in the file.

The file on disk holds each mesh as it was at the last save. After recovery the history must have
that state at its cursor, and every position must give the shape the session had there. The session
is "interrupted" by opening the file again without saving, with its journal left as it was.
"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import errno
import glob
import shutil
import tempfile
from types import SimpleNamespace
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import cleanup, datarec, runtime, persistence, joinsep
from hindsight.bl import prefs
from hindsight.core import globaltl, journal, persist, step
from hindsight.core.types import SETTINGS, JOIN

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hindsight_recovery_")
NAME = "Sculpty"


def setup():
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    runtime.missing_message[0] = None


def stroke(ob, seed, after):
    """One recorded stroke; after[step number] is the mesh right after it."""
    h = runtime.history_of(ob)
    had, at, was = (seqs(ob), h.cursor, H.snapshot(ob)) if h is not None else ([], 0, None)
    H.fake_stroke(ob, seed, n=80)
    assert H.commit(ob) is not None, f"no step for seed {seed}"
    if at < len(had) and len(seqs(ob)) > len(had) + 1:      # with a join on the way there is no Back (the tests here say how many steps)
        went_after(ob, had, at, was, after)
    h = runtime.history_of(ob)
    after[h.entries[h.cursor - 1].seq] = H.snapshot(ob)


def went_after(ob, had, at, was, after):
    """One change was made while the steps `had` stood with the slider at `at` and the shape `was`: all of them are still there, in
    order, then "Back to step N" for that place and with that shape, then the change (Choice 19). -> the two new steps"""
    h = runtime.history_of(ob)
    new, n = h.entries[len(had):], len(had)
    backs = [globaltl.back_number(e) for e in new]
    assert seqs(ob)[:n] == had and (len(new), h.cursor) == (2, n + 2), (had, at, seqs(ob), h.cursor)
    assert backs[0] is not None and backs[1] is None and globaltl.cursor_at(h, backs[0], n) == at, (had, at, seqs(ob), backs)
    after[new[0].seq], after[new[1].seq] = was, H.snapshot(ob)
    return [e.seq for e in new]


def start(tag, n, name=NAME):
    ob = H.make_mesh(1500, name=name)
    H.enter(ob, "SCULPT")
    after = {}
    for s in range(n):
        stroke(ob, 10 + s, after)
    return ob, after, os.path.join(TMP, f"{tag}.blend")


def save(ob, path):
    H.enter(ob, "OBJECT")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    H.enter(ob, "SCULPT")
    return H.snapshot(ob)


def interrupt(path, name=NAME):
    """The session ends without saving; the file is opened again."""
    if C.view_layer.objects.active is not None and C.view_layer.objects.active.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.open_mainfile(filepath=path)
    return bpy.data.objects[name]


def crash(path, name=NAME):
    """The same without the mark of a session that ended by itself: it was killed (#670)."""
    with mock.patch.object(persistence, "_left", lambda: None):
        return interrupt(path, name)


def seqs(ob):
    return [e.seq for e in runtime.history_of(ob).entries]


def check(ob, after, file_state):
    """The mesh is the file's, and every position of the recovered history is the session's shape."""
    h = runtime.history_of(ob)
    H.enter(ob, "SCULPT")
    H.assert_same(H.snapshot(ob), file_state, "mesh after recovery")
    cursor = h.cursor
    first = h.reach()[0]            # 0, or just after a change made without Hindsight (#309)
    for i in list(range(first, len(h.entries) + 1)) + [first, len(h.entries), cursor]:
        runtime.goto(C, i)
        assert h.cursor == i, (h.cursor, i)
        if i > first:
            H.assert_same(H.snapshot(ob), after[h.entries[i - 1].seq], f"position {i}")
    H.assert_same(H.snapshot(ob), file_state, "back at the saved position")
    for i, e in enumerate(h.entries):           # and "Back to step N" still names the place it looks like
        if (n := globaltl.back_number(e)) is not None and (at := globaltl.cursor_at(h, n, i)) > first:
            H.assert_same(after[e.seq], after[h.entries[at - 1].seq], f"step {e.seq} says back to position {at}")


def notes():
    return [t for _sev, t in runtime.load_notes]


# Decision 3 (#283): the step cap and the memory limit drop nothing, so recovery gives back every step
# Decision 3 (#283): the step cap and the memory limit drop nothing, so recovery gives back every step
# (these replace the two tests that asserted the cap dropped steps; Delete earlier steps still does, see below)
def test_recovery_keeps_every_step_after_the_save():
    setup()
    ob, after, path = start("keep_all", 5)
    file_state = save(ob, path)
    for s in range(6):
        stroke(ob, 50 + s, after)
    live = seqs(ob)
    assert len(live) == 11
    ob = interrupt(path)
    h = runtime.history_of(ob)
    assert seqs(ob) == live and h.cursor == 5, (seqs(ob), h.cursor)
    check(ob, after, file_state)
    assert not notes(), notes()


def test_recovery_keeps_every_step_after_saving_scrubbed_back():
    setup()
    ob, after, path = start("keep_all_back", 5)
    all5 = seqs(ob)
    runtime.goto(C, 2)
    file_state = save(ob, path)
    runtime.goto(C, 5)
    stroke(ob, 50, after)
    live = seqs(ob)
    assert live == all5 + [live[-1]], live
    ob = interrupt(path)
    h = runtime.history_of(ob)
    assert seqs(ob) == live and h.cursor == 2, (seqs(ob), h.cursor)
    check(ob, after, file_state)


def test_delete_earlier_steps_past_the_saved_step():
    setup()
    ob, after, path = start("delete_past", 4)
    all4 = seqs(ob)
    runtime.goto(C, 1)
    file_state = save(ob, path)
    runtime.goto(C, 3)
    assert runtime.delete_past(C, ob) == 3
    stroke(ob, 50, after)           # recorded at the state after step 3; step 4 stays before it
    live = seqs(ob)
    assert live[:1] == all4[3:] and len(live) == 3      # step 4, Back to after step 3, the stroke
    ob = crash(path)
    h = runtime.history_of(ob)
    # the step before the saved state goes, the two that lead to where the session went on stay
    assert seqs(ob) == all4[1:3] + live and h.cursor == 0, (seqs(ob), h.cursor)
    check(ob, after, file_state)


def test_strokes_after_a_save_that_followed_delete_earlier_steps():
    """#640: the file starts with its first step now, so the steps after that save count from there."""
    for n in (2, 4):                    # some, all
        setup()
        ob, after, path = start(f"deleted_saved{n}", 4)
        runtime.goto(C, n)
        assert runtime.delete_past(C, ob) == n
        runtime.goto(C, 4 - n)
        file_state = save(ob, path)
        stroke(ob, 50, after)
        stroke(ob, 51, after)
        live = seqs(ob)
        assert len(live) == 6 - n
        ob = interrupt(path)
        assert seqs(ob) == live, (n, seqs(ob), live)
        check(ob, after, file_state)


def test_a_session_left_on_a_full_disk_was_left():
    """#637: "left" had no room, so it stands in "last", with the number of the last record then: nothing came after it."""
    last = ("META", {"last": "000001", "end": "1"}, b"")
    for no, left in ((1, True), (2, False)):
        assert persistence._was_left([last, ("STEP", {"no": no}, b"")]) == left, no


# D78, #637: going back past the saved state and recording there replaces the steps that lead to the file's mesh. In a
# window the mesh goes back through them and the new steps take their place; in the background they wait. Every session
# here is killed: one that is closed without saving stays as saved (test_bl_crash_branch, closed_without_saving)
@mock.patch.object(persistence, "_left", lambda: None)
def test_new_branch_below_the_saved_step():
    from tests.test_bl_crash_branch import opened
    setup()
    ob, after, path = start("branch", 5)
    saved = seqs(ob)
    file_state = save(ob, path)
    runtime.goto(C, 2)
    stroke(ob, 50, after)
    stroke(ob, 51, after)
    live = seqs(ob)
    assert live[:5] == saved and len(live) == 8  # Back to step 2, then the two strokes
    ob = interrupt(path)
    h = runtime.history_of(ob)
    assert seqs(ob) == live and h.cursor == 5, (seqs(ob), h.cursor)
    check(ob, after, file_state)                 # a script that jumps makes no step
    assert seqs(ob) == live and not notes(), (seqs(ob), notes())
    stroke(ob, 60, after)                        # what it changes goes after the steps that wait
    assert seqs(ob)[:8] == live and len(seqs(ob)) == 10, (seqs(ob), live)
    live = seqs(ob)
    for _ in range(2):                           # and a second interruption brings all of them back, as often as it happens
        interrupt(path)
        opened(path)
        ob = bpy.data.objects[NAME]
        h = runtime.history_of(ob)
        assert seqs(ob) == live and h.cursor == 5 and not notes(), (seqs(ob), h.cursor, notes())
        H.enter(ob, "SCULPT")
        for i in (*range(len(live), 0, -1), len(live)):
            runtime.goto(C, i)
            H.assert_same(H.snapshot(ob), after[live[i - 1]], f"position {i}")


def test_branch_at_or_after_the_saved_step_is_recovered():
    setup()
    ob, after, path = start("branch_ok", 3)
    file_state = save(ob, path)
    stroke(ob, 50, after)
    stroke(ob, 51, after)
    runtime.goto(C, 3)              # back to the saved state itself: nothing the file needs goes
    stroke(ob, 52, after)
    live = seqs(ob)
    assert len(live) == 7, live     # 3 saved, 2 strokes, Back to step 3, the stroke
    ob = interrupt(path)
    h = runtime.history_of(ob)
    assert seqs(ob) == live and h.cursor == 3, (seqs(ob), h.cursor)
    check(ob, after, file_state)
    assert not notes(), notes()


# D79: clearing a history
def test_clear_at_the_saved_step_keeps_later_strokes():
    setup()
    ob, after, path = start("clear_same", 3)
    file_state = save(ob, path)
    runtime.reset_history(C, ob)
    stroke(ob, 50, after)
    stroke(ob, 51, after)
    live = seqs(ob)
    ob = crash(path)
    h = runtime.history_of(ob)
    assert seqs(ob) == live and h.cursor == 0, (seqs(ob), h.cursor)
    check(ob, after, file_state)
    assert not notes(), notes()


def test_clear_somewhere_else_leaves_later_strokes_out():
    setup()
    ob, after, path = start("clear_else", 3)
    file_state = save(ob, path)
    runtime.goto(C, 1)
    runtime.reset_history(C, ob)
    stroke(ob, 50, after)
    ob = crash(path)
    h = runtime.history_of(ob)
    assert h is None or (seqs(ob) == [] and h.cursor == 0), seqs(ob)
    H.assert_same(H.snapshot(ob), file_state, "mesh after recovery")
    assert any("1 unsaved step of 'Sculpty'" in t for t in notes()), notes()


def test_the_same_closed_without_saving_opens_as_saved():
    """#670: the acts of the tests around this one, without a crash: every saved step at its place; what stood after the last one stays ahead."""
    def past(ob, after):
        runtime.goto(C, 3)
        runtime.delete_past(C, ob)
        stroke(ob, 50, after)

    def clear(ob, after):
        runtime.reset_history(C, ob)
        stroke(ob, 50, after)
        stroke(ob, 51, after)

    def clear_else(ob, after):
        runtime.goto(C, 1)
        runtime.reset_history(C, ob)
        stroke(ob, 50, after)

    def twice(ob, after):
        for s in range(6):
            stroke(ob, 50 + s, after)
        runtime.goto(C, 8)
        runtime.delete_past(C, ob)

    def again(ob, after):
        twice(ob, after)
        ob = interrupt(path)
        H.enter(ob, "SCULPT")
        runtime.goto(C, 8)
        stroke(ob, 70, after)

    wrong = []
    for act, n, at, ahead in ((past, 4, 1, 2), (clear, 3, 3, 2), (clear_else, 3, 3, 0), (twice, 5, 5, 6), (again, 5, 5, 8)):
        setup()
        ob, after, path = start("closed_" + act.__name__, n)
        runtime.goto(C, at)
        file_state, own = save(ob, path), seqs(ob)
        act(ob, after)
        ob = interrupt(path)
        now, h = seqs(ob), runtime.history_of(ob)
        if now[:n] != own or len(now) != n + ahead or h.cursor != at:
            wrong.append((act.__name__, now, h.cursor))
        check(ob, after, file_state)
    assert not wrong, wrong


# D80: a second interruption after a recovery that kept steps the session had dropped
def test_second_interruption_starts_from_the_recovered_history():
    setup()
    ob, after, path = start("twice", 5)
    file_state = save(ob, path)
    for s in range(6):
        stroke(ob, 50 + s, after)
    runtime.goto(C, 8)
    runtime.delete_past(C, ob)      # drops more of the oldest steps than lay before the saved position (the step cap did)
    ob = crash(path)
    first = seqs(ob)
    assert len(first) == 6 and runtime.history_of(ob).cursor == 0
    H.enter(ob, "SCULPT")
    runtime.goto(C, 3)
    stroke(ob, 70, after)           # comes after the recovered steps
    live = seqs(ob)
    assert live[:6] == first and len(live) == 8, live
    ob = crash(path)
    h = runtime.history_of(ob)
    assert seqs(ob) == live and h.cursor == 0, (seqs(ob), h.cursor)
    check(ob, after, file_state)


# D81: a join made after the save, with strokes before and after it
def test_join_after_the_save():
    setup()
    A = H.make_mesh(1500, name="A", location=(0, 0, 0))
    B = H.make_mesh(1200, name="B", location=(3, 1, 0))
    C.view_layer.update()
    a_after, b_after = {}, {}
    H.enter(A, "SCULPT")
    stroke(A, 1, a_after)
    stroke(A, 2, a_after)
    H.enter(B, "SCULPT")
    stroke(B, 3, b_after)
    H.enter(A, "SCULPT")
    stroke(A, 4, a_after)
    path = os.path.join(TMP, "join.blend")
    H.enter(A, "OBJECT")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    a_file, b_file = H.snapshot(A), H.snapshot(B)
    H.enter(B, "SCULPT")
    stroke(B, 5, b_after)           # not saved
    b_last = H.snapshot(B)
    H.enter(B, "OBJECT")
    for o in C.selected_objects:
        o.select_set(False)
    A.select_set(True); B.select_set(True)
    C.view_layer.objects.active = A
    assert joinsep.join_with_history(C) is True
    joined = H.snapshot(A)
    H.enter(A, "SCULPT")
    H.fake_stroke(A, 6, n=80)
    assert H.commit(A) is not None
    last = H.snapshot(A)
    live = seqs(A)
    assert len(live) == 7 and runtime.history_of(A).entries[5].kind == JOIN

    A = crash(path, "A")
    B = bpy.data.objects["B"]
    h = runtime.history_of(A)
    assert seqs(A) == live, (seqs(A), live)
    assert h.cursor == 4, h.cursor               # the four steps that are in the file
    H.assert_same(H.snapshot(A), a_file, "A after recovery")
    H.assert_same(H.snapshot(B), b_file, "B after recovery")
    H.enter(A, "SCULPT")
    runtime.goto(C, 5)                           # B's stroke that wasn't saved
    H.assert_same(H.snapshot(bpy.data.objects["B"]), b_last, "B at 5")
    H.assert_same(H.snapshot(bpy.data.objects["A"]), a_file, "A at 5")
    runtime.goto(C, 6)                           # the join
    assert bpy.data.objects.get("B") is None
    H.assert_same(H.snapshot(bpy.data.objects["A"]), joined, "joined")
    runtime.goto(C, 7)
    H.assert_same(H.snapshot(bpy.data.objects["A"]), last, "stroke after the join")
    runtime.goto(C, 4)
    H.assert_same(H.snapshot(bpy.data.objects["A"]), a_file, "A back at the saved position")
    H.assert_same(H.snapshot(bpy.data.objects["B"]), b_file, "B back at the saved position")
    runtime.goto(C, 0)
    runtime.goto(C, 4)
    H.assert_same(H.snapshot(bpy.data.objects["A"]), a_file, "A after a round trip")
    H.assert_same(H.snapshot(bpy.data.objects["B"]), b_file, "B after a round trip")


def change_without_hindsight(path, seed):
    """A session without Hindsight strokes the mesh and saves; no backup copy is left (D107 aside)."""
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    H.fake_stroke(bpy.data.objects[NAME], seed, n=80)
    bpy.ops.wm.save_mainfile()
    if os.path.isfile(path + "1"):
        os.remove(path + "1")


def assert_left_out(path):
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects[NAME])
    assert h is not None and h.entries[-1].meta["label"] == runtime.OUTSIDE_WALL_LABEL and h.reach()[0] == len(h.entries)
    assert any(f"{NAME} was changed" in t and "stay in the file" in t for t in notes()), notes()


# D82: a mesh changed in a session without Hindsight: that object's history is left out when the
# file is opened. Strokes made after that must come back after an interruption.
def test_strokes_after_a_mesh_changed_without_hindsight():
    setup()
    ob, _after, path = start("outside_mesh", 3)
    save(ob, path)
    change_without_hindsight(path, 99)
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects[NAME]
    h = runtime.history_of(ob)
    assert h is not None and h.entries[-1].meta["label"] == runtime.OUTSIDE_WALL_LABEL and h.reach()[0] == len(h.entries)
    assert any(f"{NAME} was changed" in t and "stay in the file" in t for t in notes()), notes()
    H.enter(ob, "SCULPT")
    file_state = H.snapshot(ob)
    after = {}
    stroke(ob, 50, after)
    stroke(ob, 51, after)
    live = seqs(ob)
    ob = interrupt(path)
    h = runtime.history_of(ob)
    assert h is not None and seqs(ob) == live and h.cursor == 4, (h and seqs(ob), h and h.cursor)
    assert not notes(), notes()
    check(ob, after, file_state)
    # the same file changed again without Hindsight is caught again
    change_without_hindsight(path, 98)
    assert_left_out(path)


# R060: the same, with the session before the interruption run by a build before R060: the file's
# fingerprints and the RESET written when the file was opened hold blake2b values without a tag. This build
# recovers it and compares them that way: the strokes come back, and a further change without Hindsight is
# still caught.
def test_strokes_after_a_mesh_changed_without_hindsight_by_an_older_build():
    real = runtime.mesh_fingerprint

    def older_build(ob, algo="x3"):
        return real(ob, "blake2b")               # every fingerprint as builds before R060 made it
    setup()
    runtime.mesh_fingerprint = older_build
    try:
        ob, _after, path = start("outside_mesh_old", 3)
        save(ob, path)
        change_without_hindsight(path, 99)
        setup()
        bpy.ops.wm.open_mainfile(filepath=path)
        ob = bpy.data.objects[NAME]
        h = runtime.history_of(ob)
        assert h is not None and h.entries[-1].meta["label"] == runtime.OUTSIDE_WALL_LABEL and h.reach()[0] == len(h.entries)
        assert any(f"{NAME} was changed" in t and "stay in the file" in t for t in notes()), notes()
        H.enter(ob, "SCULPT")
        file_state = H.snapshot(ob)
        after = {}
        stroke(ob, 50, after)
        stroke(ob, 51, after)
        live = seqs(ob)
    finally:
        runtime.mesh_fingerprint = real
    ob = interrupt(path)
    # what was compared is the RESET's blake2b value of the mesh as the file holds it
    fp = runtime.reg().saved[runtime.obj_uid(ob)]["mesh"]
    assert fp == real(ob, "blake2b") and ":" not in fp, fp
    h = runtime.history_of(ob)
    assert h is not None and seqs(ob) == live and h.cursor == 4, (h and seqs(ob), h and h.cursor)
    assert not notes(), notes()
    check(ob, after, file_state)
    # the same file changed again without Hindsight is caught again
    change_without_hindsight(path, 98)
    assert_left_out(path)


# D107 with D82: the change is bridged from Blender's backup copy; strokes after it come back after an
# interruption, and the file's state is after the bridging step
def test_strokes_after_a_change_bridged_by_the_backup():
    setup()
    ob, after, path = start("outside_bridge", 3)
    save(ob, path)
    H.fresh(register=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    H.fake_stroke(bpy.data.objects[NAME], 99, n=80)
    bpy.ops.wm.save_mainfile()
    setup()
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects[NAME]
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 4 and h.entries[-1].load().label == runtime.OUTSIDE_LABEL
    H.enter(ob, "SCULPT")
    file_state = H.snapshot(ob)
    after[h.entries[-1].seq] = file_state
    stroke(ob, 50, after)
    live = seqs(ob)
    ob = interrupt(path)
    h = runtime.history_of(ob)
    assert h is not None and seqs(ob) == live and h.cursor == 4, (h and seqs(ob), h and h.cursor)
    check(ob, after, file_state)


# D83: values changed in a session without Hindsight become one step when the file is opened. The
# file already holds them, so after an interruption its state is the position after that step, and
# what was recorded next comes back as a step ahead.
def test_steps_after_values_changed_without_hindsight():
    import hindsight
    from tests import oracle as O
    from tests import t1_gate_lib as L
    from tests import t1_ops as T

    def state():
        return O.object_state(bpy.data.objects["A"], derived=False)

    def op(o):
        o.run()
        L.tick_like(o.label)

    def configure():
        SETTINGS.crash_recovery = "INTERRUPTED"

    L.fresh_scene()
    L.track_all()
    runtime.reg().preserve_modes = False
    configure()
    states = [state()]
    for o in (T.translate("A", (1, 0, 0)), T.resize("A", 1.5)):
        op(o)
        states.append(state())
    path = os.path.join(TMP, "outside_values.blend")
    T.select()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    hindsight.unregister()
    H._registered[0] = False
    bpy.ops.wm.open_mainfile(filepath=path)      # a session without Hindsight (format 5: Blender holds no parts)
    T.select("A")
    bpy.ops.transform.translate(value=(0, 5, 0))
    bpy.ops.wm.save_as_mainfile(filepath=path)
    hindsight.register()
    H._registered[0] = True
    configure()
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    states.append(state())
    op(T.translate("A", (0, 0, 2)))              # not saved
    states.append(state())
    h = runtime.history_of(bpy.data.objects["A"])
    live = [e.seq for e in h.entries]
    assert len(live) == 4 and h.entries[2].meta.get("label") == runtime.OUTSIDE_LABEL

    bpy.ops.wm.open_mainfile(filepath=path)      # interrupted
    prefs.FORCE["record_scope"] = "EVERYTHING"
    h = runtime.history_of(bpy.data.objects["A"])
    assert [e.seq for e in h.entries] == live and h.cursor == 3, ([e.seq for e in h.entries], h.cursor)
    assert state() == states[3], "the file's state"
    for pos in (0, 1, 2, 3, 4, 3):
        runtime._goto_history(h, pos, True)
        assert state() == states[pos], f"position {pos}"


# R064: recovery takes the journal's step bytes as they are (meta from the step's header), so opening a
# file after a crash decodes no step; the steps come back packed and play exactly as the session's did.
def test_recovery_decodes_no_step():
    from hindsight.core import step as stepmod
    setup()
    ob, after, path = start("nodecode", 3)
    file_state = save(ob, path)
    for s in range(12):
        stroke(ob, 80 + s, after)
    live = seqs(ob)
    real = stepmod.step_from_bytes
    calls = []

    def spy(b):
        calls.append(1)
        return real(b)
    stepmod.step_from_bytes = spy
    try:
        ob = interrupt(path)
    finally:
        stepmod.step_from_bytes = real
    h = runtime.history_of(ob)
    assert seqs(ob) == live and h.cursor == 3, (seqs(ob), h.cursor)
    assert not calls, f"recovery decoded {len(calls)} steps"
    recovered = h.entries[3:]
    assert all(e.is_packed() and e.blob is not None for e in recovered)
    for e in recovered:
        st = e.load()
        assert st.seq == e.seq and st.target == e.target and st.meta()["label"] == e.meta["label"], e.meta
    check(ob, after, file_state)


# R067: with Crash Recovery set to Last saved (the default) the journal of an earlier session is let go
# when the file is opened: it isn't read first (it was read through, checksums and all, and then emptied)
def test_last_saved_doesn_t_read_the_old_journal():
    from hindsight.core import journal as J
    setup()
    ob, after, path = start("lastsaved", 2)
    file_state = save(ob, path)
    for s in range(15):
        stroke(ob, 90 + s, after)
    jp = persistence.journal_path(path)
    assert os.path.getsize(jp) > 10_000
    SETTINGS.crash_recovery = "LAST_SAVED"
    real = J._scan
    scans = []

    def spy(*a, **k):
        scans.append(a[1])
        return real(*a, **k)
    J._scan = spy
    try:
        ob = interrupt(path)
    finally:
        J._scan = real
        SETTINGS.crash_recovery = "INTERRUPTED"
    assert not [n for n in scans if n > 1000], scans
    h = runtime.history_of(ob)
    assert seqs(ob) == seqs(ob)[:2] and h.cursor == 2 and len(h.entries) == 2, (seqs(ob), h.cursor)
    H.enter(ob, "SCULPT")
    H.assert_same(H.snapshot(ob), file_state, "the saved mesh")
    recs = J.Journal(jp).read()
    assert recs and recs[0][0] == "SAVE" and not [r for r in recs if r[0] == "STEP"], [r[0] for r in recs]


# #496: nobody is asked in the background, so a script that changes something there cuts none of the recovered steps
def shapes_from(ob, after, seqs_):
    """The recovered steps are the first ones of ob's history, each with its own shape."""
    h = runtime.history_of(ob)
    assert seqs(ob)[:len(seqs_)] == seqs_, (seqs(ob), seqs_)
    for i in range(1, len(seqs_) + 1):
        runtime.goto(C, i)
        H.assert_same(H.snapshot(ob), after[seqs_[i - 1]], f"position {i}")
    runtime.goto(C, len(h.entries))


def crashed(tag, name=NAME):
    ob, after, path = start(tag, 3, name)
    save(ob, path)
    for s in range(4):
        stroke(ob, 50 + s, after)
    return seqs(ob), after, path


def test_a_crash_record_is_never_emptied_because_something_failed():
    """Whatever goes wrong while the steps after a crash are brought back, they stay on the disk (set aside, or where
    they are), and the next opening without the fault brings them back."""
    def goes_meanwhile():
        """A second Blender with the file open ends, and its record goes, while this one counts its steps."""
        count, read = persistence._unsaved_elsewhere, journal.headers

        def headers(p, payloads=False):
            recs = read(p, payloads)
            if p.endswith("-1.hsj") and os.path.exists(p):
                os.remove(p)
            return recs

        def counting(*args):
            with mock.patch.object(journal, "headers", headers):
                return count(*args)
        return mock.patch.object(persistence, "_unsaved_elsewhere", counting)

    @contextlib.contextmanager
    def blind():
        with (mock.patch.object(persist, "replay", side_effect=MemoryError),
              mock.patch.object(persistence, "_others_steps", side_effect=MemoryError)):
            yield

    full = OSError(errno.ENOSPC, "No space left on device")
    gone = []
    for how, fault in (("no fault", contextlib.nullcontext),
                       ("the other Blender's record goes meanwhile", goes_meanwhile),
                       ("a step of a later version in the other's record", contextlib.nullcontext),
                       ("a step of a later version in the own record", contextlib.nullcontext),
                       ("disk full", lambda: mock.patch.object(journal.Journal, "append", side_effect=full)),
                       ("no memory", lambda: mock.patch.object(persist, "replay", side_effect=MemoryError)),
                       ("no memory for the record", lambda: mock.patch.object(journal, "_records",
                                                                              side_effect=MemoryError)),
                       ("no memory to look at it either", blind),
                       ("a saved history of an older build that can't be read now", lambda: mock.patch.multiple(
                           persistence, _load_registry=lambda *_a: None, SAVE_ID_PROP="none"))):
        setup()
        live, _after, path = crashed("failed_" + "".join(c for c in how if c.isalpha()))
        persistence.drain_journal_writer()
        own = persistence._J["journal"].path
        recs = journal.headers(own, payloads=True)
        later = [(t, h, step.with_encoding(b, 200) if t == "STEP" else b) for t, h, b in recs]
        with mock.patch.object(persistence, "_left", lambda: None):
            bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.wm.read_homefile(use_empty=True)
        fd = None
        for record, its, wanted in ((own, later if "own" in how else recs, True),
                                    (own[:-4] + "-1.hsj", later if "later" in how else recs, "other" in how)):
            if wanted:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(record)
                with journal.Journal(record) as j:
                    for r in its:
                        j.append(*r)
        if "other" in how:
            fd, _sure = journal.hold(own[:-4] + "-1.hsj")        # as a living Blender does
        try:
            with fault(), mock.patch.object(persistence, "_left", lambda: None):
                bpy.ops.wm.open_mainfile(filepath=path)
                persistence.drain_journal_writer()
            told = [t for _sev, t in runtime.load_notes if t in (persistence.NOT_NOW_TEXT, persistence.NOT_READ_TEXT)]
            want = ([persistence.NOT_READ_TEXT] if "own" in how else
                    [persistence.NOT_NOW_TEXT] if how in ("disk full", "no memory") else [])
            if told != want and how != "no memory for the record":      # which can't be looked at then
                gone.append(f"{how}: told {told}")
            now = persistence._J["journal"]
            if (want or "memory" in how) and now and not now.closed and [r for r in journal.headers(now.path)[1:] if "last" not in r[1]]:
                gone.append(f"{how}: the session goes on in that record")
            there = max(sum(t == "STEP" for t, _h, _b in journal.headers(p))
                        for p in glob.glob(glob.escape(own[:-4]) + "*.hsj") if not p.endswith("-1.hsj"))
            if there < 4:
                gone.append(f"{how}: {there} of 4 steps left on the disk")
            elif "own" not in how and seqs(interrupt(path)) != live:
                gone.append(f"{how}: not back at the next opening")
        finally:
            if fd is not None:
                os.close(fd)
    assert not gone, "; ".join(gone)


def test_a_record_that_cannot_be_opened_is_told_but_not_a_living_blenders():
    """No memory to open the crash record: the message says that its steps are kept. The unsaved steps of a Blender
    that is still running did not get lost, so nothing is said about those."""
    for alive in (False, True):
        setup()
        _live, _after, path = crashed(f"cannot_open_{alive}")
        persistence.drain_journal_writer()
        own = persistence._J["journal"].path
        with mock.patch.object(persistence, "_left", lambda: None):
            bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.wm.read_homefile(use_empty=True)
        fd = journal.hold(own)[0] if alive else None        # as a living Blender does
        try:
            with mock.patch.object(persistence, "Journal", side_effect=MemoryError):
                bpy.ops.wm.open_mainfile(filepath=path)
        finally:
            if fd is not None:
                os.close(fd)
        told = [t for _sev, t in runtime.load_notes if t in (persistence.NOT_NOW_TEXT, persistence.NOT_READ_TEXT)]
        assert told == ([] if alive else [persistence.NOT_NOW_TEXT]), (alive, told)
        assert sum(t == "STEP" for t, _h, _b in journal.headers(own)) == 4, alive


def test_steps_this_version_cannot_read_are_kept_once_and_new_ones_are_recorded():
    """#581: a crash record with steps of a later version, opened ten times: one record is kept, the message comes each
    time, and what is done from here on survives the next crash."""
    setup()
    _live, after, path = crashed("ten_times")
    persistence.drain_journal_writer()
    own = persistence._J["journal"].path
    recs = [(t, h, step.with_encoding(b, 200) if t == "STEP" else b) for t, h, b in journal.headers(own, payloads=True)]

    def crash():
        with mock.patch.object(persistence, "_left", lambda: None):
            return interrupt(path)

    def kept():
        return [n for n in (sum(t == "STEP" for t, _h, _b in journal.headers(p))
                            for p in glob.glob(glob.escape(own[:-4]) + "*.hsj")) if n]
    with mock.patch.object(persistence, "_left", lambda: None):
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.wm.read_homefile(use_empty=True)
    os.remove(own)
    with journal.Journal(own) as j:
        for r in recs:
            j.append(*r)
    files = []
    for n in range(10):
        ob = crash()
        assert kept() == [4], (n, kept())
        assert ("ERROR", persistence.NOT_READ_TEXT) in runtime.load_notes, (n, runtime.load_notes)
        files.append(len(glob.glob(glob.escape(own[:-4]) + "*")))
    assert files[-1] == files[3], files
    H.enter(ob, "SCULPT")
    stroke(ob, 90, after)
    new = seqs(ob)
    ob = crash()
    assert seqs(ob) == new, (seqs(ob), new)
    assert sorted(kept()) == [1, 4], kept()


def test_entering_a_mode_after_a_recovery_is_no_change():
    for everyone in (False, True):
        setup()
        ob, after, path = start(f"enter_{everyone}", 2)
        runtime.set_global(C, everyone)
        save(ob, path)
        for s in range(3):
            stroke(ob, 50 + s, after)
        live = seqs(ob)
        ob = interrupt(path)
        for mode in ("SCULPT", "OBJECT", "WEIGHT_PAINT", "OBJECT", "EDIT", "OBJECT", "SCULPT"):
            H.enter(ob, mode)
            h = runtime.history_of(ob)
            assert (seqs(ob), h.cursor) == (live, 2), (everyone, mode, seqs(ob), h.cursor)
        stroke(ob, 60, after)                    # a real one goes after them
        assert seqs(ob)[:5] == live and h.cursor == len(h.entries) > 5, (everyone, seqs(ob), h.cursor)
        shapes_from(ob, after, live)


def test_a_change_by_a_script_goes_after_the_recovered_steps():
    for how in ("stroke", "only saved", "saved unchanged first"):
        setup()
        live, after, path = crashed("script_" + how.replace(" ", "_"))
        with mock.patch.object(persistence, "_left", lambda: None) if how == "stroke" else contextlib.nullcontext():
            ob = interrupt(path)        # a crash: nothing says that the file was left
        h = runtime.history_of(ob)
        assert (seqs(ob), h.cursor) == (live, 3), (how, seqs(ob), h.cursor)
        if how == "saved unchanged first":
            bpy.ops.wm.save_mainfile()
            assert (seqs(ob), h.cursor) == (live, 3), (how, seqs(ob), h.cursor)
        was = H.snapshot(ob)
        H.fake_stroke(ob, 90, n=80)
        mine = H.snapshot(ob)
        if how == "stroke":
            assert H.commit(ob) is not None
        bpy.ops.wm.save_mainfile()
        H.assert_same(H.snapshot(ob), mine, f"{how}: the scene jumped")
        now = live + went_after(ob, live, 3, was, after)
        ob = interrupt(path)
        h = runtime.history_of(ob)
        assert (seqs(ob), h.cursor) == (now, 9), (how, seqs(ob), h.cursor)
        H.assert_same(H.snapshot(ob), mine, f"{how}: opened again")
        H.enter(ob, "SCULPT")
        shapes_from(ob, after, now)
        H.assert_same(H.snapshot(ob), mine, f"{how}: the newest position")


def test_a_change_by_a_script_with_global_history_and_two_objects():
    setup()
    C.scene.hindsight.use_global = True
    a, after, path = start("script_global", 2, "A")
    H.enter(a, "OBJECT")
    b, more, _ = start("script_global", 2, "B")
    save(b, path)
    stroke(b, 60, more)
    stroke(b, 61, more)
    H.enter(b, "OBJECT")
    H.enter(a, "SCULPT")
    stroke(a, 62, after)
    live = {"A": seqs(a), "B": seqs(b)}
    a = interrupt(path, "A")
    b = bpy.data.objects["B"]
    kept = H.snapshot(b)
    H.fake_stroke(a, 90, n=80)
    mine = H.snapshot(a)
    bpy.ops.wm.save_mainfile()
    a = interrupt(path, "A")
    b = bpy.data.objects["B"]
    H.assert_same(H.snapshot(a), mine, "A")
    H.assert_same(H.snapshot(b), kept, "B")
    for ob, shapes in ((a, after), (b, more)):
        h, was = runtime.history_of(ob), live[ob.name]
        assert seqs(ob)[:len(was)] == was and h.cursor == len(h.entries) > len(was), (ob.name, was, seqs(ob), h.cursor)
        for i in range(1, len(was) + 1):
            runtime._goto_history(h, i, True)
            H.assert_same(H.snapshot(ob), shapes[was[i - 1]], f"{ob.name} at {i}")


def test_the_file_counts_as_changed_once_the_steps_are_played():
    setup()
    live, after, path = crashed("changed")
    with mock.patch.object(persistence, "_left", lambda: None):       # a crash: no mark that it was closed
        ob = interrupt(path)
    H.enter(ob, "SCULPT")
    opened, edit, timers = bpy.data.is_dirty, bpy.context.preferences.edit, []      # the bpy module of 4.2: True already
    steps, prefs = edit.undo_steps, bpy.context.preferences.is_dirty
    with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
        runtime.show_recovered(set(live[3:]))
    assert bpy.data.is_dirty == opened, "marked before anything was shown"
    assert timers[0]() is None
    assert runtime.history_of(ob).cursor == 7
    assert bpy.data.is_dirty, "Blender would close without asking"
    assert (edit.undo_steps, bpy.context.preferences.is_dirty) == (steps, prefs)


def test_a_change_before_the_steps_are_shown_goes_after_them():
    """In a window the steps are played by a timer. Another add-on changes the mesh before that, with and without a
    save (#572): the file and the session keep every step, and the change is the last one, behind "Back to step 3". After a
    second crash all of them are there again."""
    for saves in (True, False):
        setup()
        live, after, path = crashed(f"before_{saves}")
        with mock.patch.object(persistence, "_left", lambda: None):
            ob = interrupt(path)
        h, timers = runtime.history_of(ob), []
        h.waits = False             # as in a window: only the background sets it on opening
        with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
            runtime.show_recovered(set(live[3:]))
            was = H.snapshot(ob)
            H.fake_stroke(ob, 90, n=80)
            mine = H.snapshot(ob)
            if saves:
                bpy.ops.wm.save_mainfile()
                assert (seqs(ob)[:7], len(h.entries)) == (live, 9), ("not every step is there after the save", seqs(ob), live)
            assert timers[0]() is None
        now = live + went_after(ob, live, 3, was, after)
        assert not h.waits, (saves, h)
        H.assert_same(H.snapshot(ob), mine, "the change is on screen")
        shapes_from(ob, after, now)
        ob = crash(path)
        assert (seqs(ob), runtime.history_of(ob).cursor) == (now, 9 if saves else 3), (saves, seqs(ob), runtime.history_of(ob).cursor)
        H.enter(ob, "SCULPT")
        shapes_from(ob, after, now)


def test_any_change_before_the_steps_are_shown_goes_after_them():
    """Not only meshes (#572): a lamp's, its light's, a material's or the scene's steps came back after a crash, and before
    the timer runs another add-on changes the same thing, something else, or nothing (Blender only names it)."""
    lamp_of, mesh_of = (lambda: bpy.data.objects["Lamp"]), (lambda: bpy.data.objects[NAME])
    things = {"lamp": (lamp_of, "location", lamp_of), "light": (lambda: bpy.data.lights["Lamp"], "color", lamp_of),
              "material": (lambda: bpy.data.materials["Mat"], "diffuse_color", mesh_of),
              "scene": (lambda: C.scene, "gravity", lambda: C.scene)}        # last: whose history has the steps

    def put(what, x):
        find, attr, _of = things[what]
        getattr(find(), attr)[0] = x
        C.view_layer.update()
    for everyone in (False, True):
        for what, then in ((w, t) for w in things for t in ("same", "other", "nothing")):
            case, apart = f"{what}, {then}, global {everyone}", "Lamp" if what == "material" else NAME    # its own object: #596
            setup()
            ob, lamp = H.make_mesh(300, name=NAME), bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
            C.collection.objects.link(lamp)
            ob.data.materials.append(bpy.data.materials.new("Mat"))
            for o in (ob, lamp, things[what][2]()):
                datarec.set_tracked(o, True)
            C.scene.hindsight.use_global = everyone
            uid, reg = runtime.any_uid(things[what][2]()), runtime.reg
            path = os.path.join(TMP, f"any_{what}_{then}_{everyone}.blend")
            for x in (.2, .4, .6, .8):
                put(what, x)
                datarec.commit(f"Change {x}", [uid])        # one label for all would be one step
                if x == .4:
                    bpy.ops.wm.save_as_mainfile(filepath=path)
            live = [e.seq for e in reg().history_for(uid).entries]
            with mock.patch.object(persistence, "_left", lambda: None):
                interrupt(path)
            h, timers = reg().history_for(uid), []
            assert ([e.seq for e in h.entries], h.cursor) == (live, len(live) - 2), (case, live, h.cursor)
            h.waits = False             # as in a window: only the background sets it on opening
            with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
                runtime.show_recovered(set(live[-2:]))
                if then == "same":
                    put(what, 1.)
                elif then == "other":
                    bpy.data.objects[apart].location.x = 7
                    C.view_layer.update()
                else:
                    datarec._state(uid).values = {}         # not looked at yet
                    datarec._DIRTY[uid] = 0.0
                assert timers[0]() is None
            now = [e.seq for e in h.entries]
            assert (now[:len(live)], h.cursor) == (live, len(now)), (case, live, now, h.cursor)
            assert then != "other" or bpy.data.objects[apart].location.x == 7, f"{case}: the other change is gone"
            stays = then == "other" and (everyone or what == "scene")       # Global, and a scene with any change (#532): by a step of its own it stays as it was on screen
            backs = [globaltl.cursor_at(h, n, i) for i, e in enumerate(h.entries) if (n := globaltl.back_number(e)) is not None]
            assert len(now) == len(live) + (2 if then == "same" else stays), (case, live, now)
            assert backs == [len(live) - 2] * (then == "same" or stays), (case, live, now, backs)     # the place on screen before the change
            find, attr, _of = things[what]
            on_screen = getattr(find(), attr)[0]
            assert abs(on_screen - (1. if then == "same" else .4 if stays else .8)) < 1e-6, f"{case}: {on_screen} is on screen"
            for pos, x in enumerate((.2, .4, .6, .8) + ((.4, 1.) if then == "same" else (.4,) if stays else ()), 1):   # one step back from 1.0: #596
                runtime._goto_history(h, pos, True)
                assert abs(getattr(find(), attr)[0] - x) < 1e-6, (case, pos, x, getattr(find(), attr)[0])


def test_no_jump_while_a_change_waits_for_memory():
    """The jump would write over a change that isn't a step yet (#107)."""
    setup()
    ob = H.make_mesh(300, name=NAME)
    H.enter(ob, "SCULPT")
    after = {}
    for seed in (1, 2):
        stroke(ob, seed, after)
    h, shape = runtime.history_of(ob), H.snapshot(ob)
    with mock.patch.object(datarec, "flush_pending", lambda: True):
        runtime.goto(C, 1)
    assert h.cursor == 2, h.cursor
    H.assert_same(H.snapshot(ob), shape, "the change that waits")
    runtime.goto(C, 1)
    assert h.cursor == 1, h.cursor


def test_showing_the_steps_makes_none():
    """In a window Blender calls the object changed when the file is opened and when its mode changes, though nothing is:
    with global history a step nobody made then stood after the recovered ones (window scenarios crash_more, two_blenders)."""
    for everyone in (False, True):
        for before in (True, False):        # Blender says it before the playback, or during it
            setup()
            C.scene.hindsight.use_global = everyone
            live, after, path = crashed(f"shown_{everyone}_{before}")
            with mock.patch.object(persistence, "_left", lambda: None):
                ob = interrupt(path)
            h, timers, begin = runtime.history_of(ob), [], runtime._begin_in_object_mode
            uid = runtime.obj_uid(ob)
            h.waits = False             # as in a window: only the background sets it on opening

            def dirty(*args):
                datarec._DIRTY[uid] = 0.0
                return begin(*args) if args else None
            with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)), \
                    mock.patch.object(runtime, "_begin_in_object_mode", begin if before else dirty):
                runtime.show_recovered(set(live[3:]))
                if before:
                    dirty()
                assert timers[0]() is None
            assert (seqs(ob), h.cursor, h.waits) == (live, 7, False), (everyone, before, live, seqs(ob), h.cursor)
            H.assert_same(H.snapshot(ob), after[live[-1]], f"{everyone} {before}: the newest step is on screen")


def test_the_file_is_marked_once_more_after_blenders_own_start():
    """Started with the file, Blender calls it saved after the first timers (window scenario crash_more, blend=)."""
    setup()
    live, after, path = crashed("started")
    interrupt(path)
    timers = []
    with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
        runtime.show_recovered(set(live[3:]))
        assert timers[0]() is None
    with mock.patch.object(datarec, "mark_changed") as mark:
        assert timers[1]() is None and mark.call_count == 1
        with mock.patch.object(runtime, "_REG", object()):
            assert timers[1]() is None
        assert mark.call_count == 1, "another file was opened in between: it is not marked"
    assert len(timers) == 2, "marked again and again"


def test_the_message_after_a_crash_says_to_save_until_that_is_done():
    setup()
    live, after, path = crashed("says")
    interrupt(path)
    timers = []
    with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
        runtime.show_recovered(set(live[3:]))
    assert timers[0]() is None
    assert notes()[-1] == "Blender closed unexpectedly. 4 unsaved steps were brought back. Save the file to keep them.", notes()
    bpy.ops.wm.save_mainfile()
    assert not notes(), notes()


def test_marking_the_file_leaves_blenders_undo_and_the_preferences_alone():
    setup()
    prefs_, scene = C.preferences, C.scene
    was = prefs_.edit.undo_steps, prefs_.is_dirty
    no_push = SimpleNamespace(data=SimpleNamespace(is_dirty=False), context=C,
                              ops=SimpleNamespace(ed=SimpleNamespace(undo_push=mock.Mock(side_effect=RuntimeError("no")))))
    try:
        prefs_.edit.undo_steps, prefs_.is_dirty = 32, False
        for i in range(11):
            scene.frame_current = 100 + i
            bpy.ops.ed.undo_push(message=str(i))
        with mock.patch.object(datarec, "bpy", SimpleNamespace(data=no_push.data, context=C, ops=bpy.ops)):
            datarec.mark_changed()
        assert (prefs_.edit.undo_steps, prefs_.is_dirty) == (32, False)
        with mock.patch.object(datarec, "bpy", no_push):
            datarec.mark_changed()                      # the push fails: still put back
        assert no_push.ops.ed.undo_push.called
        assert (prefs_.edit.undo_steps, prefs_.is_dirty) == (32, False), "Blender would save the person's settings"
        for i in range(9, -1, -1):
            bpy.ops.ed.undo()
            assert C.scene.frame_current == 100 + i, (C.scene.frame_current, i)
    finally:
        prefs_.edit.undo_steps, prefs_.is_dirty = was


def test_a_join_by_a_script_goes_after_the_recovered_steps():
    setup()
    live, after, path = crashed("script_join")
    ob = interrupt(path)
    other = H.make_mesh(200, name="Other")
    for o in (other, ob):
        o.select_set(True)
    C.view_layer.objects.active = ob
    assert joinsep.join_with_history(C) is True
    assert seqs(ob)[:7] == live, (seqs(ob), live)


def test_steps_that_cannot_be_shown_are_said_so_and_stay():
    """No memory while the steps after a crash are played: the message says so, and the next stroke doesn't cut them."""
    setup()
    live, after, path = crashed("stuck")
    with mock.patch.object(persistence, "_left", lambda: None):       # a crash: no mark that it was closed
        ob = interrupt(path)
    H.enter(ob, "SCULPT")
    runtime.history_of(ob).waits = False        # as in a window: there the steps are played, nothing waits
    timers, full = [], mock.Mock(side_effect=MemoryError)
    with (mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)),
          mock.patch.object(runtime, "goto", full), mock.patch.object(runtime, "_goto_history", full)):
        runtime.show_recovered(set(live[3:]))
        assert timers[0]() is None and full.called
    told = [t for _sev, t in runtime.load_notes]
    assert any("can't be shown here" in t for t in told), told
    H.fake_stroke(ob, 91, n=80)
    assert H.commit(ob) is not None
    now = seqs(ob)
    assert now[:7] == live and len(now) > 7, (live, now)
    assert seqs(interrupt(path)) == now, "after a second crash"


def test_a_value_changed_by_a_script_goes_after_the_recovered_steps():
    setup()
    live, after, path = crashed("value")
    ob = interrupt(path)
    H.enter(ob, "OBJECT")
    ob.location.x += 1.0
    datarec._commit("Move", [runtime.obj_uid(ob)], False)
    now = seqs(ob)
    assert now[:7] == live and len(now) > 7, (live, now)


def test_removing_the_data_leaves_a_living_blenders_record():
    setup()
    ob, after, path = start("remove_held", 2)
    save(ob, path)
    theirs = persistence.journal_path(path, not persistence._J["beside"])
    with journal.Journal(theirs) as j:
        j.append("META", {"hist": "x"})
    fd, _sure = journal.hold(theirs)            # as a living Blender does
    try:
        cleanup.remove()
        assert os.path.exists(theirs), "the record of a living Blender was deleted"
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
