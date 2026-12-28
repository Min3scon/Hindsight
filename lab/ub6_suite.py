"""ub5_suite.py suite k/n 0|1: every test file once on the product (HS_PREVIEWS 0|1), a red one again on the base and on ours
ub5_suite.py brush: test_bl_brush_is_a_tool.py with two hash seeds on ours, then on the base (red there)
ub5_suite.py files NAME...: these files, both trees, HS_PREVIEWS 0 and 1"""
import glob, os, shutil, subprocess, sys
E = os.environ; N, B = E["HS_W"], E["HS_BASE"]; ENG = {N: E["HS_ENG"], B: E["HS_BASE_ENG"]}
def one(tree, f, **more):
    env = dict(E, PYTHONPATH=tree + ":" + ENG[tree], HINDSIGHT_VERIFY="1", HS_T=tree, **more)
    try: r = subprocess.run([sys.executable, tree + "/tests/" + f], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=1200); rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e: rc, o = "TIMEOUT", (e.stdout or b"").decode(errors="replace")
    return rc == 0 and "FAIL " not in o and "PASS " in o, rc, [x[:260] for x in o.splitlines() if "FAIL " in x or x.startswith("LOST") or "Error: " in x][:12] or [x[:170] for x in o.splitlines()[-2:]]
for t in (N, B):
    p = subprocess.run([sys.executable, "-c", "import importlib.util as u; print(u.find_spec('hindsight').origin)"], env=dict(E, PYTHONPATH=t + ":" + ENG[t]), capture_output=True, text=True).stdout.strip()
    print("RESULT TREE", p, subprocess.run(["git", "-C", t, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(), "hash", E.get("PYTHONHASHSEED"), flush=True)
if sys.argv[1] == "fault":
    p = N + "/hindsight/bl/adapters/loose.py"; x = open(p, encoding="utf-8").read()
    old, new = {"kept": ("c or _GONE_SNAPS.get(u)", "c"), "brushes": ('_SNAP_COLLS = ("images", ', '_SNAP_COLLS = ("brushes", "paint_curves", "images", ')}[sys.argv[2]]
    assert x.count(old) == 1; open(p, "w", encoding="utf-8").write(x.replace(old, new)); print("RESULT FAULT", sys.argv[2], flush=True); del sys.argv[1:3]
what, a = sys.argv[1], sys.argv[2:]
say = lambda *x: print("RESULT", *x, flush=True)
if what == "suite":
    (k, n), pv = map(int, a[0].split("/")), {"HS_PREVIEWS": "1"} if a[1] == "1" else {}
    files, bad = sorted(glob.glob(N + "/tests/test_*.py"))[k::n], 0
    for f in map(os.path.basename, files):
        ok, rc, o = one(N, f, **pv)
        if not ok:
            bad += 1; say("RED", f, "previews", a[1], rc, o)
            if os.path.exists(B + "/tests/" + f): ok, rc, o = one(B, f, **pv); say("  on the base", "green" if ok else "red", rc, o)
            ok, rc, o = one(N, f, PYTHONHASHSEED="4711", **pv); say("  ours again", "green" if ok else "red", rc, o)
    say("END suite", a[0], "previews", a[1], "files", len(files), "red", bad)
elif what == "brush":
    f = "test_bl_brush_is_a_tool.py"
    for seed in ("31337", "8128"): say("BRUSH ours", seed, one(N, f, PYTHONHASHSEED=seed))
    shutil.copy(N + "/tests/" + f, B + "/tests/" + f); say("BRUSH base", one(B, f)); say("END brush")
else:
    for f in a:
        for pv in ({}, {"HS_PREVIEWS": "1"}):
            for t in (N, B): say(f, "previews", len(pv), "ours" if t == N else "base", one(t, f, **pv) if os.path.exists(t + "/tests/" + f) else "no such file")
    say("END files")
