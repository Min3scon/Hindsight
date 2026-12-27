"""f382c_lab.py six | fault a..e | anything else = f382b_lab.py ; RESULT lines"""
import os, runpy, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); W, OUT = os.environ["HS_W"], os.environ["HS_OUT"]
os.environ["BROWSER"] = "true"
F = {"a": ("meshio.py", "        for x, a in readers:", "        for x, a in ():"),
     "b": ("adapters/objects.py", "    from .. import datarec, runtime\n    for ob in obs:", "    from .. import datarec, runtime\n    global _REMADE\n    _REMADE, now = set(), _REMADE\n    for ob in obs:"),
     "c": ("adapters/objects.py", "        if du not in _REMADE or st is None", "        if st is None"),
     "d": ("meshio.py", "        if uid:\n            key[", "        if False:\n            key["),
     "e": ("adapters/scene.py", "        if made and isinstance(rec, dict)", "        if False and isinstance(rec, dict)")}


def test(tree, name, pv=""):
    env = dict(os.environ, HS_PREVIEWS=pv, PYTHONPATH=os.pathsep.join((tree, os.environ["HS_ENG"])))
    if not pv: env.pop("HS_PREVIEWS")
    try: r = subprocess.run([sys.executable, f"{tree}/tests/{name}.py"], cwd=tree, env=env, capture_output=True, text=True, errors="replace", timeout=800); rc, o = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired: rc, o = "timeout", ""
    return rc, [x[:230] for x in o.splitlines() if x.startswith(("FAIL", "WRONG", "AssertionError"))][:5]


if sys.argv[1] == "six":
    for name in "test_bl_comeback_data", "test_bl_kinds_saved":
        for pv in "", "1": print("RESULT six", name, "previews" if pv else "normal", *test(W, name, pv), flush=True)
elif sys.argv[1] == "fault":
    f, a, b = F[sys.argv[2]]; tree = f"{OUT}/../fault"
    shutil.copytree(W, tree, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
    p = f"{tree}/hindsight/bl/{f}"; s = open(p, encoding="utf-8").read(); assert s.count(a) == 1, (f, s.count(a))
    s = s.replace(a, b)
    if sys.argv[2] == "b": s = s.replace("        if du not in _REMADE or st", "        if du not in now or st")
    open(p, "w", encoding="utf-8").write(s)
    rc, o = test(tree, "test_bl_comeback_data"); print("RESULT fault", sys.argv[2], "RED" if rc else "GREEN", rc, o, flush=True)
    shutil.rmtree(tree, ignore_errors=True)
else:
    sys.argv[0] = HERE + "/f382b_lab.py"; runpy.run_path(sys.argv[0], run_name="__main__")
