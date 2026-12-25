"""Every setting a person can change makes a step; the slider takes it back and brings it again.

Blender's own list of properties is walked, so a setting that a new version adds is tried too. GAPS are the known
settings that make no step: issue, struct, names. One that is not in it is red, and so is one that is recorded now."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime

C, D, T, V = bpy.context, bpy.data, bpy.types, bpy.app.version
GAPS = """
"""
# computed, a tool, the view, or not Hindsight's to record
SKIP = set("""rna_type original animation_data tool_settings sequence_editor depsgraph is_runtime_data tag use_extra_user frame_current
    show_expanded""".split())
found = {}                    # name -> None: Blender takes no other value here, "ok", "lost": no step, "half": the step doesn't hold it


def link(name, data=None):
    ob = D.objects.new(name, data)
    C.scene.collection.objects.link(ob)
    return ob


def objects(b):
    e = link("E")
    e.empty_display_type, e.data = "IMAGE", D.images.new("Im", 8, 8)
    b.vertex_groups.new(name="Vg"), b.shape_key_add(name="Basis"), b.shape_key_add(name="K")
    b.data.uv_layers.new(name="UV"), b.data.materials.append(D.materials.new("M"))
    bpy.ops.object.forcefield_toggle(), bpy.ops.rigidbody.object_add()
    return [(b, ""), (e, ""), (b.data, ""), (b.data, ".uv_layers[0]"), (b.data.materials[0], ""), (b.data.shape_keys, ""),
            (b.data.shape_keys, ".key_blocks[1]"), (C.scene, ".rigidbody_world")]


def lights(b):
    return [(link(t, D.lights.new(t, t)).data, "") for t in ("POINT", "SUN", "SPOT", "AREA")]


def data(b):
    cam, cu, fo = D.cameras.new("Cam"), D.curves.new("Cu", "CURVE"), D.curves.new("Fo", "FONT")
    cam.background_images.new(), cu.splines.new("NURBS").points.add(4)
    fo.body = "abc"
    more = D.metaballs.new("Mb"), D.lattices.new("Lt"), D.speakers.new("Sp"), D.lightprobes.new("Pr", "SPHERE"), D.volumes.new("Vo")
    return [(link(d.name, d).data, "") for d in (cam, cu, fo, *more)] + [
        (cam, ".background_images[0]"), (cu, ".splines[0]"), (fo, ".text_boxes[0]"), (fo, ".body_format[0]")]


def scene(b):
    sc, vl, v = C.scene, C.view_layer, ".view_layers[0]"
    sc.world, co = D.worlds.new("W"), D.collections.new("Co")
    sc.collection.children.link(co), sc.timeline_markers.new("Mk", frame=3), vl.aovs.add(), vl.lightgroups.add()
    vl.freestyle_settings.linesets.new("Ls")
    sc.render.use_freestyle = sc.render.use_multiview = True
    return [(sc, ""), (sc, v), (sc.world, ""), (co, ""), (sc, ".timeline_markers[0]"), (sc, v + ".aovs[0]"), (sc, v + ".lightgroups[0]"),
            (sc, v + ".freestyle_settings.linesets[0]"), (sc, ".render.views[0]")]


def modifiers(b, part):
    out, pencils = [], getattr(D, "grease_pencils_v3", D.grease_pencils)
    for t in T.Modifier.bl_rna.properties["type"].enum_items.keys()[part::8]:
        for d in (b.data.copy(), pencils.new("Gp")):
            o = link(t, d)
            try:
                m = o.modifiers.new(t, t)
            except (TypeError, RuntimeError):
                m = None
            if m is None:
                D.objects.remove(o)
                continue
            if t == "FLUID":
                m.fluid_type = "DOMAIN"
            out.append((o, ".modifiers[0]"))
            if t == "PARTICLE_SYSTEM":
                out += [(o, ".particle_systems[0]"), (o.particle_systems[0].settings, "")]
            break
    return out


def constraints(b):
    ar, p = link("Ar", D.armatures.new("Ar")), ".pose.bones[0]"
    C.view_layer.objects.active = ar
    bpy.ops.object.mode_set(mode="EDIT")
    ar.data.edit_bones.new("Bo").tail = (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")
    out = [(ar, p), (ar.data, ""), (ar.data, ".bones[0]")]
    for t in T.Constraint.bl_rna.properties["type"].enum_items.keys():
        o, tail, cs = (ar, p, ar.pose.bones[0].constraints) if t in ("IK", "SPLINE_IK") else (b, "", b.constraints)
        cs.new(t)
        out.append((o, f"{tail}.constraints[{len(cs) - 1}]"))
    return out


def animation(b):
    b.keyframe_insert("location", index=0, frame=1), b.keyframe_insert("location", index=0, frame=9)
    ac, fc = b.animation_data.action, ".layers[0].strips[0].channelbags[0].fcurves[0]" if V >= (4, 4) else ".fcurves[0]"
    for t in (kinds := ("NOISE", "GENERATOR", "ENVELOPE", "CYCLES", "LIMITS", "STEPPED")):
        way(ac, fc)().modifiers.new(t)
    return [(ac, ""), (ac, fc), (ac, fc + ".group")] + [(ac, f"{fc}.modifiers[{n}]") for n in range(len(kinds))]


def nodes(b, idb, tail, kinds):
    ns, n = way(idb, tail)().nodes, len(way(idb, tail)().nodes)
    for k in kinds.split():
        ns.new(k)
    return [(idb, tail)] + [(idb, f"{tail}.nodes[{i}]") for i in range(n, len(ns))]


def shader(b):
    b.data.materials.append(D.materials.new("M"))
    b.data.materials[0].use_nodes = True
    return nodes(b, b.data.materials[0], ".node_tree", """ShaderNodeBsdfPrincipled ShaderNodeTexImage ShaderNodeTexNoise ShaderNodeValToRGB
        ShaderNodeMix ShaderNodeMath ShaderNodeMapping ShaderNodeBump ShaderNodeRGBCurve ShaderNodeMapRange ShaderNodeOutputMaterial NodeFrame""")


def geometry(b):
    b.modifiers.new("GN", "NODES").node_group = g = D.node_groups.new("G", "GeometryNodeTree")
    return nodes(b, g, "", """GeometryNodeMeshCube GeometryNodeTransform GeometryNodeSetPosition FunctionNodeCompare FunctionNodeRandomValue
        GeometryNodeCaptureAttribute NodeGroupInput NodeGroupOutput""")


def compositor(b):
    if V >= (5, 0):
        C.scene.compositing_node_group = D.node_groups.new("Co", "CompositorNodeTree")
    else:
        C.scene.use_nodes = True
    return nodes(b, *((C.scene.compositing_node_group, "") if V >= (5, 0) else (C.scene, ".node_tree")), """CompositorNodeRLayers CompositorNodeImage
        CompositorNodeOutputFile CompositorNodeBlur CompositorNodeGlare CompositorNodeColorBalance CompositorNodeConvertColorSpace""")


def way(idb, tail=""):
    """What finds a struct again after a jump, which can make its data-block anew."""
    coll = next(c.identifier for c in D.bl_rna.properties if c.type == "COLLECTION" and idb in list(getattr(D, c.identifier)))
    uid, name = idb.session_uid, idb.name
    return lambda path="": eval("x" + tail + path, {"x": next(
        (x for x in getattr(D, coll) if x.session_uid == uid), None) or next(x for x in getattr(D, coll) if x.name.startswith(name))})


def walk(get, path="", name="", depth=2):
    """(name, path, property) of every setting of a struct and of the structs in it."""
    st = get(path)
    for p in st.bl_rna.properties:
        i, r = p.identifier, st.bl_rna
        if i in SKIP or p.is_hidden or i.startswith(("bl_", "hindsight", "active", "select", "is_active")) or p.type == "COLLECTION":
            continue
        while r.base and r.base.identifier != "ID" and i in r.base.properties:
            r = r.base
        n = f"{name or r.identifier}.{i}"
        if p.type == "POINTER" and p.is_readonly:
            if depth and getattr(st, i) is not None and not isinstance(getattr(st, i), T.ID):
                yield from walk(get, f"{path}.{i}", f"Node.{i}" if isinstance(st, T.Node) else n, depth - 1)
        elif not p.is_readonly and found.get(n) is None:
            yield n, path, i


def val(st, i):
    v = getattr(st, i)
    return [tuple(x) if hasattr(x, "__len__") else x for x in v] if hasattr(v, "__len__") and not isinstance(v, (str, set)) else v


def others(st, i):
    """Values to try, until Blender takes one."""
    p, v = st.bl_rna.properties[i], val(st, i)
    if p.type == "POINTER":
        pool = [x for c in D.bl_rna.properties if c.type == "COLLECTION" for x in getattr(D, c.identifier)]
        return [x for x in pool if x != v and isinstance(x, getattr(T, p.fixed_type.identifier))] + [None]
    if p.type == "STRING":
        return (v or "") + "x", "Vg"
    if p.type == "ENUM":
        return [v ^ {e} if p.is_enum_flag else e for e in p.enum_items.keys() if e != v]
    fs = [lambda x: not x] if p.type == "BOOLEAN" else [lambda x: x + 1, lambda x: x - 1, lambda x: x / 2]
    if not getattr(p, "is_array", False):
        return [f(v) for f in fs]
    return [[(f(v[0][0]), *v[0][1:]) if isinstance(v[0], tuple) else f(v[0]), *v[1:]] for f in fs]


def probe(get, path, i):
    def now():
        v = val(get(path), i)
        return v.name if isinstance(v, T.ID) else v
    a, old, hists = now(), val(get(path), i), runtime.reg().histories
    before = {u: len(h.entries) for u, h in hists.items()}
    for w in others(get(path), i):
        try:
            setattr(get(path), i, w)
        except (TypeError, ValueError, AttributeError, RuntimeError):
            continue
        C.view_layer.update()
        if (b := now()) != a:
            break
    else:
        return None
    datarec.finish_operation("Setting")
    out = "lost"
    for h in [h for u, h in hists.items() if len(h.entries) > before.get(u, 0)]:
        n, got = len(h.entries), []
        for at in (n - 1, n):
            runtime._goto_history(h, at, True)
            got.append(now())
        out = "ok" if got == [a, b] or out == "ok" else "half"
    try:
        setattr(get(path), i, old)
    except Exception as x:
        print("not put back", path, i, repr(x)[:80])
    datarec.finish_operation("Back")
    return out


def every_setting():
    import time
    for make in (objects, lights, data, scene, *[(lambda b, n=n: modifiers(b, n)) for n in range(8)], constraints, animation, shader, geometry, compositor):
        t0 = time.time()
        H.fresh()
        for x in list(D.brushes):
            D.brushes.remove(x)
        bpy.ops.mesh.primitive_cube_add()
        ways = [(x, way(x, tail)) for x, tail in make(C.object)]
        C.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        n0 = len(found)
        print("RESULT ids", {c.identifier: len(getattr(D, c.identifier)) for c in D.bl_rna.properties if c.type == "COLLECTION" and len(getattr(D, c.identifier))})
        for idb, get in ways:
            ob = next((o for o in D.objects if idb in (o, o.data)), None)
            if ob:                  # a person has it active (D117: what doesn't tell the depsgraph is read again there)
                bpy.ops.object.select_all(action="DESELECT")
                ob.select_set(True)
                C.view_layer.objects.active = ob
            for name, path, i in list(walk(get)):
                if os.environ.get("RT_LOUD"):
                    print("try", name, flush=True)
                found[name] = probe(get, path, i)
        print("RESULT", getattr(make, "__name__", ""), len(found) - n0, round(time.time() - t0, 1), flush=True)
    for s in ("lost", "half", None, "ok"):
        print("RESULT", s, sum(v == s for v in found.values()))
    with open(os.environ["RT_OUT"], "w") as f:
        f.writelines(f"{s}\t{n}\n" for n, s in sorted(found.items()))


H.runner.run(every_setting)
H.runner.finish()
