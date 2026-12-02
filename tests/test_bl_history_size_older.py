import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#175 phase 2 (PR #233): a history this build saves (encoding 5 steps, metas through zstd) goes back a version
safely. The build before it, this add-on on the 0.25.0 engine from hindsight/wheels in a separate process, opens the
file, says "saved by a newer Hindsight" (the index part says format 6) and saves the parts back untouched; this build
then opens the whole history again, every position as recorded.

Run: blender -b --factory-startup --python tests/test_bl_history_size_older.py (or tests/run_tests.py).
"""
import glob
import platform
import struct
import subprocess
import tempfile
import zipfile

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from tests import t1_ops as T
from hindsight.bl import persistence, prefs, runtime
from hindsight.core.native import ENGINE

OLDER = r'''
import os
import sys
sys.path[:0] = [OLD, ROOT]
import bpy
import hindsight
hindsight.register()
import hindsight_native
from hindsight.bl import runtime
print("ENGINE", os.path.dirname(os.path.dirname(os.path.abspath(hindsight_native.__file__))))
bpy.ops.wm.open_mainfile(filepath=PATH)
print("NOTES", [t for _s, t in runtime.load_notes])
bpy.ops.wm.save_mainfile(filepath=PATH)
print("SAVED")
'''


def _older_engine():
    """The 0.25.0 engine (the build before #175) unpacked to a folder, or None without a 0.25.0 wheel for here.
    shortcut: the older build is the 0.25.0 wheel in hindsight/wheels; when a new build replaces the wheels, keep a
    0.25.0 wheel for this test."""
    arch = {"amd64": "x86_64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    system = {"win32": "win", "darwin": "macosx"}.get(sys.platform, "linux")
    for w in glob.glob(os.path.join(H.ROOT, "hindsight", "wheels", "hindsight_native-0.25.0-*.whl")):
        tag = os.path.basename(w).split("-")[-1].replace("amd64", "x86_64").replace("aarch64", "arm64")
        if system in tag and tag.endswith(f"_{arch}.whl"):
            out = tempfile.mkdtemp(prefix="hs_older_engine_")
            with zipfile.ZipFile(w) as z:
                z.extractall(out, [n for n in z.namelist() if n.startswith("hindsight_native/")])
            return out
    return None


def _steps_and_metas(group):
    """(encodings of every step, first byte of every step part's metas) of a stored parts group."""
    encodings, metas = [], []
    for uid, parts in group.items():
        if uid in ("index", "index_copy"):
            continue
        for p in parts.values():
            p = bytes(p)
            _first, offs, lens, _crcs, _m = ENGINE.part_read(p)
            encodings += [ENGINE.step_encoding(p[o:o + n]) for o, n in zip(offs, lens)]
            (n,) = struct.unpack_from("<I", p, 12)
            metas.append(p[20 + 12 * n + 4])
    return encodings, metas


def test_an_older_build_keeps_the_history_and_this_build_opens_it_whole():
    old = _older_engine()
    if old is None:
        print("  skipped: no 0.25.0 wheel for this platform in hindsight/wheels")
        return
    r = L.Run(T.sequences()["obj.editsteps"])
    path = os.path.join(tempfile.mkdtemp(prefix="hs_older_"), "older.blend")
    T.select()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    before = H.stored_text(path)[persistence.PARTS_PROP]
    encodings, metas = _steps_and_metas(before)
    assert 5 in encodings and 3 in metas, (encodings, metas)        # what the older build meets in the parts

    script = os.path.join(tempfile.mkdtemp(prefix="hs_older_probe_"), "older.py")
    with open(script, "w") as f:
        f.write(f"OLD = {old!r}\nROOT = {H.ROOT!r}\nPATH = {path!r}\n" + OLDER)
    exe = bpy.app.binary_path
    cmd = [exe, "-b", "--factory-startup", "--python", script] if exe else [sys.executable, script]
    run = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    out = run.stdout
    tail = (out[-2500:], run.stderr[-1500:])
    assert f"ENGINE {old}" in out, tail                     # the older build's engine, not this one
    assert "SAVED" in out, tail
    notes = next(line for line in out.splitlines() if line.startswith("NOTES"))
    assert "saved by a newer Hindsight" in notes and "could not be read" not in notes, notes
    assert H.stored_text(path)[persistence.PARTS_PROP] == before, "the older build changed the parts"

    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    assert runtime.reg().load_report["damaged"] == [], runtime.reg().load_report
    L.recheck(r)
    L.check_object_histories(r)


H.run(test_an_older_build_keeps_the_history_and_this_build_opens_it_whole)
H.finish()
