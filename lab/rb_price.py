"""rb_price.py: a jump over a group step with 1,000 objects and 1,000 materials: v2/slider-rule (HS_W) and its base (HS_BASE) in turn, five pairs."""
import os, subprocess, sys, statistics, time
if len(sys.argv) > 1 and sys.argv[1] == "one":
    W = sys.argv[2]
    sys.path[:0] = [W]
    import bpy, hindsight
    import tests; tests.__path__.append(os.environ["HS_W"] + "/tests")      # (the base has no such file)
    import tests.test_bl_group_copied as T
    from hindsight.bl import datarec, runtime
    assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(W)), hindsight.__file__
    T.start(5)
    me = bpy.data.meshes.new("m")
    for i in range(1000):
        m = bpy.data.materials.new("M%d" % i); m.use_nodes = True
        o = bpy.data.objects.new("X%d" % i, me.copy()); o.data.materials.append(m)
        bpy.context.scene.collection.objects.link(o)
    T.L.track_all(); datarec.finish_operation("many"); T.look()
    T.act(lambda: T.put(bpy.data.materials["Paint"].node_tree, T.tree("New")))
    T.act(lambda: bpy.data.objects["O"].location.__setitem__(0, 3.0))
    n, big, small = T.count(), [], []
    for _ in range(7):
        for to, out in ((n - 1, small), (n - 2, big), (n - 1, big), (n, small)):
            t = time.perf_counter(); runtime.global_goto(bpy.context, to); out.append((time.perf_counter() - t) * 1000); T.look()
    print("ONE", round(statistics.median(big), 1), round(statistics.median(small), 1), flush=True)
    os._exit(0)
rows = {}
for i in range(5):
    for name in ("HS_BASE", "HS_W"):
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((os.environ[name], os.environ["HS_BASE_ENG" if name == "HS_BASE" else "HS_ENG"])))
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "one", os.environ[name]], env=env, capture_output=True, text=True)
        v = [x for x in p.stdout.splitlines() if x.startswith("ONE")]
        rows.setdefault(name, []).append(v[0].split()[1:] if v else p.stderr[-300:])
for name, r in rows.items():
    print("RESULT", name, "material step / plain move, ms:", r)
