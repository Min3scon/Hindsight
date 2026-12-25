"""speed.py TREE: ms of a jump over 100 steps on an object with many values, and of one over 1,000 objects"""
import os, sys, time, statistics as S
sys.path.insert(0, sys.argv[1])
import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, prefs, runtime
now = time.perf_counter; out = {}
real = datarec.write; part = [0]
def write(*a, **k):
    t = now(); r = real(*a, **k); part[0] += now() - t; return r
datarec.write = write
def goto(k, pos):
    a = now(); part[0] = 0; runtime.goto(bpy.context, pos); out.setdefault(k, []).append((now() - a) * 1000); out.setdefault('w_' + k, []).append(part[0] * 1000)
def start():
    H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; datarec.set_file_tracked(True)
    a = H.make_mesh(300, name="A"); bpy.context.view_layer.objects.active = a; return a
a = start()
for i in range(20):
    a.modifiers.new("S%d" % i, "DISPLACE"); a.constraints.new("LIMIT_LOCATION").name = "L%d" % i
    m = bpy.data.materials.new("M%d" % i); m.use_nodes = True; a.data.materials.append(m)
for i in range(60): a["p%d" % i] = float(i)
datarec.commit("Add"); h = runtime.history_of(a); n0 = len(h.entries) if h else 0
for x in range(100):
    a.location = x, x, x; a.rotation_euler = x * .01, 0, 0; a.scale = 1 + x, 1, 1
    for i in range(20):
        a.modifiers[i].strength = x; a.modifiers[i].mid_level = x * .001; a.constraints[i].max_x = x
        a.data.materials[i].node_tree.nodes[0].inputs[1].default_value = x * .01; a.data.materials[i].roughness = x * .01
    for i in range(60): a["p%d" % i] = float(x + i)
    a.update_tag(); bpy.context.view_layer.update(); datarec.commit("Move")
n = len(runtime.history_of(a).entries); assert n - n0 == 100, (n0, n)
for _ in range(40): goto("values_back", n - 100); goto("values_on", n)
for _ in range(20): goto("one_step", n - 1); goto("one_step", n)
assert tuple(a.location) == (99, 99, 99) and a["p3"] == 102 and a.modifiers[19].strength == 99
out2 = dict(out)
a = start(); runtime._scene_props(bpy.context).use_global = True
obs = [bpy.data.objects.new("o%d" % i, a.data) for i in range(1000)]
for o in obs: bpy.context.scene.collection.objects.link(o)
bpy.context.view_layer.update(); datarec.commit("Add")
for x in 1, 2, 3:
    for i, o in enumerate(obs): o.location = x, i, 0; o.rotation_euler.x = x; o.scale = x, x, x
    bpy.context.view_layer.update(); datarec.commit("Move")
g = len(runtime._groups(runtime._visible_uids()))
for _ in range(6):
    goto("objects_back", g - 3); assert obs[999].location.x == 0, obs[999].location
    goto("objects_on", g); assert obs[999].location.x == 3 and obs[0].scale.x == 3
print("RESULT", "g", g, *["%s=%.2f" % (k, S.median(v[1:])) for k, v in out.items()], flush=True)
os._exit(0)
