"""lu2_lab.py files TREE NAME...   whole test files; lu2_lab.py many TREE N P NAME   one file N times, P beside each other
TREE own (HS_W: e) or join (HS_BASE: f)"""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import bpy
if sys.argv[1] == 'time': os.execv(sys.executable, [sys.executable, '-u', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fb1_time.py')])
mode, which, *a = sys.argv[1:]
tree = os.environ["HS_W" if which == "own" else "HS_BASE"]
eng = os.environ["HS_ENG" if which == "own" else "HS_BASE_ENG"]
env = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng)
v = bpy.app.version_string
def one(f):
    p = subprocess.run([sys.executable, "-u", os.path.join(tree, "tests", f + ".py")], env=env, cwd=tree, capture_output=True, text=True, errors="replace", timeout=1500)
    t = p.stdout + p.stderr
    bad = [l[:300] for l in t.splitlines() if l.startswith(("FAIL", "AssertionError"))]
    n = sum(l.startswith(("ok ", "PASS", "  ok")) for l in t.splitlines())
    return p.returncode, n, bad or ([] if p.returncode == 0 else [t[-500:]])
if mode == "files":
    for f in a:
        c, n, bad = one(f)
        print("RESULT", v, which, f, "exit", c, "passes", n, *(bad or ["GREEN"]), flush=True)
elif bpy.app.version[:2] != (5, 2): print('RESULT', v, 'many: 5.2 only')
else:
    n, p, f = int(a[0]), int(a[1]), a[2]
    with ThreadPoolExecutor(p) as ex: r = list(ex.map(one, [f] * n))
    red = [x for x in r if x[0] or x[2]]
    print("RESULT", v, which, f, "RED", len(red), "of", n, "beside", p, *(red[:2]), flush=True)
