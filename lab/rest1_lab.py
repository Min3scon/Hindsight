"""seeds 0,1,2.. : test_bl_evening_rest per hash seed on HS_W and HS_BASE"""
import os, subprocess, sys
E = os.environ; N, B = E["HS_W"], E["HS_BASE"]; ENG = {N: E["HS_ENG"], B: E["HS_BASE_ENG"]}
for t in (N, B):
    env = dict(E, PYTHONPATH=t + ":" + ENG[t], HINDSIGHT_VERIFY="1")
    p = subprocess.run([sys.executable, "-c", "import importlib.util as u; print(u.find_spec('hindsight').origin)"], env=env, capture_output=True, text=True).stdout.strip()
    h = subprocess.run(["git", "-C", t, "rev-parse", "--short=8", "HEAD"], capture_output=True, text=True).stdout.strip()
    print("RESULT TREE", p, h, flush=True)
    for s in sys.argv[2].split(","):
        r = subprocess.run([sys.executable, "tests/test_bl_evening_rest.py"], cwd=t, env=dict(env, PYTHONHASHSEED=s), capture_output=True, text=True, errors="replace", timeout=600)
        L = (r.stdout + r.stderr).splitlines()
        print("RESULT", h, "seed", s, "rc", r.returncode, "PASS", sum(x.startswith("PASS ") for x in L), "FAIL", [x[5:45] for x in L if x.startswith("FAIL ")], flush=True)
print("END", flush=True)
