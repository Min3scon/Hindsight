"""rs_lab.py files F.. | suite I N [previews] | guard : the product; what is red there runs on the base too. Only RESULT lines count."""
import glob, os, subprocess, sys, time
E, T0 = os.environ, time.time()
TREES = {"cure": (E["HS_W"], E["HS_ENG"]), "base": (E["HS_BASE"], E["HS_BASE_ENG"])}
HERE = os.path.dirname(os.path.abspath(__file__))


def one(which, script, *args, prev=False):
    tree, eng = TREES[which]
    env = dict(E, PYTHONPATH=os.pathsep.join((tree, eng)), BROWSER="true")
    env.update({"HS_PREVIEWS": "1"} if prev else {})
    try:
        r = subprocess.run([sys.executable, script.replace("TREE", tree), *args], env=env, cwd=tree, capture_output=True, text=True, errors="replace", timeout=700)
        t, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        t, rc = "", "timeout"
    if rc:
        open(os.path.join(E["HS_OUT"], os.path.basename(script) + "_" + which + ".txt"), "w", encoding="utf-8").write(t[-60000:])
    return rc, t


mode, *a = sys.argv[1:]
if mode == "guard":
    for w in ("cure", "base"):
        script = os.path.join(HERE, "gr_guard.py")
        tree = TREES[w][0]
        if w == "base":         # (the base has no test_bl_group_copied: only the tests' file is lent to it)
            import shutil
            shutil.copy(TREES["cure"][0] + "/tests/test_bl_group_copied.py", tree + "/tests/")
        rc, t = one(w, script, tree)
        [print(w, l[:230], flush=True) for l in t.splitlines() if l.startswith("RESULT") and ("good" in l or "held False" in l or "steps 1 " not in l)]
    sys.exit()
prev = "previews" in a
if mode == "suite":
    i, n = int(a[0]), int(a[1])
    files = sorted(glob.glob(TREES["cure"][0] + "/tests/test_bl_*.py") + glob.glob(TREES["cure"][0] + "/tests/test_core_*.py"))[i::n]
else:
    files = [TREES["cure"][0] + "/tests/test_bl_%s.py" % f for f in a if f != "previews"]
green = 0
for f in files:
    name = os.path.basename(f)
    if time.time() - T0 > 1500:
        print("RESULT NOT RUN", name, flush=True)
        continue
    rc, t = one("cure", "TREE/tests/" + name, prev=prev)
    if not rc:
        green += 1
        mode == "files" and print("RESULT green", name, flush=True)
        continue
    has = os.path.exists(TREES["base"][0] + "/tests/" + name)
    rb, tb = one("base", "TREE/tests/" + name, prev=prev) if has else ("none", "")
    fails = lambda x: [l[8:110] for l in x.splitlines() if l.startswith("FAILED:")]
    print("RESULT RED", name, "cure", rc, fails(t), "| base", rb, fails(tb), flush=True)
    [print("  WHY", name, l[:170], flush=True) for l in t.splitlines() if l.startswith("AssertionError")][:3]
print("RESULT", mode, *a[:2], "previews" if prev else "", "green", green, "of", len(files), "secs", int(time.time() - T0), flush=True)
