"""jo3_lab.py I N: jo_suite.py's part | price keyed|plain: HS_BASE and HS_W in turn, five pairs (5.3 only) | child keyed|plain"""
import os, re, runpy, statistics, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))


def child():
    tree = os.environ["HS_TREE"]; sys.path.insert(0, tree)
    src = open(os.path.join(os.environ["HS_NEW"], "tests/test_bl_keyed_number.py"), encoding="utf-8").read()
    src = src[:src.index("@both\n")].replace("from hindsight.bl.adapters import keyed\n", "")
    g = {"__file__": os.path.join(tree, "tests", "x.py"), "__name__": "x"}
    exec(compile(src, "helpers", "exec"), g)
    import bpy, hindsight
    from hindsight.bl import datarec
    print("LOADED", hindsight.__file__)
    C, D, done, go = bpy.context, bpy.data, g["done"], g["go"]
    T = {}
    def t(name, f, *a):
        x = time.perf_counter(); f(*a); T.setdefault(name, []).append((time.perf_counter() - x) * 1000)
    def begin():
        g["prefs"].FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True
        datarec.set_file_tracked(True); done("Start"); done("Start")
    g["H"].fresh()
    o = D.objects.new("Box", D.meshes.new("Box")); C.collection.objects.link(o)
    m = D.materials.new("Big"); m.use_nodes = True; o.data.materials.append(m)
    nodes = [m.node_tree.nodes.new("ShaderNodeValue").name for _ in range(200)]
    begin()
    def ty(i): m.node_tree.nodes[nodes[i]].outputs[0].default_value = .3 + i / 100; done("Value")
    for i in range(40): t("nodes200_typed", ty, i)
    for _ in range(25):
        t("nodes200_back", go, -1); done(); t("nodes200_on", go, None); done()
    g["H"].fresh()
    obs = [D.objects.new("P%d" % i, None) for i in range(1000)]
    for o in obs: C.collection.objects.link(o)
    begin()
    def move():
        for o in obs: o.location.x += 1
        done("Move")
    for _ in range(8): t("move1000", move)
    for _ in range(15):
        t("move1000_back", go, -1); done(); t("move1000_on", go, None); done()
    print("PRICE", " ".join("%s=%.3f" % (k, statistics.median(v)) for k, v in T.items())); sys.stdout.flush(); os._exit(0)


def price(what):
    import bpy
    if bpy.app.version[:2] != (5, 3): print("RESULT price only on 5.3"); return
    got, script = {}, [os.path.join(HERE, "rev4_price.py")] if what == "keyed" else [os.path.abspath(__file__), "child"]
    trees = [("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"]), ("mine", os.environ["HS_W"], os.environ["HS_ENG"])]
    for i in range(5):
        for n, tree, e in trees[:: 1 if i % 2 else -1]:
            r = subprocess.run([sys.executable, *script], capture_output=True, text=True, errors="replace", cwd=tree,
                               env=dict(os.environ, HS_TREE=tree, HS_NEW=os.environ["HS_W"], PYTHONPATH=os.pathsep.join((tree, e))))
            loaded = [l for l in r.stdout.splitlines() if l.startswith("LOADED")]
            line = next((l for l in r.stdout.splitlines() if l.startswith("PRICE")), "")
            if not i or not line or "LOADED " + tree not in r.stdout: print("RESULT", n, tree, loaded, r.returncode, "" if line else "NOPRICE " + (r.stdout + r.stderr)[-500:], flush=True)
            for k, v in re.findall(r"([\w-]+)=([\d.]+)", line): got.setdefault(k, {}).setdefault(n, []).append(float(v))
    for k, v in got.items():
        b, m = (statistics.median(v.get(n) or [0]) for n in ("base", "mine"))
        print("RESULT %-16s base %.2f mine %.2f ms %+.1f %%  least %+.1f %%  runs %s %s" % (k, b, m, 100 * (m / b - 1) if b else 0, 100 * (min(v["mine"]) / min(v["base"]) - 1), v["base"], v["mine"]), flush=True)


if sys.argv[1] == "child": child()
elif sys.argv[1] == "price": price(sys.argv[2])
else: runpy.run_path(os.path.join(HERE, "jo_suite.py"), run_name="__main__")
