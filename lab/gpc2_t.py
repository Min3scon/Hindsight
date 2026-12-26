"""runs test files of HS_W (names; BASE:name = the new test on the tree without the cure); prints what failed"""
import os, shutil, subprocess, sys
W, B = os.environ["HS_W"], os.environ.get("HS_BASE")
for a in sys.argv[1:]:
    base = a.startswith("BASE:"); name = a.split(":")[-1]; tree, eng = (B, os.environ["HS_BASE_ENG"]) if base else (W, os.environ["HS_ENG"])
    if base: shutil.copy(W + "/tests/" + name + ".py", B + "/tests/")
    p = subprocess.run([sys.executable, tree + "/tests/" + name + ".py"], cwd=tree, capture_output=True, text=True, errors="replace", env=dict(os.environ, PYTHONPATH=tree + os.pathsep + eng), timeout=1500)
    out = (p.stdout + p.stderr).splitlines()
    bad = [l.strip()[:620] for l in out if "FAIL" in l or "Error" in l and "Not freed" not in l or "line " in l and "test_bl" in l][:9]
    print("RESULT", "BASE" if base else "CURED", name, "code", p.returncode, "GREEN" if p.returncode == 0 else "RED", *(bad if p.returncode else []), sep="\n   " if p.returncode else " ", flush=True)
