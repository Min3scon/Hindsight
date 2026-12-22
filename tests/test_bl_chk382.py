"""Checker's own test for PR #382 (throwaway). Deletes, brings back, compares every RNA property with an own reader."""
import os, re, sys, tempfile, traceback; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime

C, D = bpy.context, bpy.data
SKIP = {"rna_type", "bl_rna", "id_data", "original", "preview", "asset_data", "library", "override_library", "users", "tag",
        "session_uid", "loop_triangles", "loop_triangle_polygons", "corner_normals", "vertex_normals", "polygon_normals",
        "children", "children_recursive", "edit_bones", "cycles", "eevee", "grease_pencil", "all_objects", "cursor",
        "tool_settings", "persistent_uid", "last_slot_identifier", "debug_log_level", "use_extra_user", "location_absolute",
        "users_collection", "users_scene", "bone_groups", "motion_path", "motion_paths", "path_resolve", "collision", "field"}
REFS = {"parent", "child", "bone", "relative_key", "reference_key", "bbone_custom_handle_start", "from_node", "to_node",
        "bbone_custom_handle_end", "custom_shape_transform", "from_socket", "to_socket", "node", "next", "previous",
        "internal_links", "interface"}
SCENE = {"camera", "world", "timeline_markers", "view_layers", "collection", "frame_current", "animation_data", "name"}
LAYER = {"name", "layer_collection", "use"}
NO_WALK = ("Screen", "WorkSpace", "WindowManager", "Library", "Text", "VectorFont", "Brush", "Image")


def ref(i):
    return f"{type(i).__name__}:{i.name}"


def plain(v):
    if isinstance(v, float):
        return 0.0 if abs(v) < 1e-5 else float(f"{v:.4g}")
    if isinstance(v, (set, frozenset)):
        return sorted(v)
    if isinstance(v, (str, int, bool, bytes, type(None))):
        return v
    if hasattr(v, "to_dict"):
        return repr(v.to_dict())
    if hasattr(v, "to_list"):
        v = v.to_list()
    try:
        return [plain(x) for x in v]
    except TypeError:
        return repr(v)[:60]


def walk(st, todo, stack=()):
    if len(stack) > 9:
        return "deep"
    out, t = {}, st.bl_rna.identifier
    only = SCENE if t == "Scene" else LAYER if t == "ViewLayer" else None
    for p in st.bl_rna.properties:
        k = p.identifier
        if (k in SKIP or (only and k not in only)
                or k.startswith(("select", "active", "show_expanded", "is_", "hindsight", "bl_"))):
            continue
        try:
            v = getattr(st, k)
        except Exception:
            continue
        if p.type == "POINTER":
            if isinstance(v, bpy.types.ID) and not v.is_embedded_data:
                out[k] = ref(v)
                todo.append(v)
            elif v is None or not hasattr(v, "bl_rna"):
                out[k] = None
            elif k in REFS:
                out[k] = getattr(v, "name", "?")
            elif v.as_pointer() not in stack:
                out[k] = walk(v, todo, stack + (st.as_pointer(),))
        elif p.type == "COLLECTION":
            items = [x for x in v][:300]
            if t == "Mesh" and k == "attributes":
                items = [x for x in items if not x.name.startswith(".")]
            if items and isinstance(items[0], bpy.types.ID):
                out[k] = sorted(ref(x) for x in items)
                todo.extend(items)
            else:
                out[k] = [walk(x, todo, stack + (st.as_pointer(),)) if hasattr(x, "bl_rna") else plain(x) for x in items]
        elif not p.is_readonly or k in ("type", "name"):
            out[k] = plain(v)
    try:
        for k in st.keys():
            if k != idmap.UID_PROP and not k.lower().lstrip("_").startswith(("hs", "hindsight", "cycles", "rna_ui")):
                v = st[k]
                out[f'["{k}"]'] = ref(v) if isinstance(v, bpy.types.ID) else plain(v)
    except TypeError:
        pass
    return out


def dump():
    if C.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    C.view_layer.update()
    todo, out = list(D.scenes) + list(D.objects), {}
    while todo:
        i = todo.pop()
        if ref(i) in out or type(i).__name__ in NO_WALK:
            continue
        out[ref(i)] = None
        out[ref(i)] = walk(i, todo)
        if isinstance(i, bpy.types.Object):
            out[ref(i)]["hidden"] = [i.hide_get(view_layer=y) for y in C.scene.view_layers if i.name in y.objects]
            if i.type == "MESH":
                out[ref(i)]["weights"] = [[(g.group, plain(g.weight)) for g in v.groups] for v in i.data.vertices]
    return out


def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            yield from diff(a.get(k, "<none>"), b.get(k, "<none>"), f"{path}.{k}" if path else k)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for n, (x, y) in enumerate(zip(a, b)):
            yield from diff(x, y, f"{path}[{n}]")
    elif a != b:
        yield path, a, b


# ---------------------------------------------------------------- the scenes
def ob(n):
    return D.objects[n]


def add(name, data=None, x=0.0):
    o = D.objects.new(name, data)
    C.scene.collection.objects.link(o)
    o.location = x, 0.5, 0.25
    return o


def cube(name, x=0.0):
    bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0))
    C.active_object.name = C.active_object.data.name = name
    return C.active_object


def drive(idb, path, target, bone=None, i=-1):
    f = idb.driver_add(path, i) if i >= 0 else idb.driver_add(path)
    v = f.driver.variables.new()
    v.name, v.type = "x", "TRANSFORMS"
    v.targets[0].id = target
    if bone:
        v.targets[0].bone_target = bone
    f.driver.expression = "0.25 + 0.1 * x"


def con(o, kind, target, **kw):
    c = o.constraints.new(kind)
    c.target = target
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def keyed(o):
    for n in ("Basis", "Up", "Wide"):
        o.shape_key_add(name=n, from_mix=False)
    ks = o.data.shape_keys
    ks.key_blocks["Up"].data[0].co.z += 1.5
    ks.key_blocks["Wide"].relative_key = ks.key_blocks["Up"]
    ks.key_blocks["Wide"].slider_max, ks.key_blocks["Wide"].value = 2.0, 0.4
    ks["note"] = "key"
    return ks


def rig():
    z = ob("Z")
    arm = add("Rig", D.armatures.new("RigData"), 1.0)
    C.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    e = arm.data.edit_bones
    a, b = e.new("B1"), e.new("B2")
    a.head, a.tail, b.head, b.tail = (0, 0, 0), (0, 0.1, 1), (0, 0.1, 1), (0, 0, 2)
    b.parent, b.use_connect, b.roll = a, True, 0.3
    bpy.ops.object.mode_set(mode="OBJECT")
    g = arm.data.collections.new("Grp")
    g.assign(arm.data.bones["B2"])
    pb = arm.pose.bones
    pb["B1"].rotation_mode, pb["B1"].rotation_euler, pb["B1"]["power"] = "XYZ", (0.2, 0.1, 0), 7
    con(pb["B2"], "IK", z, chain_count=2, influence=0.5)
    con(pb["B1"], "COPY_ROTATION", z, name="Rot", mix_mode="ADD")
    drive(arm, 'pose.bones["B1"].constraints["Rot"].influence', z)
    con(arm, "COPY_LOCATION", z, name="Loc", use_y=False)
    drive(arm, 'constraints["Loc"].influence', z)
    drive(arm, "scale", z, i=1)
    arm.data["own"], arm["mine"], arm.show_in_front, arm.data.display_type = 3, [1.0, 2.0], True, "STICK"
    pb["B2"].custom_shape = z
    skin = cube("Skin", 1.0)
    for n, w in (("B1", 0.75), ("B2", 0.25)):
        skin.vertex_groups.new(name=n).add([0, 1, 2, 3], w, "REPLACE")
    skin.vertex_groups["B2"].lock_weight = True
    m = skin.modifiers.new("Arm", "ARMATURE")
    m.object, m.use_deform_preserve_volume = arm, True
    skin.parent = arm


def boned_keys():
    rig()
    ks = keyed(ob("Skin"))
    drive(ks, 'key_blocks["Up"].value', ob("Rig"), "B1")
    ks.key_blocks["Wide"].vertex_group = "B1"


def mutual():
    a, b = cube("A"), cube("B", 3.0)
    p = add("P", None, -2.0)
    con(a, "TRACK_TO", b, influence=0.6)
    con(b, "LIMIT_DISTANCE", a, distance=2.5)
    drive(a, "location", b, i=2)
    drive(b, "scale", a, i=0)
    m = a.modifiers.new("Bool", "BOOLEAN")
    m.object, m.operation = b, "UNION"
    b.modifiers.new("Mir", "MIRROR").mirror_object = a
    a.parent = p
    a.matrix_parent_inverse = p.matrix_world.inverted()
    con(p, "COPY_SCALE", b)
    ob("Z").parent = a


def shared():
    a = cube("A")
    keyed(a)
    a.data["m"] = 5
    a.vertex_groups.new(name="G").add([1, 2], 0.5, "REPLACE")
    a.data.materials.append(D.materials.new("M1"))
    drive(a.data.shape_keys, 'key_blocks["Up"].value', ob("Z"))
    for n, x in (("B", 3.0), ("C", 6.0)):
        o = add(n, a.data, x)
        o.modifiers.new("Sub", "SUBSURF").levels = 2
        o.active_shape_key_index, o.show_only_shape_key = 1, n == "C"
    ob("B").material_slots[0].link = "OBJECT"
    ob("B").material_slots[0].material = D.materials.new("OnB")


def zoo_curve():
    c = D.curves.new("Path", "CURVE")
    c.dimensions, c.bevel_depth, c.resolution_u, c["cp"] = "3D", 0.1, 5, 2
    s = c.splines.new("BEZIER")
    s.bezier_points.add(2)
    for n, q in enumerate(s.bezier_points):
        q.co, q.handle_left, q.handle_right, q.tilt, q.radius = (n, n * n, 0), (n - .3, n, 0), (n + .3, n, 1), .1 * n, 1 + n
    s.use_cyclic_u = True
    n = c.splines.new("NURBS")
    n.points.add(3)
    n.order_u, n.use_endpoint_u = 3, True
    n.points[1].co = 1, 2, 3, 0.5
    o = add("Path", c, 1.0)
    c.materials.append(D.materials.new("CM"))
    t = D.curves.new("Words", "FONT")
    t.body, t.size, t.align_x, t.follow_curve, t.extrude = "Hi there", 0.7, "CENTER", o, 0.05
    t.body_format[1].use_bold = True
    add("Words", t, 2.0)
    drive(c, "extrude", ob("Z"))
    con(ob("Z"), "FOLLOW_PATH", o)


def zoo_meta():
    m = D.metaballs.new("Ball")
    e, f = m.elements.new(type="CUBE"), m.elements.new()
    e.co, e.radius, e.size_x, e.stiffness, f.use_negative, m.resolution = (1, 0, 0), 1.5, 0.7, 3.0, True, 0.3
    add("Ball", m, 1.0)
    q = D.lattices.new("Cage")
    q.points_u, q.points_v, q.interpolation_type_u = 3, 4, "KEY_LINEAR"
    q.points[2].co_deform = 0.3, 0.6, 0.9
    o = add("Cage", q, 3.0)
    ob("Z").modifiers.new("Lat", "LATTICE").object = o


def zoo_pic():
    im = D.images.new("Im", 8, 8)
    e = add("Pic", im, 1.0)
    e.empty_display_type, e.empty_display_size, e.empty_image_offset, e.use_empty_image_alpha = "IMAGE", 2.0, (.1, .2), True
    e.color[3] = 0.5


def zoo_cam():
    im, e = D.images.new("Im", 8, 8), ob("Z")
    c = D.cameras.new("Cam")
    c.lens, c.clip_end, c.shift_x, c.type = 35, 77, 0.1, "PERSP"
    c.dof.use_dof, c.dof.focus_object, c.dof.aperture_fstop = True, ob("Z"), 1.8
    c.show_background_images = True
    c.background_images.new().image = im
    o = add("Cam", c, 4.0)
    con(o, "TRACK_TO", e)
    C.scene.camera = o
    C.scene.timeline_markers.new("Cut", frame=5).camera = o


def zoo_lamp():
    y = D.lights.new("Lamp", "SPOT")
    y.energy, y.spot_size, y.color, y.use_nodes = 55, 0.9, (1, .5, .2), True
    nt = y.node_tree
    nt.nodes["Emission"].inputs["Strength"].default_value = 3.0
    r = nt.nodes.new("ShaderNodeRGB")
    r.outputs[0].default_value = .1, .2, .3, 1
    nt.links.new(r.outputs[0], nt.nodes["Emission"].inputs["Color"])
    drive(y, "energy", ob("Z"))
    add("Lamp", y, 5.0)


def places():
    k1, k2, k3 = (D.collections.new(n) for n in ("K1", "K2", "K3"))
    C.scene.collection.children.link(k1), k1.children.link(k2), C.scene.collection.children.link(k3)
    a, b = cube("A"), cube("B", 3.0)
    for k in (k1, k2):
        k.objects.link(a)
    C.scene.collection.objects.unlink(a)
    k3.objects.link(b)
    y2 = C.scene.view_layers.new("Second")
    y2.layer_collection.children["K3"].exclude = True
    y2.layer_collection.children["K1"].holdout = True
    C.view_layer.layer_collection.children["K1"].children["K2"].hide_viewport = True
    k1.color_tag, k3.hide_render = "COLOR_03", True
    a.hide_render = a.hide_select = True
    b.hide_set(True)
    b.visible_shadow = False
    c = cube("H", 6.0)
    c.hide_viewport, c.display_type = True, "WIRE"


def materials():
    m = D.materials.new("Both")
    m.use_nodes, m.diffuse_color, m["mp"] = True, (.1, .2, .3, 1), "x"
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.15
    drive(m.node_tree, 'nodes["Principled BSDF"].inputs["Metallic"].default_value', ob("Z"))
    for n in ("A", "Stay"):
        o = cube(n, 2.0)
        o.data.materials.append(m)
    ob("A").data.materials.append(D.materials.new("Alone"))
    ob("A").data.polygons[2].material_index = 1
    ob("A").keyframe_insert("location", frame=1)
    ob("A").keyframe_insert("location", frame=9)


CASES = {"rig": (rig, ["Rig", "Skin"]), "rig_rev": (rig, ["Skin", "Rig"]),
         "keys_bone": (boned_keys, ["Skin", "Rig"]), "keys_bone_rev": (boned_keys, ["Rig", "Skin"]),
         "mutual": (mutual, ["A", "B"]), "mutual_rev": (mutual, ["B", "A", "P"]), "shared": (shared, ["A", "B", "C"]),
         "shared_mid": (shared, ["B", "C", "A"]), "curves": (zoo_curve, ["Path", "Words"]),
         "meta_lattice": (zoo_meta, ["Ball", "Cage"]), "pic": (zoo_pic, ["Pic"]), "cam": (zoo_cam, ["Cam"]), "lamp": (zoo_lamp, ["Lamp"]),
         "places": (places, ["A", "B", "H"]), "materials": (materials, ["A"])}


# ---------------------------------------------------------------- deleting and going back
def delete(names, how):
    gone = [ob(n) for n in names if n in D.objects]
    if how == "data":
        D.batch_remove([o.data for o in gone if o.data is not None] or gone)
        gone = [ob(n) for n in names if n in D.objects]
    if gone and how != "data":
        bpy.ops.object.select_all(action="DESELECT")
        for o in gone:
            try:
                o.select_set(True)
            except RuntimeError:
                pass
        if all(o.select_get() for o in gone):
            bpy.ops.object.delete()
            gone = []
    for o in gone:
        D.objects.remove(o)
    if how == "purge":
        D.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)


def count():
    return sum(len(h.entries) for h in runtime.reg().histories.values()), L.max_seq()


def play(setup, names, how, mode, say):
    L.fresh_scene()
    for o in list(D.objects):
        D.objects.remove(o)
    D.orphans_purge(do_local_ids=True, do_recursive=True)
    cube("Z", 5.0)
    setup()
    C.view_layer.update()
    L.track_all()
    L.tick_like("baseline")
    bpy.ops.ed.undo_push(message="start")
    uids = {n: idmap.uid_of(ob(n)) for n in names}
    seen = [(L.max_seq(), dump())]

    def op(label, fn):
        fn()
        bpy.ops.ed.undo_push(message=label)
        L.tick_like(label)
        if L.max_seq() == seen[-1][0]:
            say("NOSTEP", label, "")
        seen.append((L.max_seq(), dump()))

    def at(i, note=""):
        n = count()
        L.goto_after(seen[i][0])
        got = dump()
        for path, w, g in diff(seen[i][1], got):
            say(path, w, g, f"@{i}{note}")
        L.tick_like("idle")
        if count() != n:
            say("STEPS CHANGED BY A JUMP", n, count(), f"@{i}{note}")

    if mode == "together":
        op("Delete all", lambda: delete(names, how))
    else:
        for n in names:
            op(f"Delete {n}", lambda: delete([n], how))
    if mode == "taken":
        op("New ones", lambda: [cube(n, 9.0) for n in names])
    if mode == "undo":
        bpy.ops.ed.undo()
        L.tick_like("after undo")
        for path, w, g in diff(seen[-2][1], dump()):
            say(path, w, g, "@ctrlz")
        at(0, "u")
        at(len(seen) - 1, "u")
    if mode == "reopen":
        f = os.path.join(tempfile.mkdtemp(), "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f)
        bpy.ops.wm.open_mainfile(filepath=f)
    if mode == "bring":
        for n in names[1:] + names[:1]:
            datarec.bring_back(uids[n])
        for path, w, g in diff(seen[0][1], dump()):
            say(path, w, g, "@brought")
        return
    if mode == "twice":
        at(0)
        del seen[1:]
        for n in names:
            op(f"Again {n}", lambda: delete([n], how))
    order = list(range(len(seen)))
    for i in order[::-1] + order[1:] + [0]:
        at(i)


RUNS = [("op", "walk"), ("op", "together"), ("op", "reopen"), ("op", "undo"), ("op", "taken"), ("op", "bring"),
        ("purge", "walk"), ("purge", "twice"), ("purge", "bring"), ("data", "walk"), ("data", "together"),
        ("data", "reopen"), ("data", "undo"), ("data", "bring")]


def check(case):
    found: dict = {}
    for how, mode in RUNS:
        def say(path, w, g, where=""):
            key = re.sub(r"\[\d+\]", "[]", path)
            e = found.setdefault(key, (repr(w)[:70], repr(g)[:70], []))
            if f"{how}.{mode}{where}" not in e[2]:
                e[2].append(f"{how}.{mode}{where}")
        try:
            play(*CASES[case], how, mode, say)
        except Exception as x:
            line = traceback.extract_tb(x.__traceback__)[-1]
            say(f"EXC {type(x).__name__} {str(x)[:90]} {os.path.basename(line.filename)}:{line.lineno}", "", "")
    # the runner shows the last 30 lines, stderr after stdout: one line per case
    return "DIFFS " + case + " ## " + " ## ".join(
        f"{p[-110:]} | {w} | {g} | {len(at)}x {' '.join(at[:6])}".replace("\n", " ")
        for p, (w, g, at) in sorted(found.items(), key=lambda kv: -len(kv[1][2]))[:60])


if __name__ == "__main__":
    lines = [check(c) for c in CASES]
    sys.stdout.flush()
    print("\n".join(lines), file=sys.stderr, flush=True)
    os._exit(1 if any(" | " in x for x in lines) else 0)
