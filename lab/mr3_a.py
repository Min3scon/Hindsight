"""mr2_a.py x (lab): acts nobody played (#1132): real undo after the jump, files of the base, properties of a scene/World/camera, an interrupted jump; both trees, seeds 1 and 8"""
import json, os, re, subprocess, sys, tempfile, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ME = os.path.abspath(__file__)
import mr1_p
CHK = []


def child(how, case, seed, f):
    X = mr1_p.load(); D, C, rt, dr = X.D, X.C, X.runtime, X.datarec
    from unittest import mock
    bad = []; js = lambda x: json.loads(json.dumps(x, default=str))
    def steps():
        r = []
        for h in rt.reg().histories.values():
            for i, e in enumerate(h.entries):
                t = repr([(x.adapter, sorted(x.changes.items(), key=str)) for x in getattr(h.step(i), "records", None) or ()])
                r.append([e.seq, e.meta["label"], zlib.crc32(re.sub("0x[0-9a-fA-F]+", "", t).encode())])
        return sorted(r)
    from types import SimpleNamespace as SN
    from hindsight.bl import idmap; from hindsight.bl.adapters import loose
    name = lambda x: x and x.name; seen = [0, 0]; used = [False]
    def of_u():
        with mock.patch.object(X, "D", SN(objects={"O": D.objects["U"]}, node_groups=D.node_groups, materials=D.materials)): o, k = X.the_input(); return getattr(o, k) if k == "value" else o.get(k)
    def to_u(m):
        with mock.patch.object(X, "D", SN(objects={"O": D.objects["U"]}, node_groups=D.node_groups, materials=D.materials)): X.by_input(m); used[0] = True
    def has():
        xs = [C.scene, C.scene.world, D.cameras.get("Cam"), D.scenes.get("S2"), D.scenes.get("A2"), D.collections.get("Co"), D.texts.get("Tt")]
        return [name(x and x.get("m")) for x in xs] + [name(getattr(x, "hsm", None)) for x in xs[:5]] + [name(x and x.view_layers[0].material_override) for x in (xs[0], *xs[3:5])] + [used[0] and of_u() is None]
    if hasattr(loose, "used_by_others"):
        real = loose.used_by_others
        def fresh_too():
            c = idmap._FCACHE[0]; kept = c is not None and "mat_else" in c; a = real(); idmap._FCACHE[0] = None
            try: b = real()
            finally: idmap._FCACHE[0] = c
            seen[0] += 1; seen[1] += kept
            if a != b: bad.append(["STALE", len(a), len(b)])
            return a
        loose.used_by_others = fresh_too
        import atexit; CHK.append(seen)
    shown = lambda: js([X.shown(), has()])
    count = lambda: len(rt._groups(rt._visible_uids()))
    def look(tag, was, ids, p):
        if shown() != was[p]: bad.append([tag, p, str(shown())[:230], "not", str(was[p])[:230]])
        if steps() != ids: bad.append([tag, p, "STEPS", str([s for s in steps() if s not in ids])[:160], "gone", str([s for s in ids if s not in steps()])[:160]]); ids[:] = steps()
    def ways(tag, was, ids):
        end = len(was) - 1
        for p in (0, end, 1, 2, 0, end, end - 1, end): X.goto("global", p); look(tag, was, ids, p)
    def on(tag, ids):
        n = count(); X.act(X.move)
        if count() != n + 1 or [s for s in ids if s not in steps()]: bad.append([tag, "working on", count(), "not", n + 1])
    def start():
        X.H.fresh(); X.seeded(int(seed)); X.prefs.FORCE["record_scope"] = "EVERYTHING"
        C.scene.collection.objects.link(D.objects.new("O", D.meshes.new("M"))); X.group()
        C.scene.collection.objects.link(D.objects.new("Cam", D.cameras.new("Cam"))); C.scene.world = X.world("Before", red=.125)
        if "ptr" in case:
            for t in (X.bpy.types.Scene, X.bpy.types.World): t.hsm = X.bpy.props.PointerProperty(type=X.bpy.types.Material)
        if "two" in case: D.scenes.new(case.split("two ")[1].split()[0])
        if "coll" in case: C.scene.collection.children.link(D.collections.new("Co"))
        if "untracked" in case: u = D.objects.new("U", D.meshes.new("Mu")); C.scene.collection.objects.link(u); u.modifiers.new("G", "NODES").node_group = D.objects["O"].modifiers["G"].node_group
        X.L.track_all()
        if "untracked" in case: rt.reg().disabled.add(idmap.uid_of(D.objects["U"]))
        dr.finish_operation("start"); C.scene.hindsight.use_global = True
    node, inp = (lambda: X.by_node(X.mat())), (lambda: X.by_input(X.mat()))
    kept = lambda: X.mat(fake=True) and None; wo = lambda: X.world("Kept", fake=True) and None
    prop = lambda get: lambda: get().__setitem__("m", X.mat())
    A = {"undo node": [node, X.T], "undo input": [inp, X.T], "broken node": [node, X.T], "broken input": [inp, X.T], "old kept": [kept, wo, X.T], "old kept painted": [kept, X.paint, X.T],
         "old kept keyed prop": [kept, X.keyed_prop, X.T], "old kept keyed colour": [kept, X.KEYS["keyed colour"], X.T], "old node": [node, X.T],
         **{f"two {n} {k}": [(lambda n=n, k=k: D.scenes[n].__setitem__("m", X.mat()) if k == "prop" else setattr(D.scenes[n].view_layers[0], "material_override", X.mat())), X.T] for n in ("A2", "S2") for k in ("prop", "layer")},
         "ptr scene": [lambda: setattr(C.scene, "hsm", X.mat()), X.T], "ptr world": [lambda: setattr(C.scene.world, "hsm", X.mat()), X.T], "layer": [lambda: setattr(C.view_layer, "material_override", X.mat()), X.T],
         "prop and node": [X.both(prop(lambda: C.scene), lambda: X.by_node(D.materials["Ma"])), X.T], "prop then node": [prop(lambda: C.scene), lambda: X.by_node(D.materials["Ma"]), X.T],
         "prop renamed": [prop(lambda: C.scene), lambda: setattr(D.materials["Ma"], "name", "Mb"), X.T], "undo prop scene": [prop(lambda: C.scene), X.T], "undo layer": [lambda: setattr(C.view_layer, "material_override", X.mat()), X.T],
         "prop coll": [prop(lambda: D.collections["Co"]), X.T], "prop text": [lambda: D.texts.new("Tt").__setitem__("m", X.mat()), X.T],
         "untracked": [X.both(lambda: to_u(X.mat()), X.T), X.T], "untracked and node": [X.both(lambda: to_u(X.mat()), lambda: X.by_node(D.materials["Ma"])), X.T],
         "prop scene": [prop(lambda: C.scene), X.T], "prop world": [prop(lambda: C.scene.world), X.T], "prop camera": [prop(lambda: D.cameras["Cam"]), X.T]}
    acts = [X.move, *A[case.split(" @")[0]], X.move]; end = len(acts)
    if how == "open":
        was, ids = json.load(open(f + ".json")); X.H.fresh(); X.prefs.FORCE["record_scope"] = "EVERYTHING"; X.bpy.ops.wm.open_mainfile(filepath=f); X.look(); X.look()
        C.scene.hindsight.use_global = True; X.look()
        if case.startswith("old node"): was = None
        if steps() != ids: bad.append(["opened", "STEPS", str([s for s in steps() if s not in ids])[:160], "gone", str([s for s in ids if s not in steps()])[:160]]); ids = steps()
        if was: ways("old", was, ids)
        else:
            for p in (0, end, 1, 2, 0, end):
                X.goto("global", p)
                if steps() != ids: bad.append(["old", p, "STEPS"]); ids = steps()
        on("old", ids); return bad
    start(); was = [shown()]
    if case.startswith("undo"):
        from tests import t1_real_undo as R
        U = R.RealUndo()
        for i, a in enumerate(acts): U.op(f"act {i}", a); was.append(shown())
        ids = steps()
        X.goto("global", 1); look("back", was, ids, 1); X.goto("global", end); look("forward", was, ids, end)
        for tag, d, p in (("undo", "undo", 1), ("redo", "redo", end), ("undo 2", "undo", 1), ("undo 3", "undo", end), ("redo 2", "redo", 1), ("redo 3", "redo", end)):
            r = U.move(d); X.look(); look(tag, was, ids, p)
            if r and r[1]: bad.append([tag, "RealUndo", str(r[1])[:200]])
        ways("after undo", was, ids); on("after undo", ids); U.close(); return bad
    for a in acts: X.act(a); was.append(shown())
    if count() != end: bad.append(["steps made", count(), "not", end])
    ids = steps()
    if how == "make":
        X.goto("global", int(case.split("@")[1])); X.bpy.ops.wm.save_as_mainfile(filepath=f); json.dump([was, steps()], open(f + ".json", "w")); return bad
    if case.startswith("broken"):
        for back in (1, 0):
            X.goto("global", back)
            with mock.patch.object(dr, "resolve_missing_refs", side_effect=RuntimeError("cut off")):
                try: rt.global_goto(C, end)
                except Exception as e: pass
            X.look()
            if steps() != ids: bad.append(["broken", back, "STEPS"]); ids = steps()
            X.goto("global", back); look("broken, back", was, ids, back); X.goto("global", end); look("broken, again", was, ids, end)
        ways("after", was, ids); on("after", ids); return bad
    ways("way", was, ids); p = tempfile.mkdtemp() + "/m.blend"
    for at in (0, 2, end):
        X.goto("global", at); X.bpy.ops.wm.save_as_mainfile(filepath=p); X.bpy.ops.wm.open_mainfile(filepath=p); X.look(); look(f"opened at {at}", was, ids, at); ways(f"saved at {at}", was, ids)
    on("end", ids); return bad


def sub(t, *a):
    e = dict(os.environ, PYTHONPATH=os.environ[t[1]] + os.pathsep + os.environ[t[2]], BLENDER_USER_RESOURCES=tempfile.mkdtemp(), BROWSER="true", PYTHONHASHSEED=str(3 + int(a[2])))
    try: q = subprocess.run([sys.executable, "-u", ME, "child", *a], cwd=os.environ[t[1]], env=e, capture_output=True, text=True, errors="replace", timeout=300)
    except subprocess.TimeoutExpired: return ["TIMEOUT"] * 99
    g = [l for l in q.stdout.splitlines() if l.startswith("GOT ")]; print([l for l in q.stdout.splitlines() if l.startswith("CHK")], t[0], *a[:3], flush=True)
    return json.loads(g[-1][4:]) if g else ["DIED " + (q.stdout + q.stderr)[-300:].replace("\n", " / ")] * 99


if sys.argv[1] == "child": r = child(*sys.argv[2:]); print("CHK", *CHK, flush=True); print("GOT " + json.dumps(r, default=str), flush=True); os._exit(0)
new, base = mr1_p.T3
for case in ("ptr scene", "ptr world", "layer", "prop and node", "prop then node", "prop renamed", "undo prop scene", "undo layer", "two A2 prop", "two S2 prop", "two A2 layer", "two S2 layer", "prop coll", "prop text", "untracked", "untracked and node", "undo node", "undo input", "broken node", "broken input", "prop scene", "prop world", "prop camera", *(f"old {k} @{a}" for k in ("kept", "kept painted", "kept keyed prop", "kept keyed colour", "node") for a in (1, 9))):
    for s in "18":
        r = []
        for t in (new, base):
            f = tempfile.mkdtemp() + "/x.blend"
            made = sub(base, "make", case, s, f) if case.startswith("old") else []      # (always a file the base made)
            r.append(sub(t, "open" if case.startswith("old") else "run", case, s, f)); made and print("NOTE", case, "make", str(made)[:200])
        n, b = map(len, r)
        print("ROW", "WORSE" if n > b else "same" if n == b else "better", case, s, "new", n, "base", b, "| NEW", str(r[0][:2])[:420], "| BASE", str(r[1][:1])[:200] if b else "", flush=True)
