"""f809g_lab.py TREE WHAT [only]: TREE = W (product) | NOCOND (product without the condition in flush_loose_removals) | BASE. WHAT = pairs | a test's name."""
import os, re, shutil, subprocess, sys
tree, what = sys.argv[1:3]; only = sys.argv[3] if len(sys.argv) > 3 else ""
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
wt, eng = (B, os.environ["HS_BASE_ENG"]) if tree == "BASE" else (W, os.environ["HS_ENG"])
if tree == "BASE":
    for f in ("test_bl_pencil_purged", "test_bl_beta2_pencil", "test_bl_all_kinds_back", "test_bl_kinds_saved"):
        if os.path.exists(f"{W}/tests/{f}.py"): shutil.copy(f"{W}/tests/{f}.py", f"{B}/tests/")
    shutil.copytree(f"{W}/tests/fixtures", f"{B}/tests/fixtures", dirs_exist_ok=True)
if tree == "NOCOND":
    p = f"{W}/hindsight/bl/adapters/loose.py"; s = open(p, encoding="utf-8").read(); t = s.replace('if kind in (*_OFF_SCENE, "grease_pencils") and', "if kind in _OFF_SCENE and")
    assert s != t; open(p, "w", encoding="utf-8").write(t)
s = os.path.join(os.path.dirname(os.path.abspath(__file__)), "f809g_pairs.py") if what == "pairs" else f"{wt}/tests/{what}.py"
env = dict(os.environ, HINDSIGHT_VERIFY="1", PYTHONPATH=wt + os.pathsep + eng, F809_WT=wt)
if only: env["F809_ONLY"] = only
r = subprocess.run([sys.executable, s], cwd=wt, env=env, capture_output=True, text=True, errors="replace")
o = r.stdout + r.stderr
open(os.path.join(os.environ["HS_OUT"], "full.txt"), "w", encoding="utf-8").write(o)
print("==", tree, what, only, "exit", r.returncode)
L = [l for l in o.splitlines() if l.startswith(("RESULT", "FAIL", "PASS")) or re.match(r"\s*(AssertionError|\w+Error)", l)]
print("\n".join(l[:420] for l in L) or o[-900:])
