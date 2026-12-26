"""hack868g_case.py TREE FIRST LAST: the cases of test_bl_reopen_unused.py on TREE, seeds FIRST..LAST, all kinds, places and limits; none stops."""
import os, sys, time, collections
W, A, B = os.environ["HS_W"], int(sys.argv[1]), int(sys.argv[2]); sys.path.insert(0, W)
import bpy, hindsight, importlib.util
import tests.harness
sp = importlib.util.spec_from_file_location("ru", os.path.join(W, "tests", "test_bl_reopen_unused.py")); M = importlib.util.module_from_spec(sp); sp.loader.exec_module(M)
bad, n, first, t = collections.Counter(), 0, {}, time.time()
for seed in range(A, B):
    for k in M.KINDS:
        for back in (0, 1, 3):
            for s in (10, 0):
                n += 1
                try: M.case(k, back, s, seed)
                except Exception as e: bad[(k, back, s)] += 1; first.setdefault(k, type(e).__name__ + str(e)[:150])
print("RESULT", bpy.app.version_string, hindsight.__file__, flush=True)
if first: print("RESULT first", list(first.items())[:2], flush=True)
print("RESULT bad", sum(bad.values()), "of", n, str(dict(bad))[:170], round(time.time() - t), "s", flush=True); os._exit(0)
