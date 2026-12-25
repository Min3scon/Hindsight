"""micro.py TREE: us per object of the adapters' write alone, the least of many rounds (a busy PC doesn't change it)"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, idmap, prefs, runtime
H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; datarec.set_file_tracked(True)
a = H.make_mesh(300, name="A")
for i in range(20):
    a.modifiers.new("S%d" % i, "DISPLACE"); a.constraints.new("LIMIT_LOCATION").name = "L%d" % i
obs = [bpy.data.objects.new("o%d" % i, a.data) for i in range(300)]
for o in obs: bpy.context.scene.collection.objects.link(o)
bpy.context.view_layer.update()
now = time.perf_counter
def best(f, rounds=60):
    b = 1e9
    for r in range(rounds):
        t = now(); f(r); b = min(b, now() - t)
    return b
R, O = adapters.ADAPTERS["rna"], adapters.ADAPTERS["object"]
def rows(r):
    x = float(r % 2 + 1)
    for o in obs: R.write(o, {"location": [x, 0.0, -0.0], "rotation_euler": [x, 0.0, 0.0], "scale": [x, x, x]}, lambda p: adapters.MISSING if hasattr(adapters, "MISSING") else None)
def rows_plain(r):
    x = float(r % 2 + 1)
    for o in obs: R.write(o, {"location": [x, 0.0, -0.0], "rotation_euler": [x, 0.0, 0.0], "scale": [x, x, x]})
cap = {k: v for k, v in O.capture(a).items() if k.startswith("mod:") or k == "constraints"}
import copy
two = [copy.deepcopy(cap), copy.deepcopy(cap)]
for i in (0, 1):
    for k, v in two[i].items():
        if k.startswith("mod:"): v["values"]["strength"] = float(i + 2); v["values"]["mid_level"] = i * .5
        else:
            for c in v: c["values"]["max_x"] = float(i + 1)
def structs(r): O.write(a, two[r % 2], lambda p: None)
print("RESULT rows %.2f us/object, structs %.2f us/write" % (best(rows_plain) / 300 * 1e6, best(structs, 300) * 1e6), flush=True)
os._exit(0)
