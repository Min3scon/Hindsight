"""one-number lab. test SEED: the test file on ours and on the base (its product, our test). price: 500 keyed cameras, ms of a commit, trees in turn."""
import os, shutil, statistics, subprocess, sys, time
W, B = os.environ["HS_W"], os.environ["HS_BASE"]
def go(tree, eng, args, tag, seed="1"):
    e = dict(os.environ, PYTHONPATH=tree + os.pathsep + eng, HINDSIGHT_VERIFY="0" if "one" in args else "1", PYTHONHASHSEED=seed, BLENDER_USER_RESOURCES=os.environ["HS_OUT"] + "/../r" + tag)
    os.makedirs(e["BLENDER_USER_RESOURCES"], exist_ok=True)
    o = subprocess.run([sys.executable, "-u", *args], env=e, cwd=tree, capture_output=True, text=True, errors="replace", timeout=900)
    for l in (o.stdout + o.stderr).splitlines():
        if l.startswith(("PASS", "FAIL", "PRICE")) or "Error:" in l and "Not freed" not in l: print("RESULT", tag, "seed", seed, l[:1500], flush=True)
    print("RESULT", tag, "rc", o.returncode, flush=True)
if sys.argv[1] == "one":
    import bpy, hindsight, tests.harness as H
    from hindsight.bl import datarec, prefs, runtime
    H.fresh(); C, D = bpy.context, bpy.data
    for i in range(500):
        c = D.cameras.new("c%d" % i); o = D.objects.new("o%d" % i, c); C.scene.collection.objects.link(o)
        for f, v in ((1, 20), (20, 80)): c.lens = v; c.keyframe_insert("lens", frame=f)
    prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True; datarec.set_file_tracked(True); C.scene.frame_set(1); C.view_layer.update()
    datarec.finish_operation("Start"); runtime._tick_once(); datarec.tick(); r = []
    for k in range(9):
        for o in D.objects: o.location.x = k + 1
        C.view_layer.update(); t = time.perf_counter(); datarec.finish_operation("Move"); r.append((time.perf_counter() - t) * 1000)
    print("PRICE ms %.1f" % statistics.median(r), hindsight.__file__[-40:], flush=True); os._exit(0)
if sys.argv[1] == "test":
    shutil.copy(W + "/tests/test_bl_one_number.py", B + "/tests/")
    for tree, eng, tag in ((W, "HS_ENG", "ours"), (B, "HS_BASE_ENG", "base")): go(tree, os.environ[eng], [tree + "/tests/test_bl_one_number.py"], tag, sys.argv[2])
else:
    for i in range(5):
        for tree, eng, tag in ((W, "HS_ENG", "ours"), (B, "HS_BASE_ENG", "base")): go(tree, os.environ[eng], [os.path.abspath(__file__), "one"], tag)
