"""One part = one test file; for the two old files only the test that waited for stage 2."""
import importlib, os, sys, traceback
W = os.environ["HS_W"]
sys.path.insert(0, W)
which = sys.argv[-1]
only = {"test_bl_no_silent_loss": "a_shared_mesh_two_recorded", "test_bl_t1_added": "a_topology_change_of_the_mesh_left"}
m = importlib.import_module("tests." + which)
import hindsight
print("RESULT product", hindsight.__file__, flush=True)
bad = 0
for n, f in list(vars(m).items()):
    if n.startswith("test_") and callable(f) and f.__module__ == m.__name__ and only.get(which, "") in n:
        try:
            f()
            print("RESULT green", n, flush=True)
        except BaseException as e:
            bad += 1
            tb = traceback.extract_tb(e.__traceback__)
            print("RESULT RED", n, type(e).__name__, str(e)[:300], [(os.path.basename(x.filename), x.lineno) for x in tb[-3:]], flush=True)
print("RESULT end", which, "red", bad, flush=True)
sys.stdout.flush()
os._exit(bad != 0)
