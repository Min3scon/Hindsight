# ms5_see.py out|small : out = t1_outside's five, ours beside the base (what _back_from_end, _back_steps, _take_back do), small = first error lines
import os, re, subprocess, sys
CHILD = r'''
import sys, os, traceback
w = os.environ["MS4_W"]
sys.path.insert(0, w + "/tests"); sys.path.insert(0, w)
name, p = sys.argv.pop(1), w + "/tests/test_bl_t1_outside.py"
src = open(p, encoding="utf-8").read()
g = {"__name__": "test_bl_t1_outside", "__file__": p}
exec(compile(src[:src.index("\nfor fn in (test_record_everything_switched_off_and_on")], p, "exec"), g)
import hindsight
from hindsight.bl import runtime as rt, idmap
from hindsight import log
from hindsight.core.history import History
print("LOADED", hindsight.__file__, flush=True)
def wrap(owner, n, show):
    real = getattr(owner, n)
    def f(*a, **k):
        try:
            r = real(*a, **k)
        except Exception as e:
            print("T", n, show(a, k), "RAISED", type(e).__name__, str(e)[:80], flush=True); raise
        print("T", n, show(a, k), "->", str(r)[:50], flush=True)
        return r
    setattr(owner, n, f)
nm = lambda u: getattr(idmap.find(u), "name", "(gone)")
of = lambda e: str(getattr(e, "of", "-"))[:4]
es = lambda h, c: [(e.seq, e.kind, of(e), (e.meta.get("extra") or {}).get("back")) for e in h.entries[c:]]
wrap(rt, "_play_alone", lambda a, k: (nm(a[1]), a[3], a[4]))
wrap(rt, "_back_from_end", lambda a, k: (nm(a[1]), "c", a[3], "mesh", str(a[2].values.get(("rna", "data")))[:4], str(a[5].get(("rna", "data")))[:4], "steps", es(a[0], a[3])))
wrap(rt, "_take_back", lambda a, k: (nm(a[1]), k, es(a[0], a[0].cursor)))
wrap(rt, "_back_missing", lambda a, k: (nm(a[1]), a[0].cursor, len(a[0].entries)))
if hasattr(History, "_stop"):
    wrap(History, "_stop", lambda a, k: (nm(a[1].target), a[1].seq, a[1].kind, of(a[1]), "forward", a[2], "real", a[3] is rt.BODIES))
once = log.error_once
log.error_once = lambda key, msg, e=None: (print("T error", msg[:160], flush=True), once(key, msg, e))[1]
try:
    g[name]()
    print("V PASS", name, flush=True)
except BaseException as e:
    at = traceback.extract_tb(e.__traceback__)[-1]
    print("V FAIL", name, at.lineno, type(e).__name__, str(e)[:200].replace("\n", " "), flush=True)
os._exit(0)
'''
child = os.path.join(os.environ["HS_OUT"], "ms5_child.py")
open(child, "w").write(CHILD)
FIVE = ("weights_ahead_on_a_copy_with_its_own_mesh", "an_object_with_steps_ahead_is_deleted", "objects_added_and_deleted_ahead_with_their_own_steps",
        "the_object_deleted_ahead_is_the_one_changed", "what_a_step_on_a_shared_mesh_leaves_out")


def run(who, seed, *cmd):
    w, eng = (os.environ[k] for k in (("HS_W", "HS_ENG") if who == "ours" else ("HS_BASE", "HS_BASE_ENG")))
    env = dict(os.environ, MS4_W=w, PYTHONPATH=w + os.pathsep + eng, PYTHONHASHSEED=seed, BROWSER="true")
    try:
        r = subprocess.run([sys.executable, *(c.replace("W/", w + "/") for c in cmd)], cwd=w, env=env, capture_output=True, text=True, errors="replace", timeout=800)
    except subprocess.TimeoutExpired:
        return ["V TIMEOUT"], None
    return (r.stdout + r.stderr).splitlines(), r.returncode


if sys.argv[1] == "out":
    seeds = sys.argv[2:] or ["3"]
    for n in FIVE:
        for who, seed in [("ours", s) for s in seeds] + [("base", "3")]:
            for x in dict.fromkeys(run(who, seed, child, "test_global_" + n)[0]):
                if x.startswith(("V ", "T ", "LOADED")):
                    print("RESULT", who, seed, x[:330], flush=True)
else:
    for seed in sys.argv[2:] or ["3"]:
        for f in ("core_native_steps", "bl_outside_change_limits", "bl_quick_two", "bl_crash_attacks", "bl_v1_move_in"):
            lines, rc = run("ours", seed, f"W/tests/test_{f}.py")
            print("RESULT", "file", f, seed, "rc", rc, "FAIL lines", sum("FAIL" in x for x in lines), flush=True)
            for i, x in enumerate(lines):
                if "FAIL" in x or re.match(r"\w*(Error|Exception)\b", x):
                    at = next((y.strip() for y in reversed(lines[max(0, i - 12):i]) if 'File "' in y), "")
                    print("RESULT", f, x[:200], "|", at[-70:], flush=True)
