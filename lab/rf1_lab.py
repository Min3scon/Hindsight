"""rf1_lab.py suite PREVIEWS K N | own | fault NAME | acts SCENES ACTS [WHENS]"""
import glob, os, shutil, subprocess, sys
W, B, OUT = os.environ["HS_W"], os.environ["HS_BASE"], os.environ["HS_OUT"]
OWN = ["test_bl_group_copied.py", "test_bl_slider_rule.py"]
FAULTS = {
    "cureout": ("hindsight/bl/datarec.py", " and g.session_uid not in keyed._IDLE]", "]"),
    "onlyusers": ("hindsight/bl/adapters/keyed.py", "if g.animation_data and not (dg and g.evaluated_get(dg).is_evaluated))", "if g.animation_data and g.users <= g.use_fake_user)"),     # (red on 4.2 only)
    "noloop": ("hindsight/bl/datarec.py", "for g in [g for g in bpy.data.node_groups if getattr(", "for g in [g for g in () if getattr("),
    "noupdate": ("hindsight/bl/runtime.py", 'if drag or context.mode == "OBJECT" and not (compared or IN_HANDLER[0]):', "if drag:"),
    "nogroups": ("hindsight/bl/adapters/materials.py", "    _MAT_GROUPS.clear()             # #1073", "    pass             # #1073"),
}


def test(tree, f, prev="0"):
    e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=tree + os.pathsep + os.environ["HS_BASE_ENG" if tree == B else "HS_ENG"], BROWSER="true")
    e.pop("HS_PREVIEWS", None)
    if prev == "1": e["HS_PREVIEWS"] = "1"
    try: r = subprocess.run([sys.executable, os.path.join(tree, "tests", f)], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=700)
    except subprocess.TimeoutExpired: return "TIMEOUT", []
    return r.returncode, [x[:230] for x in (r.stdout + r.stderr).splitlines() if x.startswith(("FAIL", "ERROR", "AssertionError"))][:6]


m, a = sys.argv[1], sys.argv[2:]
if m == "suite":
    red, fs = 0, sorted(os.path.basename(f) for f in glob.glob(W + "/tests/test_bl_*.py"))[int(a[1])::int(a[2])]
    for f in fs:
        rc, bad = test(W, f, a[0])
        if rc != 0 or bad:
            red += 1
            print("RESULT RED prev%s %s rc %s %s | base rc %s %s" % (a[0], f, rc, bad, *test(B, f, a[0])), flush=True)
    print("RESULT SUITE prev%s part %s: %d files, %d red" % (a[0], a[1], len(fs), red), flush=True)
if m == "own":
    for f in OWN: print("RESULT OWN %s rc %s %s" % (f, *test(W, f)), flush=True)
if m == "fault":
    t = os.path.join(OUT, "tree")
    shutil.copytree(W, t, ignore=shutil.ignore_patterns(".git"))
    p, old, new = FAULTS[a[0]]
    s = open(os.path.join(t, p), encoding="utf8", newline="").read()
    assert s.count(old) == 1, s.count(old)
    open(os.path.join(t, p), "w", encoding="utf8", newline="").write(s.replace(old, new))
    for f in OWN: print("RESULT FAULT %s %s rc %s %s" % (a[0], f, *test(t, f)), flush=True)
    shutil.rmtree(t, ignore_errors=True)
if m == "acts":
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "sr3_att.py"), "run", *a], capture_output=True, text=True, errors="replace")
    print("\n".join("RESULT " + x[:420] for x in r.stdout.splitlines() if x.startswith(("SUM", "BAD", "TOTAL"))), r.stderr[-300:], flush=True)
    print("\n".join(x[:3000] for x in r.stdout.splitlines() if x.startswith("NOTE")), flush=True)
