"""as1_lab.py SCRIPT|test_bl_x "ACTS" ...: each in its own process, on the product (HS_W) and, if HS_BASE differs, the base."""
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__)); s, *runs = sys.argv[1:]
for tag, tree, eng in (("P", "HS_W", "HS_ENG"), ("B", "HS_BASE", "HS_BASE_ENG")):
    W = os.environ[tree]
    e = dict(os.environ, PYTHONPATH=W + os.pathsep + os.environ[eng])
    f = os.path.join(here, s) if s.endswith(".py") else os.path.join(W, "tests", s + ".py")
    if not os.path.exists(f): print("RESULT", tag, s, "NO SUCH TEST", flush=True); continue
    for a in runs or [""]:
        o = subprocess.run([sys.executable, f, *a.replace(',', ' ').split()], env=e, capture_output=True, text=True, errors="replace", timeout=1500, cwd=W)
        L = (o.stdout + o.stderr).splitlines()
        R = [l[:900] for l in L if l.startswith(("RESULT", "Traceback", "AssertionError", "FAIL", "ALL ")) or "Error:" in l and "Not freed" not in l] or L[-12:]
        print("RESULT ====", tag, a, "exit", o.returncode); print("\n".join(R), flush=True)
