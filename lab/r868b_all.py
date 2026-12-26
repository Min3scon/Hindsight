"""r868b_all.py FIRST LAST [BASE]: every row of test_bl_reopen_unused.py on HS_W (BASE: on HS_BASE), none stops; RESULT lines."""
import os, sys, collections, importlib.util
W = os.environ["HS_W"]; P = os.environ["HS_BASE"] if len(sys.argv) > 3 else W; sys.path.insert(0, P)
import bpy, hindsight, tests.harness
sp = importlib.util.spec_from_file_location("ru", W + "/tests/test_bl_reopen_unused.py"); M = importlib.util.module_from_spec(sp); sp.loader.exec_module(M)
bad, n, first = collections.Counter(), collections.Counter(), {}
rows = [(k, b, s, i, None) for i in range(int(sys.argv[1]), int(sys.argv[2])) for k in M.KINDS for b in (0, 1, 3) for s in (10, 0)]
rows += [("chain", b, 0, int(sys.argv[1]), r) for r in M.REAL for b in (0, 3)[r.count("active_material"):]]
for c in rows:
    w = "real" if c[4] else "open"; n[w] += 1
    try: M.case(*c)
    except Exception as e: bad[w, c[0], c[1], c[2], (c[4] or "")[:30]] += 1; first.setdefault((w, c[0]), type(e).__name__ + str(e)[:160])
print("RESULT", bpy.app.version_string, hindsight.__file__, "bad", sum(bad.values()), "of", dict(n), str(dict(bad))[:400], flush=True)
print("RESULT first", str(list(first.items())[:2])[:400], flush=True); os._exit(0)
