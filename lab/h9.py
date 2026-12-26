"""h9.py MODE ARGS: the driver (part of a lab run); h9.py -in MODE ...: inside one Blender, with one tree."""
import glob, json, os, statistics, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.environ["HS_OUT"]

def drive(mode, *a):
    env = os.environ; T = {"N": (env["HS_W"], env["HS_ENG"]), "L": (env["HS_BASE"], env["HS_BASE_ENG"])}
    def go(tree, *args, script="h9.py", pre=("-in",)):
        e = dict(env, PYTHONPATH=os.pathsep.join(T[tree]), HS_TREE=tree)
        p = subprocess.run([sys.executable, os.path.join(HERE, script), *pre, *args], env=e, capture_output=True, text=True, errors="replace")
        for l in p.stdout.splitlines():
            if l.startswith("RESULT"): print(tree, " ".join(args[:3]), l[7:], flush=True)
        done = any(l.startswith("RESULT done") for l in p.stdout.splitlines())
        if not done: print(tree, args, "DIED", p.returncode, "last:", p.stdout.splitlines()[-2:], p.stderr[-700:], flush=True)
        return p.stdout
    if mode == "set": go("N", *a, script="h8_set.py", pre=())
    elif mode == "price":
        for kind in ("plain", "phys"):
            got = {"N": [], "L": []}
            for i in range(5):
                for t in ("N", "L") if i % 2 else ("L", "N"):
                    o = go(t, "price", kind)
                    got[t] += [float(l.split()[2]) for l in o.splitlines() if l.startswith("RESULT ms")]
            print("PRICE", kind, {t: round(statistics.median(v), 2) for t, v in got.items() if v}, flush=True)
    elif mode == "notes":
        b = os.path.join(HERE, "..", "..", "beta2")
        if not os.path.exists(b):
            subprocess.run(["git", "clone", "-q", "--depth", "1", "-b", "v1.0.0-beta.2", "https://github.com/Min3scon/Hindsight", b], check=True)
            w = [x for x in glob.glob(b + "/hindsight/wheels/*manylinux*x86_64.whl")]
            for x in w: subprocess.run(["unzip", "-q", "-o", x, "-d", b + "-eng"], check=True)
        T["B"] = (os.path.abspath(b), os.path.abspath(b + "-eng"))
        for maker, openers in (("N", "NLB"), ("L", "NL"), ("B", "NB")):
            d = os.path.join(HERE, "f" + maker); os.makedirs(d, exist_ok=True)
            go(maker, "make", d, *a)
            for o in openers: go(o, "open", d, *a)
    else:
        for t in "NL": go(t, mode, *a)

def inside(mode, *a):
    import bpy, tests.harness as H, h9_cases as K
    from tests import t1_gate_lib as L
    from hindsight.bl import adapters, datarec, idmap, runtime
    D, S, P = bpy.data, K.S, K.P
    say = lambda *x: print("RESULT", *x, flush=True)
    seqs = lambda: {(u, e.seq) for u, h in runtime.reg().histories.items() for e in h.entries}
    notes = lambda: {k: list(v) for k, v in adapters.MISSING_REFS.items() if v}
    def tick(n=3):
        for _ in range(n):
            bpy.context.view_layer.update(); L.tick_like("x"); runtime._tick_once(); datarec.tick()
    def val(at, attr):
        try: v = getattr(at(), attr); return idmap.uid_of(v) if v else None
        except Exception as e: return "ERR " + str(e)[:60]
    def draw():
        from unittest import mock
        from hindsight.bl import ui_panel, warnings
        lay, said = mock.MagicMock(), []
        for idb in [*D.objects, S()]:
            for f in (lambda: [datarec.ref_label(r) for _p, r in adapters.missing_refs(idb)],
                      lambda: [str(x)[:60] for x in warnings.collect(bpy.context, idb) if "delet" in str(x).lower()] if isinstance(idb, bpy.types.Object) else []):
                try: said += f()
                except Exception as e: said.append(f"DRAW ERR {idb.name} {type(e).__name__} {e}")
        bpy.context.view_layer.objects.active = P(); ui_panel._draw_bring_back(lay, bpy.context)
        return said, [c.kwargs.get("text") for c in lay.operator.call_args_list]
    def make(case, target_name="Target", rename=None):
        """The setting points at the target, a step after it, the target deleted, the owner's slider back to the setting's step."""
        name, mk, attr, target = case
        L.fresh_scene(); bpy.ops.mesh.primitive_cube_add(); bpy.context.object.name = "P"
        at = mk(); t = target(); L.track_all(); tick(); s0 = seqs()
        setattr(at(), attr, t); tick(); set_ = seqs() - s0; uid = idmap.uid_of(t)
        P().location.x = 3.0; S().render.bake.margin = 5; tick()
        if rename: t.name = rename; tick()
        D.batch_remove([t]); tick()
        return at, attr, uid, set_, target
    def back(set_):
        for u, h in list(runtime.reg().histories.items()):
            ps = [i + 1 for i, e in enumerate(h.entries) if (u, e.seq) in set_]
            if ps and ps[-1] < len(h.entries): runtime._goto_history(h, ps[-1], True); tick()
    def walk():
        for h in list(runtime.reg().histories.values()):
            c, top = h.cursor, len(h.entries)
            for p in [*range(top - 1, 0, -1), *range(1, top + 1), c]: runtime._goto_history(h, p, True); tick(1)
    cases = lambda a: list(enumerate(K.CASES))[int(a[0]):int(a[1])] if a else list(enumerate(K.CASES))
    meta = lambda d, i: os.path.join(d, f"c{i}.json")
    blend = lambda d, i: os.path.join(d, f"c{i}.blend")

    if mode == "make":
        for i, c in cases(a[1:]):
            try:
                at, attr, uid, set_, _t = make(c); s = seqs(); back(set_); cut = len(s - seqs()); s = seqs()
                n = notes(); bpy.ops.wm.save_as_mainfile(filepath=blend(a[0], i))
                json.dump([sorted(s), uid, n, val(at, attr)], open(meta(a[0], i), "w"))
                say("made", i, c[0], attr, "steps", len(s), "setting's", len(set_), "CUT" if cut else "cut", cut, "notes", [x for v in n.values() for x in v], "size", os.path.getsize(blend(a[0], i)))
            except Exception as e: say("made", i, c[0], c[2], "ERR", type(e).__name__, str(e)[:150])
    elif mode == "open":
        for i, c in cases(a[1:]):
            if not os.path.exists(meta(a[0], i)): continue
            try:
                was, uid, n, _v = json.load(open(meta(a[0], i))); was = {tuple(x) for x in was}
                H.fresh(); bpy.ops.wm.open_mainfile(filepath=blend(a[0], i)); tick()
                D = bpy.data; at = finder(c)
                now, r = seqs(), []
                r.append(("open", len(was - now), len(now - was)))
                n2 = notes(); dr = draw(); w = now
                walk(); now = seqs(); r.append(("walk", len(w - now), len(now - w))); w = now
                bad = [x for x in dr[0] if "ERR" in x]
                ob = None
                if hasattr(datarec, "bring_back"):
                    ob = datarec.bring_back(uid); tick(); now = seqs(); r.append(("bring", len(w - now), len(now - w)))
                tgt = idmap.find(uid)
                say("opened", i, c[0], c[2], *[f"{k}:-{x}+{y}" for k, x, y in r], "notes same" if n2 == n else f"notes {n} > {n2}", "drawn", dr[0][:2], dr[1][:2], "DRAWBAD" if bad else "",
                    "target back" if tgt else "target not", "points" if tgt and val(at, c[2]) == uid else val(at, c[2]))
            except Exception as e: say("opened", i, c[0], c[2], "ERR", type(e).__name__, str(e)[:150])
    elif mode == "attack":
        for i, c in cases(a):
            for what in ("same name", "renamed", "undo", "append", "grow"):
                try:
                    lib = os.path.join(HERE, f"lib{i}.blend")
                    at, attr, uid, set_, target = make(c, rename="Other" if what == "renamed" else None)
                    s = seqs(); back(set_); r = [f"back -{len(s - seqs())}+{len(seqs() - s)}"]; s = seqs()
                    if what == "same name":
                        t2 = target(); tick(); u2 = idmap.uid_of(t2); s = seqs(); walk(); v = val(at, attr)
                        r += [f"walk -{len(s - seqs())}+{len(seqs() - s)}", "POINTS AT THE NEW ONE" if v == u2 else v]
                    elif what == "renamed":
                        ob = datarec.bring_back(uid); tick(); r += [f"bring -{len(s - seqs())}+{len(seqs() - s)}", "back" if ob else "no", "points" if val(at, attr) == uid else val(at, attr)]
                    elif what == "undo":
                        bpy.ops.ed.undo_push(message="a"); t2 = target(); t2.name = "Gone"; tick(); bpy.ops.ed.undo_push(message="b"); s = seqs()
                        bpy.ops.ed.undo(); tick(); r += [f"undo -{len(s - seqs())}+{len(seqs() - s)}"]; s = seqs()
                        bpy.ops.ed.redo(); tick(); r += [f"redo -{len(s - seqs())}+{len(seqs() - s)}", len([x for v in notes().values() for x in v])]
                    elif what == "append":
                        t2 = target(); t2["hindsight_uid"] = uid; kind = {"Object": "objects", "Collection": "collections"}.get(t2.bl_rna.identifier, "images" if "Image" in t2.bl_rna.identifier else "textures")
                        D.libraries.write(lib, {t2}); D.batch_remove([t2]); tick(); s = seqs()
                        with D.libraries.load(lib) as (src, dst): setattr(dst, kind, ["Target"])
                        tick(); g = seqs(); walk(); r += [f"append -{len(s - g)}+{len(g - s)}", f"walk -{len(g - seqs())}+{len(seqs() - g)}", val(at, attr)]
                    else:
                        sz = []
                        for k in range(6):
                            walk(); back(set_); f = os.path.join(HERE, "grow.blend"); bpy.ops.wm.save_as_mainfile(filepath=f)
                            sz.append((os.path.getsize(f), sum(map(len, adapters.MISSING_REFS.values())), len(adapters.WANTED)))
                        setattr(at(), attr, None); P().location.y = 1; tick(); r += [sz[0], sz[-1], "after", len([x for v in notes().values() for x in v]), f"-{len(s - seqs())}"]
                    say(what, i, c[0], attr, *r)
                except Exception as e: say(what, i, c[0], c[2], "ERR", type(e).__name__, str(e)[:150])
    elif mode == "price":
        phys = a[0] == "phys"; L.fresh_scene()
        for i in range(200 if phys else 1000):
            me = D.meshes.new("m"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)]); o = D.objects.new(f"X{i}", me); S().collection.objects.link(o)
            if phys: o.modifiers.new("C", "CLOTH"); o.modifiers.new("P", "PARTICLE_SYSTEM"); o.modifiers.new("S", "SOFT_BODY"); o.modifiers.new("K", "COLLISION")
        if phys: bpy.ops.rigidbody.world_add()
        L.track_all(); tick()
        for i in range(9):
            D.objects[f"X{i}"].location.x += 1; bpy.context.view_layer.update(); t = time.perf_counter(); L.tick_like("x"); runtime._tick_once(); datarec.tick(); say("ms", (time.perf_counter() - t) * 1000)
    say("done")

def finder(c):
    """after a load: the way to the setting without making it again (the makers return a lambda, so only that is taken)."""
    import bpy, h9_cases as K, types
    from unittest import mock
    sub = {"rigid body world": lambda: K.S().rigidbody_world, "rigid body world weights": lambda: K.S().rigidbody_world.effector_weights,
           "field": lambda: K.P().field, "rigid body constraint": lambda: K.P().rigid_body_constraint, "camera focus": lambda: bpy.data.cameras["Cam"].dof,
           "grease pencil material": lambda: bpy.data.materials["Ink"].grease_pencil,
           "scene render.bake": lambda: K.S().render.bake, "light linking": lambda: K.P().light_linking,
           "particle weights": lambda: K.P().particle_systems[0].settings.effector_weights, "particle force field": lambda: K.P().particle_systems[0].settings.force_field_1}
    if c[0] in sub: return sub[c[0]]
    s = {"cloth weights": "settings.effector_weights", "cloth collision": "collision_settings", "soft body": "settings", "soft body weights": "settings.effector_weights",
         "fluid domain": "domain_settings", "fluid domain weights": "domain_settings.effector_weights", "fluid flow": "flow_settings"}[c[0]]
    return lambda: K.P().modifiers["M"].path_resolve(s)

if sys.argv[1] == "-in":
    inside(*sys.argv[2:]); sys.stdout.flush(); os._exit(0)
drive(*sys.argv[1:])
