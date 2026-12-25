"""reds.py NAMES(comma): these test files on the product and, when there is one, on the base; one process each"""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
def one(a):
    side, w, eng, n = a
    e = dict(os.environ, PYTHONPATH=os.pathsep.join([eng, w]) if eng else os.environ.get("PYTHONPATH", ""))
    try:
        r = subprocess.run([sys.executable, w + "/tests/" + n], cwd=w, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        return side, n, r.returncode, r.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as x:
        return side, n, "TIMEOUT", (x.stdout or b"").decode("utf-8", "replace")
jobs = []
for n in sys.argv[1].split(","):
    n = "test_bl_" + n + ".py"
    jobs.append(("product", os.environ["HS_W"], os.environ.get("HS_ENG"), n))
    if os.environ.get("HS_BASE"):
        jobs.append(("base", os.environ["HS_BASE"], os.environ.get("HS_BASE_ENG"), n))
with ThreadPoolExecutor(2) as p:
    for side, n, code, out in p.map(one, jobs):
        red = [l for l in out.splitlines() if l.startswith("FAIL") or "Error:" in l]
        print("RESULT", side, n, code, " | ".join(red)[:900], flush=True)
        if code != 0:
            with open(os.path.join(os.environ["HS_OUT"], side + "_" + n + ".txt"), "w") as f: f.write(out[-60000:])
