# mv_w.py : why test_bl_other_version is red: the last frame and the error of each
import os, subprocess, sys, tempfile
W = os.environ["HS_W"]
e = dict(os.environ, PYTHONPATH=W + os.pathsep + os.environ["HS_ENG"], BROWSER="true", BLENDER_USER_RESOURCES=tempfile.mkdtemp())
r = subprocess.run([sys.executable, W + "/tests/test_bl_other_version.py"], env=e, cwd=W, capture_output=True, text=True, errors="replace")
L = (r.stdout + r.stderr).splitlines()
for i, l in enumerate(L):
    if "Error" in l and not l.startswith(" "): print("ML WHY", next((x.strip()[-60:] for x in reversed(L[:i]) if x.strip().startswith("File") and "other_version" in x), ""), l[:220])
print("ML WHY rc", r.returncode)
