"""fewest steps: a new text made at place 0 (Global), then the end, the start, the end; with and without a new scene before"""
import os, sys, importlib.util, bpy
W = os.environ["HSX"]; sys.path.insert(0, W)
import hindsight, tests.harness
s = importlib.util.spec_from_file_location("e27t", os.environ["HST"] + "/tests/test_bl_evening_rest.py"); T = importlib.util.module_from_spec(s); s.loader.exec_module(T)
from hindsight.bl import datarec, runtime
datarec._now = lambda: T.CLOCK[0]; D = bpy.data
for name, first in (("moves", (T.move, T.move)), ("a scene", (T.move, lambda: D.scenes.new("N"), T.move)), ("a text", (T.move, T.text, T.move)), ("a material", (T.move, T.material, T.move))):
    T.seeded(1); T.H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"
    o = T.H.make_mesh(8, name="O"); bpy.context.view_layer.update(); T.L.track_all(); datarec.finish_operation("set up"); T.look()
    for f in first: T.act(f)
    bpy.context.scene.hindsight.use_global = True; T.goto("global", 0); T.act(lambda: D.texts.new("Zz")); r = ["Zz" in D.texts]
    for k in (99, 0, 99): T.goto("global", k); r.append("Zz" in D.texts)
    print("RESULT few", name, "made, end, start, end:", r, flush=True)
sys.stdout.flush(); os._exit(0)
