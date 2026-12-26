"""made-up records reach the writer in a real jump; one process each, 10 s for the jump"""
import os, sys, subprocess
CASES = ["none", "str", "nolayers", "layers_none", "wrong_layer", "noname", "neg", "zero", "tenmillion", "count_more", "count_less", "nan", "inf", "badtype", "baddomain", "badattr", "frames_bad", "frames_twice", "huge_frame", "legacy_flip", "values_bad", "sizes_str", "bigint", "longname"]
if len(sys.argv) < 2:
    for t in ("W", "BASE"):
        for c in CASES:
            try:
                p = subprocess.run([sys.executable, os.path.abspath(__file__), t, c], capture_output=True, text=True, timeout=90)
                ls = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
                if not any("SURVIVED" in l for l in ls): ls.append(f"RESULT {t} {c} DIED code {p.returncode} {(p.stderr.strip().splitlines() or ['?'])[-1][-160:]}")
            except subprocess.TimeoutExpired: ls = [f"RESULT {t} {c} HANGS"]
            print("\n".join(l for l in ls if "FROM" not in l or c == "none"), flush=True)
    sys.exit()
TREE, CASE = sys.argv[1:3]
sys.path[:0] = [os.environ["HS_" + TREE], os.environ["HS_ENG" if TREE == "W" else "HS_BASE_ENG"]]
import bpy, time, copy
import tests.harness as H
from tests import t1_gate_lib as L
import hindsight
from hindsight.core import globaltl
from hindsight.bl import datarec, runtime
from hindsight.bl.adapters import geometry
C, D = bpy.context, bpy.data; OLD = bpy.app.version < (4, 3); T = f"RESULT {bpy.app.version_string[:3]} {TREE} {CASE}"
print(T, "FROM", os.path.dirname(hindsight.__file__), flush=True)
def tick(): C.view_layer.update(); runtime._tick_once(); datarec.tick(); C.view_layer.update()
def settle(): datarec.commit(label="Change", uids=None, mesh=True, settled=True); tick()
glen = lambda: globaltl.global_length(runtime.reg(), runtime._visible_uids())
def rec(label):
    for o in C.scene.objects: o.update_tag(); o.data and o.data.update_tag()
    tick(); L.tick_like(label); tick()
def bend(g):
    g = copy.deepcopy(g); ls = g.get("layers") or [{}]; f = (ls[0].get("frames") or [[1, {}]])[0][1]
    st = f.get("strokes") if OLD else f
    def sizes(v, n=None):
        if OLD: f["strokes"] = [dict(st[0], n=v)] * (n or 1) if st else [{"n": v}]
        else: f["sizes"] = [v] * (n or 1)
    def pos(v):
        if OLD: st[0]["co"] = [v] * len(st[0]["co"])
        else: f["attrs"]["position"][2] = [v] * len(f["attrs"]["position"][2])
    c = CASE
    if c == "none": return None
    if c == "str": return "x"
    if c == "nolayers": return {}
    if c == "layers_none": g["layers"] = None
    if c == "wrong_layer": g["layers"] = [{"name": "Nope", "values": {"opacity": 3}, "frames": [[5, {}]]}]
    if c == "noname": ls[0].pop("name")
    if c == "neg": sizes(-5)
    if c == "zero": sizes(0, 3)
    if c == "tenmillion": sizes(10_000_000)
    if c == "bigint": sizes(2 ** 31 - 1)
    if c == "sizes_str": sizes("9")
    if c == "count_more": sizes(500)
    if c == "count_less": sizes(1)
    if c == "nan": pos(float("nan"))
    if c == "inf": pos(1e39)
    if c == "badtype" and not OLD: f["attrs"]["position"][1] = "NOPE"
    if c == "baddomain" and not OLD: f["attrs"]["position"][0] = "FACE"
    if c == "badattr" and not OLD: f["attrs"]["material_index"] = ["POINT", "FLOAT", [1.0]]; f["attrs"]["cyclic"] = ["CURVE", "STRING", ["a"]]
    if c == "badattr" and OLD: st[0]["pressure"] = ["a"]
    if c == "frames_bad": ls[0]["frames"] = [["a", None], [None, {}]]
    if c == "frames_twice": ls[0]["frames"] = ls[0]["frames"] * 3; g["layers"] = ls * 3
    if c == "huge_frame": ls[0]["frames"][0][0] = 2 ** 40
    if c == "legacy_flip": g["legacy"] = not g.get("legacy"); ls[0]["frames"] = [[1, {"strokes": [{"n": 3}]} if not OLD else {"sizes": [3]}]]
    if c == "values_bad": ls[0]["values"] = {"opacity": "x", "blend_mode": 9, "tint_color": None}
    if c == "longname": ls[0]["name"] = "n" * 5000
    return g
H.fresh(); bpy.ops.mesh.primitive_cube_add(); L.track_all(); datarec.set_file_tracked(True); runtime.set_global(C, True); tick(); L.tick_like("Start"); tick()
low = glen(); (bpy.ops.object.gpencil_add if OLD else bpy.ops.object.grease_pencil_add)(type="STROKE"); g = C.object; rec("Add"); g.location.x = 2; rec("Move"); top = glen()
runtime.goto(C, low); tick(); settle()
for d in list(D.grease_pencils) + list(getattr(D, "grease_pencils_v3", ())): (getattr(D, "grease_pencils_v3", None) or D.grease_pencils).remove(d) if not d.users else None
hit = [0]; orig = geometry.write_geometry
def bad(d, r, *a, **k):
    if "GreasePencil" in d.bl_rna.identifier: hit[0] += 1; r = bend(r)
    return orig(d, r, *a, **k)
for m in list(sys.modules.values()):
    if getattr(m, "write_geometry", None) is orig: m.write_geometry = bad
t = time.perf_counter(); e = ""
try:
    for q in range(low + 1, top + 1): runtime.goto(C, q); tick(); settle()
except Exception as x: e = f"RAISED {type(x).__name__}: {str(x)[:120]}"
s = time.perf_counter() - t
for m in list(sys.modules.values()):
    if getattr(m, "write_geometry", None) is bad: m.write_geometry = orig
try: C.view_layer.update(); runtime.goto(C, low); tick(); runtime.goto(C, top); tick(); [o.evaluated_get(C.evaluated_depsgraph_get()) for o in C.scene.objects]
except Exception as x: e += f" AFTER {type(x).__name__}: {str(x)[:120]}"
print(T, f"SURVIVED hits={hit[0]} {s:.2f}s steps {top}->{glen()} {'SLOW' if s > 10 else ''} {e}", flush=True); os._exit(0)
