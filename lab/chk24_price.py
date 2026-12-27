"""1,000 objects with a keyed material each, 900 hidden (eye or monitor); ms, the middle one"""
import json, os, sys, time; W = os.environ["HS_TREE"]; sys.path.insert(0, W + "/tests"); sys.path.insert(0, W)
import statistics as S
import bpy, hindsight, tests.harness as H
from hindsight.bl import datarec, prefs, runtime
print("FILE", hindsight.__file__)
C, D, P = bpy.context, bpy.data, 'nodes["Value"].outputs[0].default_value'
def done(l=None):
    C.view_layer.update(); runtime._tick_once(); datarec.tick()
    if l: datarec.finish_operation(l)
    C.view_layer.update()
H.fresh(); bpy.ops.mesh.primitive_cube_add(); me = C.object.data; first = C.object
for i in range(1000):
    m = D.materials.new("M%d" % i); m.use_nodes = True; t = m.node_tree; t.nodes.new("ShaderNodeValue")
    for fra, v in ((1, 0.0), (20, 1.0)): t.nodes["Value"].outputs[0].default_value = v; t.keyframe_insert(P, frame=fra)
    o = D.objects.new("O%d" % i, me.copy()); o.data.materials.append(m); C.collection.objects.link(o)
prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True; datarec.set_file_tracked(True); C.scene.frame_set(1); done("Start"); done("Start")
for o in D.objects: o.location.y += 1
done("Move all")
for i in range(100, 1000):
    if sys.argv[1] == "eye": D.objects["O%d" % i].hide_set(True)
    else: D.objects["O%d" % i].hide_viewport = True
done("Hide"); done()
for i in range(3): D.objects["O%d" % i].location.x += 1; done("Move")
D.materials["M0"].node_tree.nodes["Value"].outputs[0].default_value = 0.7; done("Value"); done()
n = runtime.scrub_info(C)["len"]
def ms(f, k):
    r = []
    for _ in range(k): a = time.perf_counter(); f(); r.append((time.perf_counter() - a) * 1000)
    return S.median(r)
def tick(): runtime._tick_once(); datarec.tick()
def frame(): C.scene.frame_set(C.scene.frame_current % 20 + 1); done()
def goto(i): runtime.goto(C, i); C.view_layer.update()        # (what Blender does before it draws)
def step(): goto(n - 1); goto(n)
def move(): goto(n - 2); goto(n - 1)
def far(): goto(0); goto(n)
tick()
r = {"steps": n, "idle tick": ms(tick, 300), "slider, the number": ms(step, 9) / 2, "slider, a move": ms(move, 9) / 2, "slider, all the way": ms(far, 3) / 2, "frame jump": ms(frame, 9)}
r["steps after"] = runtime.scrub_info(C)["len"]
print("RESULT " + json.dumps(r)); sys.stdout.flush(); os._exit(0)
