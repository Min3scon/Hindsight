"""se11_suite.py I N : every N-th test file of HS_W, two at a time, 900 s each; RESULT lines for red ones (lab)"""
import sys
if sys.argv[1] == "redo":
    import os, runpy; sys.argv = ["se11_redo.py", "both"]; runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "se11_redo.py"), run_name="__main__"); sys.exit()
import concurrent.futures as cf, glob, os, subprocess, sys
i, n = map(int, sys.argv[1:3]); W = os.environ["HS_W"]
files = sorted(glob.glob(W + "/tests/test_bl_*.py"))[i::n]
def one(f):
    try: r = subprocess.run([sys.executable, f], cwd=W, capture_output=True, text=True, errors="replace", timeout=900)
    except subprocess.TimeoutExpired: return f, "timeout", ""
    return f, r.returncode, r.stdout + r.stderr
with cf.ThreadPoolExecutor(2) as p:
    red = 0
    for f, rc, o in p.map(one, files):
        if rc: red += 1; print("RESULT RED", os.path.basename(f), rc, [l[:200] for l in o.splitlines() if l.startswith(("FAIL", "AssertionError"))][:4], flush=True)
print("RESULT part", i, "files", len(files), "red", red, flush=True)
