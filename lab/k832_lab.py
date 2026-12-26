"""GROUPS(comma) LOUD [TEST]: the test of the product tree, in this process's place."""
import os, sys, runpy
g, loud = sys.argv[1], sys.argv[2]
if g != "all": os.environ["RT_GROUPS"] = g.replace(",", " ")
if loud == "1": os.environ["RT_LOUD"] = "1"
os.environ["HINDSIGHT_VERIFY"] = "1"
sys.path.insert(0, os.environ["HS_W"])
import hindsight; print("RESULT tree", hindsight.__file__, flush=True)
f = os.path.join(os.environ["HS_W"], "tests", (sys.argv[3] if len(sys.argv) > 3 else "test_bl_reads_alone") + ".py")
sys.argv = [f]
runpy.run_path(f, run_name="__main__")
