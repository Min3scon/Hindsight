"""one part: a script on the new tree and on the base, RESULT lines only"""
import os, subprocess, sys
here, out = os.path.dirname(os.path.abspath(__file__)), os.environ["HS_OUT"]
W, B, E, F = (os.environ[k] for k in ("HS_W", "HS_BASE", "HS_ENG", "HS_BASE_ENG"))
for name, tree, eng in ("new", W, E), ("base", B, F):
    r = subprocess.run([sys.executable, os.path.join(here, sys.argv[1]), *sys.argv[2:]], env=dict(os.environ, HS_TREE=tree, PYTHONPATH=os.pathsep.join((tree, eng))), capture_output=True, text=True, errors="replace", timeout=1200, cwd=tree)
    t = r.stdout + r.stderr
    open(os.path.join(out, name + ".txt"), "w").write(t)
    print("\n".join(name + " " + x for x in t.splitlines() if x.startswith("RESULT") or "Error" in x), flush=True)
