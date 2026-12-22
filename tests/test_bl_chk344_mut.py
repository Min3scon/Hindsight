"""Throwaway check of PR 344: planted bugs in temporary copies on the CI machine; which tests notice?"""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
import bpy
import tests.harness as H
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

import builtins
def print(*a, **k):
    k.pop("flush", None); builtins.print(*a, flush=True)
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ci-out"); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, os.path.basename(__file__)[:-3] + ".txt"), "a", encoding="utf8") as f: f.write(" ".join(map(str, a)) + "\n")

RT, MA, OB = "hindsight/bl/runtime.py", "hindsight/bl/adapters/materials.py", "hindsight/bl/adapters/objects.py"
MUT = {
 "control": [],
 "P1 cut after cursor": [(RT, "at = h.cursor = len(h.entries)\n", "at = h.cursor\n")],
 "P2 wall not counted after a crash": [("hindsight/core/persist.py", "            h.unknown += entry.step is None and is_wall(entry._bc[0])", "            pass  #")],
 "P3 global goto starts at 0": [("hindsight/core/globaltl.py", "cur[h.uid] = e[1][k - 1] if k else h.reach()[0]", "cur[h.uid] = e[1][k - 1] if k else 0")],
 "X4 rebuilt mesh not compared": [(RT, "for k, a in st.arrays.items()}, algo) != fp:", "for k, a in st.arrays.items()}, algo) is None:")],
 "X5 backup mesh not compared": [(RT, "if algo is None or meshio.fingerprint(loaded, ob if ext else None, algo) != fp:", "if algo is None:")],
 "X6 join doesn't count walls": [("hindsight/bl/joinsep.py", "    hist.unknown += sum(hb.unknown for hb in absorbed)\n", "")],
 "X7 join leaves walls in between": [("hindsight/bl/joinsep.py", "(id(e) not in behind, e.seq)", "e.seq")],
 "X8 material index not kept": [(MA, "            if index:\n                at = data", "            if False:\n                at = data")],
 "X9 parent inverse not kept": [(OB, '    if body.get("parent_inverse"):  ', "    if False:  ")],
 "X10 values of the end not used": [(RT, 'rec = {**rec, "values": [[a, p, v] for (a, p), v in end.items()]}', "pass")],
 "X11 no wall text on a jump": [(RT, "log.warn(WALL_TEXT if is_wall(h.entries[lo - 1 if pos < lo else hi]._bc[0]) else STOPPED_TEXT)", "log.warn(STOPPED_TEXT)")],
 "X12 duplicates each get a note": [(RT, "if changed and _mesh_steps_elsewhere(ob):", "if False:")],
 "X13 morph target behind the wall stays": [(RT, "    if h.morph_target is not None:         # it is behind the wall", "    if False:")],
 "X14 weights of a big mesh": [(RT, "return any_size or len(me.vertices) <= EXTRAS_TOPO_MAX", "return len(me.vertices) <= EXTRAS_TOPO_MAX")],
}
WHO = ("outside", "bl_recovery", "joinsep", "bl_join", "global", "materials", "t1_prop", "older_builds", "unknown")


def one(item):
    name, edits = item
    d = tempfile.mkdtemp(prefix="mut_")
    shutil.copytree(ROOT, d + "/r", ignore=shutil.ignore_patterns(".git", "unity", "ci-out", ".tmp"))
    for f, a, b in edits:
        s = open(f"{d}/r/{f}", encoding="utf8").read()
        if s.count(a) != 1:
            return name, f"NOT PLANTED ({s.count(a)})", []
        open(f"{d}/r/{f}", "w", encoding="utf8").write(s.replace(a, b))
    red, n = [], 0
    for t in sorted(os.listdir(d + "/r/tests")):
        if t.startswith("test_") and t.endswith(".py") and "chk344" not in t and any(w in t for w in WHO):
            n += 1
            try:
                r = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "--python", f"{d}/r/tests/{t}"],
                                   cwd=d + "/r", capture_output=True, text=True, errors="replace", timeout=900)
                if r.returncode:
                    why = [x.strip()[:110] for x in (r.stdout + r.stderr).splitlines() if "FAIL" in x or "Error" in x][:3]
                    red.append((t, why))
            except subprocess.TimeoutExpired:
                red.append((t, "timeout"))
    shutil.rmtree(d, True)
    return name, f"{n} files", red


with ThreadPoolExecutor(4) as ex:
    for name, n, red in ex.map(one, MUT.items()):
        print("MUT", name, "|", n, "|", "CAUGHT by" if red else "nobody noticed", red)
print("MUT DONE")


def show():
    assert False, "red on purpose"


H.run(show)
H.finish()
