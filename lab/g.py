"""g.py run CASES: both trees. anim: keyed modifier and node, action given back at another frame (plain, playing, handler). refuse: refused move, then Ctrl+Z / Dyntopo / driver. sp1: 1,000 objects. sp2: 500,000 points, 200 steps, one change of mesh"""
import os, subprocess, sys
if sys.argv[1] == "run":
    for c in sys.argv[2].split(","):
        for tag, w, e in (("ours", "HS_W", "HS_ENG"), ("base", "HS_BASE", "HS_BASE_ENG")):
            env = dict(os.environ, PYTHONPATH=os.environ[w] + os.pathsep + os.environ[e], PYTHONUTF8="1", TAG=tag)
            r = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "one", os.environ[w], c], stdin=subprocess.DEVNULL, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
            x = [l for l in r.stdout.splitlines() if l.startswith("RESULT")]
            print("\n".join(x), flush=True)
            if r.returncode or not x: print("RESULT", tag, c, "EXIT", r.returncode, repr((r.stdout + r.stderr)[-400:]), flush=True)
    sys.exit()
root, case = sys.argv[2:4]; sys.argv = sys.argv[:1]; sys.path.insert(0, root)
import bpy, numpy as np, time, statistics
import tests.harness as H
from hindsight.bl import datarec, runtime, prefs
C = bpy.context; TAG = os.environ["TAG"]; V = bpy.app.version_string[:3]
said = []; tell = runtime.tell; runtime.tell = lambda w, *a, **k: (said.append(str(w)[:60]), tell(w, *a, **k))[1]
def out(*a): print("RESULT", TAG, V, case, *a, flush=True)
def tick(w=None):
    if w: bpy.ops.ed.undo_push(message=w)
    C.view_layer.update()
    for _ in range(2): time.sleep(.32); runtime._tick_once(); datarec.tick()
def go(p):
    try: runtime.goto(C, p); return ""
    except Exception as e: return f"{type(e).__name__} {str(e)[:50]}"
def co(o): a = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", a); return a.tobytes()
H.fresh(); A = H.make_mesh(50, "A"); C.view_layer.objects.active = A; tick("Add"); datarec.set_tracked(A, True); tick()
hist = lambda: runtime.history_of(bpy.data.objects["A"])
def ids(): return [e.seq for e in hist().entries]
if case == "anim":
    m = A.modifiers.new("D", "DISPLACE"); m.strength = .5; mat = bpy.data.materials.new("M"); mat.use_nodes = True; A.data.materials.append(mat); tick("Setup")
    nd = mat.node_tree.nodes.new("ShaderNodeValue"); nd.name = "V"; sock = nd.outputs[0]; sock.default_value = .5; tick("Node")
    def rd(): return round(A.modifiers["D"].strength, 3), round(mat.node_tree.nodes["V"].outputs[0].default_value, 3) if "V" in mat.node_tree.nodes else None, bool(A.animation_data and A.animation_data.action), bool(mat.node_tree.animation_data and mat.node_tree.animation_data.action)
    look = {}
    def note(): look[hist().cursor] = rd()
    note()
    def keys():
        for f, v in ((1, .2), (20, 1.2)): m.strength = v; m.keyframe_insert("strength", frame=f); sock.default_value = v; sock.keyframe_insert("default_value", frame=f)
    for w, f in (("Key", keys), ("Clear", lambda: (A.animation_data_clear(), mat.node_tree.animation_data_clear())), ("Set", lambda: (setattr(m, "strength", .7), setattr(sock, "default_value", .7))), ("Key2", keys), ("Clear2", lambda: (A.animation_data_clear(), mat.node_tree.animation_data_clear()))): f(); tick(w); note()
    T = len(ids()); i0 = ids(); out("steps", T, "known", look)
    for how in ("plain", "nextframe", "playing", "handler"):
        C.scene.frame_set(10 if how != "handler" else 9); tick(); rows = []; seen = []
        for p in list(range(T - 1, -1, -1)) + list(range(1, T + 1)):
            if how == "handler":
                def hd(sc, dg=None): bpy.app.handlers.frame_change_post.remove(hd); rows.append(go(p)); seen.append(1)
                bpy.app.handlers.frame_change_post.append(hd); C.scene.frame_set(10); r = rows.pop()
            elif how == "playing": C.scene.frame_set(C.scene.frame_current % 20 + 1); r = go(p); C.scene.frame_set(10)
            else: r = go(p)
            C.view_layer.update(); now = rd()
            if how == "nextframe": C.scene.frame_set(11); C.scene.frame_set(10); now = rd()
            tick(); rows.append(f"{p}>{hist().cursor}:{now[0]}/{now[1]}{'k' if now[2] else ''}{'n' if now[3] else ''}{'' if now == rd() else '~' + str(rd()[:2])}{r}")
        out(how, "steps kept", ids() == i0, *rows)
elif case.startswith("refuse"):
    B = H.make_mesh(50, "B"); tick("AddB"); datarec.set_tracked(B, True); tick(); C.view_layer.objects.active = A
    if case.endswith("0"): C.preferences.edit.undo_steps = 0
    def stroke(s):
        o = bpy.data.objects["A"]; bpy.ops.object.mode_set(mode="SCULPT"); tick("Mode"); H.fake_stroke(o, s, n=20); tick("Stroke"); bpy.ops.object.mode_set(mode="OBJECT"); tick("Mode")
    def dyn():
        bpy.ops.object.mode_set(mode="SCULPT"); bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True); tick("Dyn"); bpy.ops.object.mode_set(mode="OBJECT"); H.fake_stroke(bpy.data.objects["A"], 77, n=20); bpy.ops.object.mode_set(mode="SCULPT"); tick("DynS")
        if bpy.data.objects["A"].use_dynamic_topology_sculpting: bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True)
        tick("Off"); bpy.ops.object.mode_set(mode="OBJECT"); tick()
    def z(): bpy.ops.ed.undo() if bpy.ops.ed.undo.poll() else None; tick()
    def drv(): bpy.data.objects["A"].driver_add("location", 0).driver.expression = "1+1"; tick("Driver")
    stroke(1); A.data = B.data; tick("Swap"); stroke(2); A.data = A.data.copy(); tick("Own"); stroke(3)
    for nm, f in (("dyn", dyn), ("driver", drv), ("stroke", lambda: stroke(9)), ("undo", z)):
        i = ids(); e = len(i); c0 = co(bpy.data.objects["A"]), co(bpy.data.objects["B"]); said.clear(); r = go(0); tick(); cur = hist().cursor; same = (co(bpy.data.objects["A"]), co(bpy.data.objects["B"])) == c0; s = bool(said)
        try: f(); x = ""
        except Exception as ex: x = f"EXC {type(ex).__name__} {str(ex)[:50]}"
        j = ids(); end = go(len(j)); tick(); out(nm, f"to 0 of {e} -> {cur}", "said" if s else "NOT SAID", "stood still" if same else "MOVED", r, "| then", len(j), "steps, old kept", set(i) <= set(j), "new", len(set(j) - set(i)), x, "| end", hist().cursor == len(ids()), end)
elif case == "sp1":
    for i in range(1000): o = bpy.data.objects.new(f"O{i}", A.data.copy()); C.scene.collection.objects.link(o)
    tick("Many")
    for o in list(bpy.data.objects): datarec.set_tracked(o, True)
    tick()
    for s in range(4): H.fake_stroke(A, s); runtime.commit(A)
    for g in (False, True):
        C.scene.hindsight.use_global = g; tick(); i = runtime.scrub_info(C); T = int(i["len"]); ts = []
        go(T)
        for _ in range(6):
            for p in (T - 1, T): t = time.perf_counter(); r = go(p); ts.append(time.perf_counter() - t)
        out("global" if g else "own", "steps", T, "one step s: median", round(statistics.median(ts), 4), "max", round(max(ts), 4), r)
elif case == "sp2":
    n = 708; me = bpy.data.meshes.new("Big"); g = np.stack(np.meshgrid(np.arange(n), np.arange(n), [0.]), -1).reshape(-1, 3).astype(np.float32)
    q = np.arange(n * (n - 1)).reshape(n - 1, n)[:, :-1].reshape(-1); f = np.stack([q, q + 1, q + n + 1, q + n], 1)
    me.vertices.add(len(g)); me.vertices.foreach_set("co", g.ravel()); me.loops.add(f.size); me.loops.foreach_set("vertex_index", f.ravel()); me.polygons.add(len(f)); me.polygons.foreach_set("loop_start", np.arange(0, f.size, 4)); me.update(calc_edges=True)
    A.data = me; tick("Big")
    for s in range(100): H.fake_stroke(A, s, n=5000); runtime.commit(A)
    A.data = A.data.copy(); tick("Own")
    for s in range(100): H.fake_stroke(A, 100 + s, n=5000); runtime.commit(A)
    tick(); T = len(ids()); c = co(A); rows = []
    for p in (T - 1, T, 2, T, 2, T, T // 2 + 20, T):
        t = time.perf_counter(); r = go(p); rows.append(f"{p}>{hist().cursor} {time.perf_counter() - t:.2f}s{r}")
    out("points", len(A.data.vertices), "steps", T, len(ids()), "end right", co(A) == c, *rows)
