"""mr1_t.py FILE N: a test file of the product, N times with other hash seeds; every line of its results"""
import os, subprocess, sys, tempfile, time
import bpy
W = os.environ["HS_W"]
for s in range(1, int(sys.argv[2]) + 1):
    e = dict(os.environ, PYTHONPATH=W + os.pathsep + os.environ["HS_ENG"], PYTHONHASHSEED=str(s * 7), HINDSIGHT_VERIFY="1", BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    t = time.time(); q = subprocess.run([sys.executable, "-u", "tests/" + sys.argv[1]], cwd=W, env=e, capture_output=True, text=True, errors="replace")
    ls = (q.stdout + q.stderr).splitlines()
    print("ROW", bpy.app.version_string, "hash", s * 7, "rc", q.returncode, "PASS", sum(l.startswith("PASS") for l in ls), "FAIL", [l[:300] for l in ls if l.startswith("FAIL")], f"{time.time() - t:.0f}s", flush=True)
    if q.returncode: print("\n".join(l[:300] for l in ls[-25:]), flush=True)
