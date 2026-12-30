"""#643: one of the unsaved steps that come back after a crash is damaged, or in an encoding this build doesn't know. What
the person does next on that object is recorded after it, nothing is cut, and it is said once."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import itertools
import pickle
import shutil
import struct
from unittest import mock
from zlib import crc32

import bpy
import numpy as np
import tests.harness as H
from hindsight.bl import datarec, persistence, prefs, runtime
from hindsight.core import journal, persist
from hindsight.core.history import Entry, History
from hindsight.core.types import POSITION_KEY
from tests import test_bl_crash_attacks as A
from tests import test_bl_crash_branch as B
from tests import test_bl_crash_objects as T
from tests import test_bl_crash_waits as W
from tests.f5_unknown import as_encoding


BAD = set()      # seqs of steps whose bytes turn out to be damaged only when they are played
_load = Entry.load


def _load_or_not(e):
    if e.seq in BAD:
        raise ValueError("damaged")
    return _load(e)


Entry.load = _load_or_not


def damage(path, which, kind="unknown", of=0):
    """A's unsaved step number `which`: "unknown": in an encoding no build knows (its sums are right, so it is brought
    back), "load": reading it fails when it is played. Returns how many unsaved steps A has."""
    jp = persistence.journal_path(path)
    steps = [r for r in journal.headers(jp, payloads=True) if r[0] == "STEP"]
    steps = [r for r in steps if r[1]["hist"] == steps[of][1]["hist"]]     # A is the first one the child works on (of=-1: the last)
    BAD.clear()
    if kind == "load":
        BAD.add(persist._journal_entry(steps[which][2], {}, None).seq)
        return len(steps)
    data = open(jp, "rb").read()
    old = bytes(steps[which][2])
    i = old.index(b"HSS3")
    new = old[:i] + as_encoding(old[i:])
    at, end = data.index(old), data.index(old) + len(old)
    crc = struct.unpack("<I", data[end:end + 4])[0] ^ crc32(old) ^ crc32(new)
    with open(jp, "wb") as fh:
        fh.write(data[:at] + new + struct.pack("<I", crc) + data[end + 4:])
    return len(steps)


def stroke(a):
    T.strokes(a, 1)


def moved(a):
    a.location.x += 1.0
    bpy.context.view_layer.update()
    datarec.commit("Move", uids={runtime.obj_uid(a)})


def edited(a):
    bpy.context.view_layer.objects.active = a
    H.enter(a, "EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.transform.translate(value=(0, 0, 0.5))
    runtime.commit_edit(a, "Move")
    H.enter(a, "OBJECT")


def look(a):
    return H.snapshot(a), tuple(a.location)


def same(a, want, why):
    H.assert_same(H.snapshot(a), want[0], why)
    assert tuple(a.location) == want[1], why


def check(role):
    wrong = []
    for kind, which in (("load", 0), ("load", -1)):
        for act in (stroke, moved, edited):
            path, why = W.left(role), f"{role}, {kind} {which}, {act.__name__}"
            assert damage(path, which, kind) > 1
            T.opened(path)
            a = bpy.data.objects["A"]
            h = runtime.history_of(a)
            before, was, base = [e.seq for e in h.entries], h.cursor, look(a)
            assert was < len(before), (why, "the damaged step was passed")
            # damaged right after the save: left as saved; one step came back before it: that one is shown
            assert (was, h.stuck is not None) == ((3, False) if which else (2, True)), (why, was, h.stuck)
            runtime._TOLD[:] = "", 0.0, False
            act(a)
            now, told = [e.seq for e in h.entries], runtime._TOLD[0]
            print("SAY", why, was, len(before), "->", h.cursor, len(now), "| told:", told[:170], flush=True)
            if now[:len(before)] != before or len(now) < len(before) + 2 or h.cursor != len(now) or "recorded after them" not in told:
                wrong.append(why)
                continue
            end = look(a)
            bpy.context.view_layer.objects.active = a
            wall = h.reach()[0]
            runtime._goto_history(h, wall, True)
            same(a, base, why + ": back at the wall")
            runtime._goto_history(h, len(now), True)
            same(a, end, why + ": forward again")
            runtime._TOLD[:] = "", 0.0, False
            act(a)
            assert len(h.entries) > len(now) and not runtime._TOLD[0], (why, "said again", runtime._TOLD[0])
            end, count = look(a), len(h.entries)
            persistence.current_journal().flush()
            with mock.patch.object(persistence, "_left", lambda: None):     # a second crash
                T.opened(path)
            a = bpy.data.objects["A"]
            bpy.context.view_layer.objects.active = a
            H.enter(a, "OBJECT")                # global history goes back into the mode of the step
            h = runtime.history_of(a)
            assert len(h.entries) == count, (why, "a second crash", len(h.entries), count)
            shown, notes = h.cursor == count, " | ".join(map(str, runtime.load_notes))
            print("SAY  crashed again: shown", shown, h.cursor, count, "| notes:", notes[:200], flush=True)
            if shown:
                same(a, end, why + ": a second crash")
            else:
                assert "'A'" in notes, (why, "a second crash: not shown and not said")
            runtime._TOLD[:] = "", 0.0, False
            act(a)
            assert len(h.entries) == count + 1 or "recorded after them" in runtime._TOLD[0], (why, "after a second crash")
            assert h.cursor == len(h.entries) > count, (why, "a second crash: not recorded", h.cursor, len(h.entries))
            end, count = look(a), len(h.entries)
            bpy.ops.wm.save_mainfile()
            bpy.ops.wm.open_mainfile(filepath=path)
            a = bpy.data.objects["A"]
            h = runtime.history_of(a)
            assert (h.cursor, len(h.entries)) == (count, count), (why, "saved and opened", h.cursor, len(h.entries), count)
            same(a, end, why + ": saved and opened")
    assert not wrong, wrong


def test_what_is_done_after_a_damaged_step_is_recorded():
    check("kept")


def test_the_same_with_global_history():
    check("kept global")


def test_steps_that_cannot_be_read_ahead_of_where_it_stood_are_told():
    """A stood at 2 of 5, four of them unsaved: which can be shown is said right for a damaged step before, at and after that place."""
    for bad in ((), (0,), (1,), (2,), (3,), (1, 3), (2, 3)):
        path = B.crashes("ahead_" + "".join(map(str, bad)), "sA save sA sA sA sA 2")
        with open(path + ".state", "rb") as fh:
            was, known = pickle.load(fh)
        seqs = set()
        for i in bad:
            damage(path, i, "load")
            seqs |= BAD
        BAD.clear()
        BAD.update(seqs)
        with mock.patch.object(persistence, "bpy", B.Window()), mock.patch.object(persistence, "_left", lambda: None):
            T.opened(path)
        a, note = bpy.data.objects["A"], " | ".join(str(n[1]) for n in runtime.load_notes)
        h, back = runtime.history_of(a), bad[0] if bad else 4
        print("SAY", bad, B.state()["A"], h.cursor, note, flush=True)
        assert B.state()["A"] == was["A"] and h.cursor == min(2, 1 + back), (bad, B.state(), was, h.cursor)
        H.assert_same(H.snapshot(a), known[was["A"][h.cursor - 1]], f"{bad}: where it stood, or as far as it can be read")
        for n, words in ((back, "brought back"), (4 - back, "can't be shown")):
            assert (words in note) == bool(n), (bad, note)
            assert not n or f"{n} unsaved step" in note.split(words)[0].split("|")[-1], (bad, n, note)
        if bad:             # the next stroke goes behind them all, with the damaged one still ahead or right there
            runtime._TOLD[:] = "", 0.0, False
            stroke(a)
            now = B.state()["A"]
            assert now[:5] == was["A"] and h.cursor == len(now) > 5, (bad, "a stroke cut", now, was, h.cursor)
            assert "recorded after them" in runtime._TOLD[0], (bad, runtime._TOLD)
    BAD.clear()


def test_a_stroke_below_the_save_and_a_step_that_cannot_be_played():
    """#637 and #643 at once: what can be read is shown and is where it stood, the rest stays ahead and is told."""
    def sayings():
        return " | ".join(str(n[1]) for n in runtime.load_notes)

    def opened(path):       # in a window: a script gets the file as it was saved
        with mock.patch.object(persistence, "bpy", B.Window()), mock.patch.object(persistence, "_left", lambda: None):
            T.opened(path)
    for kind in ("load",):       # "unknown" in the record: nothing of it is played, all is kept and told (NOT_READ_TEXT)
        # on one object: the second of the three strokes made below the save is damaged
        path, why = B.crashes(f"meet_{kind}", "sA sA sA save 1 sA sA sA"), kind
        with open(path + ".state", "rb") as fh:
            was, known = pickle.load(fh)
        damage(path, 2, kind)       # 0 is "Back to step 1"
        opened(path)
        a, note = bpy.data.objects["A"], sayings()
        h = runtime.history_of(a)
        print("SAY", why, B.state()["A"], h.cursor, note, flush=True)
        assert B.state()["A"] == was["A"] == [1, 2, 3, 4, 5, 6, 7] and h.cursor == 5, (why, B.state(), was, h.cursor)
        H.assert_same(H.snapshot(a), known[5], why + ": the last one that can be played")
        assert "2 unsaved steps were brought back" in note and "2 unsaved steps of 'A' were kept on the disk, but can't be shown" in note, (why, note)
        # saved so; then a stroke below that save, with the damaged one still ahead: after them all, and a second crash
        bpy.ops.wm.save_mainfile()
        saved = H.snapshot(a)
        bpy.context.view_layer.objects.active = a
        runtime.goto(bpy.context, 1)
        runtime._TOLD[:] = "", 0.0, False
        stroke(a)
        now = B.state()["A"]
        # two steps: behind one that can't be played the mesh as it was on screen is kept first, then the stroke
        assert now[:7] == was["A"] and len(now) == 10 and "recorded after them" in runtime._TOLD[0], (why, now, was, runtime._TOLD)
        persistence.current_journal().flush()
        opened(path)
        a, note = bpy.data.objects["A"], sayings()
        h = runtime.history_of(a)
        print("SAY", why, "crashed again:", B.state()["A"], h.cursor, note, flush=True)
        assert B.state()["A"] == now, (why, "a second crash cut", B.state(), now)
        assert "1 unsaved step of 'A' was kept" in note and "can't be shown" in note and "brought back" not in note, (why, note)
        H.assert_same(H.snapshot(a), saved, why + ": as saved")
        for at, seq in enumerate((1, 2, 3, 1, 5), 1):      # place 4 is "Back to step 1"
            runtime.goto(bpy.context, at)
            H.assert_same(H.snapshot(a), known[seq], f"{why}: place {at}")
        # on two objects: B has the stroke below the save, A the damaged step
        path, why = B.crashes(f"meet_two_{kind}", "sA sA sB sB sB save 1 sB sB sA sA"), kind + ", two objects"
        with open(path + ".state", "rb") as fh:
            was, known = pickle.load(fh)
        damage(path, 0, kind, of=-1)
        opened(path)
        note = sayings()
        print("SAY", why, B.state(), note, flush=True)
        assert B.state() == was, (why, B.state(), was)
        for name, at in (("A", 2), ("B", 6)):
            assert runtime.history_of(bpy.data.objects[name]).cursor == at, (why, name, at)
            H.assert_same(H.snapshot(bpy.data.objects[name]), known[was[name][at - 1]], f"{why}: {name}")
        assert "3 unsaved steps were brought back" in note and "2 unsaved steps of 'A' were kept on the disk, but can't be shown" in note, (why, note)


def test_a_join_keeps_the_steps_ahead():
    path = W.left("kept")
    damage(path, 0, "load")
    T.opened(path)
    a, b = bpy.data.objects["A"], bpy.data.objects["B"]
    before = {e.seq for e in runtime.history_of(a).entries}
    for o in bpy.data.objects:
        o.select_set(o in (a, b))
    bpy.context.view_layer.objects.active = a
    bpy.ops.hindsight.join()
    left = {e.seq for e in runtime.history_of(a).entries}
    assert before <= left, ("the join cut", len(before - left))


def test_a_join_keeps_steps_that_cannot_be_shown_after_a_crash():
    """A's steps came back after a crash and can't be played; the next thing the person does is a join."""
    H.fresh()
    h = A.waiting("A", 2)
    a, b = bpy.data.objects["A"], H.make_mesh(300, name="B")
    h.stuck, h._span = h.waits, None
    before = [e.seq for e in h.entries]
    for o in bpy.data.objects:
        o.select_set(o in (a, b))
    bpy.context.view_layer.objects.active = a
    runtime._TOLD[:] = "", 0.0, False
    with A.broken("A", 3, []):
        bpy.ops.hindsight.join()
    h = runtime.history_of(a)
    assert [e.seq for e in h.entries][:len(before)] == before, "the join cut steps"
    assert h.cursor == len(h.entries) and not h.waits and h.stuck is None, h
    assert runtime._TOLD[0] == runtime.WAITING_WALL_TEXT.format(name="'A'"), runtime._TOLD


def test_short_of_memory_with_a_damaged_step_further_ahead_makes_no_wall():
    """Steps wait, a later one is damaged (known before, or found on the way), and memory runs short for a moment."""
    for known in (True, False):
        BAD.clear()
        H.fresh()
        h = A.waiting("A", 1)
        a = bpy.data.objects["A"]
        h.stuck = h.waits = h.entries[1]
        BAD.add(h.entries[3].seq)
        h.entries[3].step = None
        if known:
            h.entries[3].sound, h.unknown = False, h.unknown + 1
        before = [e.seq for e in h.entries]
        a.data.vertices[0].co.z += 5
        a.data.update()
        said = None
        met = mock.Mock(side_effect=MemoryError)
        with mock.patch.object(A.History, "_cross", staticmethod(met)):
            try:
                runtime.commit(a)
            except MemoryError as e:
                said = str(e)
        assert met.called and said == runtime.NO_MEMORY_TEXT.format(n=1), (known, met.called, said)
        assert [e.seq for e in h.entries] == before and h.cursor == 1 and h.waits and h.stuck, (known, "a wall for good", h)
        now = H.snapshot(a)
        assert runtime.commit(a) is not None, (known, "not recorded once there is memory")
        assert [e.seq for e in h.entries][:5] == before and h.cursor == len(h.entries) > 5, (known, h)
        H.assert_same(H.snapshot(a), now)


def test_a_scene_changed_or_deleted_while_its_steps_wait_keeps_them():
    """Steps of a scene wait after a crash; the person changes or deletes it. They were cut without a word."""
    cross = History.cross

    def crossing(h, order, *args):
        if h.members[0] == uid and any(i >= n - 2 for i in order):
            raise ValueError("planted")
        return cross(h, order, *args)
    for deleted in (False, True):
        for bad in ("", "damaged", "error"):    # one of them turns out damaged when it is played; none can be played
            BAD.clear()
            H.fresh()
            H.make_mesh(300, name="A")
            datarec.set_tracked(bpy.context.scene, True)
            datarec.finish_operation("Start")
            sc = bpy.data.scenes.new("Two")
            datarec.finish_operation("New")
            for i in range(4):
                sc.frame_end = 100 + i
                datarec.finish_operation("End")
            uid = runtime.idmap.uid_of(sc)
            h = runtime.reg().history_for(uid)
            n, before = len(h.entries), [e.seq for e in h.entries]
            runtime._goto_history(h, n - 2, True)
            assert sc.frame_end == 101 and h.future_count() == 2, (sc.frame_end, h)
            h.waits = h.entries[n - 2]
            if bad == "damaged":
                BAD.add(before[-1])
                h.entries[-1].step = None
            runtime._TOLD[:] = "", 0.0, False
            if deleted:
                bpy.data.scenes.remove(sc)
            else:
                sc.frame_end = 200
            with mock.patch.object(History, "cross", crossing if bad == "error" else cross):
                datarec.finish_operation("Mine")
            why = (deleted, bad, h, runtime._TOLD[0])
            assert [e.seq for e in h.entries][:n] == before, ("steps cut", why)
            assert h.step(len(h.entries) - 1).label == "Mine" and h.cursor == len(h.entries) and not h.waits, why
            assert ("came back after the crash can't be played" if bad == "error" else "") in runtime._TOLD[0], why
            assert bool(runtime._TOLD[0]) == bool(bad), why
            end = h.cursor
            runtime._goto_history(h, end - 1, True)
            assert end == n + 2 + bool(bad) and bpy.data.scenes["Two"].frame_end == 101, why         # "Back to step", what was there
            for k in () if bad else (n, n - 1, n - 2):             # the steps that waited are in reach
                runtime._goto_history(h, k, True)
                assert bpy.data.scenes["Two"].frame_end == 103 - (n - k), (k, why)
            runtime._goto_history(h, end, True)
            assert ("Two" not in bpy.data.scenes) if deleted else bpy.data.scenes["Two"].frame_end == 200, why


def test_a_mesh_change_right_after_recording_is_switched_on_is_a_step():
    """Reset and turn off, turn on: the object has no recorded values yet, and its first mesh change went into them."""
    H.fresh()
    a = H.make_mesh(300, name="A")
    datarec.set_tracked(a, True)
    runtime.reset_and_turn_off(bpy.context, a)
    runtime.turn_on(bpy.context, a)
    assert datarec.is_tracked(a)
    was = look(a)
    a.data.vertices[0].co.x += 1
    a.data.update()
    now = look(a)
    datarec.finish_operation("Mine")
    h = runtime.history_of(a)
    assert h is not None and [e.step.label for e in h.entries] == ["Mine"], h
    runtime._goto_history(h, 0, True)
    same(a, was, "back")
    runtime._goto_history(h, 1, True)
    same(a, now, "forward")
    datarec.finish_operation("Nothing")
    assert len(h.entries) == 1, "a step nobody made"


def test_a_stroke_on_a_mesh_not_read_yet_is_said():
    for shared in (False, True):
        H.fresh()
        a = H.make_mesh(300, name="A")
        if shared:
            T.strokes(a, 2)
            b = a.copy()
            bpy.context.collection.objects.link(b)
            a = b
        bpy.context.view_layer.objects.active = a
        H.enter(a, "SCULPT")
        for seen in (False, True):          # without a stroke nothing is said: there is nothing to say
            runtime._STATES.clear()
            runtime._TOLD[:] = "", 0.0, False
            H.fake_stroke(a, 5 + seen)
            if seen:
                runtime._STROKE_SEEN.add(runtime.obj_uid(a))
            assert runtime.commit(a) is None
            assert runtime._TOLD[0] == (runtime.NOT_READ_YET_TEXT.format(name=a.name) if seen else ""), (shared, seen, runtime._TOLD)
        H.fake_stroke(a, 9)
        assert runtime.commit(a) is not None, (shared, "the next stroke")


def test_the_next_stroke_is_only_promised_where_it_is_recorded():
    """Dyntopo or Multires pauses the recording (both preferences are off by default), or the user switched it off."""
    for kind, said in (("dyntopo", "Dyntopo is on"), ("multires", "this object has a Multires modifier"), ("off", None)):
        H.fresh()
        a = H.make_mesh(300, name="A")
        bpy.context.view_layer.objects.active = a
        if kind == "multires":
            a.modifiers.new("Multires", "MULTIRES")
            bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
        H.enter(a, "SCULPT")
        if kind == "dyntopo":
            bpy.ops.sculpt.dynamic_topology_toggle()
        elif kind == "off":
            runtime.turn_off(bpy.context, a)
        runtime._STATES.clear()
        runtime._TOLD[:] = "", 0.0, False
        for _ in range(2):                  # the first stroke, and the next one: neither is a step
            runtime._STROKE_SEEN.add(runtime.obj_uid(a))
            assert runtime.commit(a) is None, kind
        assert runtime._TOLD[0] == (runtime.PAUSED_STROKE_TEXT.format(name="A", why=said) if said else ""), (kind, runtime._TOLD)


class OBJECT_OT_hs_apply_all(bpy.types.Operator):
    """What add-ons that apply modifiers do: leave Edit Mode, then change the mesh."""
    bl_idname, bl_label, bl_options = "object.hs_apply_all", "Apply All", {"REGISTER", "UNDO"}

    def execute(self, context):
        obs = [o for o in context.view_layer.objects if o.mode == "EDIT"]
        bpy.ops.object.mode_set(mode="OBJECT")
        for o in obs:
            with context.temp_override(object=o, active_object=o, selected_objects=[o]):
                bpy.ops.object.modifier_add(type="SOLIDIFY")
                bpy.ops.object.modifier_apply(modifier=o.modifiers[0].name)
        return {"FINISHED"}


def test_an_operator_that_leaves_edit_mode_and_changes_the_mesh_is_a_step():
    """The first thing done with an object that was opened (one, two at once) or added in Edit Mode, or got its mesh to
    itself there: its mesh was read only when it had left Edit Mode, with what the operator had changed already in it."""
    bpy.utils.register_class(OBJECT_OT_hs_apply_all)
    try:
        for way in ("opened", "two opened", "added", "switched on", "left the mesh"):
            H.fresh()
            with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
                if way in ("added", "left the mesh"):
                    datarec.set_tracked(bpy.context.scene, True)
                    datarec.finish_operation("Start")
                bpy.ops.mesh.primitive_cube_add(enter_editmode=way == "added")
                if way == "two opened":
                    bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))
                    bpy.ops.object.select_all(action="SELECT")
                if way == "left the mesh":      # Alt+D, and the object that recorded their mesh is deleted (Outliner)
                    first = bpy.context.object
                    datarec.finish_operation("Add Cube")
                    bpy.ops.object.duplicate(linked=True)
                    datarec.finish_operation("Duplicate Linked")
                    first.data.vertices[0].co.x -= 1
                    first.data.update()
                    datarec.finish_operation("Move")
                if way != "added":
                    bpy.ops.object.mode_set(mode="EDIT")
                if "opened" in way:
                    path = os.path.join(T.TMP, "edit.blend")
                    bpy.ops.wm.save_as_mainfile(filepath=path)
                    H.fresh()
                    bpy.ops.wm.open_mainfile(filepath=path)
                elif way == "added":
                    datarec.finish_operation("Add Cube")
                elif way == "left the mesh":
                    bpy.data.objects.remove(first)
                    datarec.finish_operation("Delete")
                else:
                    datarec.set_tracked(bpy.context.object, True)
                obs = sorted((o for o in bpy.data.objects if o.mode == "EDIT"), key=lambda o: o.name)
                assert len(obs) == 1 + (way == "two opened"), (way, obs)
                was = [sorted(tuple(v.co) for v in o.data.vertices) for o in obs if o.update_from_editmode() or True]
                bpy.ops.object.hs_apply_all()
                datarec.finish_operation("Apply All")
                for a, mesh in zip(obs, was):
                    now, h = look(a), runtime.history_of(a)
                    assert len(a.data.vertices) == 16, (way, a.name)
                    assert h is not None and [e.step.label for e in h.entries] == ["Apply All"], (way, a.name, h and [e.step.label for e in h.entries])
                    runtime._goto_history(h, 0, True)
                    assert sorted(tuple(v.co) for v in a.data.vertices) == mesh, (way, a.name, "back")
                    runtime._goto_history(h, 1, True)
                    same(a, now, (way, a.name, "forward"))
                datarec.finish_operation("Nothing")
                assert all(len(runtime.history_of(a).entries) == 1 for a in obs), (way, "a step nobody made")
    finally:
        bpy.utils.unregister_class(OBJECT_OT_hs_apply_all)


def test_what_was_changed_in_edit_mode_before_recording_is_switched_on_is_a_step():
    """A sculpted object that isn't recorded fully is changed in Edit Mode, then Record Everything is pressed there: the
    change went into the baseline without a word and every older place was wrong."""
    for way in ("object", "file", "opened"):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        a = H.make_mesh(300, name="A")
        datarec.set_file_tracked(True)
        datarec.set_file_tracked(False)             # chosen, so opening the file doesn't switch it on
        path = os.path.join(T.TMP, "switched_on_in_edit.blend")
        if way == "opened":
            T.strokes(a)
            H.enter(a, "EDIT")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        a = bpy.data.objects["A"]
        if way == "opened":
            runtime.check_mode_transition()
            was = None
        else:
            T.strokes(a)
            was = look(a)
            H.enter(a, "EDIT")
        assert a.mode == "EDIT" and not datarec.is_tracked(a), way
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.translate(value=(1, 0, 0))
        if way == "file":
            bpy.ops.hindsight.record_file()
        else:
            bpy.ops.hindsight.record_everything()
        datarec.finish_operation("Record")
        H.enter(a, "OBJECT")
        datarec.finish_operation("Edit Mode")
        h = runtime.history_of(a)
        assert datarec.is_tracked(a) and h.cursor == len(h.entries) == 3, (way, "the change is no step", h)
        now = look(a)
        runtime._goto_history(h, 2, True)
        if was is not None:
            same(a, was, way + ": back")
        assert not np.array_equal(look(a)[0][POSITION_KEY], now[0][POSITION_KEY]), (way, "the older place has the change")
        runtime._goto_history(h, 3, True)
        same(a, now, way + ": forward")


def looked():
    runtime.check_mode_transition()
    datarec.tick()
    datarec.tick(flush=True)


def edited_then_switched_on(way, strokes):
    op, path = bpy.ops.hindsight, os.path.join(T.TMP, f"edits {way} {strokes}.blend")   # its own: no crash record of another case
    H.fresh()
    with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
        names = ["A", "B"] if way in ("two", "second") else ["A"]
        for n in names:
            a = H.make_mesh(300, name=n)
            bpy.context.view_layer.objects.active = a
            if way == "another mesh":
                datarec.finish_operation("Add")
                a.data.vertices[0].co.x += 1
                a.data.update()
                datarec.finish_operation("Move")
                a.data = H.make_mesh(400, name="O").data
                datarec.finish_operation("Mesh")
            op.record_file(on=False)
            if strokes:
                T.strokes(a, strokes)
                H.enter(a, "OBJECT")
        if way == "second":
            bpy.context.view_layer.objects.active = bpy.data.objects["A"]
            op.record_everything(on=True)
        if way == "preference":
            prefs.FORCE["record_scope"] = "SCULPTING"
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        obs = [bpy.data.objects[n] for n in names]
        bpy.ops.object.select_all(action="DESELECT")
        for a in obs:
            a.select_set(True)
            bpy.context.view_layer.objects.active = a
        looked()
        was = [look(a) for a in obs]
        had = [len(h.entries) if (h := runtime.history_of(a)) else 0 for a in obs]
        bpy.ops.object.mode_set(mode="EDIT")
        looked()
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.translate(value=(0, 0, 0.5))
        looked()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        op.record_everything(on=True) if way in ("object", "second") else op.record_file(on=True)
        looked()
        bpy.ops.object.mode_set(mode="OBJECT")
        looked()
        now = [look(a) for a in obs]
        for a, n, back, end in zip(obs, had, was, now):
            h, why = runtime.history_of(a), (way, strokes, a.name)
            assert h is not None and len(h.entries) == n + 1, (why, n, [e.meta["label"] for e in h.entries])
            runtime._goto_history(h, n, True)
            same(a, back, (why, "back"))
            runtime._goto_history(h, n + 1, True)
            same(a, end, (why, "forward"))


def test_edits_made_before_everything_is_switched_on_are_a_step():
    """An object or a file not recorded fully is opened; in Edit Mode, after an edit, "Record everything" is switched on.
    The mesh was read before the edit: reading it again there would take the edit in."""
    for way in ("object", "preference", "two", "second", "another mesh"):
        for strokes in (0, 2):
            edited_then_switched_on(way, strokes)


def test_an_edit_on_an_object_the_slider_brought_back_is_one_step():
    """Tab right after the slider brought the object back, an edit, Tab again."""
    H.fresh()
    with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
        datarec.set_tracked(bpy.context.scene, True)
        bpy.context.scene.hindsight.use_global = True
        datarec.finish_operation("Start")
        bpy.ops.mesh.primitive_cube_add()
        name = bpy.context.object.name
        datarec.finish_operation("Add Cube")
        bpy.ops.object.delete()
        datarec.finish_operation("Delete")
        runtime.goto(bpy.context, 1)
        a = bpy.data.objects[name]
        was = look(a)
        H.enter(a, "EDIT")
        datarec.finish_operation("Tab")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.translate(value=(0, 0, 0.5))
        datarec.finish_operation("Move")
        bpy.ops.object.mode_set(mode="OBJECT")
        looked()
        datarec.finish_operation("Nothing")
        h, now = runtime.history_of(a), look(a)
        assert h is not None and len(h.entries) == 1, h and [e.meta["label"] for e in h.entries]
        runtime._goto_history(h, 0, True)
        same(a, was, "back")
        runtime._goto_history(h, 1, True)
        same(a, now, "forward")


def test_an_object_switched_off_gets_no_step():
    H.fresh()
    with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
        a = H.make_mesh(300, name="A")
        bpy.context.view_layer.objects.active = a
        bpy.ops.hindsight.record_everything(on=True)
        moved(a)
        h = runtime.history_of(a)
        count = len(h.entries)
        assert count and h.enabled
        runtime.turn_off(bpy.context, a)
        assert not h.enabled
        moved(a)
        a.data.vertices[0].co.x += 1
        a.data.update()
        datarec.finish_operation("Off")
        assert len(h.entries) == count, [e.meta["label"] for e in h.entries]


def test_an_edit_right_after_the_object_got_another_mesh_is_a_step():
    """Another mesh is chosen, then Tab at once: nothing had looked at the new mesh before the edit."""
    H.fresh()
    with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
        a = H.make_mesh(300, name="A")
        bpy.context.view_layer.objects.active = a
        bpy.ops.hindsight.record_everything(on=True)
        moved(a)
        h = runtime.history_of(a)
        count, was = len(h.entries), look(a)
        a.data = H.make_mesh(400, name="O").data
        bpy.context.view_layer.objects.active = a
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.transform.translate(value=(0, 0, 0.5))
        looked()
        bpy.ops.object.mode_set(mode="OBJECT")
        looked()
        now = look(a)
        assert len(h.entries) > count, "the edit is no step"
        runtime._goto_history(h, count, True)
        same(a, was, "back")
        runtime._goto_history(h, len(h.entries), True)
        same(a, now, "forward")


def test_a_mesh_taken_over_in_edit_mode_from_a_deleted_object():
    """B uses A's mesh (as a linked duplicate, or by Link Object Data over a mesh with a step of its own) and A is
    deleted while B is in Edit Mode: B's edit is a step, and every step can be shown."""
    ops = bpy.ops

    def lifted(z):
        ops.mesh.select_all(action="SELECT")
        ops.transform.translate(value=(0, 0, z))
        looked()

    def mode(to):
        ops.object.mode_set(mode=to)
        looked()

    def pick(*obs):
        ops.object.select_all(action="DESELECT")
        for o in obs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = obs[-1]

    def ended(label):
        runtime.check_mode_transition()
        datarec.finish_operation(label)
        looked()
    for own, off, before in itertools.product((True, False), repeat=3):
        why = f"own mesh {own}, switched off {off}, edited before the delete {before}"
        H.fresh()
        with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
            ops.hindsight.record_file(on=True)
            looked()
            a = H.make_mesh(300, name="A")
            ended("Add A")
            if own:
                b = H.make_mesh(400, name="B")
                ended("Add B")
                shapes = [look(b)]
                pick(b)
                mode("EDIT")
                lifted(0.2)
                mode("OBJECT")
                shapes.append(look(b))
                pick(b, a)
                ops.object.make_links_data(type="OBDATA")
                ended("Link Object Data")
            else:
                pick(a)
                ops.object.duplicate(linked=True)
                b, shapes = bpy.context.object, []
                ended("Duplicate Linked")
            assert b.data == a.data, why
            pick(b)
            taken = look(b)
            if off:
                runtime.turn_off(bpy.context, b)
            mode("EDIT")
            if before:
                lifted(0.3)
            bpy.data.objects.remove(a)
            ended("Delete")
            lifted(0.5)
            mode("OBJECT")
            if off:
                runtime.turn_on(bpy.context, b)
                looked()
            end, h = look(b), runtime.history_of(b)
            assert h is not None and h.entries, (why, "no step")
            count = len(h.entries)
            seen = {}
            for at in range(count, -1, -1):
                runtime._goto_history(h, at, True)
                assert h.cursor == at, (why, at, h.cursor)
                seen[at] = look(b)
            for at, want in enumerate(shapes or [taken]):
                H.assert_same(seen[at][0], want[0], f"{why}: back at {at}")
            if own and not off and not before:
                H.assert_same(seen[count - 1][0], taken[0], why + ": before the edit")
            runtime._goto_history(h, count, True)
            same(b, end, why + ": forward")


def test_a_step_found_damaged_on_the_way_to_the_end():
    """What is in the file goes after the steps ahead (always), and one of them turns out to be damaged: all of them stay.
    With a change it goes behind them and that is said; with none there is no wall and nothing is said."""
    for change in (True, False):
        BAD.clear()
        H.fresh()
        h = A.waiting("A", 2)
        a = bpy.data.objects["A"]
        h.waits = None
        BAD.add(h.entries[3].seq)
        h.entries[3].step = None
        before = [e.seq for e in h.entries]
        if change:
            a.data.vertices[0].co.z += 5
            a.data.update()
        now, said = H.snapshot(a), []
        with mock.patch.object(runtime, "tell", said.append):
            runtime.commit_paused(h, runtime.OUTSIDE_LABEL, True)
        BAD.clear()
        assert [e.seq for e in h.entries][:5] == before, (change, "steps are gone")
        assert (h.cursor, len(h.entries)) == ((7, 7) if change else (2, 5)), (change, h.cursor, len(h.entries))
        assert len(said) == change, (change, said)
        H.assert_same(H.snapshot(a), now)


def test_the_first_mesh_change_of_an_object_the_slider_brought_back_is_a_step():
    """An operator given the object by name (an add-on's button), or a quick click on it first: nothing had looked yet
    who records the mesh that came back."""
    for steps in (0, 2):
        for selected in (False, True):
            H.fresh()
            with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
                datarec.set_tracked(bpy.context.scene, True)
                bpy.context.scene.hindsight.use_global = True
                datarec.finish_operation("Start")
                bpy.ops.mesh.primitive_cube_add()
                name = bpy.context.object.name
                datarec.finish_operation("Add Cube")
                for op in (bpy.ops.object.shade_smooth, bpy.ops.object.shade_flat)[:steps]:
                    op()
                    datarec.finish_operation("Shade")
                bpy.ops.object.delete()
                datarec.finish_operation("Delete")
                runtime.goto(bpy.context, 1 + steps)
                a = bpy.data.objects[name]
                was = look(a)
                if selected:
                    a.select_set(True)
                    bpy.context.view_layer.objects.active = a
                    bpy.ops.object.shade_smooth()
                else:
                    with bpy.context.temp_override(object=a, active_object=a, selected_objects=[a], selected_editable_objects=[a]):
                        bpy.ops.object.shade_smooth()
                now = look(a)
                datarec.finish_operation("Mine")
                h = runtime.history_of(a)
                assert h is not None and [e.step.label for e in h.entries] == ["Shade"] * steps + ["Mine"], (steps, selected, h)
                runtime._goto_history(h, steps, True)
                same(a, was, (steps, selected, "back"))
                runtime._goto_history(h, steps + 1, True)
                same(a, now, (steps, selected, "forward"))
                datarec.finish_operation("Nothing")
                assert len(h.entries) == steps + 1, "a step nobody made"


def test_an_edit_made_while_off_on_a_mesh_taken_over_in_edit_mode_is_a_step():
    """#643: a linked copy that isn't recorded is in Edit Mode when the other object gets another mesh: what was
    edited while it was off is a step once it is recorded again, and going back shows the mesh from before"""
    with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
        H.fresh()
        a = H.make_mesh(300, name="A")
        b = a.copy()
        bpy.context.collection.objects.link(b)
        other = H.make_mesh(400, name="C")
        bpy.ops.hindsight.record_file(on=True)
        looked()
        bpy.ops.object.select_all(action="DESELECT")
        b.select_set(True)
        bpy.context.view_layer.objects.active = b
        b.location.x += 1
        datarec.finish_operation("Move")
        runtime.turn_off(bpy.context, b)
        was = look(b)
        bpy.ops.object.mode_set(mode="EDIT")
        for lift in (.5, .25):
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.transform.translate(value=(0, 0, lift))
            looked()
            a.data = other.data
            looked()
        bpy.ops.object.mode_set(mode="OBJECT")
        looked()
        now = look(b)
        runtime.turn_on(bpy.context, b)
        looked()
        h = runtime.history_of(b)
        assert [e.step.label for e in h.entries] == ["Move", "Changes While Off"], h.entries
        runtime._goto_history(h, 1, True)
        same(b, was, "back")
        runtime._goto_history(h, 2, True)
        same(b, now, "forward")


def test_a_step_from_a_newer_version_in_the_file_and_a_crash():
    """#671 with #643: one of A's four saved steps can't be read. After a crash A stands where it stood, or as far as it can be read."""
    read = persist._entry
    for bad, at, stands in ((4, 2, 1), (3, 1, 2)):
        path = B.crashes(f"newer_{bad}", f"sB sA sA sA sA {at} save")
        with open(path + ".state", "rb") as fh:
            saved, known = pickle.load(fh)

        def entry(blob, meta, crc, *rest, seq=saved["A"][bad - 1]):
            if meta and meta.get("seq") == seq:
                blob = as_encoding(blob[:])
                crc = crc32(blob)
            return read(blob, meta, crc, *rest)
        with mock.patch.object(persist, "_entry", entry), mock.patch.object(persistence, "bpy", B.Window()), \
                mock.patch.object(persistence, "_left", lambda: None):
            T.opened(path)
            a, b = (bpy.data.objects[n] for n in "AB")
            h = runtime.history_of(a)
            assert (h.cursor, h.reach()[1], h.held()) == (at, bad - 1, True), (bad, h.cursor, h.reach())
            bpy.context.view_layer.objects.active = a
            if bad == 4:                    # back to the first step, then a stroke on another object
                runtime.goto(bpy.context, 1)
                stroke(b)
            else:                           # a stroke: it goes behind them all
                stroke(a)
            was = B.state()
            persistence.current_journal().flush()
            T.opened(path)                  # after a crash
            a, note = bpy.data.objects["A"], " | ".join(str(n[1]) for n in runtime.load_notes)
            h = runtime.history_of(a)
            print("SAY", bad, B.state() == was, len(was["A"]), h.cursor, h.reach(), h.held(), note, flush=True)
            assert B.state() == was and was["A"][:4] == saved["A"], (bad, "cut", B.state(), was, saved)
            assert (h.cursor, h.held()) == (stands, True), (bad, "stands at", h.cursor, h.reach())
            H.assert_same(H.snapshot(a), known[was["A"][stands - 1]], f"{bad}: where it stood, or as far as it can be read")
            assert bad == 4 or "1 unsaved step of 'A' was kept" in note, (bad, note)


def test_a_crash_right_after_steps_could_not_be_shown():
    """#628 with #671: no memory for the steps that came back, so A went back to the save. After the next crash they are shown."""
    path = B.crashes("short_twice", "sA save sA sA")
    with open(path + ".state", "rb") as fh:
        was, known = pickle.load(fh)
    play, failed = runtime._goto_history, []

    def once(h, at, *rest):
        if failed:
            return play(h, at, *rest)
        failed.append(at)
        play(h, h.cursor + 1, *rest)
        raise MemoryError
    with mock.patch.object(persistence, "bpy", B.Window()), mock.patch.object(persistence, "_left", lambda: None):
        with mock.patch.object(runtime, "_goto_history", once):
            T.opened(path)
        h = runtime.history_of(bpy.data.objects["A"])
        assert failed == [3] and h.cursor == 1 and h.stuck is not None, (failed, h.cursor, h.stuck)
        persistence.current_journal().flush()
        T.opened(path)
    a, note = bpy.data.objects["A"], " | ".join(str(n[1]) for n in runtime.load_notes)
    h = runtime.history_of(a)
    print("SAY", h.cursor, len(h.entries), note, flush=True)
    assert B.state()["A"] == was["A"] and h.cursor == 3, (B.state(), was, h.cursor)
    H.assert_same(H.snapshot(a), known[was["A"][2]], "where it stood")
    assert "2 unsaved steps were brought back" in note, note


if __name__ == "__main__":
    only = sys.argv[1] if sys.argv[0].endswith(".py") and len(sys.argv) > 1 else ""
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn) and only in name:
                H.run(fn)
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    H.finish()
