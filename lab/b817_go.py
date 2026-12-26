"""b817_go.py WHAT args: the part on the lab. HS_W the product, HS_BASE the line."""
import os, subprocess, sys
E = os.environ; here = os.path.dirname(os.path.abspath(__file__))
def run(tree, eng, *cmd, **more):
    r = subprocess.run([sys.executable, *cmd], env=dict(E, PYTHONPATH=tree + os.pathsep + E[eng], **more), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    keep = [l for l in r.stdout.splitlines() if "RESULT" in l or l.startswith(("FAIL", "PASS", "   ")) or "Traceback" in l or "Error:" in l and "memory" not in l]
    print("LAB", *map(os.path.basename, cmd), "exit", r.returncode, flush=True)
    for l in keep[-60:]: print("  ", l[:600], flush=True)
    return r.returncode
what, *a = sys.argv[1:]
if what == "mem": run(E["HS_W"], "HS_ENG", here + "/b817_mem.py", *a)
elif what == "py": run(E["HS_W"], "HS_ENG", here + "/" + a[0], *a[1:]); run(E["HS_BASE"], "HS_BASE_ENG", here + "/" + a[0], *a[1:], LINE="1")
