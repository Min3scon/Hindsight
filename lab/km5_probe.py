"""#944: at a frame change, does Blender name every animated datablock it plays in depsgraph.updates? (no add-on loaded)"""
import os, sys
import bpy
D, C = bpy.data, bpy.context
bpy.ops.wm.read_factory_settings(use_empty=True)
T = []          # name, datablock, path, value typed by hand


def anim(name, idb, path, a=1.0, b=2.0, hand=1.77):
    try:
        for f, v in ((1, a), (21, b)):
            idb.path_resolve(path)
            owner, _d, last = path.rpartition(".")
            if path.startswith("["):
                idb[path[2:-2]] = v
            else:
                setattr(idb.path_resolve(owner) if owner else idb, last, v)
            assert idb.keyframe_insert(path, frame=f)
        T.append((name, idb, path, hand))
    except Exception as e:
        print("RESULT skipped", name, repr(e)[:150])


def ob(name, data=None, col=None):
    o = D.objects.new(name, data)
    (col or C.scene.collection).objects.link(o)
    return o


def mesh(name):
    m = D.meshes.new(name)
    m.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    return m


def nodes(x):
    x.use_nodes = True
    n = x.node_tree.nodes.new("ShaderNodeMath"); n.name = "X"
    return x.node_tree


m = mesh("m"); o = ob("ob plain", m); o["p"] = 1.0
anim("object empty_display_size", ob("empty"), "empty_display_size")
anim("object custom value (nothing to see)", o, '["p"]')
anim("object pass_index-like constant keys", ob("const", m), "empty_display_size", 1.5, 1.5)
m["q"] = 1.0; anim("mesh custom value", m, '["q"]')
o.shape_key_add(name="Basis"); o.shape_key_add(name="A"); anim("shape keys", m.shape_keys, 'key_blocks["A"].value', 0.0, 1.0, 0.77)
o2 = ob("mod", mesh("m2")); o2.modifiers.new("W", "WAVE"); anim("modifier", o2, 'modifiers["W"].height')
c = ob("con", m).constraints.new("COPY_LOCATION"); c.name = "K"; c.target = o; anim("constraint", D.objects["con"], 'constraints["K"].influence', 0.0, 1.0, 0.77)
for n, d, p in (("light", D.lights.new("L", "POINT"), "energy"), ("camera", D.cameras.new("C"), "ortho_scale"), ("curve", D.curves.new("Cu", "CURVE"), "bevel_depth"),
                ("text", D.curves.new("Tx", "FONT"), "size"), ("metaball", D.metaballs.new("Mb"), "resolution"), ("speaker", D.speakers.new("Sp"), "pitch"),
                ("lattice", D.lattices.new("La"), '["q"]')):
    d["q"] = 1.0; ob(n, d); anim(n + " data", d, p)
ar = D.armatures.new("Ar"); a = ob("arm", ar); C.view_layer.objects.active = a
bpy.ops.object.mode_set(mode="EDIT"); b = ar.edit_bones.new("Bone"); b.tail = (0, 0, 1); bpy.ops.object.mode_set(mode="OBJECT")
a.pose.bones["Bone"].rotation_mode = "AXIS_ANGLE"
a.pose.bones["Bone"]["r"] = 1.0; anim("bone's custom value", a, 'pose.bones["Bone"]["r"]') if False else anim("bone", a, 'pose.bones["Bone"].bbone_rollin')
anim("armature data bone", ar, 'bones["Bone"].bbone_easein', 0.0, 1.0, 0.77)
mt = D.materials.new("M"); m.materials.append(mt); anim("material nodes", nodes(mt), 'nodes["X"].inputs[0].default_value')
anim("material itself", mt, "roughness", 0.1, 0.9, 0.77)
w = D.worlds.new("Wo"); C.scene.world = w; anim("world nodes", nodes(w), 'nodes["X"].inputs[0].default_value'); w["q"] = 1.0; anim("world itself", w, '["q"]')
g = D.node_groups.new("G", "GeometryNodeTree"); n = g.nodes.new("ShaderNodeMath"); n.name = "X"
o2.modifiers.new("GN", "NODES").node_group = g; anim("geometry nodes group", g, 'nodes["X"].inputs[0].default_value')
sg = D.node_groups.new("SG", "ShaderNodeTree"); n = sg.nodes.new("ShaderNodeMath"); n.name = "X"
mt.node_tree.nodes.new("ShaderNodeGroup").node_tree = sg; anim("shader group", sg, 'nodes["X"].inputs[0].default_value')
C.scene["q"] = 1.0; anim("scene", C.scene, '["q"]')
tx = D.textures.new("Te", "CLOUDS"); o2.modifiers.new("D", "DISPLACE").texture = tx; anim("texture", tx, "noise_scale", 0.1, 0.9, 0.77)
ps = D.particles.new("P"); anim("particle settings, unused", ps, "mass")
um = D.materials.new("U"); anim("material nobody uses", um, "roughness", 0.1, 0.9, 0.77)
hv = ob("hv", m); hv.hide_viewport = True; anim("object disabled", hv, "empty_display_size")
hs = ob("hs", m); anim("object hidden with H", hs, "empty_display_size"); hs.hide_set(True)
hl = ob("hl", D.lights.new("HL", "POINT")); anim("light of an object hidden with H", hl.data, "energy"); hl.hide_set(True)
cx = D.collections.new("Ex"); C.scene.collection.children.link(cx); ex = ob("ex", m, cx); anim("object excluded", ex, "empty_display_size")
C.view_layer.layer_collection.children["Ex"].exclude = True
pa = ob("par", m); ch = ob("child", m); ch.parent = pa; anim("parent", pa, "empty_display_size"); anim("child", ch, "empty_display_size")
C.view_layer.update()
got = {}


def post(_s, dg=None):
    got["ids"] = {i.original.session_uid for i in dg.ids}
    got["up"] = {u.id.original.session_uid for u in dg.updates}


bpy.app.handlers.frame_change_post.append(post)


def val(i, p):
    return i.path_resolve(p)


print("RESULT", bpy.app.version_string, len(T), "animated values")
bad = 0
for f, sub in ((2, 0), (3, 0), (3, 0), (30, 0), (31, 0), (4, 0.5), (-5, 0), (12, 0)):
    for by_hand in (True, False):
        want = {}
        if by_hand:
            for n, i, p, v in T:
                owner, _d, last = p.rpartition(".")
                if p.startswith("["):
                    i[p[2:-2]] = v
                else:
                    setattr(i.path_resolve(owner) if owner else i, last, v)
            C.view_layer.update()
        C.scene.frame_set(f if by_hand else f + 1, subframe=sub)
        for n, i, p, v in T:
            u, played = i.session_uid, abs(val(i, p) - v) > 1e-4
            listed, there = u in got["up"], u in got["ids"]
            if by_hand and played and not listed:
                bad += 1; print("RESULT MISSING played, not in updates:", f, n, "in ids", there)
            if by_hand and listed and not played:
                print("RESULT listed, not played:", f, n)
            if f == 2 and by_hand and not listed:
                print("RESULT not listed, not played" if not played else "RESULT not listed", n, "in ids", there)
            if not by_hand and there and not listed:
                print("RESULT quiet frame change, in ids, not in updates:", f + 1, n)
print("RESULT END probe: missing", bad, "of", len(T) * 8)
sys.stdout.flush(); os._exit(0)
