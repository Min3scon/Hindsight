import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Plan item 0 (owner, 2026-11-22): people using beta 2 keep their history when they update.

The files in tests/fixtures/beta2 were saved by the real 1.0.0-beta.2 code (tests/fixtures/beta2/make_beta2_files.py)
in each of its save modes (a history folder, its default; inside the .blend; both), and one was left by a crash with
two strokes only in beta 2's crash journal. Each case is copied to a new place first, as if moved to another computer
with its folder. This build must give back every step beta 2 recorded, exactly, at every position both ways (the
sculpt history with its topology step, and the moves recorded with Record everything); bring back the unsaved strokes
when "Unsaved steps" is chosen, and not when it isn't; and after one save with the default preferences, the
file alone (its folder gone) must still hold all of it, and the folder is never read again (#50).
"""
import base64
import hashlib
import json
import shutil
import struct
import tempfile

import bpy
import numpy as np

import tests.harness as H
from hindsight.bl import datarec, idmap, persistence, prefs, runtime
from hindsight.core import persist
from hindsight.core.types import SETTINGS

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "beta2")
TMP = tempfile.mkdtemp(prefix="hindsight_beta2_")


def place(case):
    """(the case's .blend at a new place, what beta 2 recorded); its crash journal goes where this build looks."""
    dst = os.path.join(TMP, f"{case}_{len(os.listdir(TMP))}")
    shutil.copytree(os.path.join(FIX, case), dst)
    blend = os.path.join(dst, "scene.blend")
    hsj = os.path.join(dst, "scene.hsj")
    if os.path.exists(hsj):
        os.replace(hsj, persistence.journal_path(blend))
    with open(os.path.join(dst, "expect.json"), encoding="utf-8") as fh:
        return blend, json.load(fh)


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def positions(ob) -> str:
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return base64.b64encode(a.tobytes()).decode()


def check(want_s, want_o, what, opened_at=None):
    """Every position of S's and O's histories, both ways, bit for bit. S opens at `opened_at` (default: its last
    position); O at its last."""
    s = bpy.data.objects["S"]
    h = runtime.history_of(s)
    at = len(want_s) - 1 if opened_at is None else opened_at
    assert h is not None, f"{what}: S has no history"
    assert len(h.entries) == len(want_s) - 1 and h.cursor == at, (what, len(h.entries), h.cursor)
    assert positions(s) == want_s[at], f"{what}: S as opened"
    for p in list(range(len(want_s) - 1, -1, -1)) + list(range(len(want_s))):
        runtime._goto_history(h, p, True)
        assert positions(s) == want_s[p], f"{what}: S at position {p}"
    o = bpy.data.objects["O"]
    ho = runtime.history_of(o)
    assert ho is not None and len(ho.entries) == len(want_o) - 1, (what, None if ho is None else len(ho.entries))
    for p in list(range(len(want_o) - 1, -1, -1)) + list(range(len(want_o))):
        runtime._goto_history(ho, p, True)
        assert list(o.location) == want_o[p], (what, p, list(o.location), want_o[p])


def open_file(blend):
    H.fresh()
    prefs.FORCE["record_scope"] = "SCULPT"      # beta 2's default; with Everything, D46 adds a step on opening
    bpy.ops.wm.open_mainfile(filepath=blend)


def quiet(what):
    """Nothing to tell the user: no sidebar note, no missing-folder message, no folder taken as a newer one's."""
    assert not runtime.load_notes and runtime.missing_message[0] is None, (what, runtime.load_notes,
                                                                          runtime.missing_message[0])
    assert not persistence._PROTECT["sidecar"], f"{what}: the folder was read"


def into_the_blend_and_alone(blend, want_s, want_o, what):
    """Saved once by this build with the default preferences, then opened with its folder gone (#50). That save is
    the move-in (#67): the .blend holds format 5, its parts every step beta 2 saved as its bytes, CRC-32 and meta,
    and the folder is left byte for byte, with a note that it is no longer used."""
    folder = persist.sidecar_file(blend)
    had = sha(folder) if os.path.isfile(folder) else None
    held = H.saved_steps(runtime.reg())
    bpy.ops.wm.save_mainfile(filepath=blend)
    stored = H.stored_text(blend)
    assert stored.get(persistence.DATA_PROP) == persist.STUB and not stored[persistence.SIDECAR_PROP], what
    assert persistence.PARTS_PROP in stored and persistence.DATA_BIN_PROP not in stored, (what, list(stored))
    got = H.saved_steps(H.stored_registry(blend))
    assert got["settings"] == held["settings"] and set(got) == set(held), what
    for uid in held:
        if uid != "settings":     # a step from the crash journal has its bytes only from this save
            assert got[uid][:3] == held[uid][:3] and len(got[uid][3]) == len(held[uid][3]), (what, uid)
            assert all(b[0] is None or a == b for a, b in zip(got[uid][3], held[uid][3])), (what, uid)
    if had:
        assert sha(folder) == had, f"{what}: the history folder changed"
        assert [t for _s, t in runtime.load_notes] == [persistence.MOVED_IN_TEXT.format(folder="scene_hindsight")]
    shutil.rmtree(os.path.splitext(blend)[0] + "_hindsight", ignore_errors=True)
    open_file(blend)
    check(want_s, want_o, what + ", saved once and opened without its folder")
    quiet(what + ", saved once and opened without its folder")


def upgrade(case):
    blend, want = place(case)
    SETTINGS.crash_recovery = "LAST_SAVED"
    open_file(blend)
    check(want["S"], want["O"], case)
    into_the_blend_and_alone(blend, want["S"], want["O"], case)


def test_history_folder_file():
    upgrade("folder")


def test_history_inside_the_blend():
    upgrade("embed")


def test_saved_both_ways():
    upgrade("both")


def test_unsaved_strokes_after_a_crash():
    blend, want = place("crash")
    SETTINGS.crash_recovery = "INTERRUPTED"
    try:
        open_file(blend)
        # the unsaved strokes come back as steps after the cursor: the file holds the mesh as it was saved
        check(want["S"] + want["S_unsaved"], want["O"], "crash, Unsaved steps", opened_at=len(want["S"]) - 1)
    finally:
        SETTINGS.crash_recovery = "LAST_SAVED"
    into_the_blend_and_alone(blend, want["S"] + want["S_unsaved"], want["O"], "crash")


def test_beta2s_limits_drop_nothing():
    """#468: beta 2's limit of 3 steps per object, still in the preferences, takes nothing from a beta 2 file: not on
    opening, not from the crash journal, not at the next stroke (when the limits were applied), not in the save."""
    for case in ("folder", "embed", "both", "crash"):
        blend, want = place(case)
        s = want["S"] + (want["S_unsaved"] if case == "crash" else [])
        assert len(s) > 3
        SETTINGS.crash_recovery = "INTERRUPTED"
        try:
            H.fresh()
            H.beta2_limits()
            SETTINGS.crash_recovery = "INTERRUPTED"
            prefs.FORCE["record_scope"] = "SCULPT"
            bpy.ops.wm.open_mainfile(filepath=blend)
            check(s, want["O"], f"{case}, beta 2's limits", opened_at=len(want["S"]) - 1)
            ob = bpy.data.objects["S"]
            H.enter(ob, "SCULPT")
            H.fake_stroke(ob, 468)
            assert runtime.commit(ob) is not None
            s = [*s, positions(ob)]
            bpy.ops.wm.save_mainfile()
            bpy.ops.wm.open_mainfile(filepath=blend)
            check(s, want["O"], f"{case}, beta 2's limits, saved", opened_at=len(s) - 1)
        finally:
            SETTINGS.crash_recovery = "LAST_SAVED"


def test_last_save_after_a_crash():
    blend, want = place("crash")
    SETTINGS.crash_recovery = "LAST_SAVED"
    open_file(blend)
    check(want["S"], want["O"], "crash, Last save")


def test_first_save_after_a_v1_journal_starts_it_again():
    """dev/FORMAT5_JOURNAL.md (#128): beta 2's crash journal is replayed onto its file, and the first save by this
    build starts the journal again, its SAVE naming the index part's save id."""
    blend, want = place("crash")
    SETTINGS.crash_recovery = "INTERRUPTED"
    try:
        open_file(blend)
        check(want["S"] + want["S_unsaved"], want["O"], "crash, Unsaved steps", opened_at=len(want["S"]) - 1)
        bpy.ops.wm.save_mainfile(filepath=blend)
        recs = persistence.current_journal().read()
        sid = H.stored_registry(blend).save_id
        assert sid and [(t, h.get("save_id")) for t, h, _p in recs if "last" not in h] == [("SAVE", sid)], recs     # "last": Journal.room_for_last
    finally:
        SETTINGS.crash_recovery = "LAST_SAVED"


def test_moved_without_its_folder():
    """Beta 2's default kept the history in a folder: a file moved without it opens, with no history and no error,
    and the user is told to keep the folder next to the .blend."""
    blend, want = place("folder")
    shutil.rmtree(os.path.splitext(blend)[0] + "_hindsight")
    open_file(blend)
    h = runtime.history_of(bpy.data.objects["S"])
    assert h is None or not h.entries, len(h.entries)
    assert positions(bpy.data.objects["S"]) == want["S"][-1]
    assert runtime.missing_message[0] == persistence.MISSING_TEXT.format(folder="scene_hindsight"), \
        runtime.missing_message[0]
    assert not runtime.load_notes, runtime.load_notes


def test_saved_without_its_folder():
    """#8 review: a beta 2 folder file opened and saved without its folder keeps pointing at the folder, and the
    user is still told to keep it next to the .blend, however often it is saved; once the folder is back, so is
    its history."""
    blend, want = place("folder")
    folder = os.path.splitext(blend)[0] + "_hindsight"
    os.replace(folder, folder + "_away")
    missing = persistence.MISSING_TEXT.format(folder="scene_hindsight")
    SETTINGS.crash_recovery = "LAST_SAVED"
    for what in ("saved", "saved again"):
        open_file(blend)
        bpy.ops.wm.save_mainfile()
        assert runtime.missing_message[0] == missing, (what, runtime.missing_message[0])
    open_file(blend)
    assert runtime.missing_message[0] == missing, ("opened", runtime.missing_message[0])
    os.replace(folder + "_away", folder)
    open_file(blend)
    check(want["S"], want["O"], "saved without its folder, then the folder put back")


def test_steps_made_without_its_folder():
    """#120 review, problem 1: steps recorded on S while the folder was away, and saved, are still there once the
    folder is back, and after the next save without it. O, not changed meanwhile, gets its folder history back."""
    blend, want = place("folder")
    folder = os.path.splitext(blend)[0] + "_hindsight"
    os.replace(folder, folder + "_away")
    SETTINGS.crash_recovery = "LAST_SAVED"
    open_file(blend)
    s = bpy.data.objects["S"]
    H.enter(s, "SCULPT")
    new = []
    for seed in (11, 12):
        H.fake_stroke(s, seed, n=80)
        assert H.commit(s) is not None, f"no step for seed {seed}"
        new.append(positions(s))
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.save_mainfile()
    os.replace(folder + "_away", folder)
    for what in ("the folder put back", "saved and opened without its folder"):
        open_file(blend)
        check([want["S"][-1]] + new, want["O"], f"steps made without its folder, {what}")
        bpy.ops.wm.save_mainfile()
        shutil.rmtree(folder, ignore_errors=True)


def test_folder_not_read_after_the_save():
    """#50: once a save has put the history in the .blend, beta 2's folder is never read again. A damaged
    folder, or one a newer Hindsight changed, left beside the file changes nothing and shows no message."""
    for case in ("folder", "both"):
        blend, want = place(case)
        SETTINGS.crash_recovery = "LAST_SAVED"
        open_file(blend)
        bpy.ops.wm.save_mainfile()
        hsr = persist.sidecar_file(blend)
        with open(hsr, "rb") as fh:
            blob = fh.read()
        (jlen,) = struct.unpack_from("<I", blob, 4)
        doc = json.loads(blob[8:8 + jlen])
        doc["format"] = doc["version"] = persist.FORMAT_VERSION + 1
        js = json.dumps(doc).encode()
        for how, data in (("damaged", b"\0not a history" * 64),
                          ("changed by a newer Hindsight", blob[:4] + struct.pack("<I", len(js)) + js
                           + blob[8 + jlen:])):
            what = f"{case}, folder {how}"
            with open(hsr, "wb") as fh:
                fh.write(data)
            for _ in range(2):             # opened, then saved and opened again
                open_file(blend)
                check(want["S"], want["O"], what)
                quiet(what)
                bpy.ops.wm.save_mainfile()
            with open(hsr, "rb") as fh:
                assert fh.read() == data, f"{what}: the folder was set aside or written"


def test_steps_made_after_the_update_stay_when_the_slider_goes_back():
    """Recorded with Record everything in beta 2 and opened with it here: the values beta 2 didn't know come in as
    one step. The slider before that step, then an update of the scene or a save, is no change: every step stays."""
    for what in ("update", "save"):
        blend, want = place("folder")
        SETTINGS.crash_recovery = "LAST_SAVED"
        open_file(blend)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=blend)
        o = bpy.data.objects["O"]
        o.location = (7, 8, 9)
        assert datarec.commit(uids={idmap.uid_of(o)}), "the move isn't recorded"
        h = runtime.history_of(o)
        steps = [e.seq for e in h.entries]
        for p in (1, 0):
            runtime._goto_history(h, p, True)
            bpy.context.view_layer.update()
            if what == "save":
                bpy.ops.wm.save_mainfile()
            else:
                datarec.tick(flush=True)
            assert [e.seq for e in h.entries] == steps and h.cursor == p, (what, p, len(steps), len(h.entries), h.cursor)
            assert list(o.location) == want["O"][p], (what, p, list(o.location))
        runtime._goto_history(h, len(steps), True)
        assert list(o.location) == [7, 8, 9], (what, list(o.location))


def _out_of_memory_save():
    real = persist.registry_to_format5      # format 5's save builds the stored history here

    def boom(*_a, **_k):
        raise MemoryError("test: out of memory building the stored history")
    persist.registry_to_format5 = boom
    try:
        bpy.ops.wm.save_mainfile()
    finally:
        persist.registry_to_format5 = real


def test_history_folder_file_saved_out_of_memory():
    """#48 (option A): the history can't be stored in the .blend at the first save of a beta 2 folder file
    (out of memory). No folder is written: the .blend keeps pointing at beta 2's folder, left as it was."""
    blend, want = place("folder")
    hsr = persist.sidecar_file(blend)
    with open(hsr, "rb") as fh:
        before = fh.read()
    SETTINGS.crash_recovery = "LAST_SAVED"
    open_file(blend)
    _out_of_memory_save()
    assert persistence.KEPT_LAST_SAVE_TEXT in [t for _s, t in runtime.load_notes], \
        ("the user isn't told the history wasn't stored", runtime.load_notes)
    with open(hsr, "rb") as fh:
        assert fh.read() == before, "beta 2's folder was written"
    open_file(blend)
    check(want["S"], want["O"], "folder file saved out of memory")


def test_a_newer_hindsights_folder_stays_pointed_at():
    """A history folder saved by a newer Hindsight is never written, and saving keeps the .blend pointing at
    it, so that Hindsight still finds it (every other save stops pointing at a folder, #48)."""
    blend, want = place("both")
    hsr = persist.sidecar_file(blend)
    with open(hsr, "rb") as fh:
        blob = fh.read()
    (jlen,) = struct.unpack_from("<I", blob, 4)
    doc = json.loads(blob[8:8 + jlen])
    doc["format"] = doc["version"] = persist.FORMAT_VERSION + 1
    js = json.dumps(doc).encode()
    newer = persist.REG_MAGIC + struct.pack("<I", len(js)) + js + blob[8 + jlen:]
    with open(hsr, "wb") as fh:
        fh.write(newer)
    SETTINGS.crash_recovery = "LAST_SAVED"
    for what in ("opened", "saved and opened again"):
        open_file(blend)
        assert persistence._PROTECT["sidecar"], f"{what}: the folder isn't taken for a newer Hindsight's"
        check(want["S"], want["O"], f"newer folder, {what}")      # the history comes from the .blend
        bpy.ops.wm.save_mainfile()
        assert bpy.data.texts[persistence.TEXT_NAME].get(persistence.SIDECAR_PROP), \
            f"{what}: the .blend no longer points at the newer Hindsight's folder"
        with open(hsr, "rb") as fh:
            assert fh.read() == newer, f"{what}: the newer Hindsight's folder was written"


def test_old_steps_are_told_which_mesh_they_are_of():
    from hindsight.bl import datarec
    from hindsight.core.history import History
    from hindsight.core.types import DATA, DELTA, DataChange, Entry, Step
    h = History("u")
    for kind, extra, move in ((DELTA, {}, None),
                              (DELTA, {"mesh": datarec.LEFT}, ("e", "b")),      # its mesh step is of the mesh it leaves
                              (DATA, {"mesh": "switched"}, None), (DELTA, {}, None),
                              (DATA, {"mesh": "changed"}, ("b", "c")), (DELTA, {}, None),
                              (DATA, {"mesh": "switched", "op": 8}, None),      # before its operation's change of mesh
                              (DATA, {"mesh": "changed"}, ("c", "d")), (DELTA, {}, None), (DELTA, {"of": "own"}, None)):
        h.entries.append(Entry(Step(seq=len(h) + 1, label="", mode="OBJECT", target="u", time=0.0, kind=kind, extra=extra,
                                    records=[DataChange("rna", "u", {"data": move})] if move else [])))
    before = [repr(e.meta) for e in h.entries]
    datarec.stamp_old(h, {})
    assert [e.of for e in h.entries] == ["e", "e", "b", "b", None, "c", "d", None, "d", "own"], [e.of for e in h.entries]
    assert [repr(e.meta) for e in h.entries] == before      # what a save writes is as it was


if __name__ == "__main__":
    try:
        for t in (test_history_folder_file, test_history_inside_the_blend, test_saved_both_ways,
                  test_unsaved_strokes_after_a_crash, test_beta2s_limits_drop_nothing, test_last_save_after_a_crash,
                  test_first_save_after_a_v1_journal_starts_it_again, test_moved_without_its_folder,
                  test_saved_without_its_folder, test_steps_made_without_its_folder, test_folder_not_read_after_the_save,
                  test_steps_made_after_the_update_stay_when_the_slider_goes_back, test_history_folder_file_saved_out_of_memory,
                  test_a_newer_hindsights_folder_stays_pointed_at, test_old_steps_are_told_which_mesh_they_are_of):
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
