"""GROUPS(comma) RED(-|slot|trail) [TEST]: the test of the product tree; RED takes one cure out, then the test must fail."""
import os, sys, runpy
g, red = sys.argv[1], sys.argv[2]
if g != "all": os.environ["RT_GROUPS"] = g.replace(",", " ")
os.environ["HINDSIGHT_VERIFY"] = "1"
sys.path.insert(0, os.environ["HS_W"])
import hindsight
from hindsight.bl.adapters import core, particles
if red == "slot": particles._PART_SKIP = particles._PART_SKIP - {"material_slot"}
if red == "trail": core._no_slot = lambda k, a, b, path: k == "slot" and path.endswith(core.ANIM_KEY) and not a.get(k) and not b.get(k)
if red == "font": core._value = getattr
print("RESULT tree", hindsight.__file__, "red", red, "skip", "material_slot" in particles._PART_SKIP, flush=True)
f = os.path.join(os.environ["HS_W"], "tests", (sys.argv[3] if len(sys.argv) > 3 else "test_bl_reads_alone") + ".py")
sys.argv = [f]
runpy.run_path(f, run_name="__main__")
