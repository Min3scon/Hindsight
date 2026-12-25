"""WHICH(0 new, 1 base) FILE [args]: a test file of the product's tests on either tree; FILE seeds = the 80 sessions; folder P N = part of the whole folder"""
import glob, os, shutil, subprocess, sys
which, f, *a = sys.argv[1:]
new = os.environ["HS_W"]
w, e = (new, os.environ["HS_ENG"]) if which == "0" else (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
if which == "1":
    for t in ("test_bl_jump_then_tick.py", "test_bl_stroke_before_look.py"):
        shutil.copy(f"{new}/tests/{t}", f"{w}/tests/{t}")
env = dict(os.environ, PYTHONPATH=e + os.pathsep + w, HS_W=w)
def go(cmd, name, limit):
    o = os.path.join(os.environ["HS_OUT"], name + ".txt")
    with open(o, "wb") as h:
        try: rc = subprocess.run([sys.executable, *cmd], cwd=w, env=env, stdout=h, stderr=subprocess.STDOUT, timeout=limit).returncode
        except subprocess.TimeoutExpired: rc = "timeout"
    return rc, o
if f == "folder":
    fs = sorted(glob.glob(w + "/tests/test_*.py"))[int(a[0])::int(a[1])]
    red = 0
    for t in fs:
        rc, o = go([t], os.path.basename(t)[:-3], 1200)
        if rc != 0:
            red += 1; print("RED", os.path.basename(t), rc, flush=True)
    print("RESULT folder", len(fs) - red, "of", len(fs)); sys.exit(0)
if f == "seeds":
    rc, o = go([os.path.join(os.path.dirname(os.path.abspath(__file__)), "lostseeds.py"), *a], "seeds", 1500)
    print("exit", rc)
    ls = [l.rstrip() for l in open(o, encoding="utf-8", errors="replace")]
    for l in ls:
        if l.startswith("SEED") and not l.endswith(("[]", "None", "''")) or "LOST" in l: print(l[:260])
    print("RESULT seeds", sum(l.startswith("SEED") for l in ls)); sys.exit(0)
rc, o = go([w + "/tests/" + f, *a], "whole", 1500)
print("exit", rc)
for l in open(o, encoding="utf-8", errors="replace"):
    if l.startswith("RESULT") or "Error" in l: print(l.rstrip()[:260])
