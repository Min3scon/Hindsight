"""one-number probe: which writable properties of one struct share a number. Args: mods | cons | data | nodes | scene
Prints RESULT version part Struct: a->b,c   (R: = Hindsight's record of the datablock changes under that name)."""
import os, re, sys
sys.path[:0] = [os.environ["HS_W"], os.environ["HS_ENG"]]
import bpy
D, C, V = bpy.data, bpy.context, bpy.app.version_string[:3]
what = sys.argv[1]
def say(*x): print("RESULT", V, what, *x, flush=True)
rec = None
try:
    from hindsight.bl import datarec
    from hindsight.bl.adapters.settings import value_changed
    def rec(idb):
        value_changed(idb); return dict(flat(datarec.capture(idb)))
except Exception as e: say("no recorder", str(e)[:100])
def flat(v, p=""):
    if isinstance(v, dict):
        for k, x in v.items(): yield from flat(x, p + "/" + str(k))
    elif isinstance(v, (list, tuple)) and len(v) < 400 and any(isinstance(x, (dict, list, tuple)) for x in v):
        for i, x in enumerate(v): yield from flat(x, p + "/" + str(i))
    else: yield p, repr(v)
SKIP = {"type", "frame_current", "frame_set", "frame_float", "engine", "is_active", "use_nodes", "mode", "rotation_mode", "ui_type", "bl_idname"}
done = set()
def val(x, p):
    v = getattr(x, p.identifier)
    if p.identifier.startswith("matrix"): return tuple(map(tuple, v))
    return tuple(v) if getattr(p, "is_array", False) else v
def test(x, idb):
    ps = [p for p in x.bl_rna.properties if p.type in ("FLOAT", "INT", "BOOLEAN", "ENUM") and p.identifier not in SKIP]
    def read():
        o = {}
        for p in ps:
            try: o[p.identifier] = val(x, p)
            except Exception: pass
        return o
    found = []
    ro = {p.identifier for p in ps if p.is_readonly}
    for p in ps:
        n = p.identifier
        if p.is_readonly or not p.is_animatable or n.startswith("matrix"): continue
        try:
            was = read(); v = was[n]
            if p.type == "ENUM":
                news = [k for k in p.enum_items.keys() if k != v][:2] if isinstance(v, str) else []
            elif p.type == "BOOLEAN": news = [tuple(not q for q in v) if isinstance(v, tuple) else not v]
            else:
                lo, hi = p.hard_min, p.hard_max; s = 0.125 if p.type == "FLOAT" else 1
                new = lambda q, k: q + s * k if q + s * k <= hi else q - s * k
                news = [tuple(new(q, k) for q in v) if isinstance(v, tuple) else new(v, k) for k in (1, 2)]
            sets = []
            for w in news:
                setattr(x, n, w); now = read(); sets.append({k for k in now if k != n and now[k] != was.get(k)}); setattr(x, n, v)
                left = {k: z for k, z in read().items() if z != was.get(k)}
                for k, z in left.items():
                    if k not in ro and k != n: setattr(x, k, was[k])
            both = set.intersection(*sets) if sets else set(); some = set.union(*sets) - both if sets else set()
            names = [k for k in sorted(both) if k not in ro]
            if names or some - ro:
                t = p.type[0].lower() + ":" + n + "->" + ",".join(names) + ("  once:" + ",".join(sorted(some - ro)) if some - ro else "")
                if rec and names:
                    try:
                        a = rec(idb); setattr(x, n, news[0]); b = rec(idb); setattr(x, n, v)
                        t += "  R:" + ",".join(sorted({re.split("[/.]", k)[-1] for k in a.keys() | b.keys() if a.get(k) != b.get(k)}))[:90]
                    except Exception as e: t += "  R ERR " + str(e)[:60]
                found.append(t)
        except Exception: pass
    if found: say(x.bl_rna.identifier + ":", " | ".join(found)[:700])
def walk(x, idb, d=0):
    if x is None or d > 4: return
    k = x.bl_rna.identifier
    if k in done: return
    done.add(k); test(x, idb)
    for p in x.bl_rna.properties:
        if p.identifier in ("rna_type", "bl_rna", "id_data", "library", "asset_data", "original", "override_library", "preview", "animation_data") or p.type not in ("POINTER", "COLLECTION"): continue
        try:
            y = getattr(x, p.identifier)
            for z in ([y] if p.type == "POINTER" else list(y)[:200]):
                if z is None or isinstance(z, bpy.types.ID) and p.identifier not in ("node_tree", "shape_keys", "compositing_node_group"): continue
                walk(z, z if isinstance(z, bpy.types.ID) else idb, d + 1)
        except Exception: pass
me = D.meshes.new("am"); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
ob = D.objects.new("A", me); C.scene.collection.objects.link(ob); C.view_layer.update()
def nodes(nt, idb, starts):
    for n in dir(bpy.types):
        if n.startswith(starts) and "Group" not in n and "Output" not in n and "Input" not in n[-5:]:
            try: nt.nodes.new(n)
            except Exception: pass
    done.add(nt.bl_rna.identifier)
    for n in list(nt.nodes): walk(n, idb)
if what == "mods":
    skip = {"FLUID", "OCEAN", "NODES", "SOFT_BODY", "CLOTH", "COLLISION", "DYNAMIC_PAINT", "EXPLODE", "PARTICLE_SYSTEM", "SURFACE"}
    for t in bpy.types.Modifier.bl_rna.properties["type"].enum_items.keys():
        if t in skip or "GREASE" in t or "LINEART" in t: continue
        try: m = ob.modifiers.new(t, t)
        except Exception: continue
        if m: say("at", t) if t == "ARRAY" else None; walk(m, ob)
elif what == "cons":
    ar = D.armatures.new("ar"); ao = D.objects.new("AO", ar); C.scene.collection.objects.link(ao); C.view_layer.objects.active = ao
    bpy.ops.object.mode_set(mode="EDIT"); ar.edit_bones.new("b").tail = (0, 0, 1); bpy.ops.object.mode_set(mode="OBJECT")
    for owner in (ob, ao.pose.bones[0]):
        for t in bpy.types.Constraint.bl_rna.properties["type"].enum_items.keys():
            try: c = owner.constraints.new(t)
            except Exception: continue
            if c: walk(c, owner.id_data)
    walk(ao.pose.bones[0], ao); walk(ar, ar); walk(ob, ob)
elif what == "data":
    cam = D.cameras.new("c"); cam.background_images.new(); walk(cam, cam)
    for fit in ("HORIZONTAL", "VERTICAL"):
        cam.sensor_fit = fit; done.discard("Camera"); say("sensor_fit", fit); walk(cam, cam)
    for t in ("POINT", "SUN", "SPOT", "AREA"): walk(l := D.lights.new(t, t), l)
    for t in ("CURVE", "FONT", "SURFACE"):
        c = D.curves.new(t, t)
        if t == "CURVE":
            for k in ("BEZIER", "POLY"): c.splines.new(k)
        walk(c, c)
    ob.shape_key_add(name="Basis"); ob.shape_key_add(name="K"); walk(me.shape_keys, me.shape_keys); done.discard("ShapeKey"); walk(me.shape_keys.key_blocks[1], me.shape_keys)
    b = D.metaballs.new("b"); b.elements.new(); walk(b, b)
    for x in (D.speakers.new("s"), D.lattices.new("l"), D.worlds.new("w"), D.materials.new("m"), D.volumes.new("v"), D.images.new("i", 4, 4), D.lightprobes.new("lp", "SPHERE") if V != "4.0" else None, me, D.particles.new("p"), D.linestyles.new("ls"), D.textures.new("t", "CLOUDS"), D.collections.new("k")): walk(x, x)
    m2 = D.materials.new("gp"); D.materials.create_gpencil_data(m2); walk(m2.grease_pencil, m2)
elif what == "nodes":
    m = D.materials.new("m"); m.use_nodes = True; nodes(m.node_tree, m, ("ShaderNode",))
    g = D.node_groups.new("G", "GeometryNodeTree"); nodes(g, g, ("GeometryNode", "FunctionNode"))
    c = D.node_groups.new("CC", "CompositorNodeTree"); nodes(c, c, ("CompositorNode",))
elif what == "scene":
    bpy.ops.mesh.primitive_cube_add(); bpy.ops.rigidbody.world_add(); bpy.ops.rigidbody.object_add()
    walk(C.object.rigid_body, C.object); walk(C.scene, C.scene)
say("END", len(done), "structs")
sys.stdout.flush(); os._exit(0)
