"""Make the files tests/test_bl_older_builds.py opens (#68): a format 5 .blend saved by this build (v2/), and that file
as each older build left it after opening it, recording in it and saving it over itself, in each of its save modes.
The older builds are run as they were, by their own code: V1 (beta 2, the tag v1.0.0-beta.2, pure Python) and the
main-branch build (beta 3, commit 6168382, with its own engine wheel, 0.9.0).

    python3 tests/fixtures/older_builds/make_older_build_files.py BLENDER_4_2_BINARY_OR_BPY_PYTHON

Beta 2 supported Blender 4.2 to 5.1, so the files are made in 4.2. This build's engine must be importable (installed,
or on PYTHONPATH); the older builds get their own (none for beta 2). Each run is a process of its own:

- this build: a sculpt history on "S" (two strokes, a topology step from Edit Mode Subdivide, one more stroke) and
  two moves of "O" recorded with Record everything, saved in format 5;
- each older build, in each save mode: opens a copy of that file and notes what it loaded and said,
  then makes a sculpt stroke on "S" and a history of its own on a new object "N" (two strokes), moves "O" (not
  recorded: Record everything is off), and saves over the file. That save leaves this build's file as scene.blend1
  (Save Versions); it is not kept, since it is v2/scene.blend byte for byte, and the test puts it back.

recorded.json holds S and O at every position as this build recorded them while it made v2/scene.blend (positions as
float32 bytes in base64, locations as floats): the test's oracle for playing that file back. expected() adds the older
builds' edits from K. What the older build said on opening (no history, one "newer Hindsight" error, no traceback) is
asserted here, when it is made.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
BUILDS = {"beta2": "v1.0.0-beta.2", "beta3": "6168382"}
MODES = {"folder": "SIDECAR", "embed": "EMBED", "both": "BOTH"}
CASES = [f"{b}_{m}" for b in BUILDS for m in MODES]
# What the builds do to the scene: the generated scripts below and expected() both read this, so the test's expected
# results come from here and not from a stored file.
K = {"S_SIZE": 100, "S_V2": (10, 11), "S_V2_LAST": (12,), "O_START": 3.0, "O_MOVES": (0.5, -1.25),
     "S_OLD": (40,), "O_OLD": 0.75, "N_SIZE": 80, "N_AT": -3.0, "N_SEEDS": (50, 51)}

COMMON = r'''
import sys, os, json, base64
CODE, BLEND, MODE = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, CODE)
import bpy
import numpy as np
import tests.harness as H          # the build's own test helpers
from hindsight.bl import datarec, runtime
from hindsight.core.types import SETTINGS


def pos(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return base64.b64encode(a.tobytes()).decode()


def strokes(ob, seeds, out):
    H.enter(ob, "SCULPT")
    for s in seeds:
        H.fake_stroke(ob, s, n=30)
        assert H.commit(ob) is not None, f"no stroke recorded on {ob.name}"
        out.append(pos(ob))
    H.enter(ob, "OBJECT")
'''

V2 = COMMON + r'''
H.fresh()
ob = H.make_mesh(K["S_SIZE"], name="S")
states = [pos(ob)]
strokes(ob, K["S_V2"], states)
H.enter(ob, "EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.subdivide()
H.enter(ob, "SCULPT")
assert runtime.history_of(ob).entries[-1].kind == "TOPO"
states.append(pos(ob))
strokes(ob, K["S_V2_LAST"], states)
o2 = H.make_mesh(50, name="O", location=(K["O_START"], 0.0, 0.0))
from hindsight.bl import prefs
prefs.FORCE["record_scope"] = "EVERYTHING"
datarec.set_tracked(o2, True)
datarec.finish_operation("baseline")
locs = [list(o2.location)]
for dx in K["O_MOVES"]:
    o2.location.x += dx
    bpy.context.view_layer.update()
    datarec.finish_operation("Move")
    locs.append(list(o2.location))
assert len(runtime.history_of(o2).entries) == 2
bpy.ops.wm.save_as_mainfile(filepath=BLEND, compress=True)
print("RESULT " + json.dumps({"blender": bpy.app.version_string, "S": states, "O": locs}))
sys.stdout.flush()
'''

OLD = COMMON + r'''
H.fresh()
SETTINGS.save_mode = MODE
bpy.ops.wm.open_mainfile(filepath=BLEND)
out = {"blender": bpy.app.version_string, "mode": MODE, "notes": [list(n) for n in runtime.load_notes],
       "histories": sorted(ob.name for ob in bpy.data.objects if runtime.history_of(ob) is not None)}
s, o = bpy.data.objects["S"], bpy.data.objects["O"]
after = []
strokes(s, K["S_OLD"], after)
out["S"] = after[0]
o.location.x += K["O_OLD"]
bpy.context.view_layer.update()
out["O"] = list(o.location)
n = H.make_mesh(K["N_SIZE"], name="N", location=(K["N_AT"], 0.0, 0.0))
out["N"] = [pos(n)]
strokes(n, K["N_SEEDS"], out["N"])
bpy.ops.wm.save_mainfile(filepath=BLEND)
print("RESULT " + json.dumps(out))
sys.stdout.flush()
'''


def run(blender, script, code, blend, mode="", env=None):
    path = os.path.join(os.path.dirname(blend), "gen.py")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"K = {K!r}\n" + script)
    py = os.path.basename(blender).lower().startswith("python")
    cmd = ([blender] if py else [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python"])
    r = subprocess.run(cmd + [path, "--", code, blend, mode], capture_output=True, text=True, env=env, timeout=600,
                       encoding="utf-8", errors="replace")
    os.remove(path)
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    if not lines:
        sys.exit(f"{code} couldn't make its file:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    out = json.loads(lines[-1][7:])
    out["traceback"] = "Traceback" in r.stdout + r.stderr          # an error the build caught and printed
    return out


def o_locations():
    """O's x after each of this build's moves (O's locations are float32), then after the older build's."""
    import numpy as np
    locs = [float(np.float32(K["O_START"]))]
    for dx in (*K["O_MOVES"], K["O_OLD"]):
        locs.append(float(np.float32(locs[-1] + np.float32(dx))))
    return locs


def expected(v2_s):
    """What the older builds' edits (the OLD script) leave, rebuilt from K on the scene with v2/scene.blend open (S and
    O at their last positions): {case: {"mode", "S", "O"}} (N, a new sphere, is not rebuilt: its vertices
    differ a little between Blenders; the test takes its first position from the file and replays K["N_SEEDS"] on it). `v2_s` is S's history in that file played back, which
    the caller reads from the file: the topology step's vertex order depends on the Blender that made it, so it is not
    rebuilt. Positions are float32 bytes in base64, as in the scripts. The test checks them against the files, so a
    wrong rebuild fails."""
    import base64
    import bpy
    import numpy as np
    import tests.harness as H

    def pos(ob):
        a = np.empty(len(ob.data.vertices) * 3, np.float32)
        ob.data.vertices.foreach_get("co", a)
        return base64.b64encode(a.tobytes()).decode()

    def strokes(ob, seeds, out):
        for seed in seeds:
            H.fake_stroke(ob, seed, n=30)
            out.append(pos(ob))

    s = bpy.data.objects["S"]
    assert pos(s) == v2_s[-1]
    old_s = []
    strokes(s, K["S_OLD"], old_s)
    one = {"S": old_s[0], "O": [o_locations()[-1], 0.0, 0.0]}
    return {c: dict(one, mode=MODES[c.split("_")[1]]) for c in CASES}


def old_build(work, name):
    """The older build's code, as git has it, with its own engine wheel for this platform if it has one."""
    code = os.path.join(work, "build_" + name)
    tar = subprocess.run(["git", "-C", ROOT, "archive", BUILDS[name], "hindsight", "tests"], capture_output=True,
                         check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        t.extractall(code)
    plat = {"win-amd64": "win_amd64", "linux-x86_64": "manylinux2014_x86_64"}.get(sysconfig.get_platform(), "?")
    wheels = os.path.join(code, "hindsight", "wheels")      # shortcut: Windows and Linux x86-64 only
    for w in (os.listdir(wheels) if os.path.isdir(wheels) else []):
        if plat in w:
            zipfile.ZipFile(os.path.join(wheels, w)).extractall(code)
    return code


def main():
    blender = sys.argv[1]
    work = os.path.join(tempfile.gettempdir(), "hindsight_older_build_fixtures")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, "v2"))
    v2_blend = os.path.join(work, "v2", "scene.blend")
    recorded = run(blender, V2, ROOT, v2_blend)
    assert not recorded.pop("traceback"), recorded
    cases = []
    old_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}     # each older build has its own engine
    for name in BUILDS:
        code = old_build(work, name)
        for mode, setting in MODES.items():
            case = f"{name}_{mode}"
            blend = os.path.join(work, case, "scene.blend")
            os.makedirs(os.path.dirname(blend))
            shutil.copyfile(v2_blend, blend)
            got = run(blender, OLD, code, blend, setting, old_env)
            got["build"] = BUILDS[name]
            assert got["histories"] == [] and not got["traceback"], (case, got)
            assert [n[0] for n in got["notes"]] == ["ERROR"] and "newer Hindsight (format 5)" in got["notes"][0][1], got
            cases.append(case)
            os.remove(blend + "1")              # v2/scene.blend byte for byte; the test puts it back
            print(case, got["histories"], got["notes"], "traceback" if got["traceback"] else "")
    for d in ["v2"] + cases:
        shutil.rmtree(os.path.join(HERE, d), ignore_errors=True)
        shutil.copytree(os.path.join(work, d), os.path.join(HERE, d))
    with open(os.path.join(HERE, "recorded.json"), "w", encoding="utf-8") as fh:
        json.dump(recorded, fh, indent=0)


if __name__ == "__main__":
    main()
