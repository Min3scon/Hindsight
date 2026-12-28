"""rest FROM | price"""
import os, shutil, subprocess, sys
E = os.environ; N, B = E["HS_W"], E["HS_BASE"]; H = os.path.dirname(os.path.abspath(__file__))
def run(tree, eng, args, **more):
    r = subprocess.run([sys.executable, *args], cwd=tree, env=dict(E, PYTHONPATH=tree + os.pathsep + eng, **more), capture_output=True, text=True, errors="replace", timeout=1200)
    return r.returncode, r.stdout + r.stderr
if sys.argv[1] == "rest":
    for i in range(int(sys.argv[2]), int(sys.argv[2]) + 10):
        rc, o = run(N, E["HS_ENG"], ["tests/test_bl_evening_rest.py"], PYTHONHASHSEED=str(i)); print("RESULT rest seed", i, rc, o.count("PASS "), [x[:90] for x in o.splitlines() if x.startswith("FAIL ")], flush=True)
else:
    shutil.copy(N + "/tests/test_bl_group_copied.py", B + "/tests/")
    for k in (1, 2, 3):
        for name, tree, eng in (("base", B, E["HS_BASE_ENG"]), ("ours", N, E["HS_ENG"])):
            print("RESULT", k, name, *[x[:260] for x in run(tree, eng, [H + "/typed7_price.py", tree, "5000", "500"])[1].splitlines() if "RESULT" in x or "Error" in x], sep="\n  ", flush=True)
print("END", flush=True)
