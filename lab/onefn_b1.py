"""onefn_r1.py TREE FN PART PARTS: one test function of test_bl_shared_jump (its orders cut in parts), or 641:script+script"""
import sys, time
T, fn, part, parts = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]); sys.path[:0] = [T, T + "/tests"]
import bpy, hindsight
print("FILE", hindsight.__file__)
import tests.test_bl_shared_jump as S
t0 = time.time()
if fn.startswith("641"):
    J = [(s, z, e) for s in fn[4:].split("+") for z in ((60, 30), (60, 60)) for e in (True, False)[:1 if "a" in s else 2]]
    for s, z, e in J[part::parts]:
        b = S.wrong_after(s, z, e)
        print("RES", "ok" if not b else "WRONG", s, z, "global" if e else "own", len(b), str(b[:1])[:140], flush=True)
else:
    o = S.scripts; fn, _, only = fn.partition("="); S.scripts = lambda n: [only] if only else o(n)[part::parts]
    try: getattr(S, fn)(); print("RES ok", fn, part)
    except Exception as e: print("RES WRONG", fn, part, str(e)[:900])
print("TIME", round(time.time() - t0))
