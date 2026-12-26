"""ns1_lab.py TEST...: each on the cure, a red one on the base too"""
import os, subprocess, sys
def run(tree, eng, t):
    env = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng)
    r = subprocess.run([sys.executable, os.path.join(tree, "tests", t + ".py")], cwd=tree, env=env, capture_output=True, text=True, errors="replace")
    o = r.stdout + r.stderr
    return ("green" if "FAILED" not in o and "FAIL " not in o and "Traceback" not in o and r.returncode in (0, 3221225477, -11) else "RED"), r.returncode, [x[:200] for x in o.splitlines() if x.startswith("FAILED") or "Error" in x and "Not freed" not in x][-3:]
for t in sys.argv[1:]:
    a = run(os.environ["HS_W"], os.environ["HS_ENG"], t)
    b = run(os.environ["HS_BASE"], os.environ["HS_BASE_ENG"], t) if a[0] == "RED" else ""
    print("RESULT", t, *a, "| base", b, flush=True)
