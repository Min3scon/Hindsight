# ka7s_lab.py ours SEED FILE | new SEED | without SEED | guard SEED : one test file; new = only the three new tests of test_bl_back_place;
# without = those on the base tree (the lines of the cures are not there); guard = the whole file with the `movers` line of 31caf475 as before
import os, re, subprocess, sys
kind, seed, *a = sys.argv[1:]
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
f = "tests/" + (a[0] if a else "test_bl_back_place.py")
tree, eng = (B, os.environ["HS_BASE_ENG"]) if kind == "without" else (W, os.environ["HS_ENG"])
x = open(f"{W}/{f}", encoding="utf-8").read()
if kind in ("new", "without"):
    runs = [l for l in x.splitlines() if l.startswith("H.run(")]
    for l in runs[2:]: x = x.replace(l + "\n", "")
open(f"{tree}/{f}", "w", encoding="utf-8").write(x)
if kind == "guard":
    p = W + "/hindsight/bl/runtime.py"; r = open(p, encoding="utf-8").read()
    m = '(e.meta.get("kind") != DATA or "back" in (e.meta.get("extra") or {}))'
    assert r.count(m) == 1; open(p, "w", encoding="utf-8").write(r.replace(m, 'e.meta.get("kind") != DATA'))
e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true", HINDSIGHT_VERIFY="1", BLENDER_USER_RESOURCES=os.path.abspath("r"))
os.makedirs(e["BLENDER_USER_RESOURCES"], exist_ok=True)
print("K7", kind, "seed", seed, f, subprocess.run([sys.executable, "-c", "import hindsight; print(hindsight.__file__)"], env=e, cwd=tree, capture_output=True, text=True).stdout.strip()[-60:], flush=True)
r = subprocess.run([sys.executable, "-u", f"{tree}/{f}"], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=1500)
for l in (r.stdout + r.stderr).splitlines():
    if l.startswith(("ROW", "PASS", "FAIL")) or re.match(r"\w*Error\b", l) and "Not freed" not in l: print("K7", l[:420])
print("K7 END rc", r.returncode)
