"""fx_run.py FILTER: the tests of test_bl_comeback_data of HS_T (or HS_W) whose name has FILTER, on the product HS_W."""
import os, sys, importlib.util
W = os.environ["HS_W"]; os.environ.setdefault("BROWSER", "true"); sys.path.insert(0, W)
import hindsight, tests.harness as H
print("PRODUCT", hindsight.__file__, flush=True)
spec = importlib.util.spec_from_file_location("cb", os.path.join(os.environ.get("HS_T", W), "tests", "test_bl_comeback_data.py"))
T = importlib.util.module_from_spec(spec); spec.loader.exec_module(T)
for n, f in list(vars(T).items()):
    if n.startswith("test_") and sys.argv[1] in n: H.run(f)
import bpy
print("DATA", [(o.name, o.type, o.data and o.data.name) for o in bpy.data.objects], [s.name for s in bpy.data.scenes])
H.finish()
