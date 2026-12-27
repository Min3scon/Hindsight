"""f382_lab.py diag | test | s382 ARGS"""
import os, runpy, sys
HERE = os.path.dirname(os.path.abspath(__file__)); W = os.environ["HS_W"]
os.environ["BROWSER"] = "true"
P = sys.argv[1]
if P == "s382":
    sys.argv = [HERE + "/s382_lab.py"] + sys.argv[2:]
    runpy.run_path(sys.argv[0], run_name="__main__")
    sys.exit()
if P == "pkg":
    import subprocess
    r = subprocess.run([sys.executable, W + "/tests/test_bl_adapters_package.py"], cwd=W, capture_output=True, text=True, timeout=600)
    print("RESULT pkg exit", r.returncode, (r.stdout + r.stderr)[-250:].replace(chr(10), " / "), flush=True)
    sys.exit(r.returncode)
sys.path.insert(0, W); os.chdir(W)
import hindsight
print("RESULT product", hindsight.__file__, flush=True)
from tests import test_bl_comeback_data as T
from hindsight.bl.adapters import objects, animation
from hindsight.bl import datarec
def wrap(mod, name):
    f = getattr(mod, name)
    def g(x, *a, **k):
        try: return f(x, *a, **k)
        finally:
            if getattr(x, "type", "") == "ARMATURE":
                up, w = [], sys._getframe(1)
                while w and len(up) < 5: up.append(w.f_code.co_name + ":" + str(w.f_lineno)); w = w.f_back
                b = x.pose.bones if x.pose else ()
                want = a[0] if a and isinstance(a[0], dict) else None
                print("RESULT diag", name, "bones", len(b), "cons", [c.name for p in b for c in p.constraints], "drivers",
                      [d.data_path[-22:] for d in x.animation_data.drivers] if x.animation_data else None,
                      "wanted", len(want.get("drivers") or ()) if want else want, "<", " ".join(up), flush=True)
    setattr(mod, name, g)
if P == "diag":
    for n in "write_bones", "write_pose", "write_anim": wrap(objects, n)
    wrap(animation, "_write_drivers")
bad = 0
for n in ("test_rig_comes_back_whole",) if P == "diag" else [n for n in dir(T) if n.startswith("test_")]:
    try: getattr(T, n)(); print("RESULT PASS", n, flush=True)
    except BaseException as e: bad = 1; print("RESULT FAIL", n, repr(e)[:700], flush=True)
sys.stdout.flush(); os._exit(bad)
