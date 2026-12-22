"""#360, #362: what an operation deletes comes back whole. Data deleted from under its object (Blender deletes the
object with it), shape key drivers over a topology change, and the scene's camera. Every case does its
operations, then visits every position of the global timeline back and forth and compares the whole scene."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L

C, D = bpy.context, bpy.data


def ob(name):
    return D.objects[name]


def cube(name, x=0.0):
    bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0))
    C.active_object.name = C.active_object.data.name = name
    return C.active_object


def select(name):
    bpy.ops.object.select_all(action="DESELECT")
    ob(name).select_set(True)
    C.view_layer.objects.active = ob(name)
    return ob(name)


def subdivide(name):
    select(name)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide()
    bpy.ops.object.mode_set(mode="OBJECT")


def drive(idb, path, expression="0.5"):
    """A driver that reads Z's X location, so its target is checked too."""
    dr = idb.driver_add(path).driver
    v = dr.variables.new()
    v.name, v.type = "x", "TRANSFORMS"
    v.targets[0].id = ob("Z")
    dr.expression = expression + " + 0 * x"


def _anim(idb):
    ad = idb.animation_data if idb is not None else None
    if ad is None:
        return None
    return ([(f.data_path, f.array_index, f.driver.expression,
              [(v.name, v.type, [t.id and t.id.name for t in v.targets]) for v in f.driver.variables])
             for f in ad.drivers],
            ad.action and ad.action.name, [(t.name, [s.name for s in t.strips]) for t in ad.nla_tracks])


def _r(v):
    return [round(x, 4) for x in v]


def state():
    out = {"camera": C.scene.camera and C.scene.camera.name}
    for o in D.objects:
        d = o.data
        s = out[o.name] = {
            "type": o.type, "data": d and d.name, "at": _r(o.matrix_basis.translation),
            "parent": o.parent and o.parent.name, "inverse": [_r(r) for r in o.matrix_parent_inverse],
            "collections": sorted(c.name for c in o.users_collection), "anim": _anim(o), "data anim": _anim(d),
            "modifiers": [(m.name, m.type, getattr(m, "levels", None)) for m in o.modifiers],
            "constraints": [(c.name, c.type) for c in o.constraints],
            "slots": [(m.link, m.material and m.material.name) for m in o.material_slots],
            "trees": [_anim(m.material.node_tree) for m in o.material_slots if m.material and m.material.node_tree]}
        if o.type == "MESH":
            s["points"] = [_r(v.co) for v in d.vertices]
            s["faces"] = [tuple(p.vertices) for p in d.polygons]
            s["uv"] = [[_r(x.uv) for x in u.data] for u in d.uv_layers]
            s["weights"] = ([g.name for g in o.vertex_groups],
                            [[(g.group, round(g.weight, 4)) for g in v.groups] for v in d.vertices])
            k = d.shape_keys
            s["keys"] = k and [(b.name, b.relative_key.name, len(b.data), _r(b.data[0].co)) for b in k.key_blocks]
            s["keys anim"] = _anim(k)
            s["keys props"] = k and k.get("note")
        elif o.type == "ARMATURE":
            s["bones"] = [(b.name, _r(b.head_local), _r(b.tail_local)) for b in d.bones]
        elif o.type == "LIGHT":
            s["light"] = (d.type, _r([d.energy]))
        elif o.type == "CAMERA":
            s["lens"] = _r([d.lens])
    return out


def _diff(want, got):
    out = []
    for n in sorted(set(want) | set(got)):
        w, g = want.get(n), got.get(n)
        if isinstance(w, dict) and isinstance(g, dict):
            out += [f"{n}.{k}: want {w[k]!r:.90}, got {g[k]!r:.90}" for k in w if w[k] != g.get(k)]
        elif w != g:
            out.append(f"{n}: want {w!r:.60}, got {g!r:.60}")
    return out


def replay(setup, *ops):
    L.fresh_scene()
    for o in list(D.objects):
        D.objects.remove(o)
    cube("A"), cube("Z", 5.0)
    setup()
    L.track_all()
    L.tick_like("baseline")
    seen = [(L.max_seq(), state())]
    for label, fn in ops:
        fn()
        L.tick_like(label)
        assert L.max_seq() > seen[-1][0], f"{label} made no step"
        seen.append((L.max_seq(), state()))
    order = list(range(len(seen)))
    bad = []
    for i in order[::-1] + order[1:] + [0, len(seen) - 1]:
        seq, want = seen[i]
        L.goto_after(seq)
        bad += [f"at {i} ({ops[i - 1][0] if i else 'start'}): {x}" for x in _diff(want, state())]
    for line in bad[:12]:
        print("WRONG", line, flush=True)
    assert not bad, f"{len(bad)} differences, the first: {bad[0]}"


def move(name):
    return f"Move {name}", lambda: setattr(ob(name), "location", [x + 1.0 for x in ob(name).location])


def remove_data(name):
    def go():
        d = ob(name).data
        D.batch_remove([d])                 # as Purge or an add-on does: Blender deletes its objects with it
        assert name not in D.objects
    return f"Delete the data of {name}", go


def nothing():
    pass


def keys(name="A"):
    o = select(name)
    for _ in range(3):
        o.shape_key_add(from_mix=False)
    o.data.shape_keys.key_blocks[2].data[0].co.x = 3.0
    o.data.shape_keys["note"] = 7
    return o.data.shape_keys


def dressed():
    """A with everything #360 names: a parent, a second collection, modifiers, materials, weights and keys."""
    a = ob("A")
    a.parent = ob("Z")
    a.matrix_parent_inverse = ob("Z").matrix_world.inverted()
    c = D.collections.new("Extra")
    C.scene.collection.children.link(c)
    c.objects.link(a)
    a.modifiers.new("Subd", "SUBSURF").levels = 2
    for n in ("Red", "Blue"):
        m = D.materials.new(n)
        m.use_nodes = True
        a.data.materials.append(m)
    a.vertex_groups.new(name="G").add([0, 1, 2], 0.5, "REPLACE")
    drive(keys(), 'key_blocks["Key 1"].value')


def test_mesh_deleted_from_under_its_object():
    replay(nothing, move("A"), remove_data("A"), move("Z"))


def test_mesh_deleted_after_an_edit():
    replay(nothing, ("Subdivide A", lambda: subdivide("A")), remove_data("A"), move("Z"))


def test_mesh_deleted_comes_back_dressed():
    replay(dressed, move("A"), remove_data("A"), move("Z"))


def test_shared_mesh_deleted():
    def share():
        b = cube("B", 9.0)
        b.data = ob("A").data
    replay(share, ("Subdivide A", lambda: subdivide("A")), remove_data("A"), move("Z"))


def _other(add, dress):
    def go():
        add()
        C.active_object.name = "X"
        dress(C.active_object.data)
    return go


def test_light_data_deleted():
    replay(_other(lambda: bpy.ops.object.light_add(type="SPOT"), lambda d: drive(d, "energy", "50")),
           move("X"), remove_data("X"), move("Z"))


def test_camera_data_deleted():
    replay(_other(bpy.ops.object.camera_add, lambda d: drive(d, "lens", "40")), move("X"), remove_data("X"), move("Z"))


def test_curve_data_deleted():
    replay(_other(bpy.ops.curve.primitive_bezier_curve_add, lambda d: drive(d, "bevel_depth")),
           move("X"), remove_data("X"), move("Z"))


def test_armature_data_deleted():
    replay(_other(bpy.ops.object.armature_add, lambda d: None), move("X"), remove_data("X"), move("Z"))


def test_key_driver_over_a_topology_change():
    replay(lambda: drive(keys(), 'key_blocks["Key 1"].value'),
           move("A"), ("Subdivide A", lambda: subdivide("A")), move("Z"))


def test_key_action_and_nla_over_a_topology_change():
    def setup():
        k = keys()
        k.key_blocks[1].keyframe_insert("value", frame=1)
        ad = k.animation_data
        ad.nla_tracks.new().strips.new("Strip", 1, ad.action)
        drive(k, 'key_blocks["Key 2"].value')
    replay(setup, move("A"), ("Subdivide A", lambda: subdivide("A")), move("Z"))


def test_other_drivers_over_a_rebuild():
    """The same loss elsewhere: a list that is written again (constraints, modifiers, a material's nodes) keeps the
    drivers on what is in it."""
    def setup():
        a = ob("A")
        a.constraints.new("COPY_LOCATION").influence = 0.0
        drive(a, 'constraints["Copy Location"].influence', "0")
        a.modifiers.new("Subd", "SUBSURF")
        drive(a, 'modifiers["Subd"].levels', "1")
        m = D.materials.new("M")
        m.use_nodes = True
        a.data.materials.append(m)
        drive(m.node_tree, 'nodes["Principled BSDF"].inputs["Roughness"].default_value')
    replay(setup, ("Add a constraint", lambda: ob("A").constraints.new("LIMIT_SCALE")),
           ("Constraint first", lambda: ob("A").constraints.move(1, 0)),
           ("Remove the constraint", lambda: ob("A").constraints.remove(ob("A").constraints["Copy Location"])),
           ("Remove the modifier", lambda: ob("A").modifiers.remove(ob("A").modifiers["Subd"])),
           ("Remove the node", lambda: D.materials["M"].node_tree.nodes.remove(
               D.materials["M"].node_tree.nodes["Principled BSDF"])), move("Z"))


def test_scene_camera_deleted():
    def setup():
        bpy.ops.object.camera_add()
        C.active_object.name = "Cam"
        C.scene.camera = ob("Cam")
    replay(setup, move("A"), ("Delete Cam", lambda: D.objects.remove(ob("Cam"))), move("Z"))


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    H.finish()
