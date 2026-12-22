import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#68 (11.5): older builds keep a format 5 history untouched, and this build gets it back (dev/FORMAT5_LAYOUT.md,
"Older builds open it without the history and save it back untouched"; dev/FORMAT5_V1.md, "A format 5 file that V1
saved again").

tests/fixtures/older_builds (make_older_build_files.py) holds a format 5 .blend this build saved (v2/), and that file
as each older build left it, run as it was by its own code: V1 (beta 2) and the main-branch build (beta 3), in each of
their save modes. There it opened without its history, with only the "newer Hindsight" note and no error; the build
then made a stroke on S, a history of its own on a new object N and an unrecorded move of O, and saved over the file.
Here:
- the saved file holds this build's parts and stub byte for byte; `sidecar` is True where the build wrote its folder;
- opened, S's and O's histories hold every step this build saved, bit-exact, and play back bit for bit at every
  position both ways; what the older build changed is one more step on each (D107 for S's mesh, from the backup copy
  its save left; D46 for O's location); N gets the older build's history from its folder, and none in the embedded
  mode, where V1 drops it;
- the next save may write those steps smaller (decision 8, #283; R114, R115), never what they hold or their metas;
- it writes `sidecar` False, says once that the folder is no longer used and leaves it byte for byte;
  opened alone, the file holds all of it.

Run: blender -b --factory-startup --python tests/test_bl_older_builds.py (or tests/run_tests.py).
"""
import importlib.util
import json
import shutil
import tempfile

import bpy

import tests.harness as H
from tests.test_bl_beta2_upgrade import check, positions, sha
from hindsight.bl import persistence, prefs, runtime
from hindsight.core import persist
from hindsight.core import step as stepmod
from hindsight.core.delta import QUICK

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "older_builds")
TMP = tempfile.mkdtemp(prefix="hindsight_older_builds_")
V2_BLEND = os.path.join(FIX, "v2", "scene.blend")
_spec = importlib.util.spec_from_file_location("make_older_build_files", os.path.join(FIX, "make_older_build_files.py"))
MAKER = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MAKER)
_expect = []


def expect():
    """{"v2": the pristine file's S and O at every position, as recorded.json holds them (recorded while the file was
    made, not played back by this build), "cases": the older builds' edits added from the fixture script's K}."""
    if not _expect:
        with open(os.path.join(FIX, "recorded.json"), encoding="utf-8") as fh:
            v2 = json.load(fh)
        assert v2["O"] == [[x, 0.0, 0.0] for x in MAKER.o_locations()[:-1]], v2["O"]
        open_file(V2_BLEND)
        _expect.append({"v2": v2, "cases": MAKER.expected(v2["S"])})
    return _expect[0]


def place(case):
    """The case's .blend at a new place, with the backup copy the older build's save left beside it (Save
    Versions): this build's file, byte for byte."""
    dst = os.path.join(TMP, f"{case}_{len(os.listdir(TMP))}")
    shutil.copytree(os.path.join(FIX, case), dst)
    blend = os.path.join(dst, "scene.blend")
    shutil.copyfile(V2_BLEND, blend + "1")
    return blend


def open_file(blend):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"      # as O was recorded: D46 compares its values at open
    bpy.ops.wm.open_mainfile(filepath=blend)


def test_older_builds_open_it_without_history_and_save_it_untouched():
    parts = H.stored_text(V2_BLEND)
    assert persistence.PARTS_PROP in parts and parts[persistence.DATA_PROP] == persist.STUB, list(parts)
    for case in MAKER.CASES:
        mode = MAKER.MODES[case.split("_")[1]]
        stored = H.stored_text(os.path.join(FIX, case, "scene.blend"))
        for key in (persistence.PARTS_PROP, persistence.DATA_PROP):
            assert stored[key] == parts[key], f"{case}: the older build changed {key}"
        assert bool(stored[persistence.SIDECAR_PROP]) == (mode != "EMBED"), case


def contents(steps):
    """What H.saved_steps' steps hold, however they were encoded: (uncompressed bytes, meta) of each."""
    return [(stepmod.step_to_bytes(stepmod.step_from_bytes(b), "none", QUICK), m) for b, _crc, m in steps]


def round_trip(case):
    got = expect()["cases"][case]
    V2 = expect()["v2"]
    folder_mode = got["mode"] != "EMBED"
    want_s, want_o = V2["S"] + [got["S"]], V2["O"] + [got["O"]]
    v2 = H.saved_steps(H.stored_registry(V2_BLEND))
    blend = place(case)
    folder = persist.sidecar_file(blend)
    had = sha(folder) if folder_mode else None

    def check_all(what, saved=False):
        check(want_s, want_o, what)
        held = H.saved_steps(runtime.reg())
        for uid in v2:
            if uid != "settings":
                was = v2[uid][3]
                now = held[uid][3][:len(was)]
                if saved:
                    assert all(len(n[0]) <= len(w[0]) for n, w in zip(now, was)), f"{what}: {uid}'s steps grew"
                    now, was = contents(now), contents(was)
                assert now == was, f"{what}: {uid}'s saved steps aren't bit-exact"
        n = bpy.data.objects["N"]
        h = runtime.history_of(n)
        if not folder_mode:
            assert h is None, f"{what}: N has a history V1 never saved"
            return
        seeds = MAKER.K["N_SEEDS"]
        assert h is not None and len(h.entries) == len(seeds), what
        runtime._goto_history(h, 0, True)
        want_n = [positions(n)]
        tmp = bpy.data.objects.new("tmp", n.data.copy())        # the older build's strokes on N, replayed
        for seed in seeds:
            H.fake_stroke(tmp, seed, n=30)
            want_n.append(positions(tmp))
        bpy.data.objects.remove(tmp)
        for p in list(range(len(seeds), -1, -1)) + list(range(len(seeds) + 1)):
            runtime._goto_history(h, p, True)
            assert positions(n) == want_n[p], f"{what}: N at position {p}"

    open_file(blend)
    opened = [runtime.OUTSIDE_BRIDGED_TEXT.format(name="S")]
    assert [t for _s, t in runtime.load_notes] == opened, (case, runtime.load_notes)
    check_all(case + ", opened")

    bpy.ops.wm.save_mainfile(filepath=blend)
    stored = H.stored_text(blend)
    assert stored[persistence.DATA_PROP] == persist.STUB and not stored[persistence.SIDECAR_PROP], case
    notes = [t for _s, t in runtime.load_notes]
    moved = [persistence.MOVED_IN_TEXT.format(folder="scene_hindsight")] if had else []
    assert notes == opened + moved, (case, notes)
    if had:
        assert sha(folder) == had, f"{case}: the history folder changed"
        shutil.rmtree(persist.sidecar_dir(blend))
    os.remove(blend + "1")
    open_file(blend)
    assert not runtime.load_notes and runtime.missing_message[0] is None, (case, runtime.load_notes)
    check_all(case + ", saved once and opened alone", saved=True)


def make_test(case):
    def t():
        round_trip(case)
    t.__name__ = f"test_{case}_round_trip"
    return t


TESTS = [test_older_builds_open_it_without_history_and_save_it_untouched] + [make_test(c) for c in MAKER.CASES]


if __name__ == "__main__":
    try:
        for t in TESTS:
            H.run(t)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
