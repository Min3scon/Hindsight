import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil
import tempfile

from types import SimpleNamespace as NS
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import datarec, runtime, persistence
from hindsight.core import persist
from hindsight.core.types import SETTINGS

C = bpy.context
TMP = tempfile.mkdtemp(prefix="hindsight_persist_")
V1_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "beta2", "folder", "scene.blend")
NAME = "Sculpty"


def setup(recovery="LAST_SAVED"):
    H.fresh()
    SETTINGS.crash_recovery = recovery
    runtime.missing_message[0] = None


def strokes(ob, seeds, states):
    for s in seeds:
        H.fake_stroke(ob, s, n=80)
        assert H.commit(ob) is not None, f"no step for seed {s}"
        states.append(H.snapshot(ob))


def sculpt_and_save(path, n=4):
    ob = H.make_mesh(1500, name=NAME)
    H.enter(ob, "SCULPT")
    states = [H.snapshot(ob)]
    strokes(ob, range(10, 10 + n), states)
    H.enter(ob, "OBJECT")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return states


def reopen(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects[NAME]
    return ob


def check_scrub(ob, states, order=None):
    H.enter(ob, "SCULPT")
    h = runtime.history_of(ob)
    order = order if order is not None else [0, 1, 2, 3, 4, 2, 4, 0, 3]
    for k in order:
        runtime.goto(C, k)
        assert h.cursor == k, (h.cursor, k)
        H.assert_same(H.snapshot(ob), states[k], f"goto {k}")


def roundtrip(tag):
    setup()
    path = os.path.join(TMP, f"rt_{tag}.blend")
    states = sculpt_and_save(path, 4)
    assert not os.path.isdir(persist.sidecar_dir(path)), "#48: a save writes no history folder"
    ob = reopen(path)
    assert runtime.missing_message[0] is None
    text = bpy.data.texts.get(persistence.TEXT_NAME)
    assert text is not None and text.use_fake_user
    assert not text.get("sidecar")                # #48: the history is in the .blend, in format 5 (#64)
    stored = H.stored_text(path)
    assert persistence.PARTS_PROP in stored and stored[persistence.DATA_PROP] == persist.STUB, list(stored)
    assert persistence.DATA_BIN_PROP not in stored, list(stored)        # nor a format 4 copy
    h = runtime.history_of(ob)
    assert h is not None, "history not restored"
    assert len(h.entries) == 4 and h.cursor == 4, (len(h.entries), h.cursor)
    H.assert_same(H.snapshot(ob), states[4], "loaded mesh")
    check_scrub(ob, states)
    return path, ob, states


def test_roundtrip():
    roundtrip("once")


def test_roundtrip_and_resave():
    path, ob, states = roundtrip("resave")
    # History persists across further sessions: continue sculpting, save again, reopen.
    runtime.goto(C, 4)
    strokes(ob, [99], states)
    H.enter(ob, "OBJECT")
    bpy.ops.wm.save_mainfile()
    ob = reopen(path)
    h = runtime.history_of(ob)
    assert len(h.entries) == 5 and h.cursor == 5, (len(h.entries), h.cursor)
    check_scrub(ob, states, [5, 0, 5, 3])


def test_missing_sidecar_message():
    # #48: no save writes a folder any more; a .blend V1 saved with its history in one (Save history:
    # next to the .blend, its default) still says when the folder is missing
    setup()
    moved = os.path.join(TMP, "renamed.blend")
    shutil.copy2(V1_FOLDER, moved)            # .blend renamed; its folder keeps the old name
    shutil.copytree(os.path.join(os.path.dirname(V1_FOLDER), "scene_hindsight"), os.path.join(TMP, "scene_hindsight"))
    bpy.ops.wm.open_mainfile(filepath=moved)
    ob = bpy.data.objects["S"]
    msg = runtime.missing_message[0]
    assert msg and "History folder missing" in msg, msg
    assert "renamed_hindsight" in msg, msg
    assert runtime.history_of(ob) is None
    assert any("History folder missing" in t for _s, t in runtime.warnings_for(C, ob))
    # deleted folder: same message
    path2 = os.path.join(TMP, "deleted.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path2)
    # #8 review: the folder's history was never read, so the .blend keeps pointing at a folder named after it
    assert "deleted_hindsight" in (runtime.missing_message[0] or ""), runtime.missing_message[0]
    shutil.copy2(V1_FOLDER, path2)            # the V1 file again, its folder gone
    bpy.ops.wm.open_mainfile(filepath=path2)
    assert "History folder missing" in (runtime.missing_message[0] or "")
    # a file that never had a sidecar shows nothing
    setup()
    path3 = os.path.join(TMP, "embedded_only.blend")
    sculpt_and_save(path3, 1)
    reopen(path3)
    assert runtime.missing_message[0] is None


def interrupted_session(recovery, tag):
    setup(recovery)
    path = os.path.join(TMP, f"crash_{tag}.blend")
    states = sculpt_and_save(path, 2)
    j = persistence.current_journal()
    assert j is not None and j.path == os.path.abspath(persistence.journal_path(path))
    assert [r[0] for r in j.read()] == ["SAVE"]
    ob = bpy.data.objects[NAME]
    H.enter(ob, "SCULPT")
    strokes(ob, [50, 51], states)            # unsaved work
    recs = [r[0] for r in persistence.current_journal().read()]
    assert recs.count("STEP") == 2 and recs[0] == "SAVE", recs
    H.enter(ob, "OBJECT")
    ob = reopen(path)                         # the session is abandoned without saving
    return path, ob, states


def test_crash_recovery_interrupted():
    path, ob, states = interrupted_session("INTERRUPTED", "int")
    h = runtime.history_of(ob)
    assert len(h.entries) == 4 and h.cursor == 2, (len(h.entries), h.cursor)
    H.assert_same(H.snapshot(ob), states[2], "mesh is the saved state")
    check_scrub(ob, states, [4, 2, 0, 3, 4, 1])
    # interrupted again (nothing saved since): recovered steps are still there
    H.enter(ob, "OBJECT")
    ob = reopen(path)
    h = runtime.history_of(ob)
    assert len(h.entries) == 4 and h.cursor == 2, (len(h.entries), h.cursor)
    check_scrub(ob, states, [4, 0])


def test_crash_recovery_last_saved():
    path, ob, states = interrupted_session("LAST_SAVED", "last")
    h = runtime.history_of(ob)
    assert len(h.entries) == 2 and h.cursor == 2, (len(h.entries), h.cursor)
    H.assert_same(H.snapshot(ob), states[2], "mesh is the saved state")
    assert [r[0] for r in persistence.current_journal().read()] == ["SAVE"], "fresh session journal"
    check_scrub(ob, states[:3], [0, 2, 1])


def test_opening_wakes_no_thread():
    # #448: Blender up to 5.0 can crash when another Python thread wakes before the opening is over
    setup()
    path = os.path.join(TMP, "threads.blend")
    sculpt_and_save(path)
    pk = runtime.packer
    q, pk._q = pk._q, type(pk._q)()       # the thread waits on q: what would have woken it stays in the new one
    pk._strong.clear()
    try:
        ob = reopen(path)
        assert runtime.history_of(ob).entries and pk._q.empty(), "the packer was woken while the file was opening"
        assert bpy.app.timers.is_registered(persistence._offer_idle_work)      # the re-packing comes after it
        persistence._offer_idle_work()
        assert not pk._q.empty(), "nothing left to re-pack: this test proves nothing"
        reopen(path)                          # a script opens many files in one turn: one timer, not one for each
        bpy.app.timers.unregister(persistence._offer_idle_work)
        assert not bpy.app.timers.is_registered(persistence._offer_idle_work), "a timer for every opening"
        runtime.packer = None                 # switched off before Blender's next turn
        persistence._offer_idle_work.__wrapped__()
    finally:
        pk._q, runtime.packer = q, pk


def test_journal_location_and_hook():
    setup()
    assert runtime.journal_hook is not None
    p1 = persistence.journal_path(os.path.join(TMP, "a.blend"))
    p2 = persistence.journal_path(os.path.join(TMP, "b.blend"))
    assert p1 != p2 and p1.endswith(".hsj") and len(os.path.basename(p1)) == 16 + 4
    untitled = persistence.journal_path("")
    ob = H.make_mesh(800, name=NAME)
    H.enter(ob, "SCULPT")
    strokes(ob, [7], [])
    j = persistence.current_journal()
    assert j is not None and j.path == os.path.abspath(untitled)
    assert [r[0] for r in j.read()] == ["META", "STEP"]
    H.enter(ob, "OBJECT")
    path = os.path.join(TMP, "named.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    assert not os.path.exists(untitled), "untitled journal removed once saved"
    persistence.unregister()
    assert runtime.journal_hook is None and persistence.current_journal() is None
    persistence.register()
    assert runtime.journal_hook is not None


def save_right_after(name, mode, change):
    """A save before the timer has recorded the last change (Ctrl+S right after it): its step is in the file, whether
    Blender's update for it has come or not. Weights and Edit Mode are in the window scenario quick_save: an operator
    called from a script isn't in Blender's list of operators, which is how an edit is noticed."""
    for updated in (True, False):
        case = f"{name}, Blender's update {'came' if updated else 'waits'}"
        setup()
        path = os.path.join(TMP, f"quick_{name}_{updated}.blend")
        ob = H.make_mesh(1500, name=NAME)
        datarec.set_tracked(ob, True)
        H.enter(ob, "SCULPT")
        strokes(ob, (1, 2), [])
        H.enter(ob, mode)
        datarec.flush_pending()
        bpy.context.view_layer.update()
        before = len(runtime.history_of(ob).entries)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        assert len(runtime.history_of(ob).entries) == before, f"{case}: a save alone is no step"
        change(ob)
        if updated:
            bpy.context.view_layer.update()
        else:
            persistence.on_save_pre()       # as Ctrl+S calls it: bpy.ops makes the update itself before it saves
            assert len(runtime.history_of(ob).entries) == before + 1, f"{case}: the step isn't there when Blender saves"
        bpy.ops.wm.save_mainfile()
        shape, place = H.snapshot(ob), tuple(ob.location)
        bpy.ops.wm.open_mainfile(filepath=path)
        ob = bpy.data.objects[NAME]
        h = runtime.history_of(ob)
        assert (len(h.entries), h.cursor) == (before + 1, before + 1), \
            f"{case}: {len(h.entries)} steps, at {h.cursor}, not {before + 1}"
        H.enter(ob, "OBJECT")
        H.assert_same(H.snapshot(ob), shape, case)
        assert tuple(ob.location) == place, case


def test_save_right_after_a_stroke():
    save_right_after("stroke", "SCULPT", lambda ob: H.fake_stroke(ob, 3, n=80))


def test_save_right_after_a_move():
    def move(ob):
        ob.location.x += 3
    save_right_after("move", "OBJECT", move)


def test_save_right_after_a_jump():
    """A stroke or a hiding, a jump and a save before the timer runs once (#500, #572): the change is a step before the
    jump, and neither the jump nor a save in the middle of the slider's drag makes another or cuts one."""
    for what, everyone, drag in ((w, e, d) for w in ("stroke", "hiding") for e in (False, True) for d in (False, True)):
        case = f"{what}, global {everyone}, {'a drag' if drag else 'a click'}"
        setup()
        bpy.context.scene.hindsight.use_global = everyone
        path = os.path.join(TMP, f"jump_{what}_{everyone}_{drag}.blend")
        ob = H.make_mesh(1500, name=NAME)
        datarec.set_tracked(ob, True)
        H.enter(ob, "SCULPT")
        strokes(ob, (1, 2), [])
        if what == "hiding":
            H.enter(ob, "OBJECT")
        datarec.flush_pending()
        bpy.ops.wm.save_as_mainfile(filepath=path)
        h = runtime.history_of(ob)
        old = [e.seq for e in h.entries]
        if what == "stroke":
            H.fake_stroke(ob, 3, n=80)
        else:
            ob.hide_set(True)
        shape, end = H.snapshot(ob), len(old) + 1
        if drag:
            runtime.begin_drag()
            with mock.patch.object(datarec, "_operation_running", lambda own=False: not own):   # the slider's own
                for pos in (2, 1):
                    runtime.goto(bpy.context, pos, final=False)
                    bpy.ops.wm.save_mainfile()
                    assert (len(h.entries), h.cursor) == (end, pos), f"{case}: saved in the drag: {len(h.entries)}, {h.cursor}"
        runtime.goto(bpy.context, 1)
        now = [e.seq for e in h.entries]
        assert (now[:-1], h.cursor) == (old, 1), f"{case}: the change isn't one step: {old}, {now}, at {h.cursor}"
        bpy.ops.wm.save_mainfile()
        datarec.flush_pending()
        assert ([e.seq for e in h.entries], h.cursor) == (now, 1), f"{case}: the save changed the steps: {now}, {len(h.entries)}"
        bpy.ops.wm.open_mainfile(filepath=path)
        ob, h = bpy.data.objects[NAME], runtime.history_of(bpy.data.objects[NAME])
        assert ([e.seq for e in h.entries], h.cursor) == (now, 1), f"{case}: opened again: {len(h.entries)}, {h.cursor}"
        runtime.goto(bpy.context, end)
        assert (len(h.entries), h.cursor) == (end, end), f"{case}: {len(h.entries)}, {h.cursor}"
        H.assert_same(H.snapshot(ob), shape, case)
        assert ob.hide_get() == (what == "hiding"), case


class HS_TEST_OT_session(bpy.types.Operator):
    """An add-on's operator that runs for the whole session."""
    bl_idname = "hs_test.session"
    bl_label = "Session"


def test_a_save_in_the_middle_of_a_drag_makes_no_step():
    """Half a stroke, half a move or half a jump is no step; an add-on's operator that runs all day doesn't keep a stroke out of the file."""
    real = datarec._operation_running

    def running(name):
        fake = NS(types=bpy.types, context=NS(window_manager=NS(windows=[NS(modal_operators=[NS(bl_idname=name)])])))

        def ask(own=False):
            with mock.patch.object(datarec, "bpy", fake):
                assert real(), f"{name}: the timer must wait for it"
                return real(own)
        return mock.patch.object(datarec, "_operation_running", ask)
    bpy.utils.register_class(HS_TEST_OT_session)
    try:
        for case, during, more in (
                ("a stroke", mock.patch.object(runtime, "stroke_running", lambda: True), 0),
                ("Hindsight's own jump", runtime.suspended(), 0),
                ("Blender's own operator", running("TRANSFORM_OT_translate"), 0),
                ("an add-on's operator", running("HS_TEST_OT_session"), 1)):
            setup()
            ob = H.make_mesh(1500, name=NAME)
            H.enter(ob, "SCULPT")
            strokes(ob, (1, 2), [])
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(TMP, "drag.blend"))
            before = len(runtime.history_of(ob).entries)
            H.fake_stroke(ob, 3, n=80)
            with during:
                bpy.ops.wm.save_mainfile()
            now = len(runtime.history_of(ob).entries)
            assert now == before + more, f"saved during {case}: {now} steps, not {before + more}"
    finally:
        bpy.utils.unregister_class(HS_TEST_OT_session)


for f in [test_roundtrip, test_roundtrip_and_resave, test_missing_sidecar_message,
          test_crash_recovery_interrupted, test_crash_recovery_last_saved,
          test_opening_wakes_no_thread, test_journal_location_and_hook,
          test_save_right_after_a_stroke, test_save_right_after_a_move, test_save_right_after_a_jump,
          test_a_save_in_the_middle_of_a_drag_makes_no_step]:
    H.run(f)
shutil.rmtree(TMP, ignore_errors=True)
H.finish()
