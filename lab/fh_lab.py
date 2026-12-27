"""fh_lab.py PART: suite N M PREV | repeat | red | fault | price | raise. RESULT lines only; whole output in HS_OUT."""
import os, sys, subprocess, glob, time
W, BASE, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
HERE = os.path.dirname(os.path.abspath(__file__)); part = sys.argv[1]
def run(args, tree=W, eng="HS_ENG", tests=W, t=1500, tag="x", **env):
    e = {**os.environ, "HS_W": tree, "HS_T": tests, "BROWSER": "true", "PYTHONPATH": tree + os.pathsep + os.environ[eng], **env}
    try: p = subprocess.run([sys.executable, *args], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=t); rc, o = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired: rc, o = "TIMEOUT", ""
    open(os.path.join(OUT, tag + ".txt"), "w").write(o); return rc, o
def reds(o): return [l[:110] for l in o.splitlines() if l.startswith(("FAIL ", "FAILED"))][:12]
if part == "suite":
    n, m, prev = int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    fs = sorted(glob.glob(os.path.join(W, "tests", "test_bl_*.py")) + glob.glob(os.path.join(W, "tests", "t1_*.py")))
    fs = [f for f in fs if "__main__" in open(f, encoding="utf-8").read()][n::m]; ok = 0
    for f in fs:
        b = os.path.basename(f)[:-3]; rc, o = run([f], t=600, tag=b, **({"HS_PREVIEWS": "1"} if prev == "1" else {}))
        ok += rc == 0
        if rc: print("RESULT RED", b, "rc", rc, reds(o), flush=True)
    print("RESULT suite", n, "previews", prev, "green", ok, "of", len(fs))
elif part == "repeat":        # another PYTHONHASHSEED each: the lab's fixed 0 hid a set's order 84 times
    rs = [run([os.path.join(W, "tests", "test_bl_comeback_data.py")], tag=f"rep{i}", t=600, PYTHONHASHSEED=str(i)) for i in range(14)]
    print("RESULT repeats clean", [r[0] for r in rs].count(0), "of 14", [r[0] for r in rs], [reds(r[1]) for r in rs if r[0]][:3])
elif part == "fault":
    A = "hindsight/bl/adapters/"
    for name, f, x, y in (("order of a bone's collections", A + "bones.py", "for c in arm.collections_all:       #", "for c in list(arm.collections_all)[::-1]:       #"),
                          ("UV map in use", A + "objects.py", "        after_mesh_write(ob)        #", "        pass        #"),
                          ("a mesh with keys after a reopen", "hindsight/bl/datarec.py", "return s.to_snapshot(), False if any(", "return s.to_snapshot(), None if any("),
                          ("the rig with the bones first", A + "scene.py", 'not (_shape_recorded("Armature", u) or _shape_recorded("Curves", u)), u))}', "u))}")):
        f = os.path.join(W, f); s = open(f, encoding="utf-8", newline="").read(); assert s.count(x) == 1, (name, s.count(x))
        open(f, "w", encoding="utf-8", newline="").write(s.replace(x, y))
        print("RESULT fault", name, reds(run([os.path.join(W, "tests", "test_bl_comeback_data.py")], tag="fault " + name)[1]) or "NOT SEEN", flush=True)
        open(f, "w", encoding="utf-8", newline="").write(s)
elif part == "sc2":
    os.makedirs(os.path.join(HERE, "t"), exist_ok=True)
    for n, tree in ("new", W), ("base", BASE): os.path.exists(os.path.join(HERE, "t", n)) or os.symlink(tree, os.path.join(HERE, "t", n))
    for arg in "two", "mesh":
        for n in "new", "base":
            for i in range(6):
                rc, o = run([os.path.join(HERE, "sc2_timer.py"), "one", "act", n, arg], os.path.join(HERE, "t", n), {"new": "HS_ENG", "base": "HS_BASE_ENG"}[n], tag=f"sc2-{arg}-{n}-{i}", PYTHONHASHSEED=str(i))
                print("RESULT sc2", i, *[l[7:330] for l in o.splitlines() if l.startswith("RESULT")] or [o[-300:]], sep=" || ", flush=True)
