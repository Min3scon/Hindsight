"""f382d_lab.py six | fault b | old ; RESULT lines"""
import os, shutil, subprocess, sys
W, HERE = os.environ["HS_W"], os.path.dirname(os.path.abspath(__file__))
os.environ["BROWSER"] = "true"


def test(tree, name, pv=""):
    env = dict(os.environ, HS_PREVIEWS=pv, PYTHONFAULTHANDLER="1", PYTHONPATH=os.pathsep.join((tree, os.environ["HS_ENG"])))
    if not pv: env.pop("HS_PREVIEWS")
    try: r = subprocess.run([sys.executable, f"{tree}/tests/{name}.py"], cwd=tree, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=600); rc, o = r.returncode, r.stdout.splitlines()
    except subprocess.TimeoutExpired: rc, o = "timeout", []
    if rc not in (0, 1):
        for x in o[-45:]: print("  TAIL", x[:200])
    return rc, [x[:230] for x in o if x.startswith(("FAIL", "WRONG", "AssertionError"))][:5]


if sys.argv[1] == "six":
    for pv in "", "1", "1", "1", "1", "1", "1": print("RESULT six new", "previews" if pv else "normal", *test(W, "test_bl_comeback_data", pv), flush=True)
elif sys.argv[1] == "old":
    shutil.copy(HERE + "/f382d_old.py", W + "/tests/f382d_old.py")
    for _ in range(8): print("RESULT old previews", *test(W, "f382d_old", "1"), flush=True)
else:
    p = W + "/hindsight/bl/adapters/objects.py"; s = open(p, encoding="utf-8").read()
    for a, b in (("    from .. import datarec, runtime\n    for ob in obs:", "    from .. import datarec, runtime\n    global _REMADE\n    _REMADE, now = set(), _REMADE\n    for ob in obs:"),
                 ("        if du not in _REMADE or st", "        if du not in now or st")):
        assert s.count(a) == 1; s = s.replace(a, b)
    open(p, "w", encoding="utf-8").write(s)
    print("RESULT fault b", *test(W, "test_bl_comeback_data"), flush=True)
