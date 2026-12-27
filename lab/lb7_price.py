"""lb7_price.py: one global jump over 1,000 scene steps in a file with 50 used groups, both trees in turn, five times"""
import os, statistics, subprocess, sys, time
if len(sys.argv) < 2:
    got = {"W": [], "BASE": []}
    for i in range(5):
        for t in got:
            tree = os.environ["HS_" + t]
            eng = os.environ["HS_ENG" if t == "W" else "HS_BASE_ENG"]
            r = subprocess.run([sys.executable, __file__, tree], cwd=tree, capture_output=True, text=True, errors="replace",
                               env=dict(os.environ, PYTHONPATH=os.pathsep.join((tree, eng))))
            x = [x for x in r.stdout.splitlines() if x.startswith("MS ")]
            print("RESULT price", t, i, x or (r.stdout + r.stderr)[-500:], flush=True)
            if x:
                got[t].append([float(v) for v in x[0].split()[1:4]])
    for k, name in enumerate(("back 1000", "forward 1000", "one step")):
        m = {t: statistics.median(v[k] for v in got[t]) for t in got if got[t]}
        print("RESULT price", name, m, "W/BASE", len(m) == 2 and round(m["W"] / m["BASE"], 3), flush=True)
    sys.exit()
sys.path[0:0] = [sys.argv[1]]
import bpy
import hindsight
from hindsight.bl import runtime
from tests import t1_gate_lib as L
L.fresh_scene()
bpy.ops.mesh.primitive_cube_add()
ob = bpy.context.object
for i in range(50):
    g = bpy.data.node_groups.new(f"G{i}", "GeometryNodeTree")
    g.interface.new_socket("Value", in_out="INPUT", socket_type="NodeSocketFloat")
    g.nodes.new("ShaderNodeMath")
    ob.modifiers.new(f"M{i}", "NODES").node_group = g
L.track_all()
L.tick_like("baseline")
s0 = L.max_seq()
for i in range(1000):
    bpy.context.scene.render.resolution_x = 1000 + i
    L.tick_like("size")
s1 = L.max_seq()
out = []
for to in (s0, s1, s1 - 1):
    best = []
    for _ in range(3):
        L.goto_after(s1 if to != s1 else s0)
        t = time.perf_counter()
        L.goto_after(to)
        best.append((time.perf_counter() - t) * 1000)
    out.append(sorted(best)[1])
print("MS", *[round(x, 2) for x in out], "steps", s1 - s0, hindsight.__file__, flush=True)
os._exit(0)
