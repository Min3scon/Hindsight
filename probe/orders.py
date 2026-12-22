"""in a tree's root: the wrong jumps of every order of up to N (test_bl_shared_jump), one line per order"""
import os, sys, time; sys.path.insert(0, os.getcwd())
import tests.test_bl_shared_jump as T
n, t0, bad = int(sys.argv[-1]), time.time(), 0
for s in T.scripts(n) + ["eLefBe"]:
    if time.time() - t0 > 230: print("@@ TIME UP at", s, flush=True); break
    try: b, st = T.wrong_jumps(s)
    except Exception as x: b, st = repr(x)[:160], []
    bad += bool(b)
    print("@@", s, "WRONG" if b else "ok", str(b)[:160] if b else "", "STEPS " + str(st[:1])[:120] if st else "", flush=True)
print("@@ bad", bad, "seconds", round(time.time() - t0), flush=True)
