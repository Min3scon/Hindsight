"""Every setting a person can change makes a step; the slider takes it back and brings it again.

Blender's own list of properties is walked, so a setting that a new version adds is tried too. Many are changed at once,
each on an object of its own: one tick, and each must have a step in its own history. every_setting_gaps.txt has the known
settings that make no step. One that is not in it is red, and so is one that is recorded now."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import functools
import time
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime

C, D, T, V = bpy.context, bpy.data, bpy.types, bpy.app.version
ROUNDS = 12                   # a block with more settings than this gets copies
# not a person's setting, or not Hindsight's to record: why, then the names (of any struct, or of one)
SKIP = {n: why for why, names in {
    "tool": "tool_settings", "view": "show_expanded show_expanded_graph", "time": "frame_current Scene.frame_float Scene.frame_subframe",
    "status": "is_runtime_data tag use_extra_user is_valid set_inverse_pending", "typing": "TextCurve.edit_format",
    "active": "Material.paint_active_slot PointCache.index", "separate": "animation_data sequence_editor",
    "computed": "rna_type depsgraph Object.dimensions Object.matrix_local Object.matrix_world",
    "twice": "original interop_id Action.frame_range Node.location_absolute PoseBone.bone ParticleSystemModifier.particle_system Key.reference_key "
             "FieldSettings.linear_drag FieldSettings.guide_minimum FieldSettings.quadratic_drag FieldSettings.inflow FieldSettings.rest_length "
             "FieldSettings.use_object_coords FieldSettings.use_2d_force "      # strength (2), harmonic_damping, flow, size, use_global_coords, use_multiple_springs
             "Object.use_mesh_mirror_x Object.use_mesh_mirror_y Object.use_mesh_mirror_z CameraBackgroundImage.show_on_foreground "
             "SceneRenderView.camera_suffix",      # Mesh.use_mirror_*, display_depth, file_suffix
    "unseen": "FieldSettings.use_root_coords " + " ".join(f"{x}.point_cache.{i}" for i in ("use_external", "filepath")      # only particles show them
                                                          for x in ("ClothModifier", "SoftBodyModifier", "Scene.rigidbody_world")),
    "crash": "FluidDomainSettings.use_noise FluidDomainSettings.cache_type",      # Blender's own, only in the bpy module
}.items() for n in names.split()}
ONLY = {n: names.split() for n, names in {        # Blender has more settings here than its interface shows: these are the shown ones
    "ParticleSystem.cloth.": """settings collision_settings air_damping bending_damping bending_stiffness density_strength density_target
        internal_friction mass pin_stiffness quality voxel_cell_size collection collision_quality distance_min impulse_clamp""",
    "ParticleSettings.force_field_": """force_field_1 force_field_2 type strength size flow harmonic_damping apply_to_location apply_to_rotation noise seed use_global_coords use_multiple_springs use_gravity_falloff use_absorption
        wind_factor z_direction falloff_power use_min_distance distance_min use_max_distance distance_max""",
}.items()}
found = {}                    # name -> None: Blender keeps no other value here, "ok", "lost": no step, "half": the step doesn't hold it


def link(name, data=None):
    ob = D.objects.new(name, data)
    C.scene.collection.objects.link(ob)
    return ob


def cube(name="Cube"):
    me = D.meshes.new(name)
    me.from_pydata([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6)])
    return link(name, me)


def mesh():
    b = C.view_layer.objects.active = cube()
    b.vertex_groups.new(name="Vg"), b.shape_key_add(name="Basis"), b.shape_key_add(name="K")
    b.data.uv_layers.new(name="UV"), b.data.materials.append(D.materials.new("M"))
    bpy.ops.rigidbody.object_add()
    return [(b, ""), (b.data, ""), (b.data, ".uv_layers[0]"), (b.data.materials[0], ""), (b.data.shape_keys, ""), (b.data.shape_keys, ".key_blocks[1]")]


def field():
    e = C.view_layer.objects.active = link("E")
    bpy.ops.object.forcefield_toggle()
    return [(e, "")]


def camera():
    c = link("Cam", D.cameras.new("Cam")).data
    c.background_images.new()
    return [(c, ""), (c, ".background_images[0]")]


def curve():
    c = link("Cu", D.curves.new("Cu", "CURVE")).data
    c.splines.new("NURBS").points.add(4)
    return [(c, ""), (c, ".splines[0]")]


def text():
    c = link("Fo", D.curves.new("Fo", "FONT")).data
    c.body = "abc"
    return [(c, ""), (c, ".text_boxes[0]"), (c, ".body_format[0]")]


def plain(coll, *kind):
    return lambda: [(link(coll, getattr(D, coll).new(coll, *kind)).data, "")]


def modifier(t):
    def make():
        for new in (lambda: cube(t), lambda: link(t, getattr(D, "grease_pencils_v3", D.grease_pencils).new("Gp"))):
            o = new()
            try:
                m = o.modifiers.new(t, t)
            except (TypeError, RuntimeError):
                m = None
            if m is None:
                D.objects.remove(o)
                continue
            if t == "FLUID":
                m.fluid_type = "DOMAIN"
            if t == "PARTICLE_SYSTEM":       # only hair with dynamics has cloth settings
                o.particle_systems[0].settings.type, o.particle_systems[0].use_hair_dynamics = "HAIR", True
            more = [(o, ".particle_systems[0]"), (o.particle_systems[0].settings, "")] if t == "PARTICLE_SYSTEM" else []
            return [(o, ".modifiers[0]"), *more]
        return []
    return make


def armature():
    ar = C.view_layer.objects.active = link("Ar", D.armatures.new("Ar"))
    bpy.ops.object.mode_set(mode="EDIT")
    ar.data.edit_bones.new("Bo").tail = (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")
    return [(ar, ".pose.bones[0]"), (ar.data, ""), (ar.data, ".bones[0]")]


def constraint(t):
    def make():
        o, tail = armature()[0] if t in ("IK", "SPLINE_IK") else (cube(t), "")
        (o.pose.bones[0] if tail else o).constraints.new(t)
        return [(o, tail + ".constraints[0]")]
    return make


def fcurve(t=None):
    def make():
        b = cube()
        b.keyframe_insert("location", index=0, frame=1, group="Gr"), b.keyframe_insert("location", index=0, frame=9)
        ac, fc = b.animation_data.action, ".layers[0].strips[0].channelbags[0].fcurves[0]" if V >= (4, 4) else ".fcurves[0]"
        if t:
            way(ac, fc)().modifiers.new(t)
        return [(ac, fc + ".modifiers[0]")] if t else [(ac, ""), (ac, fc), (ac, fc + ".group")]
    return make


def node(kind):
    def make():
        b = cube()
        if kind.startswith("Shader") or kind == "NodeFrame":
            b.data.materials.append(D.materials.new("M"))
            idb, tail = b.data.materials[0], ".node_tree"
            idb.use_nodes = True
        else:
            b.modifiers.new("GN", "NODES").node_group = idb = D.node_groups.new("G", "GeometryNodeTree")
            tail = ""
        ns = way(idb, tail)().nodes
        ns.new(kind)
        return [(idb, tail), (idb, f"{tail}.nodes[{len(ns) - 1}]")]
    return make


def scene():
    sc, vl, v = C.scene, C.view_layer, ".view_layers[0]"
    sc.world, co = D.worlds.new("W"), D.collections.new("Co")
    sc.collection.children.link(co), sc.timeline_markers.new("Mk", frame=3), vl.aovs.add(), vl.lightgroups.add()
    vl.freestyle_settings.linesets.new("Ls"), bpy.ops.rigidbody.world_add()
    sc.render.use_freestyle = sc.render.use_multiview = True
    return [(sc, ""), (sc, v), (sc.world, ""), (co, ""), (sc, ".timeline_markers[0]"), (sc, v + ".aovs[0]"), (sc, v + ".lightgroups[0]"),
            (sc, v + ".freestyle_settings.linesets[0]"), (sc, ".render.views[0]")]


def compositor():
    if V >= (5, 0):
        idb = C.scene.compositing_node_group = D.node_groups.new("Co", "CompositorNodeTree")
    else:
        idb, C.scene.use_nodes = C.scene, True
    tail = "" if V >= (5, 0) else ".node_tree"
    ns = way(idb, tail)().nodes
    n = len(ns)
    for k in """CompositorNodeRLayers CompositorNodeImage CompositorNodeOutputFile CompositorNodeBlur CompositorNodeGlare
            CompositorNodeColorBalance CompositorNodeConvertColorSpace""".split():
        ns.new(k)
    return [(idb, tail)] + [(idb, f"{tail}.nodes[{i}]") for i in range(n, len(ns))]


def kinds(struct):
    return getattr(T, struct).bl_rna.properties["type"].enum_items.keys()


GROUPS = {                    # scenes of blocks; a scene and its compositor are there once, so they change one setting at a time
    "data": [mesh, field, camera, curve, text, *[plain("lights", t) for t in ("POINT", "SUN", "SPOT", "AREA")], plain("metaballs"),
             plain("lattices"), plain("speakers"), plain("lightprobes", "SPHERE"), plain("volumes")],
    "modifiers": [modifier(t) for t in kinds("Modifier") if t != "FLUID"],
    "fluid": [modifier("FLUID")],      # in a process of its own
    "constraints": [armature, *[constraint(t) for t in kinds("Constraint")]],
    "animation": [fcurve(), *[fcurve(t) for t in ("NOISE", "GENERATOR", "ENVELOPE", "CYCLES", "LIMITS", "STEPPED")]],
    "nodes": [node(k) for k in """ShaderNodeBsdfPrincipled ShaderNodeTexImage ShaderNodeTexNoise ShaderNodeValToRGB ShaderNodeMix ShaderNodeMath
        ShaderNodeMapping ShaderNodeBump ShaderNodeRGBCurve ShaderNodeMapRange ShaderNodeOutputMaterial NodeFrame GeometryNodeMeshCube
        GeometryNodeTransform GeometryNodeSetPosition FunctionNodeCompare FunctionNodeRandomValue GeometryNodeCaptureAttribute NodeGroupInput
        NodeGroupOutput""".split()],
    "scene": [scene], "compositor": [compositor]}


def way(idb, tail=""):
    """What finds a struct again after a jump, which can make its data-block anew."""
    coll = next(c.identifier for c in D.bl_rna.properties if c.type == "COLLECTION" and idb in list(getattr(D, c.identifier)))
    uid, name = idb.session_uid, idb.name
    return lambda path="": eval("x" + tail + path, {"x": next((x for x in getattr(D, coll) if x.session_uid == uid), None)
                                                    or next(x for x in getattr(D, coll) if x.name in (name, name + "x"))})


def walk(get, path="", name="", depth=2):
    """(name, path, property) of every setting of a struct and of the structs in it."""
    st = get(path)
    for p in st.bl_rna.properties:
        i, r = p.identifier, st.bl_rna
        if p.is_hidden or i.startswith(("bl_", "hindsight", "active", "select", "is_active")) or p.type == "COLLECTION":
            continue
        while r.base and r.base.identifier != "ID" and i in r.base.properties:
            r = r.base
        if i in SKIP or f"{r.identifier}.{i}" in SKIP:
            continue
        n = f"{name or r.identifier}.{i}"
        if n in SKIP or any(n.startswith(start) and i not in shown for start, shown in ONLY.items()):
            continue
        if p.type == "POINTER" and p.is_readonly:
            if depth and getattr(st, i) is not None and not isinstance(getattr(st, i), T.ID):
                yield from walk(get, f"{path}.{i}", f"Node.{i}" if isinstance(st, T.Node) else n, depth - 1)
        elif not p.is_readonly and found.get(n) is None:
            yield n, path, i


def val(st, i):
    v = getattr(st, i)
    if isinstance(v, T.ID):
        return v.name
    return [tuple(x) if hasattr(x, "__len__") else x for x in v] if hasattr(v, "__len__") and not isinstance(v, (str, set)) else v


def others(st, i):
    """Values to try, until Blender keeps one."""
    p, v = st.bl_rna.properties[i], val(st, i)
    if p.type == "POINTER":
        return [x for x in sorted(blocks(), key=lambda x: x.name) if x != getattr(st, i) and isinstance(x, getattr(T, p.fixed_type.identifier))][:9] + [None]
    if p.type == "STRING":
        return (v or "") + "x", "Vg"
    if p.type == "ENUM":
        return [v ^ {e} if p.is_enum_flag else e for e in p.enum_items.keys() if e != v]
    fs = [lambda x: not x] if p.type == "BOOLEAN" else [lambda x: x + 1, lambda x: x - 1, lambda x: x / 2]
    if not getattr(p, "is_array", False) or not v:
        return [f(v) for f in fs] if not hasattr(v, "__len__") else []
    return [[(f(v[0][0]), *v[0][1:]) if isinstance(v[0], tuple) else f(v[0]), *v[1:]] for f in fs]


def put(st, i, w):
    try:
        setattr(st, i, w)
        return True
    except (TypeError, ValueError, AttributeError, RuntimeError):
        return False


def blocks():
    return {x for c in D.bl_rna.properties if c.type == "COLLECTION" for x in getattr(D, c.identifier) if isinstance(x, T.ID)}


def settle():
    C.view_layer.update()


def alone():
    """An update after each fluid domain. When one update rebuilds several, Blender aborts at random, without Hindsight too
    (Manta::Error "can't clean grid cache, some grids are still in use")."""
    if "fluid" in groups:
        settle()


def takes(get, path, i):
    """Which other value stays, in a Blender without Hindsight (None: it is computed, or there is nothing to choose)."""
    a, old = val(get(path), i), getattr(get(path), i)
    old = old if isinstance(old, T.ID) else a
    for k, w in enumerate(others(get(path), i)):
        if put(get(path), i, w):
            settle(), settle()
            stays = val(get(path), i) != a
            put(get(path), i, old), settle()
            if stays:
                return k if val(get(path), i) == a else None


def step(todo, label):
    """One tick, and the histories that got a step, with the place of that step."""
    before = {u: len(h.entries) for u, h in runtime.reg().histories.items()}
    datarec.finish_operation(label)
    return [(h, len(h.entries)) for u, h in runtime.reg().histories.items() if len(h.entries) > before.get(u, 0)]


def turn(todo):
    """One setting of each block changes, one tick; back and forward in each history; then all are put back."""
    def read():
        out = []
        for _name, get, path, i, _k in todo:
            try:
                out.append(val(get(path), i))
            except (AttributeError, StopIteration, IndexError):
                out.append("gone")
        return out
    a = read()
    if os.environ.get("RT_LOUD"):
        print("turn", *[t[0] for t in todo], flush=True)
    assert "gone" not in a, f"not there any more: {[t[0] for t, x in zip(todo, a) if x == 'gone']}"
    olds = [v if not isinstance(v := getattr(get(path), i), T.ID) else way(v) for _name, get, path, i, _k in todo]
    for _name, get, path, i, k in todo:
        put(get(path), i, others(get(path), i)[k])
        alone()
    settle()
    b, seen = read(), []
    steps = step(todo, "Setting")
    for back in (1, 0):
        for h, n in steps:
            runtime._goto_history(h, n - back, True)
            alone()
        seen.append(read())
    for (_name, get, path, i, _k), old, x in zip(todo, olds, a):
        put(get(path), i, old() if callable(old) else x)
        alone()
    settle()
    ok = 0
    for t, *vals in zip(todo, a, b, *seen):
        x, y, back, again = vals
        found[t[0]] = None if x == y else "ok" if (back, again) == (x, y) else "lost" if back == y else "half"
        ok += found[t[0]] == "ok"
    assert len(steps) >= ok <= len(step(todo, "Back")), f"{ok} settings of as many blocks share a step: {[t[0] for t in todo]}"


def try_all(group):
    t0 = time.time()

    def start(on):
        H.fresh(register=on)
        for x in [*D.brushes, *D.linestyles]:
            (D.brushes if isinstance(x, T.Brush) else D.linestyles).remove(x)
    start(False)
    queues = []
    for make in GROUPS[group]:
        made = [way(*x) for x in make()]
        settle()
        q = []
        for s, get in enumerate(made):
            for name, path, i in list(walk(get)):
                if os.environ.get("RT_LOUD"):
                    print("try", name, flush=True)
                k = takes(get, path, i)
                found[name] = None if k is None else "queued"
                if k is not None:
                    q.append((s, name, path, i, k))
        queues.append(q)
    t1 = time.time()
    start(True)
    once, turns = group in ("scene", "compositor"), []
    for make, q in zip(GROUPS[group], queues):
        for c in range(1 if once else -(-len(q) // ROUNDS)):
            have = make()
            settle()
            for r, (s, *rest) in enumerate(q if once else q[c * ROUNDS:(c + 1) * ROUNDS]):
                turns.extend([] for _ in range(r + 1 - len(turns)))
                turns[r].append((rest[0], way(*have[s]), *rest[1:]))
    settle()
    bpy.ops.object.select_all(action="SELECT")       # as a person has it (D117: what doesn't tell the depsgraph is read again there)
    L.track_all()
    datarec.finish_operation("set up")
    t2 = time.time()
    n = 0
    for todo in turns:
        turn(todo)
        n += len(todo)
    print("RESULT", group, n, "settings", len(turns), "turns", len(D.objects), "objects; alone", round(t1 - t0, 1), "set up", round(t2 - t1, 1),
          "turns", round(time.time() - t2, 1), flush=True)


def the_list():
    """every_setting_gaps.txt: issue, versions, start of the name, the rest of each name: "749 4.2-4.5 Node. mute hide"."""
    want = set()
    with open(os.path.join(os.path.dirname(__file__), "every_setting_gaps.txt")) as f:
        for _issue, versions, start, *names in (line.split() for line in f if line.strip() and line[0] != "#"):
            lo, hi = ([int(n) for n in x.split(".")] for x in versions.replace("+", "-99.0").split("-"))
            want |= {start + n for n in names if lo <= list(V[:2]) <= hi}
    got = {n for n, s in found.items() if s in ("lost", "half")}
    want, got = ({n for n in s if n.startswith("Fluid") == ("fluid" in groups)} for s in (want, got))     # the fluid process sees Modifier. names too
    print("RESULT", len(found), "settings,", len(got), "gaps")
    assert got == want, f"make no step and are not in the list: {sorted(got - want)}; take off the list: {sorted(want - got)}"


groups = os.environ.get("RT_GROUPS", " ".join(g for g in GROUPS if g != "fluid")).split()     # test_bl_every_setting_fluid.py has fluid
for g in groups:
    one = functools.partial(try_all, g)
    one.__name__ = g
    H.runner.run(one)
H.runner.run(the_list)
if os.environ.get("RT_OUT"):          # for making the list anew
    with open(os.environ["RT_OUT"], "w") as f:
        f.writelines(f"{s}\t{n}\n" for n, s in sorted(found.items()))
H.runner.finish()
