"""suite k/n: every test file once, a red one again on the base.  risk: the acts on both trees.  fault: each of the 6 lines out once"""
import glob, os, subprocess, sys
E = os.environ; N, B = E["HS_W"], E["HS_BASE"]; ENG = {N: E["HS_ENG"], B: E["HS_BASE_ENG"]}; P = "test_bl_copy_points_back.py"
def run(tree, args, t=1200):
    env = dict(E, PYTHONPATH=tree + ":" + ENG[tree], HINDSIGHT_VERIFY="1", HS_T=tree)
    try: r = subprocess.run([sys.executable, *args], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=t); return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e: return "TIMEOUT", (e.stdout or b"").decode(errors="replace")
def one(tree, f):
    rc, o = run(tree, [tree + "/tests/" + f]); return rc == 0 and "FAIL " not in o and "PASS " in o, rc, [x[:170] for x in o.splitlines() if "FAIL " in x or x.startswith("LOST")][:4] or [x[:170] for x in o.splitlines()[-2:]]
what = sys.argv[1]
import bpy
V = bpy.app.version[:2]; print("RESULT VERSION", V)
if what == "price" and V != (5, 3) or what == "suite" and V == (4, 5): print("RESULT ALL DONE", what, "not on this version"); sys.exit(0)
H = os.path.dirname(os.path.abspath(__file__))
E["PC6"] = " ".join(sys.argv[2:])
if what in ("acts", "price"): print(run(N, [os.path.join(H, "pc6_" + what + ".py")], 1700)[1])
if what == "suite":
    k, n = map(int, sys.argv[2].split("/")); files, bad = sorted(glob.glob(N + "/tests/test_*.py"))[k::n], 0
    for f in map(os.path.basename, files):
        ok, rc, o = one(N, f)
        if not ok:
            bad += 1; print("RESULT RED", f, rc, o, flush=True)
            if os.path.exists(B + "/tests/" + f): ok, rc, o = one(B, f); print("RESULT   on the base", "green" if ok else "red", rc, o, flush=True)
    print("RESULT END suite", k, "files", len(files), "red", bad)
if what == "risk":
    me = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ptrcopy2_risk.py")
    for c in ("off", "back", "fake", "shared", "sharedown", "link", "ownsimple", "ownthird", "unrecorded", "undo"):
        a, b = ([x[7:] for x in run(t, [me, c], 200)[1].splitlines() if x.startswith("RESULT ") or "Error" in x] for t in (N, B))
        ok = lambda x: bool(x) and x[-1].endswith("ENDED")
        strip = lambda x: [y for y in x if " FILE " not in y]
        print("RESULT", c, "same" if strip(a) == strip(b) else "NOT THE SAME", "ended", ok(a), ok(b), a[:1], b[:1])
        for t, x, y in (("new ", a, b), ("base", b, a)):
            for l in strip(x)[:40]:
                if l not in y or "steps gone" in l or "DIFF" in l: print("RESULT  ", t, l[:330])
if what == "fault":
    F = [("adapters/objects.py", ", idb, DATA_PREFIX + DATA_VALUES)", ")"), ("adapters/objects.py", 'if body.get("data_type") and "', 'if False and "'),
         ("adapters/settings.py", 'owner, "", apath)', 'owner, "", SETTINGS_KEY)'), ("adapters/settings.py", 'v[n], owner, n + ".", apath)', "v[n])"),
         ("adapters/settings.py", 'v[n], owner, n + ".", apath)', 'v[n], owner, n + ".", SETTINGS_KEY)'), ("datarec.py", "w = _pointing(now, st.values.get((aid, p)) if w is MISSING else w)", "w = st.values.get((aid, p)) if w is MISSING else w"),
         ("datarec.py", "> 1): w = now", "> 1): pass"), ("datarec.py", "owner.data.users > 1 + owner.data.use_fake_user or ", "False or "),
         ("datarec.py", '.count(st.values.get(("rna", "data"))) > 1)', '.count(st.values.get(("rna", "data"))) > 99)'),
         ("datarec.py", ' if w is MISSING else w)\n                        if w', ')\n                        if w'), ("datarec.py", '        d.pop("its data", None)\n', "")]
    print("RESULT whole", one(N, P))
    for i, (f, x, y) in enumerate(F):
        p = N + "/hindsight/bl/" + f; s = open(p, encoding="utf-8").read(); assert s.count(x) == 1, (i, s.count(x))
        open(p, "w", encoding="utf-8").write(s.replace(x, y)); ok, rc, o = one(N, P); open(p, "w", encoding="utf-8").write(s)
        print("RESULT fault", i, x[:45], "GREEN" if ok else "red", o, flush=True)
print("RESULT ALL DONE", what)
