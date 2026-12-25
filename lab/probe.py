"""probe.py TREE CASE: one suspicion on one tree; prints RESULT lines."""
import importlib.util, os, subprocess, sys, traceback
if len(sys.argv) < 3:      # every case on both trees, each in its own process
    for c in ("limit3", "noglobal", "other", "linked", "uvmap"):
        for t in ("HS_BASE", "HS_W"):
            r = subprocess.run([sys.executable, __file__, t, c], capture_output=True, text=True, errors="replace", timeout=300)
            got = [l for l in r.stdout.splitlines() if l.startswith("RESULT")]
            print("\n".join(got) or f"RESULT {t} {c} NONE exit {r.returncode} {(r.stdout + r.stderr)[-600:]!r}", flush=True)
    sys.exit(0)
if sys.argv[1] == "HS_BASE": sys.path.insert(0, os.environ["HS_BASE_ENG"])
W = os.environ[sys.argv[1]]; sys.path.insert(0, W); sys.path.insert(0, W + "/tests")
s = importlib.util.spec_from_file_location("t", W + "/tests/test_bl_dyntopo.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
import bpy
from hindsight.bl import datarec; m.datarec = datarec
rt, C = m.runtime, bpy.context
def subdivide(me):
    import bmesh
    bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:12], cuts=1, use_grid_fill=True)
    bm.to_mesh(me); bm.free()
def out(*a): print("RESULT", os.path.basename(W), bpy.app.version_string, sys.argv[2], *a, flush=True)
def tick():
    for _ in range(3):
        for u in rt._DIRTY: rt._DIRTY[u] = 0.0
        rt._tick_once()
    m.datarec.commit(label="Change", settled=True)
def hist(ob):
    h = rt.history_of(ob)
    return (h.cursor, [e.load().label for e in h.entries]) if h else (0, [])
def start(scope):
    m.setup(); bpy.ops.object.mode_set(mode="OBJECT")
    m.prefs.FORCE["record_dyntopo"], m.prefs.FORCE["record_scope"] = False, scope
    if scope == "EVERYTHING": m.datarec.set_file_tracked(True)
    tick(); [bpy.ops.ed.undo_push(message="Add") for _ in range(3)]; return C.active_object
def mode(x):
    bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode=x); tick()
def visit():
    mode("SCULPT"); bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True); tick()
    m.in_object_mode(C.active_object, subdivide); tick()
def look(ob): return (*m.state(ob), len(ob.data.uv_layers))
def walk(ob):
    n = len(hist(ob)[1]); r = []
    for p in [*range(n, -1, -1), *range(n + 1)]:
        rt.goto(C, p); ob = C.active_object; r.append((hist(ob)[0], look(ob)))
    return r
def limit(steps, glob):
    e = C.preferences.edit
    start("EVERYTHING"); e.undo_steps, e.use_global_undo = steps, glob
    bpy.ops.ed.undo_push(message="Add"); visit(); mode("OBJECT")
    for _ in range(6): bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(1, 0, 0)); tick()
    was, way = hist(C.active_object), []
    for _ in range(9):
        r = bpy.ops.hindsight.step_back(native_fallback=True); tick(); way.append((hist(C.active_object)[0], round(C.active_object.location.x), *r))
    out("undo_steps", steps, "global undo", glob, "list", was, "Ctrl+Z x9:", way)
def other():
    a = start("SCULPT"); C.scene.tool_settings.lock_object_mode = False
    visit()
    b = bpy.data.objects.new("B", bpy.data.meshes.new("B")); C.collection.objects.link(b)
    C.view_layer.objects.active = b; tick(); rt.on_undo(); tick()
    C.view_layer.objects.active = a; tick()
    bpy.ops.object.mode_set(mode="OBJECT"); tick()
    out("after the visit is left:", hist(a), "parked", len(getattr(rt, "_UNDONE", ())), "paused", len(rt._PAUSED))
def linked():
    a = start("SCULPT"); b = a.copy(); C.collection.objects.link(b); first = look(a)
    visit(); mode("OBJECT"); last = look(C.active_object)
    out("list", hist(a), hist(b), "first", first, "last", last, "walk", walk(a))
def uvmap():
    a = start("EVERYTHING"); first = look(a)
    visit(); a.data.uv_layers.remove(a.data.uv_layers[0]); a.data.update_tag(); C.view_layer.update(); tick()
    mode("OBJECT"); a = C.active_object; last = look(a)
    out("list", hist(a), "first", first, "last", last, "walk", walk(a))
try: {"limit3": lambda: limit(3, True), "noglobal": lambda: limit(32, False), "other": other, "linked": linked, "uvmap": uvmap}[sys.argv[2]]()
except BaseException: out("ERROR", repr(traceback.format_exc()[-300:]))
sys.stdout.flush(); os._exit(0)
