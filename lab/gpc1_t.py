"""runs test files of HS_W and, for the red check, the first of them on HS_BASE (the tree without the cure)"""
import os, shutil, subprocess, sys
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
shutil.copy(W + "/tests/test_bl_convert_kinds.py", B + "/tests/")
for tree, eng, name in [(B, os.environ["HS_BASE_ENG"], sys.argv[1])] + [(W, os.environ["HS_ENG"], n) for n in sys.argv[1:]]:
    p = subprocess.run([sys.executable, tree + "/tests/" + name + ".py"], cwd=tree, capture_output=True, text=True, errors="replace",
                       env=dict(os.environ, PYTHONPATH=tree + os.pathsep + eng), timeout=1500)
    bad = [l[:160] for l in p.stdout.splitlines() if "FAIL" in l or "AssertionError" in l][:4]
    print("RESULT", "BASE" if tree == B else "CURED", name, "code", p.returncode, "GREEN" if p.returncode == 0 else "RED", bad, p.stdout.strip().splitlines()[-1:], flush=True)
