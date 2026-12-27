"""f382b_lab.py pkg | slide N new|base ops|data [prof] | arm | fault I | suite I N [P] | new ; RESULT lines"""
import os, runpy, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); W, B, OUT = os.environ["HS_W"], os.environ.get("HS_BASE", ""), os.environ["HS_OUT"]
os.environ["BROWSER"] = "true"
P, A = sys.argv[1], sys.argv[2:]


def run(script, *a, tree=W):
    sys.argv = [f"{HERE}/{script}", *a]
    runpy.run_path(sys.argv[0], run_name="__main__")


def child(tree, src, *a, t=1500):
    eng = os.environ["HS_ENG"] if tree == W else os.environ["HS_BASE_ENG"]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((tree, eng)))
    try: r = subprocess.run([sys.executable, src, tree, *a], env=env, cwd=tree, capture_output=True, text=True, errors="replace", timeout=t); return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e: return "timeout", (e.stdout or b"").decode(errors="replace")


if P == "pkg":
    r = subprocess.run([sys.executable, W + "/tests/test_bl_adapters_package.py"], cwd=W, capture_output=True, text=True, timeout=600)
    print("RESULT pkg exit", r.returncode, (r.stdout + r.stderr)[-200:].replace("\n", " / "), flush=True); sys.exit(r.returncode)
if P == "suite": run("lb3_lab.py", *A)
if P == "fault": run("s382_lab.py", "faults", A[0], "99")
if P == "new":
    r = subprocess.run([sys.executable, W + "/tests/test_bl_comeback_data.py"], cwd=W, capture_output=True, text=True, errors="replace", timeout=1500)
    print("RESULT new exit", r.returncode, *[x[:420] for x in (r.stdout + r.stderr).splitlines() if x.startswith(("FAIL", "AssertionError", "WRONG"))][:14], sep="\nRESULT   ", flush=True)
if P in ("slide", "arm"):
    s = open(HERE + "/s382_act.py").read()
    s = s.replace("after = steps()\n", "after = steps(); [print('STEP', TAG, k[-4:], v[:230]) for k, v in after.items()]\n").replace("def walk(seen, tag):", "def walk(seen, tag):\n    global TAG; TAG = tag")
    src = HERE + "/f382b_act.py"; open(src, "w").write(s)
if P == "slide":
    n, which, act = A[:3]; os.environ["S382_N"] = n; tree = W if which == "new" else B
    for _ in range(1):
        if "prof" in A:         # one jump back only, under cProfile
            s2 = s.replace("for _ in range(4):", "import cProfile, pstats, io; pr = cProfile.Profile(); pr.enable(); L.goto_after(s0); pr.disable(); f = io.StringIO(); pstats.Stats(pr, stream=f).sort_stats('tottime').print_stats(16); print(f.getvalue()); L.goto_after(s1)\n    for _ in range(4):")
            assert s2 != s; open(src, "w").write(s2)
        rc, o = child(tree, src, act, "price", OUT)
        print("RESULT slide", n, which, act, rc, *[x[7:] for x in o.splitlines() if x.startswith("RESULT")], flush=True)
        if "prof" in A: print(*["RESULT    " + x[:120].strip() for x in o.splitlines() if ".py:" in x or "{" in x[:60] and "RESULT" not in x][:16], sep="\n", flush=True)
if P == "arm":
    for name, tree in ("new", W), ("base", B):
        d = f"{OUT}/arm-{name}"; os.makedirs(d, exist_ok=True)
        for how in "do", "reopen":
            rc, o = child(tree, src, "armature", how, d)
            for x in o.splitlines():
                if x.startswith("STEP"): print("RESULT arm", name, how, x, flush=True)
if P == "all":              # both trees in turn on one machine, twice
    for k in 0, 1:
        for spec in (("new", "data"), ("new", "ops"), ("base", "ops"), ("base", "data")): subprocess.run([sys.executable, __file__, "slide", A[0], *spec])
