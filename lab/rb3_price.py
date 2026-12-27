"""rb3_price.py KIND: a jump through goto (the slider's way) over a material step and over a plain move, HS_BASE and HS_W in turn, five pairs"""
import os, subprocess, sys, statistics, time
KIND = sys.argv[-1]
if sys.argv[1] == "one":
    W = sys.argv[2]
    sys.path[:0] = [W]
    import bpy, hindsight
    import tests; tests.__path__.append(os.environ["HS_W"] + "/tests")      # (the base has no such file)
    import tests.test_bl_group_copied as T
    from hindsight.bl import datarec, runtime
    assert os.path.realpath(hindsight.__file__).startswith(os.path.realpath(W)), hindsight.__file__
    T.start(5)
    D, link = bpy.data, bpy.context.scene.collection.objects.link
    if KIND == "points":
        me = D.meshes.new("m"); me.vertices.add(1000000)
        me.vertices.foreach_set("co", [float(i % 997) for i in range(3000000)])
        link(D.objects.new("X", me))
    else:
        me = D.meshes.new("m")
        for i in range(10000 if KIND == "objects" else 1000):
            o = D.objects.new("X%d" % i, me if KIND == "objects" else me.copy()); link(o)
            if KIND == "materials":
                m = D.materials.new("M%d" % i); m.use_nodes = True
                o.data.materials.append(m)
    T.L.track_all(); datarec.finish_operation("many"); T.look()
    T.act(lambda: T.put(D.materials["Paint"].node_tree, T.tree("New")))
    T.act(lambda: D.objects["O"].location.__setitem__(0, 3.0))
    n, big, small = T.count(), [], []
    for _ in range(5):
        for to, out in ((n - 1, small), (n - 2, big), (n - 1, big), (n, small)):
            t = time.perf_counter(); runtime.goto(bpy.context, to); out.append((time.perf_counter() - t) * 1000); T.look()
    print("ONE", round(statistics.median(big), 1), round(statistics.median(small), 1), flush=True)
    os._exit(0)
for i in range(5):
    for name in ("HS_BASE", "HS_W"):
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((os.environ[name], os.environ["HS_BASE_ENG" if name == "HS_BASE" else "HS_ENG"])))
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "one", os.environ[name], KIND], env=env, capture_output=True, text=True)
        v = [x for x in p.stdout.splitlines() if x.startswith("ONE")]
        print("RESULT price", KIND, name, "material step / plain move ms:", v[0].split()[1:] if v else p.stderr[-400:], flush=True)
