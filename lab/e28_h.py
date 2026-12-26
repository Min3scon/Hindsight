"""h_price.py OBJECTS: next-868 beside next-859 in turn, five times, 200 node groups; h_price.py OBJECTS TREE: one of them. ms, medians"""
import os, sys, subprocess, statistics as st
N, W = int(sys.argv[1]), os.environ["HSX"]
sys.path.insert(0, W)
import time, importlib.util, bpy, hindsight, tests.harness
s = importlib.util.spec_from_file_location("hs838h_t", os.environ["HST"] + "/tests/test_bl_evening_rest.py"); T = importlib.util.module_from_spec(s); s.loader.exec_module(T)
from hindsight.bl import datarec, runtime
print("RESULT", hindsight.__file__, flush=True)
datarec._now = lambda: T.CLOCK[0]
NEW = hasattr(runtime, "_untold")
D, C = bpy.data, bpy.context
T.seeded(1); T.H.fresh(); T.prefs.FORCE["record_scope"] = "EVERYTHING"
o = T.H.make_mesh(8, name="O")
for i in range(N - 1): C.scene.collection.objects.link(D.objects.new(f"e{i}", o.data if i % 2 else None))
def grp(n):
    g = D.node_groups.new(n, "GeometryNodeTree")
    for j in range(5): g.nodes.new("ShaderNodeMath")
    return g
for i in range(int(os.environ["E27G"])):
    g = grp(f"g{i}")
    if i % 2: g.use_fake_user = True
    else: D.objects[f"e{i // 2 % (N - 1)}"].modifiers.new("G", "NODES").node_group = g if D.objects[f"e{i // 2 % (N - 1)}"].type == "MESH" else None
C.view_layer.update(); T.L.track_all(); datarec.finish_operation("set up"); T.look()
C.view_layer.objects.active = o
def nodes(): D.objects["O"].modifiers.new("G", "NODES").node_group = grp("own")
def mv(): D.objects["O"].location.x += 1
for f in (nodes, mv, mv, nodes, mv, mv): T.act(f)
def ms(f): t = time.perf_counter(); f(); C.view_layer.update(); return 1000 * (time.perf_counter() - t)
for tl in ("own", "global"):
    C.scene.hindsight.use_global = tl == "global"
    n = int(runtime.scrub_info(C)["len"]); lo = max(0, n - 6); c, p, fr, rel = [], [], [], []
    for r in range(4):
        for to in (lo, n): c.append(ms(lambda: runtime.goto(C, to))); T.look()
        for way in (range(n, lo - 1, -1), range(lo, n + 1)):
            l = []; way = list(way)
            for i, to in enumerate(way): (fr if i > 1 else p if i else []).append(ms(lambda: runtime.goto(C, to, False, l if NEW else i > 0)))
            rel.append(ms(lambda: runtime.goto(C, way[-1], True, l if NEW else True))); T.look()
    for w, v in (("click", c), ("press", p), ("frame", fr), ("release", rel)): print("RESULT ms", tl, w, round(st.median(v), 3), flush=True)
os._exit(0)
