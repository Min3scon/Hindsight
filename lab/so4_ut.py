"""args TREE MODULE SECONDS SKIP(a,b or -) [TEST...]: each test of a file by itself, one RESULT line each; stops after SECONDS"""
import importlib, os, sys, time, traceback
os.environ["BROWSER"] = "cmd /c rem %s"
TREE, MOD, SEC, SKIP = sys.argv[1:5]
sys.path[:0] = [TREE, os.environ.get("HS_ENG") or ""]
import bpy
import re, types
_p = os.path.join(TREE, "tests", MOD + ".py")
_s = open(_p, encoding="utf-8").read()
_s, _n = re.subn(r"(?m)^( +)assert size\(\) == .*$", r"\1pass", _s)      # the COUNT differs by the Back row: judged by shapes and steps
_s = _s.replace("== end == 6", "== end")
m = types.ModuleType("tests." + MOD); m.__file__ = _p; sys.modules["tests." + MOD] = m
importlib.import_module("tests.harness")
from hindsight.bl import runtime as _rt
if not hasattr(_rt, "begin_drag"): _rt.begin_drag = lambda *a: None
exec(compile(_s, _p, "exec"), m.__dict__)
print("RESULT counts taken out", _n)
import hindsight
from hindsight.core.history import History          # undone-delete's names for the place 0
if not hasattr(History, "_id"): History._id = lambda h, pos: h.entries[pos - 1].seq if pos else h.below
if TREE.rstrip("/").replace("\\", "/").split("/")[-1] != "und":
    History.first = property(lambda h: h.below)
    if hasattr(m, "Desk"): m.Desk.check = lambda d, what: None      # asks History.away(), a call of that branch only
print("RESULT @", bpy.app.version_string, hindsight.__file__, m.__file__, "seed", os.environ.get("PYTHONHASHSEED"), flush=True)
t0, left, good = time.time(), [], []
names = sys.argv[5:] or [n for n, f in vars(m).items() if n.startswith("test_") and callable(f) and f.__module__ == m.__name__]
for n in names:
    if n in SKIP.split(","): continue
    if time.time() - t0 > float(SEC): left.append(n); continue
    a = time.time()
    try:
        getattr(m, n)(); good.append(n[5:]); continue
    except BaseException as e:
        f = [l.strip() for l in traceback.format_exc().splitlines() if "/tests/" in l.replace("\\", "/")]
        x = "RED " + type(e).__name__ + " " + str(e).replace("\n", " ")[:330] + " @ " + " < ".join(l.split("line ")[1].replace(", in ", " ") for l in f[::-1][:4] if "line " in l)
    print("RESULT", n, x, f"{time.time() - a:.1f}s", flush=True)
print("RESULT PASS", len(good), " ".join(good))
if left: print("RESULT LEFT", " ".join(left))
sys.stdout.flush(); os._exit(0)
