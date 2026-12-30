"""The new tests with the reading of the mark taken out of the product: they must be red."""
import os, re, subprocess, sys
w = os.environ["HS_W"]
f = w + "/hindsight/bl/datarec.py"
t = open(f, encoding="utf-8").read()
old = 'elif (jump_mark() < j["mark"]) != back:'
assert t.count(old) == 1
open(f, "w", encoding="utf-8").write(t.replace(old, "elif False:"))
r = subprocess.run([sys.executable, w + "/tests/test_bl_undo_quiet.py"], cwd=w, env=dict(os.environ, PYTHONPATH=w + os.pathsep + os.environ["HS_ENG"]), capture_output=True, text=True, timeout=900)
for x in (r.stdout + r.stderr).splitlines():
    if re.search("FAIL|AssertionError|passed", x):
        print("NOMARK", x[:200])
