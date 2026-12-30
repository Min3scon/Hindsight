"""mr1_p.py price N K | acts   (lab): N materials, K of them only in a node, the rest in slots; acts the tests don't have; both trees in turn"""
import json, os, statistics as st, subprocess, sys, tempfile, time
ME = os.path.abspath(__file__); T3 = (("NEW", "HS_W", "HS_ENG"), ("BASE", "HS_BASE", "HS_BASE_ENG"))


def sub(t, *a):
    e = dict(os.environ, PYTHONPATH=os.environ[t[1]] + os.pathsep + os.environ[t[2]], BLENDER_USER_RESOURCES=tempfile.mkdtemp(), BROWSER="true", PYTHONHASHSEED="7")
    try: q = subprocess.run([sys.executable, "-u", ME, "child", *a], cwd=os.environ[t[1]], env=e, capture_output=True, text=True, errors="replace", timeout=400)
    except subprocess.TimeoutExpired: return "TIMEOUT"
    g = [l[4:] for l in q.stdout.splitlines() if l.startswith("GOT ")]
    return json.loads(g[-1]) if g else "DIED " + (q.stdout + q.stderr)[-300:].replace("\n", " / ")


def load():
    sys.path[:0] = [os.getcwd()]
    import importlib.util, bpy, hindsight, tests.harness, tests.t1_gate_lib, tests.test_bl_evening_rest, hindsight.bl.runtime
    assert hindsight.__file__.startswith(os.getcwd()), hindsight.__file__
    s = importlib.util.spec_from_file_location("test_bl_world_back", os.environ["HS_W"] + "/tests/test_bl_world_back.py")
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


def price(n, k):
    X = load(); D, C, dr, rt = X.D, X.C, X.datarec, X.runtime; clock = time.perf_counter
    X.H.fresh(); X.prefs.FORCE["record_scope"] = "EVERYTHING"
    for i in range(n):
        o = D.objects.new(f"O{i}", D.meshes.new(f"M{i}")); C.scene.collection.objects.link(o); g = D.node_groups.new(f"G{i}", "GeometryNodeTree")
        g.nodes.new("GeometryNodeSetMaterial"); o.modifiers.new("G", "NODES").node_group = g
    X.L.track_all(); dr.finish_operation("start"); C.scene.hindsight.use_global = True
    def mats():
        for i in range(n):
            m = D.materials.new(f"Ma{i}"); m.use_nodes = True
            if i < k: D.node_groups[f"G{i}"].nodes[0].inputs["Material"].default_value = m
            else: D.objects[f"O{i}"].data.materials.append(m)
    X.act(mats); f = tempfile.mkdtemp() + "/p.blend"; r = {"commit": [], "save": [], "jump": []}
    for i in range(10):
        D.objects["O0"].location.x += 1; C.view_layer.update()
        t = clock(); dr.finish_operation("Move"); r["commit"].append(clock() - t)
        t = clock(); X.bpy.ops.wm.save_as_mainfile(filepath=f); r["save"].append(clock() - t)
    end = len(rt._groups(rt._visible_uids()))
    def go(p): t = clock(); rt.global_goto(X.bpy.context, p); return clock() - t
    for i in range(6): r["jump"].append(go(end - 1 + i % 2))
    r = {a: st.median(v[2:]) for a, v in r.items()}
    r["back over making"] = go(0); r["making again"] = go(end)
    t = clock(); X.bpy.ops.wm.open_mainfile(filepath=f); X.look(); r["open"] = clock() - t
    return {a: round(v * 1000, 1) for a, v in r.items()}


def acts():
    X = load(); D, C = X.D, X.C; new = lambda: X.by_node(X.mat()); Ma = lambda: D.materials["Ma"]
    def link(over=False):
        p = tempfile.mkdtemp() + "/l.blend"; m = X.mat("Ma"); D.libraries.write(p, {m}, fake_user=True); D.materials.remove(m)
        with D.libraries.load(p, link=True) as (a, b): b.materials = ["Ma"]
        m = next(x for x in D.materials if x.library); X.by_node(m.override_create() if over else m)
    def two():
        o = D.objects.new("P", D.meshes.new("P")); C.scene.collection.objects.link(o); o.modifiers.new("G", "NODES").node_group = D.node_groups["Gr"]
    def dup(): D.objects["O"].modifiers["G"].node_group = D.node_groups["Gr"].copy()
    def loose():
        g = D.node_groups["Gr"].copy(); g.name = "Lo"; g.use_fake_user = True; next(n for n in g.nodes if "Material" in n.inputs).inputs["Material"].default_value = X.mat()
    def rename(): Ma().name = "Mb"
    def gone(): D.materials.remove(Ma())
    def unslot(): D.objects["O"].data.materials.clear()
    slot = lambda: D.objects["O"].data.materials.append(X.mat()); node = lambda: X.by_node(Ma()); inp = lambda: X.by_input(Ma()); T = X.T
    A = {"slot, then node": [slot, node, T], "slot and node at once": [X.both(slot, node), T], "slot, node, slot emptied": [slot, node, unslot, T], "node and input": [new, inp, T],
         "group on two objects": [new, two, T], "group duplicated": [new, dup, T], "renamed": [new, rename, T], "deleted by hand": [new, gone, T],
         "same name twice": [new, gone, new, T], "Global off and on": [new, X.glob, X.paint, X.glob, T], "linked": [link, T], "overridden": [lambda: link(True), T],
         "made local": [link, lambda: next(x for x in D.materials if x.library).make_local() and None, T], "loose group": [loose, T],
         "layer's material": [lambda: setattr(C.view_layer, "material_override", X.mat()), T]}
    X.ACTS.update(A); out = {}
    for n in A:
        for s in (1, 8):
            try: b = X.play(n, s)
            except Exception as e: b = [repr(e)[:200]]
            out[f"{n} {s}"] = [len(b), str(b[:1])[:260]]
        print("GOT " + json.dumps(out), flush=True)
    return out


if __name__ != "__main__": pass
elif sys.argv[1] == "child":
    print("GOT " + json.dumps(price(int(sys.argv[3]), int(sys.argv[4])) if sys.argv[2] == "price" else acts()), flush=True); os._exit(0)
elif sys.argv[1] == "price":
    got = {"NEW": [], "BASE": []}
    for turn in range(5):
        for t in T3[::1 if turn % 2 else -1]:
            x = sub(t, *sys.argv[1:]); got[t[0]].append(x); print(t[0], x, flush=True)
    for a in ("commit", "save", "jump", "back over making", "making again", "open"):
        v = {w: [x[a] for x in g if isinstance(x, dict)] for w, g in got.items()}
        if all(v.values()): p, b = (st.median(v[w]) for w in ("NEW", "BASE")); print("ROW", *sys.argv[2:], a, f"new {p:.1f} [{min(v['NEW'])}-{max(v['NEW'])}] base {b:.1f} [{min(v['BASE'])}-{max(v['BASE'])}] = {p / b:.2f}x {p - b:+.1f} ms", len(v["NEW"]), len(v["BASE"]), flush=True)
else:
    n, b = (sub(t, "acts") for t in T3)
    if not isinstance(n, dict) or not isinstance(b, dict): print("ROW", str(n)[:400], str(b)[:400])
    else:
        for a in n: print("ROW", "WORSE" if n[a][0] > b.get(a, [0])[0] else "ok", a, "new", n[a][0], "base", b.get(a, ["?"])[0], n[a][1] if n[a][0] else "", flush=True)
