import os, sys, time, statistics as st
tree = os.environ["HS_TREE"]; sys.path.insert(0, tree)
src = open(os.path.join(os.environ["HS_NEW"], "tests/test_bl_keyed_number.py"), encoding="utf-8").read()
src = src[:src.index("@both\n")].replace("from hindsight.bl.adapters import keyed\n", "")
g = {"__file__": os.path.join(tree, "tests", "x.py"), "__name__": "x"}
exec(compile(src, "helpers", "exec"), g)
import bpy, hindsight
from hindsight.bl import datarec
print("LOADED", hindsight.__file__)
C, D, PATH, done, go = bpy.context, bpy.data, g["PATH"], g["done"], g["go"]
g["H"].fresh(); N = 1000
me = D.meshes.new("m")
for i in range(N):
    o = D.objects.new("O%d" % i, D.meshes.new("m%d" % i)); C.collection.objects.link(o)
    m = D.materials.new("P%d" % i); m.use_nodes = True; o.data.materials.append(m); m.node_tree.nodes.new("ShaderNodeValue")
    for f, v in ((1, 0.0), (20, 1.0)):
        m.node_tree.nodes["Value"].outputs[0].default_value = v; m.node_tree.keyframe_insert(PATH, frame=f)
T = {}
def t(name, f, *a):
    x = time.perf_counter(); f(*a); T.setdefault(name, []).append((time.perf_counter() - x) * 1000)
g["prefs"].FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True
def base(): datarec.set_file_tracked(True); done("Start")
t("first", base); C.scene.frame_set(1); t("frame", done); done()
def ty(i): D.materials["P%d" % i].node_tree.nodes["Value"].outputs[0].default_value = .3 + i / 100; done("Value")
for i in range(12): t("type", ty, i)
for i in range(6): D.objects["O%d" % i].location.x += 1; done("Move"); done()
for _ in range(7):
    t("end-1", go, -1); done(); t("end", go, None); done()
for _ in range(7):
    t("mid", go, -9); done(); t("mid", go, -10); done()
for _ in range(3):
    t("all", go, 0); done(); t("all", go, None); done()
C.scene.frame_set(10); done()
def keyall():
    for m in D.materials:
        if m.name[0] == "P": m.node_tree.nodes["Value"].outputs[0].default_value = .9; m.node_tree.keyframe_insert(PATH, frame=10)
keyall(); t("key1000", done, "Key")
print("PRICE", " ".join("%s=%.3f" % (k, st.median(v)) for k, v in T.items())); sys.stdout.flush(); os._exit(0)
