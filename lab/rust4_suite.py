"""rust4_suite.py suite I N PREVIEWS (5.3 and 4.2 only; a red file runs on the base too) | mine | plant"""
import concurrent.futures as cf, glob, os, random, subprocess, sys, time
import bpy
V = bpy.app.version[:2]; W = os.environ["HS_W"]; B = os.environ.get("HS_BASE"); OUT = os.environ["HS_OUT"]
SEED = str(random.randrange(1, 10 ** 6))
print("RESULT start", sys.argv[1:], V, "seed", SEED, W, flush=True)


def one(f, tree=W, eng="HS_ENG", env=()):
    e = dict(os.environ, PYTHONPATH=tree + os.pathsep + os.environ.get(eng, ""), PYTHONHASHSEED=SEED, **dict(env)); t = time.time()
    try:
        r = subprocess.run([sys.executable, os.path.join(tree, "tests", f)], cwd=tree, env=e, capture_output=True, text=True, errors="replace", timeout=1200)
        rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as x:
        rc, o = "timeout", (x.stdout or b"").decode(errors="replace")
    return f, rc, o, time.time() - t


def why(o):
    return [x[:230] for x in o.splitlines() if x.startswith(("FAIL ", "AssertionError"))][:5]


if sys.argv[1] == "suite":
    if V not in ((5, 3), (4, 2)):
        print("RESULT skipped"); sys.exit()
    i, n, prev = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    env = {"HS_PREVIEWS": "1"} if prev == "1" else {}
    files = sorted(os.path.basename(x) for k in ("bl", "core") for x in glob.glob(W + f"/tests/test_{k}_*.py"))[i::n]
    red = new = 0
    with cf.ThreadPoolExecutor(2) as p:
        for j in cf.as_completed([p.submit(one, f, env=env) for f in files]):
            f, rc, o, t = j.result()
            if rc:
                red += 1; open(os.path.join(OUT, f + ".txt"), "w", encoding="utf-8").write(o[-60000:])
                there = one(f, B, "HS_BASE_ENG", env)[1] if B and os.path.exists(os.path.join(B, "tests", f)) else "no base"
                new += not there
                print("RESULT RED", "BASE GREEN" if not there else f"BASE TOO ({there})", f, rc, why(o), flush=True)
    print("RESULT part", i, "previews", prev, "files", len(files), "red", red, "only ours", new, flush=True)
elif sys.argv[1] == "mine":
    for f in ("test_bl_linked_dup.py", "test_bl_update.py", "test_bl_no_helper_thread.py"):
        _, rc, o, t = one(f); print("RESULT mine", V, f, "GREEN" if not rc else "RED", rc, why(o), flush=True)
else:
    U, L = "test_bl_update.py", "test_bl_linked_dup.py"
    for name, path, old, new, f in (
            ("shared mesh told", "runtime", "        _share_mesh_state(ou, uid)\n", "        pass\n", L),
            ("own values", "runtime", "mine.values if mine is not None and mine is not s else None", "s.values", L),
            ("history timer", "persistence", "bpy.app.timers.register(register, first_interval=0)", "pass", U),
            ("unsaved steps", "persistence", "is not None or has_data():     # #396", "is not None:     # #396", U),
            ("movie timer", "movie", "bpy.app.timers.register(_on_load_post, first_interval=0)", "pass", U)):
        q = f"{W}/hindsight/bl/{path}.py"; s = open(q, encoding="utf-8", newline="").read()
        assert s.count(old.strip()) == 1, name
        open(q, "w", encoding="utf-8", newline="").write(s.replace(old.strip(), new.strip()))
        _, rc, o, t = one(f); open(q, "w", encoding="utf-8", newline="").write(s)
        print("RESULT plant", V, name, "FOUND" if rc else "NOT FOUND", why(o)[:2], flush=True)
