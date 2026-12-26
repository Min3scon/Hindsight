"""hack868a_eve.py SEED [N] : both trees after each other; hack868a_eve.py SEED N TREE NAME: one of them.
An evening of N acts by a restless person; every 10 acts the slider, Global and own by turns. RESULT lines."""
import os, sys, subprocess, traceback, random, hashlib
SEED, N = int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 80
if len(sys.argv) < 4:
    for nm, w, e in (("new", os.environ["HS_W"], os.environ["HS_ENG"]), ("base", os.environ["HS_BASE"], os.environ["HS_BASE_ENG"])):
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((w, e)))
        try:
            r = subprocess.run([sys.executable, os.path.abspath(__file__), str(SEED), str(N), w, nm], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=800)
            out, code = r.stdout, r.returncode
        except subprocess.TimeoutExpired as x:
            out, code = (x.stdout or b"").decode(errors="replace") if isinstance(x.stdout, bytes) else x.stdout or "", "timeout"
        open(os.path.join(os.environ["HS_OUT"], f"{nm}_{SEED}.txt"), "w", encoding="utf-8").write(out)
        print("\n".join(l for l in out.splitlines() if l.startswith("RESULT")), f"\nRESULT {nm} exit {code}", flush=True)
    os._exit(0)
W, NAME = sys.argv[3], sys.argv[4]
sys.path.insert(0, W)
import bpy, hindsight
import tests.harness, tests.t1_gate_lib, importlib.util
sp = importlib.util.spec_from_file_location("evening_rest", os.path.join(os.environ["HS_W"], "tests", "test_bl_evening_rest.py")); T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
from hindsight.bl import datarec, runtime, idmap, prefs
H, D, C = T.H, bpy.data, bpy.context
print("RESULT", NAME, bpy.app.version_string, "seed", SEED, hindsight.__file__, flush=True)
R = random.Random(SEED * 7919)
datarec._now = lambda: T.CLOCK[0]
import tempfile
DIR = tempfile.mkdtemp()
SKIP = {"rna_type", "is_active", "show_expanded", "execution_time", "persistent_uid", "is_override_data", "use_pin_to_last", "show_group_selector", "open_output_attributes_panel", "open_manage_panel", "open_bake_panel", "open_named_attributes_panel", "open_warnings_panel", "active_index"}


def val(v):
    if isinstance(v, float): return round(v, 4)
    if isinstance(v, bpy.types.ID): return v.name
    if isinstance(v, (int, str, bool)) or v is None: return v
    try: return tuple(val(x) for x in v)
    except Exception: return type(v).__name__


def tree(t):
    if t is None: return None
    return (tuple(sorted((n.name, n.bl_idname, tuple(val(getattr(i, "default_value", None)) for i in n.inputs)) for n in t.nodes)),
            tuple(sorted((l.from_node.name, l.from_socket.name, l.to_node.name, l.to_socket.name) for l in t.links)))


def mesh(m):
    h = hashlib.sha1(repr([val(v.co) for v in m.vertices]).encode()).hexdigest()[:8]
    return (len(m.vertices), len(m.edges), len(m.polygons), h, tuple(x.name if x else None for x in m.materials),
            tuple((k.name, round(k.value, 3)) for k in m.shape_keys.key_blocks) if m.shape_keys else ())


def mod(m):
    p = {q.identifier: val(getattr(m, q.identifier)) for q in m.bl_rna.properties if q.identifier not in SKIP and q.type in ("INT", "FLOAT", "BOOLEAN", "ENUM", "STRING", "POINTER")
         and not (q.type == "POINTER" and not isinstance(getattr(m, q.identifier), (bpy.types.ID, type(None))))}
    return m.name, tuple(sorted(p.items(), key=lambda x: x[0]))


def one(o):
    return {"tf": (val(o.location), val(o.rotation_euler), val(o.scale)), "mods": tuple(mod(m) for m in o.modifiers),
            "mesh": mesh(o.data) if o.type == "MESH" else None}


def picture():
    C.view_layer.update()
    out = {}
    for s in D.scenes:
        out["S", s.name] = tuple(sorted(o.name for o in s.objects))
        for c in s.collection.children_recursive: out["C", c.name] = (tuple(sorted(o.name for o in c.objects)), tuple(sorted(k.name for k in c.children)))
        for o in s.objects:
            out["O", o.name] = dict(one(o), type=o.type, data=o.data.name if o.data else None, parent=o.parent.name if o.parent else None, world=val([x for r in o.matrix_world for x in r]) if o.name in C.view_layer.objects else None,
                                    hide=(o.hide_viewport, o.hide_render, o.hide_get() if o.name in C.view_layer.objects else None), vg=tuple(g.name for g in o.vertex_groups))
            for m in o.material_slots:
                if m.material: out["M", m.material.name] = tree(m.material.node_tree)
            for m in o.modifiers:
                if m.type == "NODES" and m.node_group: out["G", m.node_group.name] = tree(m.node_group)
    return out


def diff(a, b):
    r = []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k), b.get(k)
        if x != y:
            if isinstance(x, dict) and isinstance(y, dict): r += [f"{k} {q}: {str(x[q])[:110]} -> {str(y[q])[:110]}" for q in x if x[q] != y.get(q)]
            else: r.append(f"{k}: {str(x)[:110]} -> {str(y)[:110]}")
    return r


def entries(): return {(h.uid, e.seq): getattr(e, "label", "") for h in runtime.reg().histories.values() for e in h.entries}
def glob(on): C.scene.hindsight.use_global = on; T.look()
def meshes(): return [o for o in C.view_layer.objects if o.type == "MESH" and o.visible_get()]
def pick(o, only=True):
    if C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
    if only: bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True); C.view_layer.objects.active = o; return o
def any_mesh(): return pick(R.choice(meshes()))


def a_cube(): bpy.ops.mesh.primitive_cube_add(location=(R.random() * 5, R.random() * 5, 0))
def a_ball(): bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, location=(R.random() * 5, 0, 2))
def a_other(): R.choice((lambda: bpy.ops.object.empty_add(), lambda: bpy.ops.curve.primitive_bezier_curve_add(), lambda: bpy.ops.object.light_add(type="POINT"), lambda: bpy.ops.object.text_add(), lambda: bpy.ops.object.camera_add()))()
def a_move(): any_mesh(); bpy.ops.transform.translate(value=(R.random(), R.random(), 1))
def a_turn(): any_mesh().rotation_euler.z += R.random() + 0.1
def a_scale(): any_mesh().scale = (1 + R.random(), 1, 1.5)
def a_edit():
    any_mesh(); bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    R.choice((lambda: bpy.ops.mesh.subdivide(), lambda: bpy.ops.mesh.inset(thickness=0.1, use_individual=True) , lambda: bpy.ops.transform.translate(value=(0, 0, 0.3)), lambda: bpy.ops.mesh.delete(type="ONLY_FACE")))()
    bpy.ops.object.mode_set(mode="OBJECT")
def a_sculpt():
    o = any_mesh()
    if o.data.shape_keys: return
    H.enter(o, "SCULPT"); H.fake_stroke(o, R.randrange(9999), 20); H.commit(o); T.look(); H.fake_stroke(o, R.randrange(9999), 20); H.commit(o); bpy.ops.object.mode_set(mode="OBJECT")
def a_mat():
    o = any_mesh(); m = D.materials.new("Mat"); m.use_nodes = True; o.data.materials.append(m)
def mats(): return [m.material for o in meshes() for m in o.material_slots if m.material and m.material.node_tree]
def a_matnode():
    m = R.choice(mats() or [None])
    if m: t = m.node_tree; n = t.nodes.new("ShaderNodeTexNoise"); b = [x for x in t.nodes if x.type == "BSDF_PRINCIPLED"][0]; t.links.new(n.outputs[0], b.inputs["Roughness"])
def a_matval():
    m = R.choice(mats() or [None])
    if m: [x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED"][0].inputs["Base Color"].default_value = (R.random(), R.random(), 0.2, 1)
def a_mod(): any_mesh(); bpy.ops.object.modifier_add(type=R.choice(("BEVEL", "ARRAY", "MIRROR", "SOLIDIFY", "TRIANGULATE")))
def a_modval():
    l = [m for o in meshes() for m in o.modifiers if m.type in ("BEVEL", "ARRAY", "SOLIDIFY")]
    if l: m = R.choice(l); setattr(m, {"BEVEL": "width", "ARRAY": "count", "SOLIDIFY": "thickness"}[m.type], {"BEVEL": R.random(), "ARRAY": R.randrange(3, 9), "SOLIDIFY": R.random()}[m.type])
def a_moddel():
    l = [o for o in meshes() if o.modifiers]
    if l: o = pick(R.choice(l)); bpy.ops.object.modifier_remove(modifier=o.modifiers[-1].name)
def a_gn():
    o = any_mesh(); m = o.modifiers.new("GeometryNodes", "NODES"); g = D.node_groups.new("Geometry Nodes", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"); g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    a, b = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput"); g.links.new(a.outputs[0], b.inputs[0]); m.node_group = g
def gns(): return [m.node_group for o in meshes() for m in o.modifiers if m.type == "NODES" and m.node_group]
def a_gnnode():
    g = R.choice(gns() or [None])
    if g: n = g.nodes.new("GeometryNodeTransform"); g.links.new(g.nodes["Group Input"].outputs[0], n.inputs[0]); g.links.new(n.outputs[0], g.nodes["Group Output"].inputs[0])
def a_gnval():
    l = [n for g in gns() for n in g.nodes if n.bl_idname == "GeometryNodeTransform"]
    if l: R.choice(l).inputs["Translation"].default_value = (R.random(), 1, 0)
def a_coll():
    o = any_mesh(); c = D.collections.new("Coll"); C.scene.collection.children.link(c); c.objects.link(o)
def a_collmove():
    o, l = any_mesh(), list(C.scene.collection.children)
    if l:
        c = R.choice(l)
        for x in list(o.users_collection): x.objects.unlink(o)
        c.objects.link(o)
def a_hide(): any_mesh().hide_set(len(meshes()) > 3)
def a_show(): [o.hide_set(False) for o in C.view_layer.objects]
def a_render(): o = any_mesh(); o.hide_render = not o.hide_render
def a_scene():
    if len(D.scenes) < 2: s = D.scenes.new("Second"); s.collection.objects.link(any_mesh())
def a_parent():
    l = R.sample(meshes(), 2) if len(meshes()) > 1 else None
    if l and l[1].parent is None and l[0] not in l[1].children_recursive and l[1] not in l[0].children_recursive: pick(l[0]); pick(l[1], False); bpy.ops.object.parent_set(type="OBJECT", keep_transform=True)
def a_unparent(): any_mesh(); bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
def a_join():
    if len(meshes()) > 4: l = R.sample(meshes(), 2); pick(l[0]); pick(l[1], False); bpy.ops.object.join()
def a_dup(): any_mesh(); bpy.ops.object.duplicate_move(TRANSFORM_OT_translate={"value": (1, 1, 0)})
def a_dupl(): any_mesh(); bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={"value": (0, 2, 0)})
def a_del():
    if len(meshes()) > 3: any_mesh(); bpy.ops.object.delete()
def a_name(): any_mesh().name = R.choice(("Wall", "Roof", "Door"))
def a_key(): o = any_mesh(); o.data.shape_keys or bpy.ops.object.shape_key_add(from_mix=False); bpy.ops.object.shape_key_add(from_mix=False)
ACTS = [a_cube, a_ball, a_other, a_move, a_move, a_move, a_turn, a_scale, a_edit, a_edit, a_sculpt, a_sculpt, a_mat, a_mat, a_matnode, a_matval, a_mod, a_mod, a_modval, a_moddel, a_gn, a_gn, a_gnnode, a_gnval,
        a_coll, a_collmove, a_hide, a_show, a_render, a_scene, a_parent, a_unparent, a_join, a_dup, a_dupl, a_dupl, a_del, a_del, a_name, a_key]
CNT, LOG = {k: 0 for k in ("lost", "made", "wrong", "missed", "undo", "file", "err")}, []
def note(kind, i, txt): CNT[kind] += 1; print(f"RESULT {NAME} {SEED} {kind} at {i}: {txt}"[:420], flush=True)


def pos():
    i = runtime.scrub_info(C) or {}
    return int(i.get("pos") or 0), int(i.get("len") or 0)


SNAP, OWN, UNDO, LAST = {}, {}, [], [(), 0, 0]
def remember():
    p, n = pos(); e = tuple(sorted(entries()))
    if e != LAST[0]:
        old = set(LAST[0]); LAST[0] = e
        if old - set(e) or LAST[1] != LAST[2]:
            for k in [k for k in SNAP if k > min(LAST[1], p)]: del SNAP[k]
    LAST[1:] = [p, n]
    if p == n: SNAP[p] = picture()
    for h in runtime.reg().histories.values():
        o = idmap.find(h.members[0]) if h.members else None
        if isinstance(o, bpy.types.Object) and h.entries:
            d = OWN.setdefault(h.uid, {})
            for k in [k for k in d if k > h.cursor]: del d[k]
            d[h.cursor] = dict(one(o), mesh=mesh(o.data) if o.type == "MESH" and o.data.users == 1 else None)


def go(i, k, how):
    if how == "drag": T.bar(T.way(k))
    elif how == "back and forth": w = T.way(k); T.bar(w + w[::-1] + w)
    else: runtime.goto(C, k); T.look()


CLEAN = [True]
def slider(i, own):
    CLEAN[0] = pos()[0] == pos()[1]
    before, e0, (p0, n0) = picture(), entries(), pos()
    how = R.choice(("drag", "drag", "back and forth", "click")); label = f"{'own' if own else 'Global'} {how}"
    if own:
        l = [o for o in C.view_layer.objects if any(h.entries and idmap.find(h.members[0]) == o for h in runtime.reg().histories.values() if h.members)]
        if not l: return
        o = R.choice(l); nm = o.name; pick(o) if o.visible_get() else setattr(C.view_layer.objects, "active", o); glob(False)
        h = next(h for h in runtime.reg().histories.values() if h.members and idmap.find(h.members[0]) == o); uid = h.uid; p0, n0 = pos(); known = OWN.get(uid, {})
    else: known = SNAP
    ks = [k for k in known if k <= n0]; ks = R.sample(ks, min(3, len(ks))) + [0, p0]
    for k in ks:
        go(i, k, how); a, n = pos()
        if a != k or n != n0: note("wrong", i, f"{label} to {k}/{n0} stands at {a}/{n}")
        if k in known and k != p0:
            if own:
                o = D.objects.get(nm); now = one(o) if o else None
                w = [f"{q}: {str(known[k][q])[:150]} -> {str(now[q])[:150]}" for q in now if known[k][q] is not None and now[q] != known[k][q]] if now else ["object gone"]
                if w: note("wrong", i, f"{label} {nm} {k}/{n0}: {w}")
            else:
                w = diff(known[k], picture())
                if w: note("wrong", i, f"{label} {k}/{n0} ({len(w)}): {w[:3]}")
    w = diff(before, picture()) if own or CLEAN[0] else []
    if w: note("wrong", i, f"{label} back at the start place {p0}/{n0} ({len(w)}): {w[:3]}")
    if own: glob(True)
    e1 = entries()
    if set(e0) - set(e1): note("lost", i, f"{label} {len(set(e0) - set(e1))} of {len(e0)}: {[e0[x] for x in set(e0) - set(e1)][:4]}")
    if set(e1) - set(e0): note("made", i, f"{label}: {[e1[x] for x in set(e1) - set(e0)][:4]}")


T.seeded(SEED); H.fresh(); prefs.FORCE["record_scope"] = "EVERYTHING"
datarec.PUSH_IN_BACKGROUND[0] = True
bpy.ops.mesh.primitive_cube_add(); T.L.track_all(); datarec.finish_operation("start"); T.look(); glob(True); bpy.ops.ed.undo_push(message="start"); remember(); UNDO.append(picture())
FILE = os.path.join(DIR, "evening.blend")
for i in range(1, N + 1):
    try:
        x = R.random()
        if x < 0.14 and len(UNDO) > 2:
            n, p1, e0 = R.choice((1, 1, 2)), pos(), entries()
            for _ in range(n): bpy.ops.ed.undo(); T.look()
            LOG.append(f"undo{n}"); w = diff(UNDO[-1 - n], picture())
            if w: note("undo", i, f"undo {n} after {LOG[-4:-1]} ({len(w)}): {w[:3]}")
            if R.random() < 0.5:
                for _ in range(n): bpy.ops.ed.redo(); T.look()
                LOG[-1] += " redo"; w = diff(UNDO[-1], picture())
                if w: note("undo", i, f"redo {n} after {LOG[-4:]} ({len(w)}): {w[:3]}")
            else: del UNDO[-n:]
            if set(entries()) != set(e0): note("lost" if set(e0) - set(entries()) else "made", i, f"{LOG[-1]}: {len(e0)} -> {len(entries())}")
        elif x < 0.2:
            e0, a = entries(), picture(); q = pos()
            if R.random() < 0.4: FILE = os.path.join(DIR, f"evening{i}.blend")
            bpy.ops.wm.save_as_mainfile(filepath=FILE); T.look()
            if R.random() < 0.5: bpy.ops.wm.open_mainfile(filepath=FILE); T.look(); datarec.PUSH_IN_BACKGROUND[0] = True; bpy.ops.ed.undo_push(message="open"); UNDO[:] = [a]; LOG.append("save open")
            else: LOG.append("save")
            w = diff(a, picture())
            if w: note("file", i, f"{LOG[-1]} ({len(w)}): {w[:3]}")
            if set(entries()) != set(e0) or pos() != q: note("file", i, f"{LOG[-1]} steps {len(e0)} -> {len(entries())}, place {q} -> {pos()}")
        else:
            f = R.choice(ACTS); LOG.append(f.__name__[2:]); a, e0 = picture(), entries()
            f()
            if C.mode != "OBJECT": bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.ed.undo_push(message=LOG[-1]); T.act(type("f", (), {"__call__": lambda s: None, "__name__": LOG[-1]})()); b = picture()
            w = diff(a, b)
            if w and not set(entries()) - set(e0): note("missed", i, f"{LOG[-1]}: {w[:2]}")
            if not w and set(entries()) - set(e0): note("made", i, f"{LOG[-1]} changed nothing: {[entries()[x] for x in set(entries()) - set(e0)][:3]}")
            UNDO.append(b)
        g = C.scene.hindsight.use_global; LOG[-1] += f":{pos()[0]}/{pos()[1]}" + ("" if g else "own")
        remember()
        if i % 10 == 0:
            slider(i, i % 20 == 0)
            if i % 20 == 10:
                l = [k for k in SNAP if 0 < k < pos()[1]]
                if l: k = R.choice(l[-6:]); go(i, k, "drag"); w = diff(SNAP[k], picture()); LOG.append(f"work on from {k}"); w and note("wrong", i, f"left standing at {k}: {w[:3]}")
            bpy.ops.ed.undo_push(message="slider"); UNDO[:] = [picture()]
    except Exception:
        note("err", i, LOG[-3:].__repr__() + traceback.format_exc()[-300:].replace("\n", " | "))
print(f"RESULT {NAME} {SEED} END {CNT} steps {len(entries())} log {' '.join(LOG)}", flush=True)
os._exit(0)
