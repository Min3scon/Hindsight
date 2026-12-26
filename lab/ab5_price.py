"""1,000 keyed materials: the idle tick, a jump over one step, the slider from the end to 0 and back; ms, the middle one"""
import os, sys, time; W = os.environ["HS_TREE"]; sys.path.insert(0, W + "/tests"); sys.path.insert(0, W)
import statistics as S
import bpy, hindsight, tests.harness as H
from hindsight.bl import datarec, prefs, runtime
print("FILE", hindsight.__file__)
C, D, P = bpy.context, bpy.data, 'nodes["Value"].outputs[0].default_value'
ONE = sys.argv[1] == "one"      # one object with 1,000 slots, else 1,000 objects
def done(l=None):
    C.view_layer.update(); runtime._tick_once(); datarec.tick()
    if l: datarec.finish_operation(l)
    C.view_layer.update()
H.fresh(); bpy.ops.mesh.primitive_cube_add(); me = C.object.data; first = C.object
for i in range(1000):
    m = D.materials.new("M%d" % i); m.use_nodes = True; t = m.node_tree; t.nodes.new("ShaderNodeValue")
    for fra, v in ((1, 0.0), (20, 1.0)): t.nodes["Value"].outputs[0].default_value = v; t.keyframe_insert(P, frame=fra)
    if ONE: me.materials.append(m)
    else:
        o = D.objects.new("O%d" % i, me.copy()); o.data.materials.append(m); C.collection.objects.link(o)
prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True; datarec.set_file_tracked(True); C.scene.frame_set(1); done("Start"); done("Start")
obs = [first] * 6 if ONE else [D.objects["O%d" % i] for i in range(6)]
for o in obs: o.location.x += 1; done("Move")
if not ONE:
    for o in D.objects: o.location.y += 1
    done("Move all")
n = runtime.scrub_info(C)["len"]
def ms(f, k):
    r = []
    for _ in range(k): a = time.perf_counter(); f(); r.append((time.perf_counter() - a) * 1000)
    return S.median(r)
def tick(): runtime._tick_once(); datarec.tick()
tick()
print("RESULT", "one" if ONE else "many", n, "tick %.4f" % ms(tick, 300), end=" ")
def act(): first.location.z += 1; done("Move")
def com(): first.update_tag(); done("Move")
def step(): runtime.goto(C, n - 1); runtime.goto(C, n)
def far(): runtime.goto(C, 0); runtime.goto(C, n)
def mid(): runtime.goto(C, 1); runtime.goto(C, 2)
print("last %.2f" % ms(step, 7), "far %.2f" % ms(far, 5), "mid %.2f" % ms(mid, 7), "com %.3f" % ms(com, 15), "act %.3f" % ms(act, 15))
sys.stdout.flush(); os._exit(0)
