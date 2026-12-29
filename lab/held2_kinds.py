"""held2_kinds.py SEED: in the lab. What was set aside at a slider move, a save, a NEW process, the file opened, the slider
to every place: the same content? Trees base (8e61aef5) and new, the save's time to read steps 0 and very large."""
import hashlib, json, os, random, subprocess, sys, tempfile, traceback
ME = os.path.abspath(__file__)


def h(b): return hashlib.md5(b).hexdigest()[:8]


def child():
    what, folder, read_s, seed = sys.argv[2:6]
    import bpy
    import numpy as np
    import hindsight
    import tests.harness as H
    from tests import t1_gate_lib as L, t1_ops as T
    from tests.test_bl_evening_rest import bar, look
    from tests.t1_real_undo import RealUndo
    from hindsight.bl import datarec, persistence as ps, prefs, runtime
    from hindsight.bl.idmap import HELD
    C, D = bpy.context, bpy.data
    ps.READ_S = float(read_s)
    COLLS = "materials worlds lights textures images node_groups actions meshes objects".split()
    shown = ("materials", "worlds", "lights", "textures", "images")
    end = lambda: runtime.scrub_info(C)["len"]

    def aside(): return [(c, x.name, x.session_uid) for c in shown for x in getattr(D, c) if x.name.startswith(HELD)]

    def pictures():
        for c in shown:
            for x in getattr(D, c):
                if not x.name.startswith(HELD): x.preview_ensure()

    def steps(): return {k.uid: [(e.seq, str(e.meta.get("label")), str(e.meta)[:200]) for e in k.entries] for k in runtime.reg().histories.values() if k.entries}

    def val(v): return [round(x, 4) for x in v] if hasattr(v, "__len__") and not isinstance(v, str) else round(v, 4) if isinstance(v, float) else str(v)

    def tree(t):
        return {"nodes": sorted([n.name, n.bl_idname, getattr(getattr(n, "image", None), "name", ""),
                                 [val(i.default_value) for i in n.inputs if hasattr(i, "default_value")]] for n in t.nodes),
                "links": sorted([l.from_node.name, l.from_socket.name, l.to_node.name, l.to_socket.name] for l in t.links)}

    def curves(a):
        fs = a.fcurves if hasattr(a, "fcurves") else [f for l in a.layers for s in l.strips for b in s.channelbags for f in b.fcurves]
        return sorted([f.data_path, f.array_index, [val(k.co) for k in f.keyframe_points]] for f in fs)

    def content():
        out = {}
        for c in COLLS:
            for x in getattr(D, c):
                if x.name.startswith(HELD): continue
                if c == "meshes" and not x.users: continue
                r = {"users": [x.users, x.use_fake_user]}
                t = getattr(x, "node_tree", None) if c in ("materials", "worlds") else x if c == "node_groups" else None
                if t is not None:
                    r["tree"] = tree(t)
                    r["where"] = sorted([n.name, val(n.location)] for n in t.nodes)
                if c == "images":
                    px = np.empty(len(x.pixels), np.float32); x.pixels.foreach_get(px)
                    r["pixels"] = [list(x.size), h((px * 255).round().astype(np.uint8).tobytes())]; r["packed"] = x.packed_file is not None
                if c == "textures": r["image"] = [x.type, getattr(getattr(x, "image", None), "name", "")]
                if c == "lights": r["light"] = [x.type, val(x.energy), val(x.color)]
                if c == "actions": r["curves"] = curves(x)
                if c == "meshes":
                    co = np.empty(len(x.vertices) * 3, np.float32); x.vertices.foreach_get("co", co)
                    r["mesh"] = [len(x.vertices), len(x.polygons), h(co.round(4).tobytes()), [m.name if m else "" for m in x.materials]]
                if c == "objects":
                    a = x.animation_data
                    r["object"] = [val(x.location), x.data.name if x.data else "", [s.material.name if s.material else "" for s in x.material_slots],
                                   a.action.name if a and a.action else ""]
                out[f"{c} {x.name}"] = r
        return out

    H.fresh()
    prefs.FORCE["record_scope"], prefs.FORCE["record_texture_painting"] = "EVERYTHING", True
    print("TREE", hindsight.__file__, bpy.app.version_string, "hash seed", os.environ["PYTHONHASHSEED"])
    if what == "build":
        ob = H.make_mesh(8, name="O")
        H.enter(ob, "TEXTURE_PAINT"); H.enter(ob, "OBJECT")
        C.view_layer.update(); L.track_all(); datarec.finish_operation("set up"); look()
        C.scene.hindsight.use_global = True

        def material():
            im, m = D.images.new("Photo", 4, 4), D.materials.new("Mat")
            m.use_nodes = True
            t = m.node_tree
            t.nodes.new("ShaderNodeTexImage").image = im
            n = t.nodes.new("ShaderNodeTexNoise"); n.location = (-333, 123); n.inputs["Scale"].default_value = 7.5
            t.links.new(n.outputs[0], next(x for x in t.nodes if x.type == "BSDF_PRINCIPLED").inputs["Roughness"])
            D.objects["O"].data.materials.append(m)

        def picture():
            im, t = D.images.new("Pack", 8, 8), D.textures.new("Tex", "IMAGE")
            im.pixels = [(i % 7) / 7 for i in range(256)]
            im.update(); im.pack()
            t.image, t.use_fake_user = im, True

        def light():
            li, w = D.lights.new("Li", "SPOT"), D.worlds.new("Wor")
            li.energy, li.color = 77, (1, .5, .25)
            li.use_fake_user = w.use_fake_user = True

        def action():
            o = D.objects["O"]
            for f, z in ((1, 0), (9, 3)): o.location.z = z; o.keyframe_insert("location", frame=f)

        def group():
            g = D.node_groups.new("Grp", "ShaderNodeTree"); g.use_fake_user = True
            n = g.nodes.new("ShaderNodeMath"); n.location = (50, 60); n.inputs[0].default_value = .25
        u = RealUndo()
        for name, f in (("mat", material), ("pic", picture), ("light", light), ("action", action), ("group", group),
                        ("mesh", lambda: T.add_primitive("cube", (0, -5, 0)).run())):
            u.op(name, f); pictures(); look()
        u.close()
        ob = D.objects["O"]
        C.view_layer.objects.active = ob
        H.enter(ob, "TEXTURE_PAINT"); look()
        for k in (1, 2):
            D.images["Photo"].pixels = [k / 4] * 64; D.images["Photo"].update()
            print("stroke made a step:", H.commit(ob) is not None); look()
        H.enter(ob, "OBJECT"); look(); pictures()
        painted = end()
        u = RealUndo()

        def off(): D.objects["O"].data.materials.clear(); D.materials.remove(D.materials["Mat"]); D.images.remove(D.images["Photo"])
        for name, f in (("del mat", off), ("del pic", lambda: (D.textures.remove(D.textures["Tex"]), D.images.remove(D.images["Pack"]))),
                        ("del light", lambda: (D.lights.remove(D.lights["Li"]), D.worlds.remove(D.worlds["Wor"]))),
                        ("del action", lambda: (D.objects["O"].animation_data_clear(), [D.actions.remove(a) for a in list(D.actions)])),
                        ("del group", lambda: D.node_groups.remove(D.node_groups["Grp"])),
                        ("del mesh", lambda: D.objects.remove(D.objects["Cube"]))):
            u.op(name, f); look()
        u.close()
        n, was, before = end(), steps(), {}
        for p in [*range(n, -1, -1), *range(n + 1)]:
            bar([p]); pictures()
            before[p] = content()       # (the second time everything has been set aside and taken again)
        res = {"n": n, "steps": was, "before": before, "aside": {}}
        for s in (0, 3, painted, n):
            bar([painted]); pictures(); bar([s])
            ps._READ.clear(); ps._NAMED.clear()
            res["aside"][s] = [a[0] for a in aside()]
            bpy.ops.wm.save_as_mainfile(filepath=f"{folder}/at{s}.blend")
        res["same_steps"] = steps() == was
    else:
        s = int(what)
        with D.libraries.load(f"{folder}/at{s}.blend") as (there, _):
            print("INFILE", s, [n for c in ("textures", "lights", "images", "worlds", "materials") for n in getattr(there, c) if not n.startswith(HELD)])
        bpy.ops.wm.open_mainfile(filepath=f"{folder}/at{s}.blend")
        left, n0 = aside(), end(); look()
        res = {"n0": n0, "left": [a[0] for a in left], "steps": steps(), "n": end(), "after": {}, "at": runtime.scrub_info(C)["pos"]}
        order = [s, *range(end() + 1)]
        more = list(range(end() + 1)); random.Random(int(seed)).shuffle(more)
        took, grew = set(), []
        for p in order + more:
            e0 = end(); bar([p]); e1 = end(); pictures(); look()
            if end() != e0: grew.append([p, e0, e1, end()])
            c = content()
            took |= {k for k, _, sid in left for x in getattr(D, k) if x.session_uid == sid and not x.name.startswith(HELD)}
            if res["after"].setdefault(p, c) != c: res.setdefault("second", {})[p] = c
        res["took_again"], res["same_steps"], res["grew"], res["last"] = sorted(took), steps() == res["steps"], grew, steps()
        bar([end()]); k = sum(map(len, steps().values()))
        u = RealUndo(); u.op("move", lambda: T.translate("O", (0, 0, 1)).run()); look(); u.close()
        res["worked"] = steps(); res["work_on"] = sum(map(len, steps().values())) - k
    json.dump(res, open(f"{folder}/{what}.json", "w"))
    H.finish()


def new_ones(a, b):
    a, b = ({(k, *map(str, e)) for k, v in x.items() for e in v} for x in (a, b))
    return ["+ " + " ".join(e)[:260] for e in sorted(b - a)][:4] + ["- " + " ".join(e)[:260] for e in sorted(a - b)][:4]


def main():
    seed = sys.argv[1]
    E, sep = os.environ, os.pathsep
    trees = {"base": (E["HS_BASE"], E["HS_BASE_ENG"]), "new": (E["HS_W"], E["HS_ENG"])}
    bad = {}
    for t, (w, eng) in trees.items():
        for r in ("0", "60"):
            v, folder = f"{t}{r}", tempfile.mkdtemp()
            hs = str(random.Random(f"{seed}{r}").randrange(1, 4000000000))      # (the same in both trees)

            def run(what):
                q = subprocess.run([sys.executable, ME, "child", what, folder, r, seed], cwd=folder, capture_output=True, text=True,
                                   errors="replace", timeout=600, env=dict(E, PYTHONPATH=w + sep + eng, PYTHONHASHSEED=hs))
                open(f"{E['HS_OUT']}/{v}-{what}.txt", "w").write(q.stdout + q.stderr)
                if not os.path.exists(f"{folder}/{what}.json"):
                    print("RESULT", v, what, "DIED", q.returncode, (q.stdout + q.stderr)[-700:]); return None
                if what == "build": print("RESULT", v, [l for l in q.stdout.splitlines() if l.startswith(("TREE", "stroke"))])
                return json.load(open(f"{folder}/{what}.json"))
            b = run("build")
            if b is None: continue
            print("RESULT", v, "places", b["n"], "set aside at the save", {k: len(x) for k, x in b["aside"].items()}, "steps kept", b["same_steps"])
            for s in b["aside"]:
                a = run(s)
                if a is None: continue
                diff = []
                for when in ("after", "second"):
                    for p, c in a.get(when, {}).items():
                        old = b["before"].get(p)
                        if old is None: continue
                        for k in sorted({*old, *c}):
                            x, y = old.get(k), c.get(k)
                            if x is None or y is None: diff.append((p, k, "missing" if y is None else "extra", ""))
                            else: diff += [(p, k, f, f"{x[f]} -> {y[f]}"[:160]) for f in x if x[f] != y.get(f)]
                bad[v, s] = diff
                kinds = {}
                for p, k, f, d in diff: kinds.setdefault(f"{k}: {f}", []).append(int(p))
                infile = [l for l in open(f"{E['HS_OUT']}/{v}-{s}.txt").read().splitlines() if l.startswith("INFILE")]
                print("SHORT", v, infile, "steps", a["n0"], a["n"], "missing", sorted({(d[0], d[1]) for d in diff if d[2] == "missing"}))
                print("RESULT", v, "saved at", s, "opened at", a["at"], "left in the file", len(a["left"]), "taken again", a["took_again"], "steps same",
                      a["steps"] == b["steps"], a["same_steps"], "n", a["n"], "work on +", a["work_on"], "MADE", a["n0"], a["grew"][:4], new_ones(b["steps"], a["last"]), "THEN", new_ones(a["last"], a["worked"]), "DIFFERENT", {k: sorted(set(x)) for k, x in kinds.items()}, [d[3] for d in diff if d[3]][:3])
    for (v, s), diff in bad.items():
        if v.startswith("new"):
            for o in ("base0", "base60"):
                worse = [d for d in diff if d not in bad.get((o, s), ())]
                print("RESULT", v, "saved at", s, "WORSE than", o, len(worse), worse[:3])


if __name__ == "__main__":
    try:
        child() if sys.argv[1] == "child" else main()
    except Exception:
        traceback.print_exc(); sys.stdout.flush(); os._exit(1)
