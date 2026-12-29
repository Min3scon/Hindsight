"""wbr.py SEED LABELS (lab): twelve cases, one process each, in the product's tree and the base's tree."""
import json, os, random, subprocess, sys, tempfile, types, uuid
ME = os.path.abspath(__file__)


def child(case, seed):
    import bpy
    import tests.harness as H
    from tests import t1_gate_lib as L
    from hindsight.bl import datarec, persistence, prefs, runtime
    from hindsight.core import registry
    C, D, folder = bpy.context, bpy.data, tempfile.mkdtemp()
    H.fresh()
    r = random.Random(seed); registry.uuid = types.SimpleNamespace(uuid4=lambda: uuid.UUID(int=r.getrandbits(128), version=4))
    if hasattr(prefs, "FORCE"): prefs.FORCE["record_scope"] = "EVERYTHING"
    info = []

    def look():
        bpy.context.view_layer.update()
        for _ in range(6): runtime._tick_once(); datarec.tick()
    count = lambda: len(runtime._groups(runtime._visible_uids()))

    def tree(name):
        g = D.node_groups.new(name, "GeometryNodeTree")
        g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        g.nodes.new("GeometryNodeSetMaterial").name = "Set"
        return g

    def obj(name, gr=None):
        me = D.meshes.new(name); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        o = D.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
        if gr: o.modifiers.new("G", "NODES").node_group = tree(gr)
        return o

    def mat(name="Ma", red=0.25):
        m = D.materials.new(name); m.use_nodes = True; m.diffuse_color = (red, .5, .75, 1)
        m.node_tree.nodes.new("ShaderNodeValue").name = "V"; m.node_tree.nodes["V"].outputs[0].default_value = red
        return m
    sock = lambda g="Gr": D.node_groups[g].nodes["Set"].inputs["Material"]

    def put(m, g="Gr"): sock(g).default_value = m; D.objects["O"].update_tag()
    M = lambda: D.materials["Ma"]

    def desc(m):
        if m is None: return None
        v = m.node_tree and m.node_tree.nodes.get("V"); ad = m.node_tree and m.node_tree.animation_data
        return [m.name, round(m.diffuse_color[0], 2), "anim" if ad and (ad.action or len(ad.drivers)) else v and round(v.outputs[0].default_value, 2), bool(m.asset_data), bool(m.library)]

    def shown():
        w, vl = bpy.context.scene.world, bpy.context.view_layer
        return [[[g.name, n.name, desc(n.inputs["Material"].default_value)] for g in D.node_groups for n in g.nodes if n.bl_idname == "GeometryNodeSetMaterial"],
                [[o.name, round(o.location.x), [desc(s.material) for s in o.material_slots]] for o in D.objects], w and [w.name, round(w.color[0], 2), bool(w.library)],
                desc(vl.material_override), len([t for t in D.texts if t.name.startswith("Tx")])]
    # the acts
    def node(): put(mat())
    def text(): D.texts.new("Tx")
    def paint(): M().diffuse_color = (.9, .5, .75, 1)
    def paint_again(): M().diffuse_color = (.6, .5, .75, 1)
    def move(): D.objects["O"].location.x += 1
    def slot(): D.objects["P"].data.materials.append(M())
    def slot_away(): D.objects["P"].data.materials.clear()
    def delete(): D.objects.remove(D.objects["P"])
    def node_two(): put(M(), "Two")
    def node_off(): put(None)
    def inner():
        g = tree("Inner"); g.nodes["Set"].inputs["Material"].default_value = mat()
        n = D.node_groups["Gr"].nodes.new("GeometryNodeGroup"); n.name = "In"; n.node_tree = g; D.objects["O"].update_tag()
    def inner_off(): t = D.node_groups["Gr"]; t.nodes.remove(t.nodes["In"]); D.objects["O"].update_tag()
    def lib_node():
        with D.libraries.load(folder + "/lib.blend", link=True) as (_a, b): b.materials = ["LibMa"]
        put(D.materials["LibMa"])
    def lib_world():
        with D.libraries.load(folder + "/lib.blend", link=True) as (_a, b): b.worlds = ["LibWo"]
        bpy.context.scene.world = D.worlds["LibWo"]
    def own_world(): w = D.worlds.new("Own"); w.color = (.3, 0, 0); bpy.context.scene.world = w
    def asset(): M().asset_mark()
    def rename(): M().name = "Ma new"
    def key(): M().node_tree.nodes["V"].outputs[0].keyframe_insert("default_value", frame=1); M().node_tree.nodes["V"].outputs[0].default_value = .8; M().node_tree.nodes["V"].outputs[0].keyframe_insert("default_value", frame=9)
    def driver(): M().node_tree.nodes["V"].outputs[0].driver_add("default_value").driver.expression = "frame * 0.1"
    def frame(): bpy.context.scene.frame_set(bpy.context.scene.frame_current + 3)
    def pin(on=True):
        s = next((a.spaces.active for s in D.screens for a in s.areas if a.type == "PROPERTIES"), None)
        if s is None: info.append("no screen"); return
        s.use_pin_id = on; s.pin_id = D.materials["Hidden"] if on else None
        info.append(sorted(type(x).__name__ for x in D.user_map(subset=[D.materials["Hidden"]])[D.materials["Hidden"]]))
    def show(): pin()
    def show_off(): pin(False)
    def override(): bpy.context.view_layer.material_override = mat()
    def override_off(): bpy.context.view_layer.material_override = None
    def node_deleted(): t = D.node_groups["Gr"]; t.nodes.remove(t.nodes["Set"]); D.objects["O"].update_tag()
    def render(): bpy.ops.render.render()
    def preview(): info.append(bool(M().preview_ensure()))
    def nothing(): pass
    def addon():
        bpy.types.WindowManager.hid = bpy.props.PointerProperty(type=bpy.types.Material)
        D.window_managers[0].hid = D.materials.new(".hid")
        info.append(sorted(type(x).__name__ for x in D.user_map(subset=[D.materials[".hid"]])[D.materials[".hid"]]))
    def in_slot(): D.objects["O"].data.materials.append(mat())
    def scene_addon():
        bpy.types.Scene.hid = bpy.props.PointerProperty(type=bpy.types.Material); bpy.context.scene.hid = D.materials.new(".hid")
    def scrub():
        n = count(); bpy.context.scene.frame_set(5); look(); info.append(["frame alone", count() - n])
    CASES = {"animated slot": [in_slot, key, frame, move], "scrub, then move": [node, key, scrub, move], "add-on on scene": [text, scene_addon, move], "add-on on window": [text, addon, move],
             "slot and node": [node, slot, text, slot_away, paint, slot, delete, move], "two trees": [node, node_two, text, node_off, paint], "group in group": [inner, text, paint, inner_off, move],
             "linked": [lib_node, lib_world, text, own_world, move], "asset": [node, asset, text, paint], "renamed": [node, text, rename, move], "animated": [node, key, text, frame, move], "driven": [node, driver, text, frame, move],
             "record off, shown": [text, show, move, show_off, move], "global off": [node, text, paint, node_off, move], "override": [override, text, paint, override_off, move],
             "node deleted": [node, text, paint, node_deleted, move], "looked at": [node, text, render, preview, frame, nothing, addon, move]}
    O, P = obj("O", "Gr"), obj("P", "Two" if case == "two trees" else None)
    if case == "linked":
        m, w = mat("LibMa"), D.worlds.new("LibWo"); D.libraries.write(folder + "/lib.blend", {m, w}); D.materials.remove(m); D.worlds.remove(w)
    if case == "record off, shown":
        q = obj("Q"); q.data.materials.append(mat("Hidden"))
    if case == "looked at":
        s = C.scene; s.render.engine = "CYCLES"; s.cycles.samples = 1; s.render.resolution_x = s.render.resolution_y = 8
        s.camera = D.objects.new("Cam", D.cameras.new("Cam")); s.collection.objects.link(s.camera)
    L.track_all()
    if case == "record off, shown": datarec.set_tracked(D.objects["Q"], False)
    datarec.finish_operation("start"); look()
    C.scene.hindsight.use_global = case != "global off"

    def act(f):
        n = count()
        try: f()
        except Exception as e: info.append(f"{f.__name__}: {str(e)[:80]}")
        datarec.finish_operation(f.__name__); look()
        if f in (frame, scrub, move) and case in ("scrub, then move", "animated"):
            h = max((e.seq, h.uid, i) for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)); h, i = runtime.reg().histories[h[1]], h[2]
            info.append([f.__name__, sorted({p.split(":")[0] for q in h.step(i).records for p in q.changes})])
        return [f.__name__, count() - n]
    was, acts = {count(): shown()}, []
    for f in CASES[case]: acts.append(act(f)); was[count()] = shown()
    C.scene.hindsight.use_global = True; look()
    bad, nobody = [], []

    def ways(tag):
        end = count()
        for way, ps in (("click", (0, end, 1, end, end // 2, 0, 2, end, 0, end)), ("walk", (*range(end, -1, -1), *range(end + 1)))):
            for p in ps:
                runtime.global_goto(bpy.context, p); look()
                if p in was and (s := shown()) != was[p]: bad.append([tag, way, p, [[a, b] for a, b in zip(s, was[p]) if a != b][0]])
                if count() != end: nobody.append([tag, way, p, count() - end]); end = count()
    if case == "group in group":
        from hindsight.bl import log
        runtime.global_goto(bpy.context, 0); look()
        g = D.node_groups.get("Inner"); n = count()
        info.append(["at 0", g and g.users, M().users if D.materials.get("Ma") else None, n])
        runtime.global_goto(bpy.context, 1); look(); runtime.global_goto(bpy.context, 0); look()
        info.append(["again at 0", bool(D.node_groups.get("Inner")), bool(D.materials.get("Ma"))])
        runtime.global_goto(bpy.context, n); look()
    names = lambda: [[e.seq, str(getattr(e, "label", ""))[:30], sorted({p.split(":")[0] for q in h.step(i).records for p in q.changes})] for h in runtime.reg().histories.values() for i, e in enumerate(h.entries)]
    ways("first")
    before = names()
    end = count(); mid = max(1, end // 2)
    runtime.global_goto(bpy.context, mid); look()
    bpy.ops.wm.save_as_mainfile(filepath=folder + "/a.blend"); look()
    bpy.ops.wm.open_mainfile(filepath=folder + "/a.blend"); look(); look()
    if case in ("asset", "add-on on window"): info.append(["gone", [x for x in before if x[0] not in [y[0] for y in names()]], "came", [x for x in names() if x[0] not in [y[0] for y in before]], "all", len(before), len(names())])
    if count() != end: nobody.append(["open", count() - end])
    if shown() != was.get(mid, shown()): bad.append(["open", mid])
    ways("opened")
    runtime.global_goto(bpy.context, count()); look()
    after = []
    for f in ([paint_again] if D.materials.get("Ma") else []) + [text, move]: after.append(act(f)); was[count()] = shown()
    ways("after")
    print("RESULT " + json.dumps([case, acts, len(bad), sorted({json.dumps([p, d]) for _t, _w, p, *d in bad})[:5], nobody[:3], after, info]), flush=True)
    H.finish()


if sys.argv[1] == "child": child(sys.argv[2], int(sys.argv[3]))
else:
    import bpy
    seed, out = sys.argv[1], []
    for label, t, e in zip(sys.argv[2].split(","), (os.environ["HS_W"], os.environ["HS_BASE"]), (os.environ["HS_ENG"], os.environ["HS_BASE_ENG"])):
        for case in ("animated slot", "animated", "scrub, then move", "add-on on scene", "add-on on window", "asset", "group in group"):
            try:
                q = subprocess.run([sys.executable, ME, "child", case, seed], env=dict(os.environ, PYTHONPATH=os.pathsep.join([t, e]), PYTHONHASHSEED=seed), cwd=tempfile.mkdtemp(), capture_output=True, text=True, errors="replace", timeout=300)
                l = [x[7:] for x in q.stdout.splitlines() if x.startswith("RESULT ")] or [json.dumps([case, "DIED", q.returncode, (q.stdout + q.stderr)[-500:]])]
            except subprocess.TimeoutExpired: l = [json.dumps([case, "DIED", "time", ""])]
            print("ROW", json.dumps([label, bpy.app.version_string, seed, json.loads(l[0])]), flush=True)
