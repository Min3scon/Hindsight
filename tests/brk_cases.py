"""The scenes of the attack (tests/brk.py): each returns (setup, operations, options)."""
import os

import bpy
import numpy as np

import tests.harness as H
from tests import brk
from tests.brk import cube, edit, ob, on, sel, setp, stroke, TMP
from hindsight.bl import prefs
from tests import t1_gate_lib as L

C = bpy.context
O_ = bpy.ops
tr = O_.transform.translate


def move(n, v=(1, 0, 0)):
    return (f"Move {n}", on([n], lambda: tr(value=v)))


def linked():
    def setup():
        lib = os.path.join(TMP, "lib.blend")
        cube("LibA"); cube("LibB", (3, 0, 0))
        m = bpy.data.materials.new("LibMat"); ob("LibA").data.materials.append(m)
        ob("LibB").parent = ob("LibA")
        co = bpy.data.collections.new("LibColl")
        for n in ("LibA", "LibB"):
            co.objects.link(ob(n))
        bpy.data.libraries.write(lib, {co}, fake_user=True)
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        bpy.data.collections.remove(co)
        O_.outliner.orphans_purge(do_recursive=True)
        cube("Local")
        with bpy.data.libraries.load(lib, link=True) as (a, b):
            b.collections = ["LibColl"]
        sel(); O_.object.collection_instance_add(collection="LibColl", location=(0, 5, 0))
        C.active_object.name = "Inst"
    lc = lambda: next(c for c in bpy.data.collections if c.name == "LibColl" and c.library)

    def override():
        lc().override_hierarchy_create(C.scene, C.view_layer)
    ov = lambda n: next(o for o in C.scene.objects if o.name.startswith(n) and o.override_library)

    def link_objects():
        C.scene.collection.children.link(lc())

    def local():
        o = ov("LibB"); sel(o.name); O_.object.make_local(type="SELECT_OBDATA")
    ops = [move("Inst"), move("Local"), ("Rotate instance", on(["Inst"], lambda: O_.transform.rotate(value=0.5))),
           ("Link collection", link_objects), move("Local", (0, 1, 0)), ("Unlink collection", lambda: C.scene.collection.children.unlink(lc())),
           ("Library override", override), ("Move override", lambda: setattr(ov("LibA"), "location", (4, 4, 4))),
           ("Constraint on override", lambda: ov("LibA").constraints.new("COPY_ROTATION").__setattr__("target", ob("Local"))),
           ("Modifier on override", lambda: ov("LibB").modifiers.new("Sub", "SUBSURF")),
           ("Parent local to override", lambda: setattr(ob("Local"), "parent", ov("LibA"))),
           ("Move override 2", lambda: setattr(ov("LibA"), "location", (0, 0, 9))), ("Make local", local),
           ("Duplicate instance", on(["Inst"], lambda: O_.object.duplicate())), ("Delete instance", on(["Inst"], lambda: O_.object.delete())),
           move("Local", (0, 0, 3))]
    return setup, ops, {}


def instances():
    def setup():
        for i, n in enumerate("ABC"):
            cube("In" + n, (i * 3, 0, 0))
            co = bpy.data.collections.new("Col" + n); C.scene.collection.children.link(co)
            co.objects.link(ob("In" + n)); C.scene.collection.objects.unlink(ob("In" + n))
        for child, parent in (("A", "B"), ("B", "C")):
            O_.object.collection_instance_add(collection="Col" + child, location=(0, 4, 0))
            e = C.active_object; e.name = "Inst" + child
            for c in list(e.users_collection):
                c.objects.unlink(e)
            bpy.data.collections["Col" + parent].objects.link(e)
        O_.object.collection_instance_add(collection="ColC", location=(0, 9, 0)); C.active_object.name = "Top"
    col = lambda n: bpy.data.collections[n]
    ops = [move("Top"), move("InstA"), move("InA", (0, 0, 1)), ("Edit source", lambda: edit("InA", lambda: O_.mesh.subdivide())),
           ("Offset", setp(lambda: col("ColA"), "instance_offset", (1, 2, 3))), ("Rename collection", setp(lambda: col("ColB"), "name", "Nested")),
           ("Point instance elsewhere", setp(lambda: ob("Top"), "instance_collection", None)),
           ("Point instance back", lambda: setattr(ob("Top"), "instance_collection", col("ColC"))),
           ("Scale instance", on(["Top"], lambda: O_.transform.resize(value=(2, -1, 1)))),
           ("New collection", lambda: C.scene.collection.children.link(bpy.data.collections.new("Extra"))),
           ("Nest collection", lambda: (col("Extra").children.link(col("ColA")), C.scene.collection.children.unlink(col("ColA")))),
           ("Duplicate instance", on(["Top"], lambda: O_.object.duplicate())),
           ("Make real", on(["Top"], lambda: O_.object.duplicates_make_real(use_hierarchy=True))),
           ("Delete source", on(["InA"], lambda: O_.object.delete())), ("Delete collection", lambda: bpy.data.collections.remove(col("ColC"))),
           ("Hide collection", setp(lambda: col("Nested"), "hide_viewport", True)), move("Top", (0, 0, 2))]
    return setup, ops, {}


def shared50():
    def setup():
        cube("S0")
        for i in range(1, 50):
            o = bpy.data.objects.new(f"S{i}", ob("S0").data); o.location = (i * 3, 0, 0); C.collection.objects.link(o)
    single = lambda ns: on(ns, lambda: O_.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True))
    sub = lambda n: (f"Subdivide {n}", lambda: edit(n, lambda: O_.mesh.subdivide()))
    ed = lambda n: (f"Edit {n}", lambda: edit(n, lambda: tr(value=(0, 0, .5))))
    ops = [ed("S0"), move("S7"), sub("S3"), ("Sculpt S0", stroke("S0", 1, 5)), ed("S20"),
           ("Single user 10", single([f"S{i}" for i in range(10, 20)])), ed("S12"), sub("S0"), ed("S40"), ("Sculpt S11", stroke("S11", 2, 5)),
           ("Single user S5", single(["S5"])), sub("S5"), ed("S6"), ("Delete S30-S35", on([f"S{i}" for i in range(30, 36)], lambda: O_.object.delete())),
           ed("S0"), ("Alt+D S12", on(["S12"], lambda: O_.object.duplicate(linked=True))), ed("S12"),
           ("Material", lambda: ob("S0").data.materials.append(bpy.data.materials.new("M"))),
           ("Single user S0", single(["S0"])), ed("S0"), ed("S49")]
    return setup, ops, {}


def geonodes():
    def setup():
        cube("G"); cube("G2", (5, 0, 0))
        O_.object.select_all(action="DESELECT"); sel("G")
        O_.node.new_geometry_nodes_modifier()
    md = lambda: next(m for m in ob("G").modifiers if m.type == "NODES")
    nt = lambda: md().node_group

    def insert(kind):
        def go():
            t = nt(); n = t.nodes.new(kind); out = next(x for x in t.nodes if x.type == "GROUP_OUTPUT")
            src = out.inputs[0].links[0].from_socket
            geo = [s for s in n.inputs if s.type == "GEOMETRY"][0]
            t.links.new(src, geo); t.links.new([s for s in n.outputs if s.type == "GEOMETRY"][0], out.inputs[0])
        return go
    node = lambda k: next(n for n in nt().nodes if n.bl_idname == k)
    ops = [("Add subdivide", insert("GeometryNodeSubdivideMesh")), ("Level 3", lambda: setattr(node("GeometryNodeSubdivideMesh").inputs[1], "default_value", 3)),
           ("Edit base", lambda: edit("G", lambda: O_.mesh.subdivide())), ("Add dual mesh", insert("GeometryNodeDualMesh")),
           ("Add triangulate", insert("GeometryNodeTriangulate")), ("Mute node", lambda: setattr(node("GeometryNodeDualMesh"), "mute", True)),
           ("Add input", lambda: nt().interface.new_socket("Amount", in_out="INPUT", socket_type="NodeSocketFloat")),
           ("Add realize", insert("GeometryNodeRealizeInstances")), ("Copy to G2", lambda: (sel("G2", "G"), setattr(C.view_layer.objects, "active", ob("G")), O_.object.make_links_data(type="MODIFIERS"))),
           ("Delete node", lambda: nt().nodes.remove(node("GeometryNodeTriangulate"))), ("Rename group", lambda: setattr(nt(), "name", "MyNodes")),
           ("Apply on G", on(["G"], lambda: O_.object.modifier_apply(modifier=md().name))), ("Edit applied", lambda: edit("G", lambda: O_.mesh.poke())),
           ("Remove from G2", lambda: ob("G2").modifiers.clear()), ("Undo-ish add", on(["G2"], lambda: O_.object.modifier_add(type="NODES"))), move("G")]
    return setup, ops, {}


def shapekeys():
    def setup():
        cube("K"); cube("Ctl", (4, 0, 0))
    k = lambda: ob("K").data.shape_keys
    add = lambda mix=False: on(["K"], lambda: O_.object.shape_key_add(from_mix=mix))

    def drive(i):
        def go():
            d = k().key_blocks[i].driver_add("value").driver
            v = d.variables.new(); v.name = "x"; v.type = "SINGLE_PROP"; v.targets[0].id = ob("Ctl"); v.targets[0].data_path = "location.x"
            d.expression = "x*0.1"
        return go

    def ekey(i, op):
        def go():
            ob("K").active_shape_key_index = i; edit("K", op)
        return go
    ops = [("Basis", add()), ("Key 1", add()), ("Edit key 1", ekey(1, lambda: tr(value=(0, 0, 1)))), ("Value", lambda: setattr(k().key_blocks[1], "value", .5)),
           ("Key 2 from mix", add(True)), ("Edit key 2", ekey(2, lambda: O_.transform.resize(value=(2, 2, 2)))), ("Driver", drive(2)), move("Ctl", (3, 0, 0)),
           ("Subdivide with keys", ekey(1, lambda: O_.mesh.subdivide())), ("Relative to 1", lambda: setattr(k().key_blocks[2], "relative_key", k().key_blocks[1])),
           ("Driver expression", lambda: setattr(k().animation_data.drivers[0].driver, "expression", "x*0.2+1")), ("Rename key", lambda: setattr(k().key_blocks[1], "name", "Smile")),
           ("Keyframe", lambda: k().key_blocks[1].keyframe_insert("value", frame=5)), ("Mute", lambda: setattr(k().key_blocks[1], "mute", True)),
           ("Move key up", lambda: (sel("K"), setattr(ob("K"), "active_shape_key_index", 2), O_.object.shape_key_move(type="UP"))),
           ("Remove driven key", lambda: (sel("K"), setattr(ob("K"), "active_shape_key_index", 1), O_.object.shape_key_remove())),
           ("Remove all", on(["K"], lambda: O_.object.shape_key_remove(all=True))), ("Edit after", lambda: edit("K", lambda: tr(value=(1, 0, 0))))]
    return setup, ops, {}


def nla():
    def setup():
        O_.object.armature_add(); C.active_object.name = "Rig"; cube("Skin")
    ad = lambda: ob("Rig").animation_data
    pb = lambda i=0: ob("Rig").pose.bones[i]
    strip = lambda: ad().nla_tracks[0].strips[0]

    def bones(fn):
        def go():
            sel("Rig"); O_.object.mode_set(mode="EDIT"); fn(); O_.object.mode_set(mode="OBJECT")
        return go

    def push():
        a = ad().action; t = ad().nla_tracks.new(); t.name = "T"; t.strips.new(a.name, 1, a); ad().action = None
    kf = lambda f, v: lambda: (setattr(pb(), "location", (v, 0, 0)), pb().keyframe_insert("location", frame=f))
    ops = [("Extrude bone", bones(lambda: O_.armature.extrude_move(TRANSFORM_OT_translate={"value": (0, 0, 1)}))), ("Pose", lambda: setattr(pb(), "location", (1, 0, 0))),
           ("Key 1", kf(1, 0)), ("Key 20", kf(20, 2)), ("Auto weights", lambda: (sel("Rig", "Skin"), O_.object.parent_set(type="ARMATURE_AUTO"))),
           ("Push down", push), ("Strip scale", lambda: setattr(strip(), "scale", 2.0)), ("Strip repeat", lambda: setattr(strip(), "repeat", 3.0)),
           ("New action key", kf(5, 4)), ("Push down 2", push), ("Blend add", lambda: setattr(ad().nla_tracks[1].strips[0], "blend_type", "ADD")),
           ("Mute track", lambda: setattr(ad().nla_tracks[0], "mute", True)), ("Rename bone", lambda: setattr(ob("Rig").data.bones[0], "name", "Root")),
           ("Subdivide bone", bones(lambda: (O_.armature.select_all(action="SELECT"), O_.armature.subdivide()))),
           ("Remove track", lambda: ad().nla_tracks.remove(ad().nla_tracks[0])), ("Delete action", lambda: bpy.data.actions.remove(bpy.data.actions[0])),
           ("Bone constraint", lambda: pb().constraints.new("COPY_LOCATION").__setattr__("target", ob("Skin"))), move("Rig")]
    return setup, ops, {}




def dyntopo():
    def setup():
        prefs.FORCE["record_dyntopo"] = True
        O_.mesh.primitive_uv_sphere_add(segments=32, ring_count=16); C.active_object.name = "Dyn"

    def dyn(fn, stay=False):
        def go():
            sel("Dyn"); H.enter(ob("Dyn"), "SCULPT")
            if not C.sculpt_object.use_dynamic_topology_sculpting:
                O_.sculpt.dynamic_topology_toggle()
            H.commit(ob("Dyn")); fn(); H.commit(ob("Dyn"))
            if not stay:
                O_.sculpt.dynamic_topology_toggle()
            H.enter(ob("Dyn"), "OBJECT")
        return go
    st = lambda: C.scene.tool_settings.sculpt

    def flood(d):
        def go():
            st().detail_type_method = "CONSTANT"; st().constant_detail_resolution = d; O_.sculpt.detail_flood_fill()
        return go
    ops = [("Flood 5", dyn(flood(5))), ("Symmetrize", dyn(lambda: O_.sculpt.symmetrize())), ("Stroke off", stroke("Dyn", 3)), ("Flood 12", dyn(flood(12), True)),
           ("Optimize", dyn(lambda: O_.sculpt.optimize())), ("Edit", lambda: edit("Dyn", lambda: O_.mesh.delete(type="ONLY_FACE"), "SELECT")),
           ("Refill", lambda: edit("Dyn", lambda: O_.mesh.edge_face_add())), ("Flood 8", dyn(flood(8))), ("Mask stroke", stroke("Dyn", 4, 50, "mask")),
           move("Dyn"), ("Stroke", stroke("Dyn", 5)), ("Remesh", on(["Dyn"], lambda: O_.object.voxel_remesh()))]
    return setup, ops, {}


def negscale():
    def setup():
        cube("N"); cube("P", (4, 0, 0)); O_.mesh.primitive_monkey_add(location=(0, 5, 0)); C.active_object.name = "M"
    ap = lambda n, **k: on([n], lambda: O_.object.transform_apply(**{**dict(location=False, rotation=False, scale=False), **k}))
    neg = lambda n, v: (f"Scale {n} {v}", on([n], lambda: O_.transform.resize(value=v)))
    ops = [neg("N", (-1, 1, 1)), ("Rotate N", on(["N"], lambda: O_.transform.rotate(value=.7, orient_axis="X"))), ("Parent P to N", lambda: (sel("N", "P"), O_.object.parent_set())),
           neg("M", (-1, -2, -.5)), ("Sculpt M", stroke("M", 1)), ("Apply scale M", ap("M", scale=True)), ("Mirror mod", on(["M"], lambda: O_.object.modifier_add(type="MIRROR"))),
           ("Mirror object", lambda: setattr(ob("M").modifiers[0], "mirror_object", ob("N"))), ("Flip normals", lambda: edit("M", lambda: O_.mesh.flip_normals())),
           ("Transform mirror", on(["P"], lambda: O_.transform.mirror(constraint_axis=(True, False, False)))), neg("P", (0, 1, 1)), ("Apply zero scale", ap("P", scale=True)),
           ("Clear parent keep", on(["P"], lambda: O_.object.parent_clear(type="CLEAR_KEEP_TRANSFORM"))), ("Apply mirror", on(["M"], lambda: O_.object.modifier_apply(modifier="Mirror"))),
           ("Join", lambda: (sel("N", "M"), O_.object.join())), ("Origin", on(["N"], lambda: O_.object.origin_set(type="ORIGIN_GEOMETRY"))),
           ("Separate", lambda: edit("N", lambda: O_.mesh.separate(type="LOOSE"))), neg("N", (1, 1, -3)), ("Apply all N", ap("N", location=True, rotation=True, scale=True))]
    return setup, ops, {}


def conloop():
    def setup():
        for i in range(4):
            cube(f"L{i}", (i * 3, 0, 0))
        for i in range(4):
            c = ob(f"L{i}").constraints.new(["COPY_LOCATION", "CHILD_OF", "TRACK_TO", "COPY_TRANSFORMS"][i]); c.target = ob(f"L{(i + 1) % 4}"); c.influence = .5
        ob("L2").parent = ob("L0")
    con = lambda i: ob(f"L{i}").constraints[0]
    ops = [move("L0"), move("L1", (0, 2, 0)), ("Influence", lambda: setattr(con(1), "influence", .9)), ("Rotate L3", on(["L3"], lambda: O_.transform.rotate(value=1))),
           ("Set inverse", on(["L1"], lambda: O_.constraint.childof_set_inverse(constraint=con(1).name))), ("Mute", lambda: setattr(con(2), "mute", True)),
           ("Self target", lambda: setattr(con(3), "target", ob("L2"))), ("Delete L2", on(["L2"], lambda: O_.object.delete())), move("L3"),
           ("Copy constraints", lambda: (sel("L0", "L3"), O_.object.constraints_copy())), ("Clear L1", on(["L1"], lambda: O_.object.constraints_clear())),
           ("Visual apply", on(["L3"], lambda: O_.object.visual_transform_apply())), ("Parent cycle", lambda: (sel("L3", "L0"), O_.object.parent_set()))]
    return setup, ops, {"snap": lambda: brk.deep(derived=False)}


def many5000():
    def setup():
        for i in range(10):
            cube(f"B{i}")
        ms = [ob(f"B{i}").data for i in range(10)]
        for i in range(4990):
            o = bpy.data.objects.new(f"O{i:04}", ms[i % 10] if i % 2 else ms[0].copy()); o.location = (i % 70, i // 70, 0); C.collection.objects.link(o)
    rng = lambda a, b: [f"O{i:04}" for i in range(a, b)]
    ev = lambda: [o.name for o in C.scene.objects]
    ops = [move("O0001"), ("Move all", lambda: (sel(*ev()), tr(value=(0, 0, 1)))), ("Edit one", lambda: edit("O0002", lambda: O_.mesh.subdivide())),
           ("Hide 1000", lambda: (sel(*rng(0, 1000)), O_.object.hide_view_set())), move("O2000"), ("Unhide", lambda: O_.object.hide_view_clear()),
           ("Delete 500", on(rng(1000, 1500), lambda: O_.object.delete())), ("Duplicate 500", on(rng(2000, 2500), lambda: O_.object.duplicate())),
           ("Parent 300", lambda: (sel(*rng(3000, 3300)), O_.object.parent_set())), ("Material 200", lambda: [ob(n).data.materials.append(None) for n in rng(4000, 4200)]), move("O4900")]
    return setup, ops, {"snap": brk.light}


def mesh1m():
    def setup():
        O_.mesh.primitive_grid_add(x_subdivisions=999, y_subdivisions=999); C.active_object.name = "Big"; cube("Small")
    ops = [("Stroke", stroke("Big", 1, 5000)), ("Stroke 2", stroke("Big", 2, 200000)), move("Big"), ("Mask", stroke("Big", 3, 5000, "mask")), ("Shade smooth", on(["Big"], lambda: O_.object.shade_smooth())),
           ("Vertex group", on(["Big"], lambda: O_.object.vertex_group_add())), ("Edit move all", lambda: edit("Big", lambda: tr(value=(0, 0, 1)))), ("Edit extrude", lambda: edit("Big", lambda: O_.mesh.extrude_region_move())),
           ("Stroke 3", stroke("Big", 4, 5000)), ("Delete Big", on(["Big"], lambda: O_.object.delete())), move("Small")]
    return setup, ops, {"snap": brk.light}


def emptynan():
    def setup():
        for n in ("Empty", "Loose", "Nan"):
            me = bpy.data.meshes.new(n); C.collection.objects.link(bpy.data.objects.new(n, me))
        ob("Loose").data.from_pydata([(i, 0, 0) for i in range(20)], [(0, 1)], [])
        ob("Nan").data.from_pydata([(float("nan"), 0, 0), (float("inf"), 1, 0), (0, -float("inf"), 1), (-0.0, 1e-42, 1)], [], [(0, 1, 2), (0, 2, 3)])
        cube("Q")
    def co(n, i, v):
        return lambda: (setattr(ob(n).data.vertices[i], "co", v), ob(n).data.update())
    ops = [move("Empty"), ("Sculpt empty", stroke("Empty", 1, 0)), ("Edit empty", lambda: edit("Empty", lambda: O_.mesh.primitive_cube_add())), ("Delete all", lambda: edit("Empty", lambda: O_.mesh.delete(type="VERT"))),
           move("Nan"), ("Edit loose", lambda: edit("Loose", lambda: tr(value=(0, 0, 1)))), ("Extrude loose", lambda: edit("Loose", lambda: O_.mesh.extrude_vertices_move(TRANSFORM_OT_translate={"value": (0, 1, 0)}))),
           ("NaN in Q", co("Q", 0, (float("nan"),) * 3)), ("Edit NaN", lambda: edit("Q", lambda: tr(value=(1, 0, 0)))), ("Sculpt NaN", stroke("Nan", 2, 2)), ("Minus zero", co("Q", 1, (-0.0, 0.0, -0.0))),
           ("Plus zero", co("Q", 1, (0.0, 0.0, 0.0))), ("NaN location", lambda: setattr(ob("Q"), "location", (float("nan"), 0, float("inf")))), ("Location back", lambda: setattr(ob("Q"), "location", (1, 2, 3))),
           ("Join empty", lambda: (sel("Loose", "Empty"), O_.object.join())), ("Delete loose", lambda: edit("Loose", lambda: O_.mesh.delete(type="VERT"))), ("Delete Nan", on(["Nan"], lambda: O_.object.delete())), move("Q")]
    return setup, ops, {}


def names():
    long = "N" * 299
    def setup():
        for i, n in enumerate(("Cube", "Cube.001", "\u0421ube", "cube", "Cube ", "C\u0301ube")):
            cube("tmp", (i * 3, 0, 0)); C.active_object.name = n; C.active_object["id"] = i; C.active_object.data.name = n
    by = lambda i: next(o for o in C.scene.objects if o.get("id") == i)
    ren = lambda i, n: (f"Rename {i} to {n[:12]!r}", lambda: setattr(by(i), "name", n))
    mv = lambda i: (f"Move {i}", lambda: move(by(i).name)[1]())

    def swap():
        a, b = by(0), by(1); x, y = a.name, b.name; a.name = "\0tmp" if False else "swap"; b.name = x; a.name = y
    ops = [ren(0, long + "1"), ren(1, long + "2"), mv(0), mv(1), ren(2, long + "1"), ren(0, "Cube.001"), ren(1, "Cube"), ("Swap", swap), mv(0), ren(3, "\u540d" * 100), ren(4, "\U0001f600" * 80),
           ren(5, "a\nb\t"), mv(5), ("Mesh same name", lambda: setattr(by(0).data, "name", by(1).data.name)), ("Material names", lambda: [by(i).data.materials.append(bpy.data.materials.new(long)) for i in (0, 1)]),
           ("Rename material", lambda: setattr(by(0).data.materials[0], "name", long + "x")), ("Collection long", lambda: C.scene.collection.children.link(bpy.data.collections.new(long))),
           ("Delete 3", lambda: on([by(3).name], lambda: O_.object.delete())()), ren(4, "\u540d" * 100), mv(4)]
    return setup, ops, {}


def scenes():
    def setup():
        cube("X"); cube("Y", (4, 0, 0)); co = bpy.data.collections.new("Sub"); C.scene.collection.children.link(co); co.objects.link(ob("Y")); C.scene.collection.objects.unlink(ob("Y")); C.scene.name = "One"
    def in2(fn):
        def go():
            C.window.scene = bpy.data.scenes["Two"]; fn(); L.tick_like("in Two"); C.window.scene = bpy.data.scenes["One"]
        return go
    vl = lambda i: bpy.data.scenes["One"].view_layers[i]
    ops = [move("X"), ("New view layer", lambda: O_.scene.view_layer_add(type="NEW")), ("Back to layer 1", lambda: setattr(C.window, "view_layer", vl(0))), ("Exclude in layer 2", lambda: setattr(vl(1).layer_collection.children["Sub"], "exclude", True)), move("Y"),
           ("New linked scene", lambda: (O_.scene.new(type="LINK_COPY"), setattr(C.scene, "name", "Two"), setattr(C.window, "scene", bpy.data.scenes["One"]))), ("Move X in Two", in2(move("X", (0, 5, 0))[1])),
           ("Add in Two", in2(lambda: cube("OnlyTwo"))), ("Edit in Two", in2(lambda: edit("OnlyTwo", lambda: O_.mesh.subdivide()))), move("X"), ("Unlink X from Two", lambda: bpy.data.scenes["Two"].collection.objects.unlink(ob("X"))),
           ("Rename layer", lambda: setattr(vl(1), "name", "Second")), ("Frame end Two", lambda: setattr(bpy.data.scenes["Two"], "frame_end", 77)), ("Remove layer 2", lambda: C.scene.view_layers.remove(vl(1))), ("Delete Two", lambda: bpy.data.scenes.remove(bpy.data.scenes["Two"])), move("Y")]
    return setup, ops, {}


def hidden():
    def setup():
        for i in range(4):
            cube(f"H{i}", (i * 3, 0, 0))
        co = bpy.data.collections.new("Col"); C.scene.collection.children.link(co)
        for n in ("H2", "H3"):
            co.objects.link(ob(n)); C.scene.collection.objects.unlink(ob(n))
    lc = lambda: C.view_layer.layer_collection.children["Col"]
    def raw(n, v):
        return lambda: setattr(ob(n), "location", v)
    ops = [("Hide H0", on(["H0"], lambda: O_.object.hide_view_set())), ("Move hidden H0", raw("H0", (0, 0, 5))), move("H1"), ("Exclude Col", lambda: setattr(lc(), "exclude", True)), ("Move excluded H2", raw("H2", (9, 9, 9))), move("H1", (0, 1, 0)),
           ("Include Col", lambda: setattr(lc(), "exclude", False)), ("Layer hide Col", lambda: setattr(lc(), "hide_viewport", True)), ("Move H3", raw("H3", (1, 1, 1))), ("Layer show Col", lambda: setattr(lc(), "hide_viewport", False)),
           ("Disable viewport H1", lambda: setattr(ob("H1"), "hide_viewport", True)), ("Move disabled H1", raw("H1", (7, 7, 7))), ("Holdout", lambda: setattr(lc(), "holdout", True)), ("Show H0", lambda: ob("H0").hide_set(False)),
           ("Disable H1 render", lambda: setattr(ob("H1"), "hide_render", True)), ("Exclude again", lambda: setattr(lc(), "exclude", True)), ("Delete excluded H3", lambda: bpy.data.objects.remove(ob("H3"))), move("H0")]
    return setup, ops, {}


def engines():
    def setup():
        cube("E"); O_.object.light_add(type="POINT"); C.scene.world = bpy.data.worlds.new("W")
    r = lambda: C.scene.render
    def eng(n):
        def go():
            r().engine = n if n != "EEVEE" else ("BLENDER_EEVEE_NEXT" if bpy.app.version < (5, 0) else "BLENDER_EEVEE")
        return (f"Engine {n}", go)
    ops = [eng("CYCLES"), ("Samples", lambda: setattr(C.scene.cycles, "samples", 33)), ("Light", lambda: setattr(C.scene.objects["Point"].data, "energy", 77)), eng("BLENDER_WORKBENCH"), ("Workbench light", lambda: setattr(C.scene.display.shading, "light", "FLAT")),
           move("E"), eng("EEVEE"), ("Eevee samples", lambda: setattr(C.scene.eevee, "taa_render_samples", 9)), ("Resolution", lambda: setattr(r(), "resolution_x", 123)), ("View transform", lambda: setattr(C.scene.view_settings, "view_transform", "Standard")),
           ("Exposure", lambda: setattr(C.scene.view_settings, "exposure", 1.5)), eng("CYCLES"), ("World colour", lambda: setattr(C.scene.world, "color", (1, 0, 0))), ("Film", lambda: setattr(r(), "film_transparent", True)), eng("EEVEE"), move("E")]
    return setup, ops, {"snap": lambda: dict(brk.deep(), more=(C.scene.cycles.samples if hasattr(C.scene, "cycles") else 0, C.scene.eevee.taa_render_samples, C.scene.display.shading.light, tuple(C.scene.world.color)))}


def alltypes():
    adds = [("Mesh", O_.mesh.primitive_ico_sphere_add, {}), ("Curve", O_.curve.primitive_bezier_curve_add, {}), ("Surface", O_.surface.primitive_nurbs_surface_sphere_add, {}), ("Meta", O_.object.metaball_add, {}), ("Text", O_.object.text_add, {}),
            ("Armature", O_.object.armature_add, {}), ("Lattice", O_.object.add, {"type": "LATTICE"}), ("Empty", O_.object.empty_add, {}), ("Light", O_.object.light_add, {"type": "AREA"}), ("Probe", O_.object.lightprobe_add, {"type": "SPHERE"}),
            ("Camera", O_.object.camera_add, {}), ("Speaker", O_.object.speaker_add, {}), ("Hair", O_.object.curves_empty_hair_add, {}), ("PointCloud", O_.object.pointcloud_random_add, {}), ("Volume", O_.object.volume_add, {}), ("GP", O_.object.grease_pencil_add, {"type": "MONKEY"}), ("Field", O_.object.effector_add, {"type": "WIND"})]
    def add(n, op, kw):
        def go():
            sel(); op(**kw); C.active_object.name = "T" + n
        return (f"Add {n}", go)
    ops = [add(*a) for a in adds]
    ops += [("Text body", lambda: setattr(ob("TText").data, "body", "h\u00e9llo\n2")), ("Curve bevel", lambda: setattr(ob("TCurve").data, "bevel_depth", .2)), ("Curve point", lambda: setattr(ob("TCurve").data.splines[0].bezier_points[0], "co", (5, 5, 5))), ("Lattice u", lambda: setattr(ob("TLattice").data, "points_u", 5)),
            ("Light spot", lambda: setattr(ob("TLight").data, "type", "SPOT")), ("Lens", lambda: setattr(ob("TCamera").data, "lens", 85)), ("Meta radius", lambda: setattr(ob("TMeta").data.elements[0], "radius", 3)), ("Text to mesh", on(["TText"], lambda: O_.object.convert(target="MESH"))),
            ("Curve to mesh", on(["TCurve"], lambda: O_.object.convert(target="MESH"))), ("Move all", lambda: (sel(*[o.name for o in C.scene.objects]), tr(value=(0, 0, 1)))), ("Delete all", lambda: (sel(*[o.name for o in C.scene.objects]), O_.object.delete()))]
    return (lambda: cube("Z")), ops, {}


def purge():
    def setup():
        for n in ("U", "V"):
            cube(n); m = bpy.data.materials.new("Mat" + n); (m.node_tree or setattr(m, "use_nodes", True)); ob(n).data.materials.append(m)
        O_.object.camera_add(); C.active_object.name = "Cam"; C.scene.camera = ob("Cam"); O_.curve.primitive_bezier_circle_add(); C.active_object.name = "Path"
    pg = ("Purge", lambda: O_.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True))
    mat = lambda n: bpy.data.materials["Mat" + n]
    ops = [("Colour", lambda: setattr(mat("U"), "diffuse_color", (1, 0, 0, 1))), ("Delete used material", lambda: bpy.data.materials.remove(mat("U"))), pg, move("U"), ("Edit V", lambda: edit("V", lambda: O_.mesh.subdivide())), ("Delete used mesh", lambda: bpy.data.meshes.remove(ob("V").data)), pg,
           ("Delete used camera data", lambda: bpy.data.cameras.remove(ob("Cam").data)), pg, ("Curve modifier", lambda: ob("U").modifiers.new("C", "CURVE").__setattr__("object", ob("Path"))), ("Delete Path", on(["Path"], lambda: O_.object.delete())), pg,
           ("New mesh on U", lambda: setattr(ob("U"), "data", bpy.data.meshes.new("Fresh"))), pg, ("Delete material V batch", lambda: bpy.data.batch_remove([mat("V")])), ("Delete world and collection", lambda: [bpy.data.collections.remove(c) for c in list(bpy.data.collections)]), pg, move("U")]
    return setup, ops, {}


def multires():  # noqa: F811
    from hindsight.bl import multires as mr
    def setup():
        prefs.FORCE["record_multires"] = True; mr.SETTLE[0] = 0.0
        cube("MR"); O_.object.modifier_add(type="MULTIRES")
        for _ in range(3):
            O_.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    def lev():
        sel("MR"); O_.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    def reshape(seed):
        def go():
            """Sculpt the top level: reshape to a displaced copy (a real stroke needs a window)."""
            sel("MR"); m = ob("MR").modifiers["Multires"]; m.levels = m.sculpt_levels = m.total_levels
            me = bpy.data.meshes.new_from_object(ob("MR").evaluated_get(C.evaluated_depsgraph_get()))
            a = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", a)
            a += np.random.default_rng(seed).normal(0, .01, a.size).astype(np.float32); me.vertices.foreach_set("co", a)
            t = bpy.data.objects.new("Tgt", me); C.collection.objects.link(t); C.view_layer.update()
            H.enter(ob("MR"), "SCULPT"); H.enter(ob("MR"), "OBJECT")
            t.select_set(True); C.view_layer.objects.active = ob("MR"); O_.object.multires_reshape(modifier="Multires")
            bpy.data.objects.remove(t); bpy.data.meshes.remove(me)
            H.enter(ob("MR"), "SCULPT"); H.commit(ob("MR")); H.enter(ob("MR"), "OBJECT")
        return go
    def snap():
        out = brk.deep(); o = C.scene.objects.get("MR")
        if o and o.modifiers.get("Multires"):
            m = o.modifiers["Multires"]; keep = (m.levels, m.sculpt_levels); m.levels = m.total_levels
            e = o.evaluated_get(C.evaluated_depsgraph_get()); me = e.to_mesh(); out["top"] = (m.total_levels, brk.O._digest(brk.O._legacy(me.vertices, "co", len(me.vertices) * 3, np.float32)))
            e.to_mesh_clear(); m.levels, m.sculpt_levels = keep
        return out
    ops = [("Reshape 1", reshape(1)), ("Level 4", lev), ("Level 5", lev), ("Level 6", lev), ("Reshape at 6", reshape(2)), ("Reshape at 6 again", reshape(3)), move("MR"), ("Reshape 4", reshape(4)), ("Delete higher", lambda: (sel("MR"), setattr(ob("MR").modifiers[0], "sculpt_levels", 4), O_.object.multires_higher_levels_delete(modifier="Multires"))),
           ("Reshape 5", reshape(5)), ("Apply base", on(["MR"], lambda: O_.object.multires_base_apply(modifier="Multires"))), ("Apply modifier", on(["MR"], lambda: O_.object.modifier_apply(modifier="Multires"))), move("MR")]
    return setup, ops, {"snap": snap}
