"""lab: b817_big.py on the product, then on the line. args: STEPS OBJECTS"""
import os, subprocess, sys
E = os.environ; here = os.path.dirname(os.path.abspath(__file__))
for tree, eng in ((E["HS_W"], "HS_ENG"), (E["HS_BASE"], "HS_BASE_ENG")):
    r = subprocess.run([sys.executable, here + "/b817_big.py", tree, *sys.argv[1:]], env=dict(E, PYTHONPATH=tree + os.pathsep + E[eng], T817=E["HS_W"] + "/tests/test_bl_kinds_saved.py"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    print("LAB", os.path.basename(tree), "exit", r.returncode, *[l[:500] for l in r.stdout.splitlines() if "RESULT" in l or "Error" in l][-30:], sep="\n   ", flush=True)
