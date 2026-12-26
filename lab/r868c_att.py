"""r868c_att.py own|gn|link|mk DIR|op DIR ; env HS_T = the tree, HS_W = the tree the test helpers come from"""
import os, sys, json, shutil, tempfile, traceback
T, W, MODE = os.environ["HS_T"], os.environ["HS_W"], sys.argv[1]
sys.path[:0] = [T]
import bpy, hindsight
from hindsight.bl import datarec, persistence, prefs, runtime
sys.path[:] = [p for p in sys.path if p != T]; sys.path[:0] = [W]
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded, steps
D, C = bpy.data, bpy.context
place = lambda: tuple(int(runtime.scrub_info(bpy.context)[k]) for k in ("pos", "len"))
DIR = os.path.abspath(sys.argv[2]) if MODE in ("mk", "op") else tempfile.mkdtemp(prefix="reopen-868c_")
F = os.path.join(DIR, "a.blend")
kept = lambda a, b: all(b.get(h, [])[:len(v)] == v for h, v in a.items())
num = lambda s: sum(map(len, s.values()))


def st():
    r = {}
    for c in ("materials", "node_groups", "images", "actions", "worlds", "lights", "palettes"):
        for d in getattr(D, c):
            if d.library is None:
                r[c, d.name] = (d.use_fake_user, tuple(round(x, 3) for x in getattr(d, "diffuse_color", ())), d.get("mine"))
    for o in D.objects:
        r["objects", o.name] = (tuple(round(x, 3) for x in o.location), tuple(s.material.name if s.material else None for s in o.material_slots),
                                tuple((m.name, getattr(m, "node_group", None) and m.node_group.name) for m in o.modifiers), bool(o.animation_data and o.animation_data.action))
    for m in D.materials:
        if m.node_tree: r["nodes", m.name] = tuple(sorted((n.name, getattr(getattr(n, "image", None), "name", None)) for n in m.node_tree.nodes))
    r["world"] = C.scene.world and C.scene.world.name
    return r


def start(seed=0, fake=False):
    H.fresh(); seeded(seed); prefs.FORCE["record_scope"] = "EVERYTHING"
    o = D.objects.new("O", D.meshes.new("M")); C.scene.collection.objects.link(o)
    o.data.materials.append(D.materials.new("Used"))
    un = D.materials.new("Un"); un["mine"] = 1; un.use_fake_user = fake
    for k, f in KINDS.items():
        d = f(); d["mine"] = 1; d.use_fake_user = False
    g = D.node_groups.new("NG", "GeometryNodeTree"); o.modifiers.new("GN", "NODES").node_group = g
    m = D.materials.new("Tex"); m.use_nodes = True; m.node_tree.nodes.new("ShaderNodeTexImage").image = D.images.new("Pic", 4, 4)
    o.data.materials.append(m)
    o.animation_data_create().action = D.actions.new("Act")
    C.scene.world = D.worlds.new("W")
    C.scene.collection.objects.link(D.objects.new("Lamp", D.lights.new("Lamp", "POINT")))
    L.track_all(); datarec.finish_operation("start"); C.scene.hindsight.use_global = True
    act(move); act(move)


KINDS = {"action": lambda: D.actions.new("UnA"), "image": lambda: D.images.new("UnI", 4, 4), "brush": lambda: D.brushes.new("UnB"),
         "pencil": lambda: getattr(D, "annotations", D.grease_pencils).new("UnP"), "palette": lambda: D.palettes.new("UnQ"),
         "group": lambda: D.node_groups.new("UnG", "ShaderNodeTree"), "chain": lambda: chain()}


def chain():
    D.materials.new("Holder").animation_data_create().action = a = D.actions.new("UnC")
    return a


def tex(m): m.node_tree.nodes.remove(next(n for n in m.node_tree.nodes if n.type == "TEX_IMAGE"))
O, U = lambda: D.objects["O"], lambda: D.materials["Un"]
ACTS = {"rename": lambda: setattr(U(), "name", "Re"), "colour": lambda: setattr(U(), "diffuse_color", (1, 0, 0, 1)), "prop": lambda: U().__setitem__("mine", 2),
        "fake off": lambda: setattr(U(), "use_fake_user", not U().use_fake_user), "delete": lambda: D.materials.remove(U()),
        "new": lambda: D.materials.new("New"), "new group": lambda: D.node_groups.new("New", "GeometryNodeTree"), "group gone": lambda: D.node_groups.remove(D.node_groups["UnG"]),
        "image renamed": lambda: setattr(D.images["UnI"], "name", "ReI"), "action gone": lambda: D.actions.remove(D.actions["UnA"]), "holder gone": lambda: D.materials.remove(D.materials["Holder"]),
        "slot": lambda: O().data.materials.__setitem__(0, None), "object": lambda: D.objects.remove(O()), "object, mesh": lambda: D.meshes.remove(D.meshes["M"]),
        "modifier": lambda: O().modifiers.clear(), "keys": lambda: O().animation_data_clear(), "node": lambda: tex(D.materials["Tex"]),
        "world": lambda: setattr(C.scene, "world", None), "lamp": lambda: D.objects.remove(D.objects["Lamp"]), "used": lambda: setattr(D.materials["Used"], "diffuse_color", (0, 1, 0, 1)),
        "gets a user": lambda: O().data.materials.__setitem__(0, U())}


def opened(was, what):
    """saves nothing: opens F, says what is not as it was"""
    bpy.ops.wm.open_mainfile(filepath=F); look()
    now = steps(), place()
    return [] if now == was else [f"{what}: steps {num(was[0])}->{num(now[0])} place {was[1]}->{now[1]} kept {kept(was[0], now[0])}"]


def own(name, f, fake, direct, later):
    start(fake=fake); s0 = st()
    if direct:                      # Ctrl+S at once, no timer between
        f()
    else:
        act(f)
    s1 = st()
    if later: act(lambda: setattr(C.scene.render, "fps", 31))
    bpy.ops.wm.save_as_mainfile(filepath=F); look(); was = steps(), place(); n = place()[1] - bool(later)
    r = opened(was, "open"); diff = [k for k in {**s0, **s1} if s0.get(k) != s1.get(k)]
    if not diff: r.append("no difference seen")
    for k, s in ((n - 1, s0), (n, s1), (n - 1, s0)):
        goto("global", k); look(); t = st()
        r += [f"at {k - n}: {d} {t.get(d)} not {s.get(d)}" for d in diff if t.get(d) != s.get(d)][:2]
    if place()[1] != was[1][1]: r.append(f"cut {was[1]}->{place()}")
    bpy.ops.wm.save_mainfile(); was = steps(), place(); r += opened(was, "2nd open, back")
    goto("global", n); t = st(); r += [f"end after 2nd: {d} {t.get(d)} not {s1.get(d)}" for d in diff if t.get(d) != s1.get(d)][:2]
    return r


def gn(seed, k):
    H.fresh(); seeded(seed); prefs.FORCE["record_scope"] = "EVERYTHING"; C.scene.hindsight.use_global = True
    D.objects.new("E", None); C.scene.collection.objects.link(D.objects["E"]); L.track_all(); datarec.finish_operation("start")
    act(lambda: setattr(D.objects["E"], "location", (1, 0, 0)))
    act(lambda: bpy.ops.mesh.primitive_cube_add())
    c = C.object.name
    def mod():
        g = D.node_groups.new("Geometry Nodes", "GeometryNodeTree"); D.objects[c].modifiers.new("GeometryNodes", "NODES").node_group = g
    act(mod); act(lambda: setattr(D.objects[c], "location", (2, 0, 0))); end = place()[1]; s1 = st(); e = steps()
    goto("global", k); bpy.ops.wm.save_as_mainfile(filepath=F); r = opened((e, (min(k, end), end)), "open")
    for x in (0, end, k, end):
        goto("global", x)
    if st() != s1: r.append(f"end {[(q, st().get(q), s1.get(q)) for q in {**s1, **st()} if st().get(q) != s1.get(q)][:2]}")
    if place()[1] != end: r.append(f"cut {place()} of {end}")
    return r


def link(kind, linked, back):
    LIB = os.path.join(DIR, "lib.blend")
    H.fresh(); lo = D.objects.new("LO", D.meshes.new("LM")); C.scene.collection.objects.link(lo); lo.data.materials.append(D.materials.new("LMat"))
    D.materials.new("LUn").use_fake_user = True; g = D.node_groups.new("LG", "GeometryNodeTree"); g.use_fake_user = True
    bpy.ops.wm.save_as_mainfile(filepath=LIB); start()
    def f():
        with D.libraries.load(LIB, link=linked) as (a, b):
            if kind == "material": b.materials = ["LUn"]
            elif kind == "group": b.node_groups = ["LG"]
            else: b.objects = ["LO"]
        if kind == "object": C.scene.collection.objects.link(b.objects[0])
        if kind == "group and user": pass
        for x in (*b.materials, *b.node_groups): x.use_fake_user = False if not linked else x.use_fake_user
    act(f); act(move); n = place()[1]; goto("global", n - back); was = steps(), place()
    bpy.ops.wm.save_as_mainfile(filepath=F); r = opened(was, "open")
    goto("global", 1); goto("global", n)
    if place() != (n, n): r.append(f"cut {place()} of {n}")
    bpy.ops.wm.save_mainfile(); was = steps(), place(); return r + opened(was, "2nd open")


def cases():
    if MODE == "own":
        for name, f in ACTS.items():
            for fake in (False, True):
                for direct in (True, False):
                    for later in (False, True):
                        yield (name, "fake" if fake else "", "direct" if direct else "", "later" if later else ""), lambda: own(name, f, fake, direct, later)
    if MODE == "gn":
        for seed in range(4):
            for k in range(5): yield (seed, k), lambda: gn(seed, k)
    if MODE == "link":
        for kind in ("material", "group", "object"):
            for linked in (False, True):
                for back in (0, 1, 2): yield (kind, "link" if linked else "append", back), lambda: link(kind, linked, back)


def mk():
    os.makedirs(DIR, exist_ok=True); out = {}
    for name in ("move", "slot", "delete", "colour", "object", "modifier", "node"):
        for back in (0, 1, 3):
            p = os.path.join(DIR, f"{name}_{back}.blend")
            start(); act(ACTS.get(name, move)); act(move if name != "object" else lambda: setattr(C.scene.render, "fps", 31)); n = place()[1]; goto("global", n - back)
            bpy.ops.wm.save_as_mainfile(filepath=p); out[os.path.basename(p)] = [steps(), place()]
    json.dump(out, open(os.path.join(DIR, "made.json"), "w"))
    print("RESULT made", bpy.app.version_string, hindsight.__file__, len(out), flush=True)


def op():
    global F
    made, tot = json.load(open(os.path.join(DIR, "made.json"))), {}
    for p, (s0, pl0) in made.items():
        F = os.path.join(DIR, "copy.blend"); shutil.copy(os.path.join(DIR, p), F)
        try:
            H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"; bpy.ops.wm.open_mainfile(filepath=F); look(); s, pl = steps(), place()
            first = place()[1] - pl0[1]; ok = kept(s0, s); same = pl[0] == pl0[0]
            bpy.ops.wm.save_mainfile(); r = opened((steps(), place()), "2nd")
            goto("global", 0); goto("global", pl[1]); cut = place()[1] < pl[1]
        except Exception as e:
            first, ok, same, r, cut = "ERR " + repr(e)[:90], 0, 0, [], 0
        key = f"first +{first} kept {ok} place {'same' if same else 'moved'} second {'0' if not r else r[0][:90]} cut later {cut}"; tot.setdefault(key, []).append(p[:-6])
    print("RESULT opened", bpy.app.version_string, hindsight.__file__, len(made), flush=True)
    for k, v in tot.items(): print("RESULT", len(v), k, v[:9], flush=True)


if MODE == "see":
    out = {}
    for name, f in ACTS.items():
        for fake in (False, True):
            start(fake=fake); s0 = st(); act(f); s1 = st(); n = place()[1]; diff = [k for k in {**s0, **s1} if s0.get(k) != s1.get(k)]
            goto("global", n - 1); a = [d for d in diff if st().get(d) != s0.get(d)]; goto("global", n); b = [d for d in diff if st().get(d) != s1.get(d)]
            out.setdefault((n - 2, "back wrong" if a and n > 2 else "", "end wrong" if b else ""), []).append(name + ("+fake" if fake else ""))
    print("RESULT see", bpy.app.version_string, hindsight.__file__)
    for k, v in out.items(): print("RESULT steps made", k, " ".join(v), flush=True)
    os._exit(0)
if MODE in ("mk", "op"):
    globals()[MODE](); os._exit(0)
n, bad = 0, []
for key, f in cases():
    n += 1
    try: r = f()
    except Exception as e: r = ["ERR " + repr(e)[:140] + " line " + str(traceback.extract_tb(e.__traceback__)[-1].lineno)]
    if r: bad.append((key, r))
print("RESULT", MODE, bpy.app.version_string, hindsight.__file__, "bad", len(bad), "of", n, flush=True)
for b in bad: print("RESULT", str(b)[:330], flush=True)
os._exit(0)
