"""s1.py TREE CASE: doubts of the audit of #500"""
import sys, time, os
root, case = sys.argv[1:3]; sys.argv = sys.argv[:1]; sys.path.insert(0, root)
import tests.harness as H
import bpy, numpy as np
from hindsight.bl import datarec, prefs, runtime
C = bpy.context
SAID = []
_tell = runtime.tell
runtime.tell = lambda why: (SAID.append(why), _tell(why))[1]


def out(*a): print("RESULT", os.path.basename(root), case, *a, flush=True)
def ob(n): return bpy.data.objects[n]
def tick(what=None):
    if what: bpy.ops.ed.undo_push(message=what)
    C.view_layer.update(); runtime._tick_once(); runtime._tick_once()
def choose(n):
    for o in C.view_layer.objects: o.select_set(o.name == n)
    C.view_layer.objects.active = ob(n); tick("Select")
def stroke(n, seed):
    choose(n); H.enter(ob(n), "SCULPT"); tick("Mode"); H.fake_stroke(ob(n), seed, n=30); tick("Stroke")
    H.enter(ob(n), "OBJECT"); tick("Mode")
def cube(n, sub=8, at=0):
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=sub, y_subdivisions=sub, location=(at, 0, 0))
    C.view_layer.objects.active.name = n; C.view_layer.objects.active.data.name = n; tick("Add")
def pos(n):
    a = np.empty(len(ob(n).data.vertices) * 3, np.float32); ob(n).data.vertices.foreach_get("co", a); return a
def hist(n):
    h = runtime.history_of(ob(n))
    return h and (h.cursor, [e.meta.get("label") for e in h.entries])


H.fresh(); datarec.PUSH_IN_BACKGROUND[0] = True
pushes = []
_push = datarec.push_undo
def push(*a, **k):
    r = _push(*a, **k); bpy.ops.ed.undo_push(message="Hindsight jump"); pushes.append(1); return r
datarec.push_undo = push

if case in ("drag", "drag2"):
    prefs.FORCE["record_scope"] = "SCULPT" if case == "drag" else prefs.FORCE.get("record_scope", "EVERYTHING")
    cube("A"); cube("B", at=3)
    for i in range(3): stroke("A", i)
    new = ob("A").data.copy(); new.from_pydata if False else None
    me = bpy.data.meshes.new("other"); import bmesh
    bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=5, y_segments=5, size=1); bm.to_mesh(me); bm.free()
    if case != "drag":
        datarec.set_tracked(ob("A"), False)
        runtime._STATES[runtime.obj_uid(ob("A"))].values.clear()
    ob("A").data = me; tick("Mesh")
    b0 = pos("B").copy()
    for i in range(3): stroke("B", 10 + i)
    runtime.set_global(C, True)
    n = runtime.scrub_info(C)["len"]; choose("B")
    out("steps", n, hist("A"), hist("B"))
    pushes.clear(); a0 = pos("A").copy(); b1 = pos("B").copy()
    if hasattr(runtime, "begin_drag"): runtime.begin_drag()
    runtime.goto(C, n - 2, final=False); out("moved to n-2", hist("B")[0], "said", SAID[-1:])
    runtime.goto(C, 1, final=False, compared=True); runtime.goto(C, 1, final=True, compared=True)
    out("let go at 1: B moved", not np.array_equal(b1, pos("B")), "cursors", hist("A")[0], hist("B")[0], "A's mesh kept",
        len(a0) == len(pos("A")) and np.array_equal(a0, pos("A")), "jumps on Blender's undo", len(pushes), "said", SAID[-1:])
    bpy.ops.ed.undo(); out("after Ctrl+Z", hist("A")[0], hist("B")[0], "B as before the drag", np.array_equal(b1, pos("B")))

if case == "bridge":
    cube("A")
    datarec.set_tracked(ob("A"), True)
    for i in range(4): stroke("A", i)
    last = pos("A").copy(); before = hist("A")
    datarec.set_tracked(ob("A"), False)
    n = before[0]; runtime.set_global(C, False)
    runtime.goto(C, n - 2); tick(); out("back 2", hist("A"))
    me = ob("A").data.copy(); me.vertices[0].co.z += 1
    ob("A").data = me; tick("Mesh")
    runtime.goto(C, n); tick()
    out("slider forward: before", before, "after", hist("A"), "said", SAID[-2:], "last shape", len(last) == len(pos("A")) and np.array_equal(last, pos("A")))

if case == "nan":
    cube("A")
    a = pos("A"); a[5] = np.nan; ob("A").data.vertices.foreach_set("co", a); tick("nan")
    datarec.set_tracked(ob("A"), True)
    for k in range(2):
        H.enter(ob("A"), "EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.subdivide(); bpy.ops.ed.undo_push(message="Subdivide")
        H.enter(ob("A"), "OBJECT"); tick("Mode")
    runtime.set_global(C, False)
    h = runtime.history_of(ob("A")); n = h.cursor; end = len(ob("A").data.vertices)
    out("steps", hist("A"))
    for p in (n - 1, n - 2, n):
        try: runtime.goto(C, p); err = ""
        except Exception as e: err = repr(e)[:160]
        out("to", p, "is at", h.cursor, "vertices", len(ob("A").data.vertices), "of", end, err, SAID[-1:])

if case == "undo":
    cube("A", sub=60); datarec.set_tracked(ob("A"), True)
    for i in range(300): 
        H.enter(ob("A"), "SCULPT") if i == 0 else None
        H.fake_stroke(ob("A"), i, n=200); runtime.commit(ob("A"))
    H.enter(ob("A"), "OBJECT")
    for i in range(40):
        H.enter(ob("A"), "EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.subdivide() if i % 2 == 0 else bpy.ops.mesh.unsubdivide(iterations=2)
        H.enter(ob("A"), "OBJECT"); tick()
    out("steps", len(runtime.history_of(ob("A")).entries), "vertices", len(ob("A").data.vertices))
    ob("A").location.x += 1; H.fake_stroke(ob("A"), 999, n=5); C.view_layer.update()
    for k in range(3):
        t = time.perf_counter(); datarec.on_undo("undo"); out("on_undo, nothing fits: ms", round((time.perf_counter() - t) * 1000))

if case == "load":
    cube("A"); datarec.set_tracked(ob("A"), True); stroke("A", 1)
    u = runtime.obj_uid(ob("A"))
    runtime._CAME[u] = 1, None; datarec._LEFT[u] = {}; runtime._WAITS[u] = (None, None)
    bpy.ops.wm.read_factory_settings(use_empty=True); runtime.on_load_post()
    out("left after another file: _CAME", len(runtime._CAME), "_LEFT", len(datarec._LEFT), "_WAITS", len(runtime._WAITS))


if case in ("cut-single", "cut-link", "cut-ui", "cut-global", "cut-still"):
    cube("A"); cube("Z", sub=5, at=4); choose("A")
    p = runtime._scene_props(C)
    datarec.set_tracked(ob("A"), True)
    for i in range(4): stroke("A", i)
    if case == "cut-global": runtime.set_global(C, True)
    n = runtime.scrub_info(C)["len"]; before = hist("A"); last = pos("A").copy()
    datarec.set_tracked(ob("A"), False)
    runtime.goto(C, n - 2); tick(); out("1 Everything off, slider back 2:", hist("A"))
    if case == "cut-single":
        ob("A").data = ob("A").data.copy()
    else:
        ob("A").data = ob("Z").data
    tick("Mesh"); z = pos("Z").copy(); out("2 another mesh:", hist("A"))
    to = n - 2 if case == "cut-still" else n - 1
    runtime.goto(C, to); tick()
    out("3 slider to", to, hist("A"), "said", SAID[-2:], "Z kept", len(z) == len(pos("Z")) and np.array_equal(z, pos("Z")),
        "pending", dict(runtime._PENDING_TRUNCATE))
    runtime.goto(C, runtime.scrub_info(C)["len"]); tick()
    out("4 slider to the end", hist("A"), "sculpted shape back", len(last) == len(pos("A")) and np.array_equal(last, pos("A")), ob("A").data.name)


if case == "drag3":        # as drag, the other mesh has as many vertices
    prefs.FORCE["record_scope"] = "SCULPT"
    cube("A"); cube("B", at=3)
    for i in range(3): stroke("A", i)
    me = ob("A").data.copy(); me.name = "other"; a = pos("A"); a[2::3] += 5; me.vertices.foreach_set("co", a); ob("A").data = me; tick("Mesh")
    for i in range(3): stroke("B", 10 + i)
    runtime.set_global(C, True); n = runtime.scrub_info(C)["len"]; choose("B"); b1 = pos("B").copy(); a0 = pos("A").copy()
    if hasattr(runtime, "begin_drag"): runtime.begin_drag()
    pushes.clear(); runtime.goto(C, n - 2, final=False); runtime.goto(C, 1, final=False, compared=True); runtime.goto(C, 1, final=True, compared=True)
    out("let go at 1: cursors", hist("A")[0], hist("B")[0], "other mesh kept", np.array_equal(a0, pos("A")), "jumps on Blender's undo", len(pushes))

if case == "keep":
    cube("A"); datarec.set_tracked(ob("A"), True)
    for i in range(4): stroke("A", i)
    runtime.set_global(C, False); runtime.goto(C, 2); tick(); choose("A")
    H.enter(ob("A"), "SCULPT"); tick("Mode")
    H.fake_stroke(ob("A"), 77, n=30)                         # what Blender's undo left
    runtime._NATIVE_PENDING.add(runtime.obj_uid(ob("A")))
    runtime.commit(ob("A"), **({"_undo": True} if hasattr(runtime, "keep_later") else {}))
    h = runtime.history_of(ob("A")); out("undo left something", hist("A"), "loose", bool(getattr(h, "loose", 0)))
    w = runtime._write_state
    def bad(*a, **k): raise OSError("planted")
    runtime._write_state = bad
    try: runtime.goto(C, 3)
    except Exception as e: out("jump failed", repr(e)[:80])
    runtime._write_state = w
    out("now", hist("A"), "loose", bool(getattr(h, "loose", 0)))
    H.fake_stroke(ob("A"), 78, n=30); C.view_layer.update()
    try: r = runtime.commit(ob("A")); out("stroke recorded", r is not None, hist("A"))
    except Exception as e: out("stroke NOT recorded", repr(e)[:160], hist("A"))


if case in ("cut-save", "cut-op"):
    import tempfile
    cube("A"); choose("A")
    if case == "cut-op":
        bpy.ops.object.duplicate("EXEC_DEFAULT", True, linked=True); C.view_layer.objects.active.name = "D"; tick("Alt+D"); choose("A")
    datarec.set_tracked(ob("A"), True)
    for i in range(4): stroke("A", i)
    runtime.set_global(C, False); n = hist("A")[0]; choose("A")
    bpy.ops.hindsight.track_object(on=False) if hasattr(bpy.types, "HINDSIGHT_OT_track_object") else datarec.set_tracked(ob("A"), False)
    runtime.goto(C, n - 2); tick(); out("1 Everything off, slider back 2:", hist("A"))
    if case == "cut-op":
        bpy.ops.object.make_single_user("EXEC_DEFAULT", True, object=False, obdata=True)
        tick("Single User"); runtime.goto(C, n - 1)
    else:
        ob("A").data = ob("A").data.copy(); tick("Mesh")
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tempfile.mkdtemp(), "m.blend"))
    out("2 another mesh, then", "slider forward 1" if case == "cut-op" else "Save", hist("A"), "said", SAID[-2:])


if case == "speed":
    prefs.FORCE["record_scope"] = "SCULPT"
    cube("A", sub=100); H.enter(ob("A"), "SCULPT")
    for i in range(2000): H.fake_stroke(ob("A"), i, n=200); runtime.commit(ob("A"))
    h = runtime.history_of(ob("A")); runtime.set_global(C, False); n = len(h.entries)
    [e.pack() for e in h.entries if e.step is not None and hasattr(e, "pack")]
    packed = sum(e.step is None for e in h.entries)
    for p in (0, n, 0, n, n // 2):
        t = time.perf_counter(); runtime.goto(C, p); out(n, "steps, packed", packed, "to", p, "ms", round((time.perf_counter() - t) * 1000))
    ts = []
    if hasattr(runtime, "begin_drag"): runtime.begin_drag()
    for p in range(n // 2, n // 2 + 60):
        t = time.perf_counter(); runtime.goto(C, p, final=False, compared=True); ts.append((time.perf_counter() - t) * 1000)
    runtime.goto(C, p, final=True, compared=True)
    out("a move of a drag by one step: ms, middle", round(sorted(ts)[30], 2), "worst", round(max(ts), 1))


if case == "big":
    prefs.FORCE["record_scope"] = "SCULPT"
    cube("A", sub=700); H.enter(ob("A"), "SCULPT")
    for i in range(80): H.fake_stroke(ob("A"), i, n=100000); runtime.commit(ob("A"))
    h = runtime.history_of(ob("A")); runtime.set_global(C, False); n = len(h.entries)
    [e.pack() for e in h.entries if e.step is not None]
    for p in (0, n, 0, n):
        t = time.perf_counter(); runtime.goto(C, p); out(n, "steps of 100,000 points, 490,000 vertices, to", p, "ms", round((time.perf_counter() - t) * 1000))
