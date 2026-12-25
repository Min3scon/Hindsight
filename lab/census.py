"""Every editable setting: a person changes it -> is there a step, and do the places before and after show it?
census.py drive BATCH[:k/n] [minutes]   runs `one` again until the batch is done (a crash of bpy costs one setting)
census.py one BATCH[:k/n] [seconds]     goes on where the file of this batch stops
Lines: status, type, path, what a person calls it, detail. Status: recorded | late (only once the next operation
ends) | half (a step, but the value isn't played) | LOST | said | refused | crash."""
import ast, os, re, subprocess, sys, time
OUT = os.environ["HS_OUT"]
mode, batch = sys.argv[1:3]
limit = float(sys.argv[3]) if len(sys.argv) > 3 else 45
part = batch.partition(":")[2]
K, N = map(int, part.split("/")) if part else (0, 1)
if mode == "drive":
    end = time.time() + limit * 60
    while time.time() < end:
        p = subprocess.run([sys.executable, __file__, "one", batch, "240"], capture_output=True, text=True, errors="replace")
        r = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
        print("\n".join(r[-2:]) or "RESULT died " + str(p.returncode) + " " + " | ".join((p.stdout + p.stderr).splitlines()[-3:])[:300], flush=True)
        if any("DONE" in l for l in r) or not any("tried" in l for l in r) and "SETUP" in p.stdout:
            break
    sys.exit()
import bpy
import qt as T
from tests import t1_gate_lib as L
from hindsight.bl import runtime, warnings as W
C, D = bpy.context, bpy.data
V5 = bpy.app.version >= (5, 0)
ROOT, WALK = {}, []
FILE = f"{OUT}/{bpy.app.version[0]}{bpy.app.version[1]}_{re.sub('[:/]', '_', batch)}.tsv"

def R(k):
    coll, su, name = ROOT[k]
    c = getattr(D, coll)
    return next((x for x in c if x.session_uid == su), None) or next((x for x in c if x.name.startswith(name)), None) or c[name]      # (a jump can make it again, renamed)
def root(coll, x, label=None, tail="", skip=(), depth=2):
    k = f"{coll}/{x.name}"
    ROOT[k] = (coll, x.session_uid, x.name)
    WALK.append((label or x.bl_rna.identifier, f"R({k!r}){tail}", frozenset(skip), depth))
def ev(e): return eval(e)
def link(name, data=None):
    o = D.objects.new(name, data); C.scene.collection.objects.link(o); return o
def each(make, names):
    for i, n in enumerate(names):
        if i % N != K: continue
        try: make(n)
        except Exception as x: print("SKIP", n, repr(x)[:90])
def enum(cls, prop): return [i.identifier for i in cls.bl_rna.properties[prop].enum_items]
def seq(sc):
    se = sc.sequence_editor_create(); return "strips" if hasattr(se, "strips") else "sequences"
def nodes(coll, idb, kind, tail=".node_tree"):
    tree = ev(f"D.{coll}[{idb.name!r}]{tail}")
    root(coll, idb, kind + " tree", tail, ("nodes", "animation_data"), 2)
    def mk(n):
        nd = tree.nodes.new(n)
        if hasattr(nd, "node_tree") and nd.node_tree is None: nd.node_tree = grp(tree.bl_idname)
        root(coll, idb, f"{kind} node {n}", f"{tail}.nodes[{nd.name!r}]", ("parent", "active_item"))
    each(mk, [n for n in dir(bpy.types) if isinstance(getattr(bpy.types, n), type) and issubclass(getattr(bpy.types, n), bpy.types.Node)
              and re.match("ShaderNode|GeometryNode|FunctionNode|CompositorNode|TextureNode|NodeGroupInput|NodeGroupOutput|NodeReroute|NodeFrame", n)])
    tree.links.new(tree.nodes[0].outputs[0], tree.nodes[-1].inputs[0]) if tree.nodes[0].outputs and tree.nodes[-1].inputs else None
def grp(kind):
    g = D.node_groups.new("Inner", kind); g.interface.new_socket("In", in_out="INPUT", socket_type="NodeSocketFloat"); return g
OBJ_SKIP = ("modifiers", "constraints", "vertex_groups", "data", "pose", "particle_systems", "material_slots", "animation_data", "users_collection")

def b_object(B):
    root("objects", B, skip=("modifiers", "constraints", "data", "pose", "particle_systems", "animation_data"))
    e = link("E"); e.empty_display_type = "IMAGE"; e.data = D.images.new("Ei", 8, 8); root("objects", e, "Object (empty)", skip=OBJ_SKIP)
    e2 = link("E2"); e2.instance_type = "COLLECTION"; e2.instance_collection = D.collections.new("Ic"); root("objects", e2, "Object (instance)", skip=OBJ_SKIP)
    B["prop"] = 1.0; root("objects", B, "Object custom property", tail="", skip=("*",))
def b_data(B):
    me = B.data; me.uv_layers.new(name="UV"); me.color_attributes.new("Col", "FLOAT_COLOR", "POINT"); me.attributes.new("At", "FLOAT", "POINT").data[0].value = 1
    B.shape_key_add(name="Basis"); B.shape_key_add(name="K1"); B.vertex_groups.new(name="Vg").add([0, 1], 0.5, "ADD")
    root("meshes", me); root("shape_keys", me.shape_keys)
    def add(n, coll, d):
        link(n, d); root(coll, d)
    for t in ("POINT", "SUN", "SPOT", "AREA"): add("L" + t, "lights", D.lights.new("L" + t, t))
    for t in ("CURVE", "SURFACE", "FONT"):
        cu = D.curves.new("C" + t, t); add("C" + t, "curves", cu)
        if t == "FONT": cu.body = "abc"
        else: cu.splines.new("NURBS").points.add(4)
        if t == "CURVE": cu.splines.new("BEZIER").bezier_points.add(2)
    mb = D.metaballs.new("Mb"); mb.elements.new(); add("Mb", "metaballs", mb)
    add("Lt", "lattices", D.lattices.new("Lt")); add("Cam", "cameras", D.cameras.new("Cam")); add("Sp", "speakers", D.speakers.new("Sp"))
    D.cameras["Cam"].background_images.new(); D.cameras["Cam"].background_images[0].image = D.images.new("Bi", 8, 8)
    for t in ("SPHERE", "PLANE", "VOLUME"): add("P" + t, "lightprobes", D.lightprobes.new("P" + t, t))
    add("Vo", "volumes", D.volumes.new("Vo")); add("Hc", "hair_curves", D.hair_curves.new("Hc")); add("Pc", "pointclouds", D.pointclouds.new("Pc"))
    gp = D.grease_pencils.new("Gp"); la = gp.layers.new("Lay"); la.frames.new(1); add("Gp", "grease_pencils", gp)
def b_mods(B):
    B.vertex_groups.new(name="Vg"); gc = D.grease_pencils.new("Gp"); gc.layers.new("Lay"); g = link("Gp", gc)
    link("Tgt", D.meshes.new("Tm")); cu = link("Cu", D.curves.new("Cu", "CURVE"))
    ng = grp("GeometryNodeTree")
    def mk(t):
        for o in (B, g, cu):
            try: m = o.modifiers.new(t, t)
            except Exception: continue
            if m is None: continue
            if t == "NODES": m.node_group = ng
            if t in ("HOOK", "WARP"): m.falloff_type = "CURVE"
            if t == "BEVEL": m.profile_type = "CUSTOM"
            root("objects", o, f"Modifier {t}", f".modifiers[{len(o.modifiers) - 1}]", ("particle_system", "settings", "collision_settings", "domain_settings", "flow_settings", "effector_settings", "point_cache")); break
    skip = {"MULTIRES", "FLUID", "CLOTH", "SOFT_BODY", "PARTICLE_SYSTEM", "PARTICLE_INSTANCE", "COLLISION", "DYNAMIC_PAINT", "SURFACE", "EXPLODE", "OCEAN"}
    each(mk, [t for t in enum(bpy.types.Modifier, "type") if t not in skip])
def b_cons(B):
    link("Tgt"); ar = D.armatures.new("Ar"); ao = link("Ar", ar); C.view_layer.objects.active = ao; bpy.ops.object.mode_set(mode="EDIT")
    for i in range(3):
        b = ar.edit_bones.new(f"B{i}"); b.head = (0, 0, i); b.tail = (0, 0, i + 1); b.parent = ar.edit_bones[i - 1] if i else None
    bpy.ops.object.mode_set(mode="OBJECT"); ar.collections.new("Bc").assign(ar.bones[0])
    if K == 0:
        root("armatures", ar); root("objects", ao, "Pose", ".pose", ("animation_visualization",)); root("objects", ao, "Pose bone", ".pose.bones[1]", ("constraints", "bone"))
    def mk(t):
        o = ao if t in ("IK", "SPLINE_IK") else B
        c = (ao.pose.bones[2] if o is ao else B).constraints; k = c.new(t)
        if hasattr(k, "target"): k.target = D.objects["Tgt"]
        if t == "ARMATURE": k.targets.new().target = ao
        root("objects", o, f"Constraint {t}", (".pose.bones[2]" if o is ao else "") + f".constraints[{len(c) - 1}]")
    each(mk, enum(bpy.types.Constraint, "type"))
def b_shader(B):
    m = D.materials.new("M"); m.use_nodes = True; B.data.materials.append(m)
    if K == 0: root("materials", m, skip=("node_tree", "animation_data"))
    nodes("materials", m, "Material")
def b_light(B):
    l = D.lights.new("Li", "POINT"); link("Li", l); l.use_nodes = True; nodes("lights", l, "Light")
def b_world(B):
    w = D.worlds.new("W"); C.scene.world = w; w.use_nodes = True
    if K == 0: root("worlds", w, skip=("node_tree", "animation_data"))
    nodes("worlds", w, "World")
def b_geo(B):
    g = D.node_groups.new("G", "GeometryNodeTree"); B.modifiers.new("GN", "NODES").node_group = g
    for io in ("INPUT", "OUTPUT"): g.interface.new_socket("Geo", in_out=io, socket_type="NodeSocketGeometry")
    g.interface.new_socket("F", in_out="INPUT", socket_type="NodeSocketFloat"); nodes("node_groups", g, "Geometry", "")
def b_comp(B):
    if V5:
        g = D.node_groups.new("Cg", "CompositorNodeTree"); C.scene.compositing_node_group = g; nodes("node_groups", g, "Compositor", "")
    else: C.scene.use_nodes = True; nodes("scenes", C.scene, "Compositor")
def b_scene(B):
    sc = C.scene; sc.timeline_markers.new("Mk", frame=3); sc.view_settings.use_curve_mapping = True; sc.world = sc.world or D.worlds.new("W")
    sc.render.use_freestyle = True; ls = C.view_layer.freestyle_settings.linesets; ls.new("Ls") if not len(ls) else None
    C.view_layer.aovs.add(); C.view_layer.lightgroups.add(); sc.render.use_multiview = True
    root("scenes", sc, skip=("tool_settings", "sequence_editor", "node_tree", "objects", "collection", "rigidbody_world", "animation_data", "view_layers"))
    root("scenes", sc, "View layer", ".view_layers[0]", ("objects", "active_layer_collection", "layer_collection")); root("scenes", sc, "Tool settings", ".tool_settings", depth=1)
    c = D.collections.new("Co"); sc.collection.children.link(c); c.objects.link(B); root("collections", c, skip=("objects", "all_objects", "children"))
    root("scenes", sc, "Layer collection", ".view_layers[0].layer_collection.children[0]", ("collection",))
def b_physics(B):
    B.modifiers.new("Ps", "PARTICLE_SYSTEM"); root("objects", B, "Particle system", ".particle_systems[0]", ("settings", "particles", "child_particles"))
    for t in ("NEWTON", "HAIR", "BOIDS"):
        o = link("Pt" + t, B.data.copy()); o.modifiers.new("P", "PARTICLE_SYSTEM"); s = o.particle_systems[0].settings; s.name = "Set" + t
        s.type, s.physics_type = ("HAIR", "NEWTON") if t == "HAIR" else ("EMITTER", t); root("particles", s, f"Particle settings {t}", skip=("animation_data",))
    for t, tail in (("CLOTH", ""), ("SOFT_BODY", ""), ("COLLISION", ""), ("FLUID", "DOMAIN"), ("FLUID", "FLOW"), ("FLUID", "EFFECTOR"), ("DYNAMIC_PAINT", ""), ("OCEAN", ""), ("EXPLODE", "")):
        o = link(t + tail, B.data.copy()); m = o.modifiers.new("Ph", t)
        if tail: m.fluid_type = tail
        root("objects", o, f"Physics {t} {tail}".strip(), ".modifiers[0]", ("fluid_group", "canvas_settings"))
        if t == "COLLISION": root("objects", o, "Collision settings", ".collision")
    bpy.ops.object.effector_add(type="WIND"); f = C.object; root("objects", f, "Force field", ".field")
    C.view_layer.objects.active = B
    if C.scene.rigidbody_world is None: bpy.ops.rigidbody.world_add()
    rc = D.collections.new("RB"); C.scene.rigidbody_world.collection = rc; rc.objects.link(B); root("objects", B, "Rigid body", ".rigid_body"); root("scenes", C.scene, "Rigid body world", ".rigidbody_world", ("collection", "constraints"))
def b_loose(B):
    im = D.images.new("Im", 8, 8); im.use_fake_user = True; root("images", im)
    for t in enum(bpy.types.Texture, "type"):
        x = D.textures.new("Tx" + t, t); x.use_fake_user = True; x.use_color_ramp = True; root("textures", x, skip=("node_tree", "animation_data"))
    b = D.brushes.new("Bx"); b.use_fake_user = True; root("brushes", b, depth=1)
    l = D.linestyles.new("Ln"); l.use_fake_user = True; [getattr(l, a).new("A", "ALONG_STROKE") for a in ("color_modifiers", "alpha_modifiers", "thickness_modifiers")]; root("linestyles", l, skip=("node_tree", "animation_data"))
    k = D.masks.new("Ma"); k.use_fake_user = True; k.layers.new(name="La").splines.new().points.add(2); root("masks", k)
    p = D.palettes.new("Pa"); p.use_fake_user = True; p.colors.new(); root("palettes", p); t = D.texts.new("Te"); t.write("a"); root("texts", t)
def b_anim(B):
    for f, v in ((1, 0.0), (20, 3.0)): B.location.x = v; B.keyframe_insert("location", index=0, frame=f)
    ac = B.animation_data.action; root("actions", ac, skip=("fcurves", "groups"))
    fc = ".layers[0].strips[0].channelbags[0].fcurves[0]" if hasattr(ac, "layers") else ".fcurves[0]"; ev(f"D.actions[{ac.name!r}]{fc}").modifiers.new("NOISE")
    root("actions", ac, "F-curve", fc, ("driver",)); root("objects", B, "Driver", ".animation_data.drivers[0]", depth=2)
    d = B.driver_add("location", 1).driver; d.expression = "var+1"; v = d.variables.new(); v.targets[0].id = B
    o = link("Nla"); o.location.x = 1; o.keyframe_insert("location", index=0, frame=1); a2 = o.animation_data.action; o.animation_data.action = None
    o.animation_data.nla_tracks.new().strips.new("St", 1, a2); root("objects", o, "Animation data", ".animation_data", ("drivers",)); root("objects", o, "NLA strip", ".animation_data.nla_tracks[0].strips[0]", ("fcurves",))
def b_strips(B):
    a = seq(C.scene); s = getattr(C.scene.sequence_editor, a)
    for i, t in enumerate(("COLOR", "TEXT", "ADJUSTMENT")):
        x = s.new_effect(name=t, type=t, channel=i + 1, frame_start=1, **({"length": 20} if V5 else {"frame_end": 20})); x.modifiers.new("Cv", "CURVES") if not i else None
        root("scenes", C.scene, f"Video strip {t}", f".sequence_editor.{a}[{t!r}]")

BASE = {}
def props(st):
    for c, k in ((bpy.types.Node, "Node"), (bpy.types.Modifier, "Modifier"), (bpy.types.Constraint, "Constraint"), (bpy.types.NodeSocket, "NodeSocket")):
        if isinstance(st, c): BASE.setdefault(k, {p.identifier for p in c.bl_rna.properties}); return k, BASE[k]
    return "", ()
SEEN = set()
def walk(label, expr, skip, depth, out, path=""):
    if skip == {"*"}: out.append((label, expr, '["prop"]', "Custom property")); return
    try: st = ev(expr)
    except Exception as x: print("SKIP", expr, repr(x)[:80]); return
    if st is None: return
    bk, base = props(st); kind = label.split(" node ")[0] if " node " in label else ""
    for p in st.bl_rna.properties:
        i = p.identifier
        if i == "name" and bk == "Node" or i in skip or i in ("rna_type", "original", "depsgraph", "internal_links", "from_node", "to_node", "from_socket", "to_socket") or p.is_hidden or i.startswith(("bl_", "hindsight")): continue
        key = (kind, bk, st.bl_rna.identifier if bk == "NodeSocket" else "", i) if i in base else (label, re.sub(r"\[.*?\]", "[]", path), st.bl_rna.identifier, i)
        try: v = getattr(st, i)
        except Exception: continue
        if p.type == "COLLECTION":
            if depth and len(v) and not isinstance(v[0], bpy.types.ID):
                kinds = set()
                for j, x in enumerate(v[:12]):
                    if x is not None and x.bl_rna.identifier not in kinds:
                        kinds.add(x.bl_rna.identifier); walk(label, f"{expr}.{i}[{j}]", frozenset(), depth - 1, out, f"{path}{i}[{j}].")
            continue
        if p.type == "POINTER" and v is not None and not isinstance(v, bpy.types.ID):
            if depth and i not in base: walk(label, f"{expr}.{i}", frozenset(), depth - 1, out, f"{path}{i}.")
            continue
        if p.is_readonly or key in SEEN: continue
        SEEN.add(key); out.append((label, expr, i, p.name))

def val(st, i):
    if i.startswith("["): return st["prop"]
    if i == "name" and isinstance(st, bpy.types.Node): return tuple(sorted(n.name for n in st.id_data.nodes))
    v = getattr(st, i)
    if isinstance(v, bpy.types.bpy_struct): return v.name if isinstance(v, bpy.types.ID) else repr(v)
    if isinstance(v, float): return round(v, 4)
    if isinstance(v, (bool, int, str, type(None))): return v
    if isinstance(v, set): return tuple(sorted(v))
    return repr([[round(y, 4) for y in x] if hasattr(x, "__len__") else round(x, 4) for x in v])
def raw(st, i):
    if i.startswith("["): return st["prop"]
    v = getattr(st, i)
    return v if isinstance(v, (bool, int, float, str, set, type(None), bpy.types.ID)) else v.copy() if hasattr(v, "copy") else [tuple(x) if hasattr(x, "__len__") else x for x in v]
def others(st, i):
    if i.startswith("["): yield 2.0; return
    p, v = st.bl_rna.properties[i], raw(st, i)
    if p.type == "POINTER":
        t = p.fixed_type.identifier
        for c in ("objects", "materials", "images", "collections", "textures", "node_groups", "meshes", "curves", "actions", "worlds", "texts", "fonts", "cameras", "scenes", "particles"):
            for x in list(getattr(D, c))[:6]:
                if x != v and (x.bl_rna.identifier == t or x.bl_rna.base and x.bl_rna.base.identifier == t): yield x
        yield None; return
    if p.type == "STRING": yield (v or "") + "x"; yield "Vg"; yield "Tgt"; return
    if p.type == "ENUM":
        if p.is_enum_flag:
            for e in p.enum_items: yield v ^ {e.identifier}
            return
        ids = [e.identifier for e in p.enum_items]
        try: setattr(st, i, "?no?")
        except Exception as x:
            m = re.search(r"not found in (\(.*\))", str(x), re.S)
            if m: ids = list(ast.literal_eval(m[1])) or ids
        yield from [e for e in ids if e != v][:12]; return
    arr = getattr(p, "is_array", False)
    step = [lambda x: not x] if p.type == "BOOLEAN" else [lambda x: x + 1, lambda x: x - 1] if p.type == "INT" else [lambda x: x + 0.25, lambda x: x - 0.25, lambda x: x * 0.5]
    for f in step:
        if not arr: yield f(v); continue
        w = [list(x) if hasattr(x, "__len__") else x for x in v]
        if hasattr(w[0], "__len__"): w[0][0] = f(w[0][0])
        else: w[0] = f(w[0])
        yield w
def lens(): return {u: len(h.entries) for u, h in runtime.reg().histories.items()}
def settle(): C.view_layer.update(); bpy.ops.ed.undo_push(message="Change"); T.wait(1)
def tag(st):
    x = st.id_data
    if hasattr(x, "update_tag"): x.update_tag()
def said(expr):
    t = [s for _v, s in W.collect(C, D.objects["B"])]
    return ".sequence_editor" in expr and W.TXT_EV_STRIPS in t or ".constraints[" in expr and ".targets[" in expr and W.TXT_EV_LISTS in t
def probe(expr, i):
    st = ev(expr); a, ra, l0 = val(st, i), raw(st, i), lens(); err = ""
    for w in others(st, i):
        try:
            if i.startswith("["): st["prop"] = w
            else: setattr(st, i, w)
        except Exception as x: err = repr(x)[:80]; continue
        st = ev(expr)
        if val(st, i) != a: break
    else: return "refused", err
    b, how, res = val(st, i), "recorded", "LOST"; settle()
    if val(ev(expr), i) == a: return "refused", "goes back by itself"
    for n in range(4):
        new = [u for u, x in lens().items() if x > l0.get(u, 0)]
        for u in new:
            h = runtime.reg().histories[u]; e = len(h.entries); got = []
            for at in (e - 1, e):
                runtime._goto_history(h, at, True)
                try: got.append(val(ev(expr), i))
                except Exception as x: got.append(repr(x)[:40])
            if got == [a, b]: res = how; break
            res = "half"; err = f"back {got[0] == a} forward {got[1] == b}"
        if res in ("recorded", "late"): err = ""; break
        l0 = lens() if new else l0
        if n < 3: how = "late"; tag(ev(expr)); L.tick_like("Next operation"); T.wait(1)
    if res in ("LOST", "half") and said(expr): res = "said"
    try:
        st = ev(expr)
        if i.startswith("["): st["prop"] = ra
        else: setattr(st, i, ra)
        tag(st)
    except Exception as x: err += " NOT PUT BACK"
    settle(); L.tick_like("Back"); T.wait(1)
    return res, err

done, last = {}, None
if os.path.exists(FILE):
    for l in open(FILE, encoding="utf-8"):
        f = l.rstrip("\n").split("\t")
        if f[0] == "TRY": last = tuple(f[1:4])
        else: done[tuple(f[1:4])] = f[0]; last = None
fh = open(FILE, "a", encoding="utf-8")
def put(*f): fh.write("\t".join(re.sub(r"\s+", " ", str(x)) for x in f) + "\n"); fh.flush()
if last: put("crash", *last, "", ""); done[last] = "crash"
t0 = time.time()
try:
    B = T.fresh(); globals()["b_" + batch.split(":")[0]](B); T.made(B); L.track_all(); L.tick_like("set up"); T.wait(3)
except Exception:
    import traceback; traceback.print_exc(); print("RESULT SETUP", traceback.format_exc()[-300:].replace("\n", " | "), flush=True); os._exit(1)
items = []
for w in WALK: walk(*w, items)
left = [x for x in items if (x[0], x[1], x[2]) not in done]
for label, expr, i, name in left:
    if time.time() - t0 > limit: break
    put("TRY", label, expr, i)
    try: r, d = probe(expr, i)
    except Exception as x: r, d = "error", repr(x)[:120]
    put(r, label, expr, i, name, d); done[(label, expr, i)] = r
    if r == "error" or "NOT PUT BACK" in d: print("RESULT fresh scene"); break      # the scene is no longer the one that was built
else: print("RESULT DONE")
n = {}
for v in done.values(): n[v] = n.get(v, 0) + 1
print("RESULT", bpy.app.version_string, batch, "tried", len(done), "of", len(items), n, round(time.time() - t0), "s", flush=True); os._exit(0)
