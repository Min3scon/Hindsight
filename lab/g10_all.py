"""One part: FILE ... on HS_W; "old" first: the new tests on the tree before (HS_BASE); "Nx" first: N times."""
import os, shutil, subprocess, sys
names = sys.argv[1:]
if names[0] == "price":
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "g6_price.py"), *names[1:]]).returncode
    sys.stdout.flush(); os._exit(r)
tree, eng, n = os.environ["HS_W"], os.environ["HS_ENG"], 1
if names[0] == "old":
    base = os.environ["HS_BASE"]
    for f in names[1:]:
        shutil.copy(os.path.join(tree, "tests", f + ".py"), os.path.join(base, "tests", f + ".py"))
    tree, eng, names = base, os.environ["HS_BASE_ENG"], names[1:]
elif names[0].endswith("x"):
    n, names = int(names[0][:-1]), names[1:]
env = dict(os.environ, PYTHONPATH=os.pathsep.join((tree, eng)))
bad = 0
for f in names * n:
    r = subprocess.run([sys.executable, os.path.join(tree, "tests", f + ".py")], cwd=tree, env=env, capture_output=True, text=True, errors="replace")
    out = (r.stdout + r.stderr).splitlines()
    bad |= r.returncode
    print("RESULT", os.path.basename(tree), f, "exit", r.returncode, [x.strip()[:260] for x in out if "FAILED" in x or "global jump" in x or "Error:" in x][:8], (out or ["-"])[-1][:120], flush=True)
sys.stdout.flush(); os._exit(1 if bad else 0)
