"""jf2_one.py FILE [test name part ...]: runs a test file of the worktree, only the tests named; H.run is wrapped"""
import os, runpy, sys
os.environ["BROWSER"] = "true %s"
W = os.environ["HS_W"]
sys.path[:0] = [W, os.environ["HS_ENG"]]
import tests.harness as H
import hindsight
print("RESULT product", hindsight.__file__, "seed", os.environ.get("PYTHONHASHSEED"))
real, want = H.run, sys.argv[2:]
H.run = lambda f, *a, **k: real(f, *a, **k) if not want or any(w in f.__name__ for w in want) else None
runpy.run_path(f"{W}/tests/{sys.argv[1]}.py", run_name="__main__")
