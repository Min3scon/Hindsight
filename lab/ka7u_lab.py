# ka7u_lab.py ours|cut|base SEED FILE [REGEX] : a test file (only the tests that fit) on ours, on ours without the 2 lines of 80450415 in _jump, or on the base with OUR test file
import os, re, subprocess, sys
kind, seed, f, *rx = sys.argv[1:]
W, B = os.environ["HS_W"], os.environ.get("HS_BASE")
tree, eng = (B, os.environ["HS_BASE_ENG"]) if kind == "base" else (W, os.environ["HS_ENG"])
x = open(f"{W}/tests/{f}", encoding="utf-8").read()
if rx: x = re.sub(r"(?m)^H\.run\((test_\w+)\)$", lambda m: m[0] if re.search(rx[0], m[1]) else "", x)
open(f"{tree}/tests/{f}", "w", encoding="utf-8").write(x)
if kind == "cut":
    p = W + "/hindsight/bl/runtime.py"; s = open(p, encoding="utf-8").read()
    s, n = re.subn(r"    if final and swapped:\n        datarec\.refresh_mesh_users\(\)[^\n]*\n", "", s)
    print("K7 cut", n); open(p, "w", encoding="utf-8").write(s)
e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true", HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath("r"))
os.makedirs(e["BLENDER_USER_RESOURCES"], exist_ok=True)
print("K7", kind, "seed", seed, f, tree[-40:], flush=True)
r = subprocess.run([sys.executable, "-u", f"{tree}/tests/{f}"], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=1500)
for l in (r.stdout + r.stderr).splitlines():
    if l.startswith(("ROW", "PASS", "FAIL", "RESULT")) or re.match(r"\w*Error\b", l) and "Not freed" not in l: print("K7", l[:300])
print("K7 END rc", r.returncode)
