"""#637: the slider goes back past the saved state, a new stroke is made, and Blender closes unexpectedly. However often that
happens, the file comes back as it was: the new stroke is there as the last step, and so is every step that was ahead (Choice 19).
"later" before a stroke is the record of a version before that, in which the stroke replaced them: it is read as it always was.
Real processes: the children are the person's Blender and are killed; this one opens the file afterwards."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import errno
import pickle

import bpy
import tests.harness as H
from hindsight.bl import datarec, persistence, runtime
from hindsight.core import globaltl, journal, persist
from tests import t1_gate_lib as L
from tests import test_bl_first_crash as F
from tests import test_bl_recovery as R
from tests.test_bl_two_blenders import forget, kill, say, wait_for

NAMES = "A", "B"


def state():
    out = {}
    for name in NAMES:
        ob = bpy.data.objects.get(name)            # None: joined into the other
        h = runtime.history_of(ob) if ob else None
        out[name] = [e.seq for e in h.entries] if h is not None else []
    return out


def child(path, ops):
    """ops, one word each: sA a stroke on A, 0 or 12 the slider, save, global, cut (killed before the step after it), full (no room
    on the disk for the next cut), oldcut (killed as an older version was, between the cut and its new stroke), nostep (none for the next step), norec (none for
    anything) until room, later (Delete later steps), undo (Ctrl+Z), track (every object is recorded), made ("Undo in Blender" is the last step), leave (closed without saving; a script), close (the same by a person), new (File > New by a person)."""
    R.setup()
    known = {}
    if os.path.exists(path):
        bpy.ops.wm.open_mainfile(filepath=path)
        with open(path + ".state", "rb") as fh:
            known = pickle.load(fh)[1]
    else:
        for name in NAMES:
            H.make_mesh(1500, name=name)
    seed = 10 + 10 * len(known)
    for op in ops.split():
        if op == "global":
            runtime.set_global(bpy.context, True)
        elif op == "save":
            bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.wm.save_as_mainfile(filepath=path)
        elif op == "cut":
            append = journal.Journal.append

            def gone(self, rtype, header, payload=b""):
                if rtype != "STEP":
                    return append(self, rtype, header, payload)
            journal.Journal.append = gone
        elif op == "backonly":            # killed when "Back to step N" is written and the change after it isn't
            put, seen = journal.Journal.append, []

            def only_back(self, rtype, header, payload=b""):
                if rtype == "STEP" and seen:
                    return
                if rtype == "STEP":
                    seen.append(1)
                return put(self, rtype, header, payload)
            journal.Journal.append = only_back
        elif op == "delB":
            bpy.ops.object.mode_set(mode="OBJECT")
            for o in bpy.data.objects:
                o.select_set(o.name == "B")
            bpy.context.view_layer.objects.active = bpy.data.objects["B"]
            bpy.ops.object.delete()
            L.tick_like("delete")
        elif op in ("full", "nostep"):
            add = journal.Journal.append

            def no_room(self, rtype, header, payload=b"", full="TRUNC" if op == "full" else "STEP"):
                if rtype == full:
                    journal.Journal.append = add
                    raise OSError(errno.ENOSPC, "No space left on device")
                return add(self, rtype, header, payload)
            journal.Journal.append = no_room
        elif op == "norec":
            write = journal.Journal.append

            def none(self, rtype, header, payload=b""):
                raise OSError(errno.ENOSPC, "No space left on device")
            journal.Journal.append = none
        elif op == "room":
            journal.Journal.append = write
        elif op == "both":                # one operation on A and B
            for name in NAMES[:2]:
                bpy.data.objects[name].location.x += 1
            bpy.context.view_layer.update()
            runtime._tick_once()
            datarec.tick()
        elif op == "later":
            assert H.old_cut(runtime.history_of(bpy.data.objects["A"])), "nothing deleted"
        elif op == "oldcut":
            h = runtime.history_of(bpy.data.objects["A"])
            runtime._journal("TRUNC", {"hist": h.uid, "keep": h.cursor})
        elif op == "past":
            assert runtime.delete_past(bpy.context, bpy.data.objects["A"]), "nothing deleted"
        elif op == "clearA":
            runtime.reset_history(bpy.context, bpy.data.objects["A"])
        elif op == "pickA":
            bpy.ops.object.mode_set(mode="OBJECT")
            bpy.context.view_layer.objects.active = bpy.data.objects["A"]
        elif op == "joinA":               # B into A
            for o in bpy.data.objects:
                o.select_set(o.name in "AB")
            bpy.context.view_layer.objects.active = bpy.data.objects["A"]
            bpy.context.view_layer.update()
            runtime._tick_once()
            bpy.ops.object.join()
            bpy.context.view_layer.update()
            runtime._tick_once()
        elif op == "clear":
            runtime.reset_history(bpy.context, bpy.data.objects["B"])
        elif op == "undo":
            bpy.ops.ed.undo()
        elif op == "far":                 # Blender's undo brings a place that no step has
            ob = bpy.data.objects["A"]
            runtime.before_undo()
            for v in list(ob.data.vertices)[:40]:
                v.co *= 1.37
            ob.data.update()
            runtime.on_undo()
            n = len(runtime.history_of(ob).entries)
            runtime._tick_once()
            datarec.tick()
            assert len(runtime.history_of(ob).entries) == n, "the undo made a step"
            assert runtime.obj_uid(ob) in datarec._SHOWN, "nothing holds what the undo brought"
            shown = H.snapshot(ob)
        elif op == "track":
            L.track_all()
        elif op == "made":
            last = runtime.history_of(bpy.data.objects["A"]).entries[-1]
            assert last.meta.get("label") == "Undo in Blender", last.meta
            known[last.seq] = shown
        elif op == "leave":
            persistence._left()
        elif op in ("close", "new"):
            was, persistence.bpy = state(), Window()
            persistence._left() if op == "close" else bpy.ops.wm.read_homefile(use_empty=True)
            persistence.bpy = bpy
        elif op.isdigit():
            runtime.goto(bpy.context, int(op))
        else:
            ob = bpy.data.objects[op[1]]
            if bpy.context.view_layer.objects.active is not ob:
                if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                bpy.context.view_layer.objects.active = ob
            H.enter(ob, "SCULPT")
            seed += 1
            R.stroke(ob, seed, known)
            if op[0] == "o":
                bpy.ops.object.mode_set(mode="OBJECT")
        if "undo" in ops and op != "undo":
            bpy.ops.ed.undo_push(message=op)
    with open(path + ".state", "wb") as fh:
        pickle.dump((was if ops.endswith("new") else state(), known), fh)
    if not ops.endswith("new"):
        persistence.current_journal().flush()
    say(path + ".ready")
    F.time.sleep(100)                  # killed long before; never left behind


def crashes(tag, *sessions):
    path = F.new(tag)
    for ops in sessions:
        forget(path + ".ready")
        p = F.python(os.path.abspath(__file__), "child", path, ops)
        wait_for(path + ".ready", p)
        kill(p, path)
    return path


class Window:
    """bpy as persistence sees it with a window; there, the steps are shown in a timer (show_recovered)."""
    app = type("app", (), {"background": False, "__getattr__": lambda self, k: getattr(bpy.app, k)})()

    def __getattr__(self, k):
        return getattr(bpy, k)


def opened(path):
    left, show = persistence._left, runtime.show_recovered

    def was_background():               # the file before this one is left as what it was opened in
        persistence.bpy = bpy
        left()
        persistence.bpy = Window()
    persistence._left, persistence.bpy = was_background, Window()
    shown = []
    runtime.show_recovered = shown.append
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    finally:
        persistence.bpy, persistence._left, runtime.show_recovered = bpy, left, show
    return shown


def test_a_script_gets_the_file_as_saved_and_the_steps_wait():
    path = crashes("script", "sA sA sA save 1 sA")
    with open(path + ".state", "rb") as fh:
        was, known = pickle.load(fh)
    ob = lambda: bpy.data.objects["A"]
    bpy.ops.wm.open_mainfile(filepath=path)                 # in the background: a render
    H.assert_same(H.snapshot(ob()), known[3], "as saved")
    h = runtime.history_of(ob())
    assert state()["A"] == [1, 2, 3, 4, 5] and h.cursor == h.waits_at() == 3, (state(), h.cursor, h.waits_at())
    opened(path)                                            # then in a window
    assert state() == was, (state(), was)
    path = crashes("script_saves", "sA sA sA save 1 sA")
    with open(path + ".state", "rb") as fh:
        was, known = pickle.load(fh)
    bpy.ops.wm.open_mainfile(filepath=path)
    bpy.ops.wm.save_mainfile()                              # a script saves: the scene as it was, after the new stroke
    H.assert_same(H.snapshot(ob()), known[3], "as saved, by the script")
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(ob())
    assert state() == was and h.cursor == h.waits_at() == 3, f"a script's save makes no step: {state(), h.cursor, h.waits_at()}"
    H.assert_same(H.snapshot(ob()), known[3], "opened again")
    assert walked(known, "the new stroke, and the Back before it") == 2


def test_a_history_a_script_cleared_after_a_crash_stays_cleared():
    path = crashes("script_clears", "sA sA sA save 1 sA")
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = lambda: bpy.data.objects["A"]
    as_saved = H.snapshot(ob())
    runtime.reset_history(bpy.context, ob())
    bpy.ops.wm.save_mainfile()
    assert state()["A"] == [], state()
    H.enter(ob(), "SCULPT")
    R.stroke(ob(), 50, known := {})
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.save_mainfile()
    was = state()["A"]
    assert len(was) == 1, was
    bpy.ops.wm.open_mainfile(filepath=path)
    assert state()["A"] == was, (state(), was)
    H.assert_same(H.snapshot(ob()), known[was[0]], "the stroke after it")
    runtime._goto_history(runtime.history_of(ob()), 0, True)
    H.assert_same(H.snapshot(ob()), as_saved, "opened again")


def back(path, want=None, slider=None):
    """The file, opened again in a window, has the steps it had, each with its shape."""
    with open(path + ".state", "rb") as fh:
        was, known = pickle.load(fh)
    opened(path)
    assert state() == (want or was), f"{state()}, before the crash {was}"
    assert not R.notes(), R.notes()
    if slider is not None:
        assert runtime.history_of(bpy.data.objects["A"]).stood == state()["A"][slider - 1]
    for name in NAMES:
        ob = bpy.data.objects[name]
        h = runtime.history_of(ob)
        for i in range(len(h.entries) if h is not None else 0, 0, -1):
            runtime._goto_history(h, i, True)
            if h.entries[i - 1].seq in known:       # else "Undo in Blender", or a stroke on what the undo brought
                H.assert_same(H.snapshot(ob), known[h.entries[i - 1].seq], f"{name} at {i}")


def every_step():
    return {e.seq: (e.meta.get("label"), e.kind) for h in runtime.reg().all() for e in h.entries}


def backs_of(h):
    """The name of every Back and the place its number leads to."""
    return [(e.meta["label"], globaltl.cursor_at(h, k, i)) for i, e in enumerate(h.entries) if (k := globaltl.back_number(e)) is not None]


def walked(known, tag):
    """Every step shows its shape, a "Back to step N" the one of N, and going there changes no step. How many Backs were seen."""
    was, backs = every_step(), 0
    for name in [n for n in NAMES if n in bpy.data.objects]:
        ob, h = bpy.data.objects[name], runtime.history_of(bpy.data.objects[name])
        n = len(h.entries) if h is not None else 0
        if n:
            runtime._goto_history(h, 0, True)
        start = H.snapshot(ob)
        for i in (*range(n, 0, -1), *range(1, n + 1)):
            runtime._goto_history(h, i, True)
            e, want = h.entries[i - 1], None
            if (k := globaltl.back_number(e)) is not None:
                at, backs = globaltl.cursor_at(h, k, i - 1), backs + 1
                want = known.get(h.entries[at - 1].seq) if at else start
            else:
                want = known.get(e.seq)
            if want is not None:
                H.assert_same(H.snapshot(ob), want, f"{tag}: {name} at {i}")
            runtime._tick_once(); datarec.tick()
    assert every_step() == was, (tag, "the slider changed the steps")
    return backs


def test_the_place_gone_back_to_after_a_crash():
    """Killed after the Back and before the change, after both, after two Backs, after a delete while back: nothing is lost or
    made, each place is right, and it is after two more strokes, a save and a reopen too."""
    for tag, lost, *sessions in (("back_only", 1, "sA sA sA save 1 backonly sA"), ("back_both", 0, "sA sA sA save 1 sA"),
                                 ("back_unsaved", 0, "sA save sA sA 1 sA"), ("back_twice", 0, "sA sA sA save 1 sA 2 sA"),
                                 ("back_global", 0, "global sA sB sA save 1 sB"), ("back_delete", 0, "global track sA sB sB save 1 delB"),
                                 ("back_again", 0, "sA sA sA save 1 sA", "save 2 sA")):
        path = crashes(tag, *sessions)
        with open(path + ".state", "rb") as fh:
            was, known = pickle.load(fh)
        opened(path)
        got = state()
        assert got["A"] == was["A"][:len(was["A"]) - lost] and (got["B"] == was["B"] or tag == "back_delete"), (tag, was, got)
        if tag == "back_delete":      # the file opens as saved, B is there: its strokes, the Back, and the delete waits
            assert len(got["B"]) == 3 and "delete" in [x[0] for x in every_step().values()], (got, every_step())
        assert not R.notes(), (tag, R.notes())
        assert walked(known, tag) >= 2, (tag, "no Back place", every_step())
        ob = bpy.data.objects["A"]
        h = runtime.history_of(ob)
        runtime._goto_history(h, len(h.entries), True)
        before = every_step()
        bpy.context.view_layer.objects.active = ob
        H.enter(ob, "SCULPT")
        for seed in (90, 91):
            R.stroke(ob, seed, known)
        bpy.ops.object.mode_set(mode="OBJECT")
        now = every_step()
        assert {k: now.get(k) for k in before} == before and len(state()["A"]) == len(got["A"]) + 2, (tag, before, now)
        walked(known, tag + ", gone on")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        opened(path)
        assert every_step() == now, (tag, "reopened", now, every_step())
        walked(known, tag + ", reopened")
        print("ROW PASS", tag, [x[0] for x in now.values()], flush=True)


def test_a_stroke_after_the_slider_went_back():
    back(crashes("once", "sA sA sA sA save 0 sA"))


def test_opening_the_file_pushes_nothing_onto_blenders_undo():
    """With a file from the command line there is no undo stack yet while it loads: a push ends Blender."""
    path = crashes("no_push", "sA sA save 0 later sA")       # only an older version's cut makes it jump while it loads
    pushed, goto = [], runtime._goto_history

    def going(*a):
        pushed.append(datarec.push_undo())
        return goto(*a)
    runtime._goto_history, datarec.PUSH_IN_BACKGROUND[0] = going, True
    try:
        opened(path)
        assert pushed == [False], pushed
        assert datarec.push_undo(), "a jump after it goes onto Blender's undo as ever"
    finally:
        runtime._goto_history, datarec.PUSH_IN_BACKGROUND[0] = goto, False


def test_the_same_with_global_history_after_a_first_crash():
    back(crashes("twice", "global sA sA save sA sA", "save", "0 sA"))


def test_two_objects_with_global_history():
    back(crashes("objects", "global sA sB sA sB save 1 sA"))
    back(crashes("other", "global sA sA sB sB save 0 sB"))


def test_two_cuts_in_a_row_and_a_crash_after_each():
    back(crashes("cuts", "sA sA sA sA save 3 sA 1 sA sA", "2 sA", "0 sA sA"))


def test_back_on_the_slider_after_the_new_stroke():
    back(crashes("undone", "sA sA sA save 1 sA sA 1"))


def test_a_save_after_the_new_stroke():
    back(crashes("saved", "sA sA sA save 1 sA save", "0 sA"))


def test_a_crash_between_the_cut_and_the_new_stroke():
    path = crashes("between", "sA sA sA save", "1 cut sA")
    recs = journal.headers(persistence.journal_path(path, False))
    assert [r[0] for r in recs if r[0] in ("TRUNC", "STEP")] == [], f"nothing is cut any more: {recs}"
    back(path, {"A": [1, 2, 3], "B": []})
    back(crashes("between_old", "sA sA sA save", "1 oldcut"), {"A": [1, 2, 3], "B": []})
    path = crashes("between_unsaved", "sA save sA sA 1 cut sA")
    back(path, {"A": [1, 2, 3], "B": []})


def test_a_saved_step_stays_when_an_operation_lost_its_step_on_the_other_object():
    """#640: B's stroke has no room, so the operation on A and B that follows can't come back: A's saved steps stay, also
    after a save. All there, it replaces them."""
    path = crashes("operation", "track sB sA sA save 1 nostep sB both")
    with open(path + ".state", "rb") as fh:
        was = pickle.load(fh)[0]
    opened(path)
    got = state()
    assert len(was["A"]) == 2 and got["A"][0] == was["A"][0] and len(got["A"]) == 2 and got["A"][1] < was["B"][1], (was, got)
    assert got["B"] == was["B"][:1] and R.notes(), (was, got, R.notes())
    bpy.ops.wm.save_as_mainfile(filepath=path)
    opened(path)
    assert state() == got, (state(), got)
    path = crashes("own_step", "sB sA sA save 1 nostep sA sB")          # its cut is written, its step has no room; B's has
    with open(path + ".state", "rb") as fh:
        was = pickle.load(fh)[0]
    opened(path)
    assert state() == {"A": [2, 3], "B": was["B"]} and R.notes(), (was, state(), R.notes())
    back(crashes("operation_whole", "track sB sA sA save 1 both"))


def test_deleting_the_later_steps_is_kept():
    back(crashes("later", "sA sA sA save 1 later"))
    back(crashes("later_stroke", "sA sA sA save 2 later 1 sA", "0 later"))


def test_deleting_the_later_steps_then_ctrl_z_a_save_or_again():
    back(crashes("later_undo", "sA sA sA save 1 later undo"))
    back(crashes("later_save", "sA sA sA save 1 later save", "sA"))
    back(crashes("later_twice", "sA sA sA sA save 3 later", "2 later"))


def test_deleting_the_later_steps_then_a_stroke_by_a_script():
    path = crashes("later_script", "sA sA sA save 1 later", "sA")       # the second: in the background, on the shape as saved
    with open(path + ".state", "rb") as fh:
        was = pickle.load(fh)[0]["A"]
    assert was == [1, 4], f"after what was left when Blender crashed comes the script's stroke, nothing else: {was}"
    back(path)


def test_a_script_goes_back_among_the_files_steps_then_a_stroke():
    path = crashes("script_jump", "sA sA sA save 1 sA", "2 sA")
    with open(path + ".state", "rb") as fh:
        was, known = pickle.load(fh)
    was = was["A"]
    assert was == [1, 2, 3, 4, 5, 6, 7], f"a saved step or the stroke made before Blender crashed is gone or not in its place: {was}"
    back(path)
    assert walked(known, "script_jump") == 4        # a Back before each of the two strokes


def test_the_steps_that_wait_begin_with_the_first_stroke_after_going_back():
    """A save writes that place down (persist, "waits"): one further on, or none, and a later change cuts off what waits."""
    bpy.ops.wm.open_mainfile(filepath=crashes("first_waits", "sA sA sA save 1 sA sA"))
    h = runtime.history_of(bpy.data.objects["A"])
    assert state()["A"] == [1, 2, 3, 4, 5, 6] and h.waits_at() == h.cursor == 3, (state(), h.waits_at(), h.cursor)
    bpy.ops.wm.open_mainfile(filepath=crashes("first_waits_old", "sA sA sA save 1 later sA sA"))
    h = runtime.history_of(bpy.data.objects["A"])
    runtime.branch_in_memory(h)
    assert state()["A"] == [1, 4, 5] and h.waits_at() == h.cursor == 1, (state(), h.waits_at(), h.cursor)


def test_strokes_that_could_not_come_back_are_not_shown_as_back():
    path = crashes("not_back", "sA sA sA save 1 later sA")          # an older version's: its stroke needs a jump
    jump = runtime._goto_history

    def no_memory(*_a):
        raise MemoryError("no memory")
    runtime._goto_history = no_memory
    try:
        shown = opened(path)
    finally:
        runtime._goto_history = jump
    assert state()["A"] == [1, 2, 3] and not shown and R.notes(), (state(), shown, R.notes())
    assert any("It was made after going back past the last save" in n for n in R.notes()), R.notes()
    path = crashes("not_deleted", "sA sA sA save 1 later")          # no step was lost, so none is said to be
    runtime._goto_history = no_memory
    try:
        opened(path)
    finally:
        runtime._goto_history = jump
    assert state()["A"] == [1, 2, 3] and not any("could not be brought back" in n for n in R.notes()), (state(), R.notes())


def test_the_last_step_of_the_session_before_is_gone_since():
    path = crashes("gone_since", "sA save sA")
    assert opened(path) and not R.notes(), R.notes()
    persistence.current_journal().flush()
    record = persistence.journal_path(path, False)
    recs = [r[:3] for r in journal.headers(record, True)]
    H.fresh()
    recs.remove([r for r in recs if r[0] == "STEP"][-1])
    forget(record)
    j = journal.Journal(record)
    for r in recs:
        j.append(*r)
    j.flush()
    j.close()
    opened(path)
    assert state()["A"] == [1] and R.notes(), f"a step is gone and nobody says so: {state()}, {R.notes()}"


def test_no_room_on_the_disk_for_the_cut():
    back(crashes("full", "sA sA sA save 1 full sA sA"))


def test_a_history_cleared_whose_first_step_had_no_room():
    path = crashes("clear", "sA save sA norec sB room clear sB sA")
    with open(path + ".state", "rb") as fh:
        was = pickle.load(fh)[0]
    opened(path)
    assert (state()["A"], state()["B"]) == (was["A"], []), (state(), was)      # B's step stood on one that was never written
    assert any("could not be brought back" in n for n in R.notes()), R.notes()


def test_a_step_at_the_start_when_the_first_step_of_the_file_is_gone():
    path = crashes("start_gone", "sA sA sA save nostep sA 0 sA")
    replay = persistence.persist.replay

    def damaged(reg, recs):              # as persist._put_history leaves a history whose first step can't be read
        for h in reg.all():
            if h.entries:
                h.entries, h.cursor, h.gone = h.entries[1:], h.cursor - 1, 1
        return replay(reg, recs)
    persistence.persist.replay = damaged
    try:
        opened(path)
    finally:
        persistence.persist.replay = replay
    assert state()["A"] == [2, 3], state()
    assert any("'A'" in n for n in R.notes()), R.notes()


def test_ctrl_z_after_the_new_stroke():
    back(crashes("ctrl_z", "sA sA sA save 1 sA sA undo"))


def test_ctrl_z_after_a_slider_move_and_a_stroke():
    back(crashes("ctrl_z_back", "sA sA sA save sA 1 sA undo"))


def test_ctrl_z_to_where_no_step_is_then_a_crash():
    """#1018: what the undo brought is in no step yet. Every step comes back, and none that nobody made."""
    back(crashes("quiet", "sA sA save sA far"))
    back(crashes("quiet_back", "sA sA sA save 1 sA far"))
    back(crashes("quiet_stroke", "sA sA sA save 1 sA far sA"))


def test_a_crash_with_the_slider_in_the_past_after_undo_in_blender():
    back(crashes("undo_in_blender", "track oA oA save oA far 1 made"), slider=1)
    back(crashes("undo_in_blender_later", "track oA oA save oA far 1 made oB"), slider=1)


def test_a_save_and_another_branch_below_it():
    back(crashes("saved_twice", "sA sA sA save 1 sA sA save 1 sA"))


def test_closed_without_saving_stays_that_after_a_script_read_the_file():
    for tag, *ops in (("left_read", "sA save sA leave"), ("left_read_branch", "sA sA sA save 1 sA leave"),
                      ("left_killed", "sA save sA leave", ""), ("left_jumped", "sA sA save sA leave", "1 leave")):
        path = crashes(tag, *ops)               # the second: a script that is killed, one that moves the slider
        F.time.sleep(1)                                     # Windows lets go of a killed process's record a moment later
        bpy.ops.wm.open_mainfile(filepath=path)             # in the background: a render
        assert not opened(path), f"{ops}: steps the person didn't save were played as after a crash"


def test_closed_without_saving_opens_as_saved_with_the_slider_in_the_middle():
    """#670: the saved steps ahead of the slider went for a stroke, or a deletion, that nobody saved. The file as saved, the
    slider where it stood; a stroke that nobody saved waits after the last step, wherever the slider was (at_the_end)."""
    wrong, saved = [], "sA sA sA 1 save "
    for tag, want, *ops in (
            ("plain", [1, 2, 3], ""), ("del", [1, 2, 3], "later"), ("stroke", [1, 2, 3, 4, 5], "sA"), ("two", [1, 2, 3, 4, 5, 6, 7, 8], "2 sA 1 sA sA"),
            ("below", [1, 2, 3, 4, 5, 6, 7], "2 sA 0 sA"), ("del_stroke", [1, 2, 3], "later sA"), ("at_the_end", [1, 2, 3, 4], "3 sA"),
            ("both", [1, 2, 3, 4, 6], "global sB sA"),               # 4: A stays as it is on screen while B gets its stroke
            ("again", [1, 2, 3, 4, 5, 6, 7], "sA", "sA"), ("again_del", [1, 2, 3], "sA", "later"),
            ("past", [1, 2, 3], "past"), ("past_ahead", [1, 2, 3], "3 past"), ("past_stroke", [1, 2, 3, 4, 5], "2 past sA"), ("clear", [1, 2, 3], "clearA"),
            ("clear_stroke", [1, 2, 3], "clearA sA"), ("past_clear", [1, 2, 3], "past clearA sA"), ("again_past", [1, 2, 3], "past", "clearA sA")):
        for how in ("leave", "close", "new"):
            path = crashes(f"mid_{tag}_{how}", *(f"{saved if not n else ''}{o} {how}" for n, o in enumerate(ops)))
            shown = opened(path)
            h = runtime.history_of(bpy.data.objects["A"])
            if (tag, how) == ("again_del", "leave"):
                want = [1, 2, 3, 4, 5]               # a script takes back only what it went on with itself
            if state()["A"] != want or h.cursor != 1 or shown:
                wrong.append((tag, how, state(), h.cursor, shown))
            with open(path + ".state", "rb") as fh:
                known = pickle.load(fh)[1]
            for i, e in enumerate(h.entries, 1):
                runtime.goto(bpy.context, i)
                if e.seq in known:
                    H.assert_same(H.snapshot(bpy.data.objects["A"]), known[e.seq], f"{tag} {how}: place {i}")
    print("RESULT closed: wrong", len(wrong), "of 51", wrong)
    assert not wrong, wrong


def test_closed_without_saving_two_objects_the_slider_at_0_and_a_join():
    """#670: what the file was saved with, of every object; after a kill the deletion counts."""
    wrong = []
    for tag, want, at, ops in (
            ("two", {"A": [1, 2, 3, 6, 7], "B": [4, 5]}, 1, "sA sA sA sB sB pickA 1 save sA past clear close"),
            ("zero", {"A": [1, 2, 3, 4, 5]}, 0, "sA sA sA 0 save sA close"), ("zero_del", {"A": [1, 2, 3]}, 0, "sA sA sA 0 save later sA sA close"),
            ("join_end", {"A": [1, 2], "B": [3, 4]}, 2, "sA sA sB sB pickA save joinA close"),
            ("join", {"A": [1, 2], "B": [3, 4]}, 1, "sA sA sB sB pickA 1 save joinA close"),
            ("join_clear", {"A": [1, 2], "B": [3, 4]}, 1, "sA sA sB sB pickA 1 save joinA clearA close"), ("join_script", {"A": [1, 2], "B": [3, 4]}, 1, "sA sA sB sB pickA 1 save joinA clearA leave"),
            ("killed", {"A": [2, 3, 4, 5, 6]}, 0, "sA sA sA sA 1 save 3 past sA")):
        path = crashes("asfile_" + tag, ops)
        opened(path)
        h, now = runtime.history_of(bpy.data.objects["A"]), state()
        if any(now[n] != w for n, w in want.items()) or h.cursor != at:
            wrong.append((tag, now, h.cursor))
        with open(path + ".state", "rb") as fh:
            known = pickle.load(fh)[1]
        if tag in ("two", "zero", "killed"):    # the stroke came after going back: one Back before it
            assert walked(known, tag) == 2, tag
        if tag == "killed":                     # the slider stood at step 3: its Back shows that one, also with steps 2 to 4 there again
            for i, k in enumerate((2, 3, 4, 3, 6), 1):
                runtime._goto_history(h, i, True)
                H.assert_same(H.snapshot(bpy.data.objects["A"]), known[k], f"killed: place {i}")
            assert backs_of(h) == [("Back to step 2", 2)], backs_of(h)
    print("RESULT as in the file: wrong", len(wrong), "of 8", wrong)
    assert not wrong, wrong


def test_a_crash_after_closing_without_saving_with_the_slider_in_the_middle():
    wrong = []
    for tag, want, *ops in (
            ("crash", [1, 2, 3, 4, 5], "sA"), ("crash_del", [1], "later"), ("then_b", [1, 2, 3, 4, 5], "sA close", "sB"),
            ("then_a", [1, 2, 3, 4, 5, 6, 7], "sA close", "3 sA"), ("then_mid", [1, 2, 3, 4, 5, 6, 7], "sA close", "sA"),
            ("script_after", [1, 2, 3, 4, 5, 6, 7], "sA", "sA leave"),
            ("past_then_0", [1, 2, 3, 4, 5], "3 past close", "0 sA"),
            ("past_then_a", [1, 2, 3, 4, 5, 6, 7], "past sA close", "3 sA"), ("crash_past", [2, 3], "past")):       # the last: a script ends only what it went on with itself
        path = crashes(f"mid_{tag}", "sA sA sA 1 save " + ops[0], *ops[1:])
        with open(path + ".state", "rb") as fh:
            was, known = pickle.load(fh)
        opened(path)
        if state()["A"] != want:
            wrong.append((tag, state(), was["A"]))
        backs = {"crash_del": 0, "crash_past": 0, "crash": 1, "then_b": 1, "past_then_0": 1}.get(tag, 2)       # one before each stroke made after going back
        if tag == "past_then_a":                # step 1 was the start when its first Back was made: that place shows step 1
            for i, k in enumerate((1, 2, 3, 1, 5, 3, 7), 1):
                runtime._goto_history(runtime.history_of(bpy.data.objects["A"]), i, True)
                H.assert_same(H.snapshot(bpy.data.objects["A"]), known[k], f"{tag}: place {i}")
            got = backs_of(runtime.history_of(bpy.data.objects["A"]))
            assert got == [("Back to step 1", 1), ("Back to step 3", 3)], got
        assert (n := walked(known, tag)) == 2 * backs, (tag, n)
    print("RESULT crash after: wrong", len(wrong), "of 9", wrong)
    assert not wrong, wrong


def test_a_branch_closed_without_saving_stays_away_after_a_later_crash():
    path = crashes("left_then_crash", "sB sA sA sA save 1 sA leave", "sB")      # the crash: work on B only
    opened(path)
    assert state()["A"] == [2, 3, 4, 5, 6], f"A's saved steps, or the stroke after them, went for one the person didn't save: {state()}"


def test_no_room_on_the_disk_for_the_new_stroke():
    for n, (ops, want) in enumerate((
            ("sA sA sA save 1 nostep sA sA", [1, 2, 3]), ("sA sA sA save 1 norec sA room sA", [1, 2, 3]),
            ("sA sA sA save 1 sA norec sA room sA", [1, 2, 3, 4, 5]), ("sA sA save nostep sA sA", [1, 2]),          # the last: #644
            ("sA save sA sA 1 norec sA room sA", [1, 2, 3]), ("sA sA sA save 1 norec sA room sB", [1, 2, 3]),
            ("sA sA sA save 1 norec sA room 0 sA", [1, 2, 3]))):       # comes after the lost one as well
        path = crashes(f"no_step{n}", ops)
        with open(path + ".state", "rb") as fh:
            known = pickle.load(fh)[1]
        opened(path)
        ob = bpy.data.objects["A"]
        h = runtime.history_of(ob)
        assert [e.seq for e in h.entries] == want, f"{ops}: {[e.seq for e in h.entries]}, not {want}"
        assert walked(known, ops) == 2 * (n == 2), ops
        assert R.notes(), f"{ops}: a stroke is missing and nothing says so ({R.notes()})"


def test_no_room_on_the_disk_for_the_record_that_the_branch_was_taken():
    append = journal.Journal.append
    for tag, ops in ("own", "sA sA sA save 1 sA"), ("global", "global sA sB sA sB save 2 sA sB"):
        path = crashes("no_mark_" + tag, ops)
        with open(path + ".state", "rb") as fh:
            known = pickle.load(fh)[1]

        def full(self, rtype, header, payload=b""):
            if header.get("branch"):
                journal.Journal.append = append
                raise OSError(errno.ENOSPC, "No space left on device")
            return append(self, rtype, header, payload)
        journal.Journal.append = full
        try:
            opened(path)
        finally:
            journal.Journal.append = append
        ob = bpy.data.objects["A"]
        bpy.context.view_layer.objects.active = ob
        for h in runtime.reg().all():                           # as the window shows them after a crash
            runtime._goto_history(h, len(h.entries), True)
        H.enter(ob, "SCULPT")
        R.stroke(ob, 77, known)
        want = [e.seq for e in runtime.history_of(ob).entries]
        persistence.drain_journal_writer()
        record = persistence.current_journal().path
        kept = {f: open(f, "rb").read() for f in (path, record)}
        H.fresh()                                               # the crash: both files as they were then
        for f, data in kept.items():
            with open(f, "wb") as fh:
                fh.write(data)
        opened(path)
        ob = bpy.data.objects["A"]
        h = runtime.history_of(ob)
        assert [e.seq for e in h.entries] == want, f"{tag}: {[e.seq for e in h.entries]}, not {want}"
        assert walked(known, tag), f"{tag}: no Back before the stroke made after going back"


def test_a_step_nobody_could_write_is_told_at_that_moment_and_once():
    path = crashes("told", "sA save sA")
    opened(path)
    ob, append, bar = bpy.data.objects["A"], journal.Journal.append, []
    bpy.context.view_layer.objects.active = ob
    H.enter(ob, "SCULPT")

    def full(*_a, **_k):
        raise OSError(errno.ENOSPC, "No space left on device")

    def stroke(seed, room):
        journal.Journal.append = append if room else full
        R.stroke(ob, seed, {})
        q = persistence._JW["q"]
        if q is not None:
            q.join()                        # not drain_journal_writer: nobody saves here
        runtime.tick()
        return [t for t in bar if "crash record (" in t]
    was, big = runtime.flash_status, persistence.BIG_RECORD[0]
    runtime.flash_status = lambda text, *_a: bar.append(text)
    try:
        for who, size in ("Blender itself", big), ("the helper", 1):
            persistence.BIG_RECORD[0] = size
            bar.clear()
            assert not stroke(1, True), f"{who}: told with room on the disk: {bar}"
            told = stroke(2, False)
            assert len(told) == 1 and "No space left on device" in told[0] and "Save the file" in told[0], f"{who}: {bar}"
            assert len(stroke(3, False)) == 1, f"{who}: told twice: {bar}"
            stroke(4, True)
            assert len(stroke(5, False)) == 2, f"{who}: full again after there was room, and nobody is told: {bar}"
            stroke(6, True)
    finally:
        runtime.flash_status, persistence.BIG_RECORD[0], journal.Journal.append = was, big, append


def test_a_record_an_older_hindsight_would_misread_says_so_to_it():
    """Older builds take "members" as a list: a number stops their reading, they keep the record and ask for an update (#637)."""
    wrote, was, write = [], dict(persistence._J), persistence._write

    class Record:
        closed, path = False, "none"

        def append(self, rtype, header, payload=b""):
            wrote.append((rtype, header))

        def flush(self, fsync=True):
            pass
    try:
        persistence._J.update(journal=Record(), lost={"h": 3}, told=True)
        persistence._write(Record(), "STEP", {"hist": "h", "at": 4, "s": "me"}, None)
        assert [(t, h.get("members")) for t, h in wrote] == [("META", persist.NEWER), ("STEP", None)], wrote
        persistence._write = lambda j, rtype, header, fn: wrote.append((rtype, header))
        persistence._on_journal("META", {"hist": "h", "branch": True})
        assert wrote[-1][1]["members"] == persist.NEWER, wrote[-1]
    finally:
        persistence._write = write
        persistence._J.clear()
        persistence._J.update(was)
    assert not isinstance(persist.NEWER, (list, tuple, str, dict))


if __name__ == "__main__":
    if "child" in sys.argv:
        child(*sys.argv[sys.argv.index("child") + 1:])
    else:
        only = sys.argv[1] if sys.argv[0].endswith(".py") and len(sys.argv) > 1 else ""     # in Blender itself these are its own options
        for name, fn in list(globals().items()):
            if name.startswith("test_") and only in name:
                H.run(fn)
        H.finish()
