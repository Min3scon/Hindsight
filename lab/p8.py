"""p8.py MAKER...: files each older version really makes (a World used, kept, used with Fake User, swapped; plain, keyed, driven),
saved at the end and at step 5, opened by this version and by the base: the same steps, none made, every place"""
import glob, json, os, shutil, subprocess, sys, tempfile, zipfile
ME = os.path.abspath(__file__)
SHA = {"bd63d2a9": "bd63d2a904b12e1a22dbe6c9263dc3b62904e39d", "beta2": "e6a8248079c736a24017e444e4302c1b051ae57d"}
TREES = {"new": (os.environ["HS_W"], os.environ["HS_ENG"]), "d6a9357e": (os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])}


def tree(n):
    if n not in TREES:
        t, e = tempfile.mkdtemp(), tempfile.mkdtemp()
        for a in (["init", "-q"], ["fetch", "-q", "--depth", "1", "https://github.com/Min3scon/Hindsight.git", SHA[n]], ["checkout", "-q", "FETCH_HEAD"]):
            subprocess.run(["git", "-C", t, *a], check=True)
        for w in glob.glob(t + "/hindsight/wheels/*manylinux*x86_64.whl"): zipfile.ZipFile(w).extractall(e)
        TREES[n] = (t, e)
    return TREES[n]


def child(mode, case, path, seed):
    import random, types, uuid
    import bpy, tests.harness as H
    from tests import t1_gate_lib as L
    from hindsight.bl import datarec, prefs, runtime
    from hindsight.core import registry
    D = bpy.data
    H.fresh(); r = random.Random(int(seed))
    registry.uuid = types.SimpleNamespace(uuid4=lambda: uuid.UUID(int=r.getrandbits(128), version=4))
    if hasattr(prefs, "FORCE"): prefs.FORCE["record_scope"] = "EVERYTHING"
    def look():
        bpy.context.view_layer.update()
        for _ in range(5): runtime._tick_once(); datarec.tick()
    def curves(o):
        ad = o and o.animation_data; a = ad and ad.action
        cs = [] if not a else a.fcurves if hasattr(a, "fcurves") else [c for l in a.layers for s in l.strips for b in s.channelbags for c in b.fcurves]
        return sorted([c.data_path, c.array_index, [round(k.co[1], 2) for k in c.keyframe_points]] for c in cs) + sorted([c.data_path, c.driver.expression] for c in (ad.drivers if ad else ()))
    def one(w):
        nt = w.node_tree
        return [w.name, w.use_fake_user, [round(x, 2) for x in w.color], sorted([n.name, round(n.outputs[0].default_value, 2) if n.type == "VALUE" else 0] for n in nt.nodes) if nt else None, curves(w), curves(nt)]
    def shown():
        s = bpy.context.scene.world; o = D.objects.get("O")
        return json.loads(json.dumps([o and round(o.location.x, 2), s and one(s), sorted(one(w) for w in D.worlds if w != s and w.use_fake_user)]))
    names = lambda: json.loads(json.dumps(sorted([h.uid, e.seq, str(getattr(e, "label", ""))] for h in runtime.reg().histories.values() for e in h.entries)))
    def goto(k): runtime.global_goto(bpy.context, k); look()
    W = lambda: D.worlds["Wo"]
    val = lambda: next(n for n in W().node_tree.nodes if n.type == "VALUE").outputs[0]
    def new(name="Wo", red=0.25, fake=False):
        w = D.worlds.new(name); w.color = (red, 0.5, 0.75)
        if not w.node_tree: w.use_nodes = True
        w.node_tree.nodes.new("ShaderNodeValue").outputs[0].default_value = red; w.use_fake_user = fake; return w
    def used(): bpy.context.scene.world = new()
    def kept(): new(fake=True)
    def usedfake(): bpy.context.scene.world = new(fake=True)
    def second(): bpy.context.scene.world = new("Second", 0.5)
    def text(): D.texts.new("Tx")
    def move(): D.objects["O"].location.x += 1
    def red(): W().color = (0.9, 0.5, 0.75)
    def rednode(): val().default_value = 0.9
    def key():
        for f, x in ((20, 0.9), (1, 0.1)): W().color = (x, 0.5, 0.75); W().keyframe_insert("color", frame=f)
    def keynode():
        for f, x in ((20, 0.9), (1, 0.1)): val().default_value = x; val().keyframe_insert("default_value", frame=f)
    def drive(): W().driver_add("color", 0).driver.expression = "0.4"
    def drivenode(): val().driver_add("default_value").driver.expression = "0.4"
    X = {"plain": [red, rednode], "keyed": [key, keynode], "driven": [drive, drivenode]}
    how, kind = case.split()
    if mode == "make":
        C = bpy.context
        C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M"))); L.track_all(); datarec.finish_operation("start"); C.scene.hindsight.use_global = True
        acts = [move, {"swapped": used}.get(how) or locals()[how], *X[kind], *([second] if how == "swapped" else []), text]
        was = [shown()]
        for f in acts + [move] * (10 - len(acts)):
            f()
            for x in (*D.objects, *D.scenes, *D.worlds): x.update_tag()
            C.view_layer.update(); datarec.finish_operation(f.__name__); look(); was.append(shown())
        made = names(); bpy.ops.wm.save_as_mainfile(filepath=path + "end.blend", compress=True)
        goto(5); bpy.ops.wm.save_as_mainfile(filepath=path + "mid.blend", compress=True)
        print("GOT " + json.dumps([made, names(), was]), flush=True); os._exit(0)
    a, b, was = json.load(open(path + "made.json")); out = {}
    for at, made in (("end", a), ("mid", b)):
        bpy.ops.wm.open_mainfile(filepath=path + at + ".blend"); look(); look()
        now = names(); r = {"lost": [x[1:] for x in made if x not in now], "came": [x[1:] for x in now if x not in made]}
        s = shown(); r["open"] = s == was[10 if at == "end" else 5]
        bpy.context.scene.frame_set(5); look(); bpy.context.scene.frame_set(1); look()
        r["frame"] = [x[1:] for x in names() if x not in now]; wrong = {}
        r["see"] = []
        for p in (0, 10, *range(10, -1, -1), *range(11), 5, 10):
            goto(p); s = shown()
            if len(r["see"]) < 3: r["see"].append([p, s[1] and [s[1][0], s[1][4:]], [[w[0], w[4:]] for w in s[2]]])
            for i in range(3):
                if s[i] != was[p][i]: wrong.setdefault(str(p), set()).add(i)
                if i == 1 and s[1] and was[p][1] and s[1] != was[p][1] and len(r.setdefault("diff", [])) < 2: r["diff"].append([p, bpy.context.scene.frame_current, [[u, v] for u, v in zip(s[1], was[p][1]) if u != v]])
        r["jumps"] = [x[1:] for x in names() if x not in now]; r["gone"] = [x[1:] for x in now if x not in names()]
        r["wrong"] = {p: "".join(map(str, sorted(v))) for p, v in wrong.items()}; r["steps"] = len(made); out[at] = r
    print("GOT " + json.dumps(out), flush=True); os._exit(0)


def sub(t, *a, seed):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(tree(t)), PYTHONHASHSEED=seed, BLENDER_USER_RESOURCES=tempfile.mkdtemp())
    q = subprocess.run([sys.executable, "-u", ME, "child", *a, seed], env=env, cwd=tempfile.mkdtemp(), capture_output=True, text=True, errors="replace")
    g = [l[4:] for l in q.stdout.splitlines() if l.startswith("GOT ")]
    return json.loads(g[0]) if g else "DIED " + (q.stdout + q.stderr)[-260:].replace("\n", " / ")


if sys.argv[1] == "child": child(*sys.argv[2:])
elif sys.argv[1] == "look":
    for m in ("d6a9357e", "new"):
        for case in ("usedfake keyed",):
            for seed in "1237":
                d = tempfile.mkdtemp() + "/"; g = sub(m, "make", case, d, seed=seed); json.dump(g, open(d + "made.json", "w"))
                for t in ("new", "d6a9357e"):
                    a = sub(t, "open", case, d, seed=seed)
                    print("ROW", m, case, seed, t, a if isinstance(a, str) else " ".join(at + " " + json.dumps(a[at]["wrong"]) for at in a), "" if isinstance(a, str) or "4" not in a["mid"]["wrong"] else "DIFF " + json.dumps(a["mid"].get("diff")), flush=True)
else:
    for m in sys.argv[1:]:
        n = dict.fromkeys(("files", "same steps", "frame 0", "jumps 0", "no place worse", "all places right", "right on base"), 0)
        for seed in ("1", "8"):
            for case in [f"{h} {k}" for h in ("used", "kept", "usedfake", "swapped") for k in ("plain", "keyed", "driven")]:
                d = tempfile.mkdtemp() + "/"; g = sub(m, "make", case, d, seed=seed)
                if isinstance(g, str): print("ROW", m, case, "make", g, flush=True); continue
                json.dump(g, open(d + "made.json", "w"))
                if m == "d6a9357e" and seed == "1" and case in ("used keyed", "kept keyed"): shutil.copytree(d, os.path.join(os.environ["HS_OUT"], "older", case.replace(" ", "_")))
                new, base = (sub(t, "open", case, d, seed=seed) for t in ("new", "d6a9357e"))
                if isinstance(new, str) or isinstance(base, str): print("ROW", m, case, "| new", str(new)[:300], "| base", str(base)[:300], flush=True); continue
                for at in new:
                    a, b = new[at], base[at]; n["files"] += 1
                    ok = [not (a["lost"] or a["came"]), not a["frame"], not (a["jumps"] or a["gone"]), all(set(v) <= set(b["wrong"].get(p, "")) for p, v in a["wrong"].items()) and a["open"] >= b["open"]]
                    for k, v in zip(("same steps", "frame 0", "jumps 0", "no place worse"), ok): n[k] += v
                    n["all places right"] += not a["wrong"]; n["right on base"] += not b["wrong"]
                    if not all(ok): print("ROW", m, case, at, "| new", json.dumps(a), "| base", json.dumps(b), flush=True)
        print("ROW SUM", m, json.dumps(n), flush=True)
