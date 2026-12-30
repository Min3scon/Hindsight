# ms3_see.py FILE TESTS(,) : those tests on ours (seeds 3, 8) and on the base (3); every step made while the slider moves is printed with
# who made it. "V" = verdict, "S" = a step made, "E" = an error line
import os, re, subprocess, sys
CHILD = r'''
import sys, os, traceback
sys.path.insert(0, os.environ["MS3_W"] + "/tests"); sys.path.insert(0, os.environ["MS3_W"])
import importlib
t = importlib.import_module(sys.argv[1])
import hindsight
print("LOADED", hindsight.__file__, flush=True)
from hindsight.core.history import History
from hindsight.bl import idmap, runtime
real = History.push
def push(h, step, *a, **k):
    fr = [f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}" for f in traceback.extract_stack()[:-1] if "hindsight" in f.filename.replace(chr(92), "/").split("/product/")[-1].split("/base/")[-1]]
    if any(x.endswith((":goto", ":go")) or "_jump" in x for x in fr) or step.kind not in ("DATA", "DELTA"):
        x = step.extra or {}
        print("S", step.label, step.kind, "target", str(step.target)[:4], "of", str(x.get("of"))[:4], "unjoin", x.get("unjoin"),
              "members", [(i["name"], i["uid"][:4], str(i.get("mesh"))[:4]) for i in x.get("members") or ()], "cursor", h.cursor, "of", len(h.entries), "|", " < ".join(reversed(fr[-7:])), flush=True)
    return real(h, step, *a, **k)
History.push = push
for n in sys.argv[2].split(","):
    f = getattr(t, n, None)
    if f is None:
        print("V NONE", n, flush=True); continue
    try:
        if hasattr(t, "setup"): t.setup()
        f()
        print("V PASS", n, flush=True)
    except BaseException as e:
        at = [x for x in traceback.extract_tb(e.__traceback__) if "tests" in x.filename][-1]
        print("V FAIL", n, "line", at.lineno, type(e).__name__, str(e)[:300], flush=True)
os._exit(0)
'''
child = os.path.join(os.environ["HS_OUT"], "ms3_child.py")
open(child, "w").write(CHILD)
f, tests = sys.argv[1:]
for who, seed in (("ours", "3"), ("ours", "8"), ("base", "3")):
    w, eng = (os.environ[k] for k in (("HS_W", "HS_ENG") if who == "ours" else ("HS_BASE", "HS_BASE_ENG")))
    env = dict(os.environ, MS3_W=w, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true")
    r = subprocess.run([sys.executable, child, f, tests], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=560)
    for x in dict.fromkeys((r.stdout + r.stderr).splitlines()):
        if re.match(r"(V|S|LOADED) |\w*Error\b", x):
            print("RESULT", who, seed, x[:900], flush=True)
