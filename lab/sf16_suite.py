"""sf16_suite.py K N PREVIEWS: every N-th test file of the product from K on, three beside each other."""
import glob, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
k, n, previews = map(int, sys.argv[1:4])
W, OUT = os.environ["HS_W"], os.environ["HS_OUT"]
env = dict(os.environ, BROWSER="true")
if previews:
    env["HS_PREVIEWS"] = "1"
files = sorted(glob.glob(os.path.join(W, "tests", "test_bl_*.py")))[k::n]

def one(f):
    t = os.path.basename(f)
    try:
        r = subprocess.run([sys.executable, f], cwd=W, env=env, capture_output=True, text=True, errors="replace", timeout=900)
        rc, out = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        rc, out = "TIMEOUT", ""
    if rc:
        open(os.path.join(OUT, t + ".txt"), "w", encoding="utf-8").write(out)
    print("RESULT", "GREEN" if rc == 0 else "RED", rc, t, re.findall(r"^FAIL .*", out, re.M)[:6], flush=True)
    return rc == 0

with ThreadPoolExecutor(3) as p:
    done = list(p.map(one, files))
print("END", len(done), "files,", done.count(False), "red, previews", previews, flush=True)
