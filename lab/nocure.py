import os, re, subprocess, sys
w = os.environ["HS_W"]
f = w + "/hindsight/bl/multires.py"
t = open(f, encoding="utf-8").read()
old = "now, was = _no_empty(now, was, white), _no_empty(was, now, white)"
assert t.count(old) == 1
open(f, "w", encoding="utf-8").write(t.replace(old, "pass"))
r = subprocess.run([sys.executable, w + "/tests/test_bl_multires.py"], cwd=w, env=dict(os.environ, PYTHONPATH=w + os.pathsep + os.environ["HS_ENG"]), capture_output=True, text=True, timeout=900)
for x in (r.stdout + r.stderr).splitlines():
    if re.search("FAIL|AssertionError", x):
        print("NOCURE", x[:160])
