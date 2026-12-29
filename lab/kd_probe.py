"""keyed-design probe: PART. facts | alias | price N | acts W/B"""
import importlib.util, os, statistics, sys, time, traceback
what, *a = sys.argv[1].split() if len(sys.argv) == 2 else sys.argv[1:]
if what == "acts":
    t, e = ("HS_W", "HS_ENG") if a[0] == "W" else ("HS_BASE", "HS_BASE_ENG")
    sys.path[:0] = [os.environ[t], os.environ[e]]
    import hindsight
import bpy
C, D = bpy.context, bpy.data; V = bpy.app.version_string[:3]
def say(*x): print("RESULT", V, what, *a, *x, flush=True)
def ms(f): t = time.perf_counter(); f(); return (time.perf_counter() - t) * 1000

def facts():
    S = C.scene; S.frame_set(1)
    ob = D.objects["Cube"] if "Cube" in D.objects else D.objects.new("Cube", D.meshes.new("m"))
    if ob.name not in S.collection.all_objects: S.collection.objects.link(ob)
    me2 = D.objects.new("Other", ob.data); S.collection.objects.link(me2)
    ob["cp"] = 1.0
    for f, v in ((1, 0.0), (21, 20.0)):
        ob.location = (v, v, v); ob["cp"] = v; ob.keyframe_insert("location", frame=f); ob.keyframe_insert('["cp"]', frame=f)
    log = []
    def post(_s, dg): log.append(("upd", [u.id.name for u in dg.updates]))
    def fr(_s, dg): log.append(("frame", len(dg.updates)))
    bpy.app.handlers.depsgraph_update_post.append(post); bpy.app.handlers.frame_change_post.append(fr)
    up = lambda: C.view_layer.update()
    def show(name, f, get):
        log.clear()
        try: f(); say(name, "| value", get(), "|", str(log)[:150])
        except Exception as e: say(name, "ERR", str(e)[:100])
    loc = lambda: round(ob.location[0], 3)
    show("frame 9", lambda: S.frame_set(9), loc)
    show("update after it", up, loc)
    show("typed 50", lambda: (setattr(ob, "location", (50, 9, 9)), up()), loc)
    show("typed cp 77", lambda: (ob.__setitem__("cp", 77.0), up()), lambda: ob["cp"])
    show("other moved", lambda: (setattr(me2, "location", (3, 3, 3)), up()), loc)
    show("new object linked (relations)", lambda: (S.collection.objects.link(D.objects.new("n", None)), up()), loc)
    bpy.ops.ed.undo_push(message="a");
    show("undo of something else", lambda: (setattr(D.objects["Other"], "location", (4, 4, 4)), up(), bpy.ops.ed.undo_push(message="b"), bpy.ops.ed.undo(), up()), lambda: round(D.objects["Cube"].location[0], 3))
    ob = D.objects["Cube"]; S = C.scene
    ob.location[0] = 50; up()
    show("hidden, frame 11", lambda: (setattr(ob, "hide_viewport", True), up(), S.frame_set(11)), loc)
    show("shown", lambda: (setattr(ob, "hide_viewport", False), up()), loc)
    col = D.collections.new("Out"); S.collection.children.link(col); [c.objects.unlink(ob) for c in list(ob.users_collection)]; col.objects.link(ob); up(); S.frame_set(9)
    ob.location[0] = 50; up(); lc = C.view_layer.layer_collection.children["Out"]
    show("typed, excluded", lambda: (setattr(lc, "exclude", True), up()), loc)
    show("shown again", lambda: (setattr(lc, "exclude", False), up()), loc)
    ob.location[0] = 50; up()
    show("another scene's render depsgraph: frame_set same frame", lambda: S.frame_set(9), loc)
    dr = me2 if False else D.objects["Other"]; dr.driver_add("location", 0).driver.expression = "3"; up()
    show("driven, typed 50", lambda: (setattr(dr, "location", (50, 0, 0)), up()), lambda: round(dr.location[0], 3))
    show("driven, other axis", lambda: (setattr(dr, "location", (dr.location[0], 1, 0)), up()), lambda: round(dr.location[0], 3))
    ob.animation_data.action_influence = 0.5; S.frame_set(11)
    say("influence 0.5 at 11 gives", loc())
    show("influence, typed 50", lambda: (setattr(ob, "location", (50, 9, 9)), up()), loc)
    ob.animation_data.action_influence = 1.0
    act = ob.animation_data.action; tr = ob.animation_data.nla_tracks.new(); tr.strips.new("s", 1, act); ob.animation_data.action = None; S.frame_set(9)
    show("NLA typed 50", lambda: (setattr(ob, "location", (50, 9, 9)), up()), loc)

def alias():
    skip = {"FLUID", "OCEAN", "NODES", "SOFT_BODY", "CLOTH", "COLLISION", "DYNAMIC_PAINT", "EXPLODE", "PARTICLE_INSTANCE", "PARTICLE_SYSTEM", "SURFACE", "MESH_CACHE", "MESH_SEQUENCE_CACHE"}
    things = []
    me = D.meshes.new("am"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)]); ob = D.objects.new("A", me); C.scene.collection.objects.link(ob)
    for t in bpy.types.Modifier.bl_rna.properties["type"].enum_items.keys():
        if t in skip or "GREASE" in t or "LINEART" in t: continue
        try: things.append(("mod " + t, ob.modifiers.new(t, t)))
        except Exception: pass
    for t in bpy.types.Constraint.bl_rna.properties["type"].enum_items.keys():
        try: things.append(("con " + t, ob.constraints.new(t)))
        except Exception: pass
    cam = D.cameras.new("c"); things += [("camera", cam), ("camera.dof", cam.dof), ("object", ob), ("world", D.worlds.new("w")), ("material", D.materials.new("m")), ("scene", C.scene), ("render", C.scene.render)]
    for t in ("POINT", "SUN", "SPOT", "AREA"): things.append(("light " + t, D.lights.new(t, t)))
    for t in ("CURVE", "FONT", "SURFACE"): things.append(("curve " + t, D.curves.new(t, t)))
    things += [("speaker", D.speakers.new("s")), ("metaball", D.metaballs.new("b")), ("lattice", D.lattices.new("l"))]
    for name, x in things:
        ps = [p for p in x.bl_rna.properties if p.type in ("FLOAT", "INT", "BOOLEAN", "ENUM") and not p.is_readonly and p.identifier not in ("type", "frame_current", "frame_set", "frame_float", "is_active")]
        def read():
            out = {}
            for p in ps:
                try: v = getattr(x, p.identifier); out[p.identifier] = [*map(tuple, v)] if p.identifier.startswith("matrix") else tuple(v) if getattr(p, "is_array", False) else v
                except Exception: pass
            return out
        found = []
        for p in ps:
            if p.type not in ("FLOAT", "INT") or p.identifier.startswith("matrix"): continue
            try:
                was = read(); v = was[p.identifier]; lo, hi = p.hard_min, p.hard_max
                new = lambda q: q + 0.25 * (1 if p.type == "FLOAT" else 4) if q + 1 <= hi else q - 0.25 * (1 if p.type == "FLOAT" else 4)
                setattr(x, p.identifier, tuple(map(new, v)) if isinstance(v, tuple) else new(v)); now = read()
                d = [k for k in now if now[k] != was.get(k) and k != p.identifier]
                if d: found.append(p.identifier + ("" if p.is_animatable else "(not animatable)") + "->" + ",".join(d))
                setattr(x, p.identifier, v)
            except Exception: pass
        if found: say(name, "; ".join(found)[:420])

def price(N):
    S = C.scene; me = D.meshes.new("p"); obs = []
    act = D.actions.new("one"); base = D.objects.new("b", me); S.collection.objects.link(base)
    for f in (1, 21): base.location = (f, f, f); base.keyframe_insert("location", frame=f)
    for i in range(N):
        o = base.copy(); o.name = "o%d" % i; o.animation_data.action = base.animation_data.action.copy(); S.collection.objects.link(o); obs.append(o)
        if V != "4.2" and o.animation_data.action_slot is None: o.animation_data.action_slot = o.animation_data.action.slots[0]
    C.view_layer.update(); S.frame_set(3)
    from hindsight.bl.adapters.drivers import _fcurves
    H = bpy.app.handlers.frame_change_post; k = [0]; seen = {}
    def med(f, n=9): return statistics.median(ms(f) for _ in range(n))
    fr = lambda: statistics.median(ms(lambda: S.frame_set(f)) for f in range(4, 19))
    def count(_s, _d): k[0] += 1
    def names(_s, dg): seen.clear(); seen.update(dict.fromkeys([u.id.original.session_uid for u in dg.updates], ()))
    r = {"frame bare": fr()}; H.append(count); r["frame count"] = fr(); H.clear(); H.append(names); r["frame names"] = fr(); H.clear(); r["frame bare again"] = fr()
    r["loop animation_data"] = med(lambda: [o for o in obs if o.animation_data is not None])
    curves = {}
    def getc():
        for o in obs: curves[o.session_uid] = (o, [(f, f.data_path, f.array_index) for f in _fcurves(o.animation_data.action, getattr(o.animation_data, "action_slot", None))])
    r["list curves"] = med(getc, 3)
    r["read by path"] = med(lambda: [o.path_resolve(p)[i] for o, cs in curves.values() for _f, p, i in cs])
    r["read whole vector once"] = med(lambda: [o.location[:] for o, _ in curves.values()])
    r["evaluate"] = med(lambda: [f.evaluate(9) for _o, cs in curves.values() for f, _p, _i in cs])
    say(" ".join("%s %.2f;" % x for x in r.items()))

def acts():
    say("TREE", hindsight.__file__.replace(chr(92), "/").split("/hindsight/")[0][-12:])
    from hindsight.bl import datarec
    s = importlib.util.spec_from_file_location("kbh", os.environ["HS_W"] + "/tests/test_bl_keyed_by_hand.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
    def camera(): bpy.ops.object.camera_add(); return (lambda: D.objects["Camera"].data), "lens", (20.0, 80.0), 35.0
    def width():
        get = m.cube(); get().modifiers.new("B", "BEVEL"); return get, 'modifiers["B"].width', (0.1, 0.9), 0.4
    m.KINDS.update({"camera": camera, "modifier value": width})
    for kind in ("camera", "modifier value", "location"):
        idb, path, hand = m.ready(kind); m.timer(); m.frame(14); was = len(m.steps())
        e = D.objects.new("E", None); C.scene.collection.objects.link(e); datarec.finish_operation("Add"); m.timer(); mid = m.steps()
        m.frame(5); datarec.finish_operation("Select"); m.timer()
        say(kind, "add at another frame:", [x[3][:200] for x in mid[was:]], "| nothing done, an operator ends:", [x[3][:260] for x in m.steps()[len(mid):]])
if what == "price": sys.path[:0] = [os.environ["HS_W"], os.environ["HS_ENG"]]
try: {"facts": facts, "alias": alias, "acts": acts}[what]() if what != "price" else price(int(a[0]))
except Exception as e: say("RED", str(e)[:200], traceback.extract_tb(e.__traceback__)[-1].lineno)
sys.stdout.flush(); os._exit(0)
