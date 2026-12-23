import json, os, sys, traceback; sys.path.insert(0, os.getcwd())
import bpy, hindsight
import tests.harness as H
from hindsight.bl import datarec, runtime
WHAT, D = sys.argv[sys.argv.index("--") + 1:][:2]; os.makedirs(D, exist_ok=True); C = bpy.context; KIND = WHAT[4:]; FILE = D + f"/s{KIND}"       # makes: saved in Sculpt Mode; makeg: Global history off
co = lambda ob: [c for v in ob.data.vertices for c in v.co]
steps = lambda: {(u[:6], e.seq): (e.meta.get("label"), e.meta.get("mode"), sorted({(r.adapter, str(k)) for r in e.load().records or () for k in r.changes})[:5]) for u, h in runtime.reg().histories.items() for e in h.entries}
mesh = lambda: next(o for o in bpy.data.objects if o.type == "MESH")
def off(a, b): d = [abs(x - y) for x, y in zip(a, b)]; return (sum(x > 0 for x in d), round(max(d), 6))
def stroke(k):
    w = C.window_manager.windows[0]; a = next(a for a in w.screen.areas if a.type == "VIEW_3D"); r = next(r for r in a.regions if r.type == "WINDOW")
    names = {p.identifier for p in bpy.types.OperatorStrokeElement.bl_rna.properties}; s = []
    for i in range(12):
        x, y = r.width / 2 + i * 4, r.height / 2 + k * 30
        e = {"name": "", "mouse": (x, y), "pressure": 1.0, "time": i * .01, "is_start": i == 0, "location": (0.05 * i, -.3 * k, 1), "size": 60.0, "mouse_event": (x, y), "pen_flip": False, "x_tilt": 0.0, "y_tilt": 0.0}
        s.append({n: v for n, v in e.items() if n in names})
    with C.temp_override(window=w, area=a, region=r): print("STROKE", bpy.ops.sculpt.brush_stroke(stroke=s, mode="NORMAL"))
def mode(m):
    with C.temp_override(window=C.window_manager.windows[0]): bpy.ops.object.mode_set(mode=m)
def make():
    H.fresh(); yield 1
    with C.temp_override(window=C.window_manager.windows[0]): bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16)
    ob = C.view_layer.objects.active; datarec.set_file_tracked(True); runtime.set_global(C, KIND != "g"); datarec.prime(); yield 1
    mode("SCULPT"); yield 1
    w = {"0": co(ob)}
    for k in (1, 2): stroke(k); yield 2; w[str(k)] = co(ob)
    if KIND != "s": mode("OBJECT")
    yield 1; w["end"] = co(ob)
    json.dump(w, open(FILE + ".json", "w")); bpy.ops.wm.save_as_mainfile(filepath=FILE + ".blend"); yield 1
    print("OUTCOMES make", WHAT, "moved", off(w["0"], w["1"]), off(w["1"], w["2"]), "sculpt/object", off(w["2"], w["end"]), "steps", list(steps().values()))
def look():
    H.fresh(); yield 1
    bpy.ops.wm.open_mainfile(filepath=FILE + ".blend"); yield 2
    ob = mesh(); C.view_layer.objects.active = ob; yield 1
    w = json.load(open(FILE + ".json")); first = steps(); brushes = set(b.name for b in bpy.data.brushes); vis = runtime._visible_uids(); n = len(runtime._groups(vis)) if runtime.use_global(C) else len(runtime.history_of(ob).entries); r = []; print('MODE at opening', ob.mode)
    for g in (0, *range(1, n + 1), 0, n):
        runtime.goto(C, g, True); yield 2; ob = mesh(); near = min((off(co(ob), x), k) for k, x in w.items()); r.append((g, near[1], *near[0], ob.mode, len(steps())))
    now = steps(); print("OUTCOMES look", WHAT, bpy.app.version_string, "steps", len(first), "->", len(now), "lost", [first[k] for k in first if k not in now], "extra", [now[k] for k in now if k not in first][:3], "new brushes", sorted(set(b.name for b in bpy.data.brushes) - brushes)[:4], "| position, nearest shape, coordinates off, by, mode, steps:", r)
def edit():
    H.fresh(); yield 1
    W = lambda: C.window_manager.windows[0]
    with C.temp_override(window=W()): bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16)
    ob = C.view_layer.objects.active; datarec.set_file_tracked(True); runtime.set_global(C, True); datarec.prime(); yield 2
    mode("WEIGHT_PAINT"); yield 1
    names = {p.identifier for p in bpy.types.OperatorStrokeElement.bl_rna.properties}
    for k in (1, 2):
        a = next(a for a in W().screen.areas if a.type == "VIEW_3D"); r = next(r for r in a.regions if r.type == "WINDOW"); q = []
        for i in range(12):
            x, y = r.width / 2 + i * 4, r.height / 2 + k * 30
            e = {"name": "", "mouse": (x, y), "pressure": 1.0, "time": i * .01, "is_start": i == 0, "location": (0, 0, 1), "size": 60.0, "mouse_event": (x, y), "pen_flip": False, "x_tilt": 0.0, "y_tilt": 0.0}
            q.append({n: v for n, v in e.items() if n in names})
        with C.temp_override(window=W(), area=a, region=r): print("STROKE", bpy.ops.paint.weight_paint("EXEC_DEFAULT", True, stroke=q))
        yield 2
    mode("OBJECT"); yield 2
    n = lambda: len(runtime._groups(runtime._visible_uids())); had = steps(); log = [("made", n(), len(had), [g.name for g in ob.vertex_groups])]
    def note(what): log.append((what, n(), len(steps()), len(ob.vertex_groups), ob.mode, "" if datarec.adapter_ok("object") else "OFF"))
    mode("EDIT"); yield 2; note("tab")
    for g in (0, n()): runtime.goto(C, g, True); yield 2; note(f"slider {g}")
    mode("OBJECT"); yield 2; note("tab")
    for g in (0, n()): runtime.goto(C, g, True); yield 2; note(f"slider {g}")
    now = steps(); print("OUTCOMES window", bpy.app.version_string, os.path.basename(os.getcwd()), "lost", [had[k][:2] for k in had if k not in now], "new", [now[k][:2] for k in now if k not in had], log)
print("USES", hindsight.__file__); g = edit() if WHAT == "edit" else make() if WHAT[:4] == "make" else look()
def tick():
    try: return next(g)
    except StopIteration: pass
    except Exception: print("OUTCOMES", WHAT, "ERROR", traceback.format_exc()[-700:].replace("\n", " / "))
    sys.stdout.flush(); os._exit(0)
bpy.app.timers.register(tick, first_interval=2, persistent=True)
