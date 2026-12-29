"""p7.py old | open | price (lab): files the base makes, opened by both; saved and opened with an asset mark; a group in a group"""
import importlib.util, json, os, runpy, subprocess, sys, tempfile
ME = os.path.abspath(__file__)
W, B = (os.environ["HS_W"], os.environ["HS_ENG"]), (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])
TREES = {"new": W, "base": B}


def child(mode, name, path, seed):
    import bpy, tests.harness as H, hindsight.bl
    from tests import t1_gate_lib as L
    sp = importlib.util.spec_from_file_location("wb", W[0] + "/tests/test_bl_world_back.py"); t = importlib.util.module_from_spec(sp); sp.loader.exec_module(t)
    from hindsight.bl import datarec, prefs, runtime
    C, D = bpy.context, bpy.data
    count = lambda: len(runtime._groups(runtime._visible_uids()))
    names = lambda: sorted([e.seq, str(getattr(e, "label", ""))[:30], sorted({p.split(":")[0] for q in h.step(i).records for p in q.changes})] for h in runtime.reg().histories.values() for i, e in enumerate(h.entries))
    def opened(): bpy.ops.wm.open_mainfile(filepath=path); t.look(); t.look()
    M = lambda: D.materials["Ma"]
    def inner():
        g = D.node_groups.new("Inner", "GeometryNodeTree"); g.nodes.new("GeometryNodeSetMaterial").inputs["Material"].default_value = t.mat()
        n = D.node_groups["Gr"].nodes.new("GeometryNodeGroup"); n.name = "In"; n.node_tree = g
    def inner_bare(): inner(); D.node_groups["Inner"].nodes.clear()
    def off(): g = D.node_groups["Gr"]; g.nodes.remove(g.nodes["In"])
    def asset(): M().asset_mark()
    def fake(): M().use_fake_user = True
    one = lambda: t.by_node(t.mat())
    slotted = lambda: D.objects["O"].data.materials.append(t.mat())
    ACTS = {"asset": [one, asset], "asset, text": [one, asset, t.T], "fake user, text": [one, fake, t.T], "asset in a slot, text": [slotted, asset, t.T],
            "inner, text": [inner, t.T], "inner, text, off": [inner, t.T, off], "bare inner, text, off": [inner_bare, t.T, off]}
    shown = lambda: [str(t.shown()), D.node_groups.get("Inner") is not None, bool(D.materials.get("Ma") and M().asset_data)]
    if mode != "open":
        H.fresh(); t.seeded(int(seed)); prefs.FORCE["record_scope"] = "EVERYTHING"
        C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M"))); t.group()
        L.track_all(); datarec.finish_operation("start"); C.scene.hindsight.use_global = True
        was = [shown()]; n = [count()]
        for f in (t.move, *(ACTS[name] if mode == "same" else t.ACTS[name][:2]), t.move): t.act(f); was.append(shown()); n.append(count())
    if mode == "make":
        bpy.ops.wm.save_as_mainfile(filepath=path); print("GOT " + json.dumps([n, was]), flush=True); os._exit(0)
    if mode == "same":
        out = {"steps": n, "wrong": [], "open": []}; end = count(); was = dict(zip(n, was))
        for p in (0, end, *range(end, -1, -1), *range(end + 1)):
            t.goto("global", p); s = shown()
            if s != was.get(p, s): out["wrong"].append([p, [i for i in range(3) if s[i] != was[p][i]]])
        for at in range(1, end + 1):
            t.goto("global", at); a = names(); bpy.ops.wm.save_as_mainfile(filepath=path); opened(); b = names()
            if count() != end or a != b: out["open"].append([at, count() - end, "gone", [x for x in a if x not in b], "came", [x for x in b if x not in a]]); break
        print("GOT " + json.dumps(out), flush=True); os._exit(0)
    H.fresh(); t.seeded(int(seed)); prefs.FORCE["record_scope"] = "EVERYTHING"; made, was = json.loads(open(path + ".json").read())
    opened(); r = {"made": made[-1], "at opening": count() - made[-1]}; r["keys right"] = shown() == was[-1]
    k = count(); t.plays(); r["frames"] = count() - k
    k = count(); t.goto("global", 0); t.goto("global", k); r["steps by jumps"] = count() - k
    r["right after start and end"] = shown() == was[-1]; r["keys left"] = len(t.played()); r["material there"] = D.materials.get("Ma") is not None
    print("GOT " + json.dumps(r), flush=True); os._exit(0)


def sub(tree, *a, seed="1"):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(TREES[tree]), PYTHONHASHSEED=seed, BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    q = subprocess.run([sys.executable, "-u", ME, "child", *a, seed], env=env, cwd=tempfile.mkdtemp(), capture_output=True, text=True, errors="replace")
    return ([l[4:] for l in q.stdout.splitlines() if l.startswith("GOT ")] or ["DIED " + (q.stdout + q.stderr)[-300:]])[0]


if sys.argv[1] == "child": child(*sys.argv[2:])
elif sys.argv[1] == "price": sys.argv = ["price.py", "500"]; runpy.run_path(os.path.join(os.path.dirname(ME), "price.py"), run_name="__main__")
else:
    for seed in ("1", "8"):
        if sys.argv[1] == "old":
            for n in [f"{a}, {k}" for a in ("kept material", "material by node") for k in ("keyed colour", "keyed node", "driver")]:
                f = tempfile.mkdtemp() + "/w.blend"; g = sub("base", "make", n, f, seed=seed); open(f + ".json", "w").write(g)
                for tree in TREES: print("ROW", n, "|", tree, "|", sub(tree, "open", n, f, seed=seed) if g[0] == "[" else g, flush=True)
        else:
            for n in ("asset", "asset, text", "fake user, text", "asset in a slot, text", "inner, text", "inner, text, off", "bare inner, text, off"):
                for tree in TREES: print("ROW", n, "|", tree, "|", sub(tree, "same", n, tempfile.mkdtemp() + "/w.blend", seed=seed), flush=True)
