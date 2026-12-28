"""c35h_suite.py k/n: every test file once on the product, a red one again on the base"""
import glob, os, subprocess, sys
E = os.environ; E["HS_PREVIEWS"] = "1"; N, B = E["HS_W"], E["HS_BASE"]; ENG = {N: E["HS_ENG"], B: E["HS_BASE_ENG"]}
def one(tree, f):
    env = dict(E, PYTHONPATH=tree + ":" + ENG[tree], HINDSIGHT_VERIFY="1", HS_T=tree)
    try: r = subprocess.run([sys.executable, tree + "/tests/" + f], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=1200); rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e: rc, o = "TIMEOUT", (e.stdout or b"").decode(errors="replace")
    return rc == 0 and "FAIL " not in o and "PASS " in o, rc, [x[:170] for x in o.splitlines() if "FAIL " in x or x.startswith("LOST")][:4] or [x[:170] for x in o.splitlines()[-2:]]
for t in (N, B):
    p = subprocess.run([sys.executable, "-c", "import importlib.util as u; print(u.find_spec('hindsight').origin)"], env=dict(E, PYTHONPATH=t + ":" + ENG[t]), capture_output=True, text=True).stdout.strip()
    print("RESULT TREE", p, subprocess.run(["git", "-C", t, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(), flush=True)
k, n = map(int, sys.argv[1].split("/")); files, bad = sorted(glob.glob(N + "/tests/test_*.py"))[k::n], 0
for f in map(os.path.basename, files):
    ok, rc, o = one(N, f)
    if not ok:
        bad += 1; print("RESULT RED", f, rc, o, flush=True)
        if os.path.exists(B + "/tests/" + f): ok, rc, o = one(B, f); print("RESULT   on the base", "green" if ok else "red", rc, o, flush=True)
print("RESULT END suite", k, "files", len(files), "red", bad)
if k == 0:
    for i in range(5):
        for t in (N, B): print("RESULT SCENES", i, "ours" if t == N else "base", one(t, "test_bl_t1_scenes.py"), flush=True)
