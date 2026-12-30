# ms4_out.py K : test_bl_t1_outside.py's tests, every sixth from the K-th, each in its own process, ours beside the base, one seed. V = verdict
import os, re, subprocess, sys
CHILD = r'''
import sys, os, traceback
w = os.environ["MS4_W"]
sys.path.insert(0, w + "/tests"); sys.path.insert(0, w)
name, p = sys.argv.pop(1), w + "/tests/test_bl_t1_outside.py"
src = open(p, encoding="utf-8").read()
cut = src.index("\nfor fn in (test_record_everything_switched_off_and_on")
g = {"__name__": "test_bl_t1_outside", "__file__": p}
exec(compile(src[:cut], p, "exec"), g)
import hindsight
print("LOADED", hindsight.__file__, flush=True)
try:
    g[name]()
    print("V PASS", name, flush=True)
except BaseException as e:
    at = [x for x in traceback.extract_tb(e.__traceback__)][-1]
    print("V FAIL", name, os.path.basename(at.filename), at.lineno, type(e).__name__, str(e)[:120].replace("\n", " "), flush=True)
os._exit(0)
'''
child = os.path.join(os.environ["HS_OUT"], "ms4_child.py")
open(child, "w").write(CHILD)
src = open(os.environ["HS_W"] + "/tests/test_bl_t1_outside.py", encoding="utf-8").read()
names = re.findall(r"^def (test_\w+)\(\)", src, re.M)[int(sys.argv[1])::6]
print("RESULT tests", len(names), flush=True)
for n in names:
    for who in ("ours", "base"):
        w, eng = (os.environ[k] for k in (("HS_W", "HS_ENG") if who == "ours" else ("HS_BASE", "HS_BASE_ENG")))
        env = dict(os.environ, MS4_W=w, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED="3", BROWSER="true")
        try:
            r = subprocess.run([sys.executable, child, n], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=150)
            out = [x for x in r.stdout.splitlines() if x.startswith(("V ", "LOADED"))]
            if not any(x.startswith("V ") for x in out):
                out.append(f"V DIED {n} rc {r.returncode} {(r.stderr.strip().splitlines() or [''])[-1][:120]}")
        except subprocess.TimeoutExpired:
            out = [f"V TIMEOUT {n}"]
        for x in out:
            print("RESULT", who, x[:280], flush=True)
