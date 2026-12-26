"""e17_who.py [SCRIPT ARGS] (or HS_SCRIPT): runs a script as it is and says at its end which hindsight it had loaded; not HSV's = exit 97"""
import atexit, os, runpy, sys
real = os._exit
def who():
    m = sys.modules.get("hindsight"); f = os.path.realpath(m.__file__) if m else "none"; ok = os.path.normcase(f).startswith(os.path.normcase(os.path.realpath(os.environ["HSV"])) + os.sep)
    print("\nRESULT FILE" if ok else "\nRESULT WRONG TREE", f, flush=True); return ok
def out(code=0): real(code if who() else 97)
os._exit = out; atexit.register(who)
if os.environ.get("HS_SCRIPT"): sys.argv = [os.environ["HS_SCRIPT"]]
else: sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))
runpy.run_path(sys.argv[0], run_name="__main__")
