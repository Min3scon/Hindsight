"""both trees in turn, five times, the middle one: 5,000 strokes of 100 points"""
import os, sys, subprocess, statistics as st, time
if len(sys.argv) < 2:
    import collections
    r = collections.defaultdict(list); N = int(os.environ.get("H862_N", 5))
    for i in range(N):
        for t in ("BASE", "W"):
            p = subprocess.run([sys.executable, os.path.abspath(__file__), t], capture_output=True, text=True, timeout=700)
            ls = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
            if i == 0 or not ls: print("\n".join(l for l in ls if "ms" not in l) or p.stderr[-500:], flush=True)
            for l in ls:
                if " ms " in l: _, _, tree, what, _, v = l.split(); r[what, tree].append(float(v))
    for w in dict.fromkeys(k[0] for k in r):
        a, b = st.median(r[w, "BASE"] or [0]), st.median(r[w, "W"] or [0])
        print(f"RESULT price {w}: a1eb9452 {a:.0f}, #862 {b:.0f}", "FINDING" if b > 2 * a and b - a > 300 else "", flush=True)
    sys.exit()
TREE = sys.argv[1]
sys.path[:0] = [os.environ["HS_" + TREE], os.environ["HS_ENG" if TREE == "W" else "HS_BASE_ENG"]]
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
import hindsight
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime
C, D = bpy.context, bpy.data; OLD = bpy.app.version < (4, 3); V = bpy.app.version_string[:3]
print("RESULT", V, TREE, "FROM", os.path.dirname(hindsight.__file__))
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def settle(): datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()
glen = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
def timed(what, f):
    t = time.perf_counter(); f(); print("RESULT", V, TREE, what, "ms", round((time.perf_counter() - t) * 1000, 1))
def rec(label):
    for o in C.scene.objects: o.update_tag(); o.data and o.data.update_tag()
    tick(); L.tick_like(label); tick()
N = 5000
H.fresh(); bpy.ops.mesh.primitive_cube_add(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
low = glen()
(bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type="EMPTY"); g = C.object
l = g.data.layers.new("L"); f = l.frames.new(1)
def many(n):
    if OLD:
        for i in range(n):
            s = f.strokes.new(); s.points.add(100); s.points.foreach_set("co", [((i + j) % 97) / 9 for j in range(300)])
    else:
        f.drawing.add_strokes([100] * n); a = f.drawing.attributes["position"].data; a.foreach_set("vector", [(j % 997) / 9 for j in range(len(a) * 3)])
many(N); timed("add", lambda: rec("Add"))
many(1); timed("stroke", lambda: rec("Stroke"))
g.location.x = 2; timed("move", lambda: rec("Move"))
timed("idle_tick", tick)
bpy.ops.mesh.primitive_cube_add(); timed("cube_after", lambda: rec("Cube"))
for o in C.scene.objects: o.select_set(o == g)
C.view_layer.objects.active = g; bpy.ops.object.delete(); timed("delete", lambda: rec("Delete"))
top = glen()
for w, p in (("back_over_delete", top - 1), ("to_start", low), ("to_end_minus1", top - 1), ("over_delete", top), ("start_to_end", None)):
    if p is None: runtime.goto(C, low); tick(); settle(); p = top - 1
    timed(w, lambda: (runtime.goto(C, p), tick(), settle()))
print("RESULT", V, TREE, "STEPS", top, glen(), "GP there", any(o.type in ("GPENCIL", "GREASEPENCIL") for o in C.scene.objects))
try:
    import resource; print("RESULT", V, TREE, "maxrss_MB", "ms", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
except ImportError: pass
sys.stdout.flush(); os._exit(0)
