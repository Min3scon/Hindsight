"""#360, #362: what an operation deletes comes back whole. Data deleted from under its object (Blender deletes the
object with it), shape key drivers over a topology change, and the scene's camera. Every case does its
operations, then visits every position of the global timeline back and forth and compares the whole scene."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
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


def _group(g):
    return g and (g.name, sorted((n.name, n.bl_idname) for n in g.nodes), _anim(g))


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
            "modifiers": [(m.name, m.type, getattr(m, "levels", None), _group(getattr(m, "node_group", None)))
                          for m in o.modifiers],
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
            s["keys time"] = k and (k.use_relative, round(k.eval_time, 4))
        elif o.type == "ARMATURE":
            s["bone constraints"] = [(b.name, [(c.name, c.type) for c in b.constraints]) for b in o.pose.bones]
            s["bones"] = [(b.name, _r(b.head_local), _r(b.tail_local)) for b in d.bones]
        elif o.type == "LIGHT":
            s["light"] = (d.type, _r([d.energy]))
        elif o.type == "CAMERA":
            s["lens"] = _r([d.lens])
        elif o.type == "CURVES":
            s["shape"] = ([c.points_length for c in d.curves], [_r(p.position) for p in d.points])
        elif o.type == "POINTCLOUD":
            s["shape"] = [_r(p.co) for p in d.points]
        elif o.type in ("GREASEPENCIL", "GPENCIL"):
            s["shape"] = [[(f.frame_number, [[_r(getattr(p, "position", None) or p.co) for p in k.points]
                                             for k in getattr(f, "drawing", f).strokes]) for f in y.frames]
                          for y in d.layers]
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


def look():
    """The scene as the user sees it after a jump. "Follow object and mode" ends a jump in the step's mode, and in
    Edit Mode Blender gives no UV coordinates at all (len(uv_layers[0].data) == 0): out of it first, which also
    writes the edit mesh back. A driver's value arrives with the next evaluation, as before every redraw."""
    if C.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    C.view_layer.update()
    return state()


def timer():
    """The product's own timer after a jump, not waiting for changes to settle: here a step nobody made appears."""
    settle, L.datarec._settle_time = L.datarec._settle_time, lambda: 0.0
    try:
        for _ in range(3):
            L.runtime._tick_once()
            L.datarec.tick()
    finally:
        L.datarec._settle_time = settle


def steps(end=True):
    """Every step there is, by its id, with what it holds."""
    if end:
        L.tick_like("after the jumps")
    return {(u, e.seq): (e.target, repr(e.meta)) for u, h in L.runtime.reg().histories.items() for e in h.entries}


def replay(setup, *ops):
    L.fresh_scene()
    for o in list(D.objects):
        D.objects.remove(o)
    cube("A"), cube("Z", 5.0)
    setup()
    L.track_all()
    L.tick_like("baseline")
    seen = [(L.max_seq(), look())]
    for label, fn in ops:
        fn()
        L.tick_like(label)
        assert L.max_seq() > seen[-1][0], f"{label} made no step"
        seen.append((L.max_seq(), look()))
    order = list(range(len(seen)))
    before = steps()
    bad = []
    for i in order[::-1] + order[1:] + [0, len(seen) - 1]:
        seq, want = seen[i]
        L.goto_after(seq)
        timer()
        bad += [f"at {i} ({ops[i - 1][0] if i else 'start'}): {x}" for x in _diff(want, look())]
    for line in bad[:12]:
        print("WRONG", line, flush=True)
    after = steps()
    other = [f"{k}: {before.get(k)!r:.300} -> {after.get(k)!r:.300}" for k in {**before, **after} if before.get(k) != after.get(k)]
    assert not other, f"going there and back made, cut or changed steps: {other[:2]}"
    assert not bad, f"{len(bad)} differences, the first: {bad[0]}"
    return seen


def reopened(name, whole, setup, *ops):
    """After a reopen what the memory held is gone: the object name comes back whole or stays away, no step changes."""
    seen = replay(setup, *ops)
    path = os.path.join(tempfile.mkdtemp(), "again.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    timer()
    before = steps(end=False)
    for i in [*range(len(seen))][::-1] * 2:
        L.goto_after(seen[i][0])
        timer()
        want = {k: v for k, v in seen[i][1].items() if whole or k != name}
        assert not _diff(want, look()), (i, _diff(want, look())[:2])
        after = steps(end=False)
        assert after == before, (i, [k for k in {**before, **after} if before.get(k) != after.get(k)])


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
    for n in ("Basis", "Key 1", "Key 2"):
        o.shape_key_add(name=n, from_mix=False)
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


def test_mesh_deleted_and_the_file_reopened():
    reopened("A", True, nothing, move("A"), remove_data("A"), move("Z"))
    reopened("A", False, keys, move("A"), remove_data("A"), move("Z"))
    reopened("A", False, lambda: ob("A").data.__setitem__("note", 7), move("A"), remove_data("A"), move("Z"))


def test_two_rigs_of_one_armature_deleted():
    """Only one of them records the bones; by round n their ids sort one way round or the other."""
    from hindsight.bl import idmap

    def rigs(n):
        bpy.ops.object.armature_add()
        C.active_object.name = "X"
        C.scene.collection.objects.link(D.objects.new("Y", ob("X").data))
        for name, c in zip("XY", "abab"[n % 2:]):
            ob(name)[idmap.UID_PROP] = f"{c}{n:031d}"
    for n in range(6):
        replay(lambda: rigs(n), move("Z"), remove_data("X"), move("Z"))


def test_mesh_deleted_after_an_edit():
    replay(nothing, ("Subdivide A", lambda: subdivide("A")), remove_data("A"), move("Z"))


def test_mesh_deleted_comes_back_dressed():
    replay(dressed, move("A"), remove_data("A"), move("Z"))


def _shared(n):
    """A and B use one mesh. By round n their ids sort one way round or the other: nothing may hang on random ids."""
    from hindsight.bl import idmap

    def share():
        b = cube("B", 9.0)
        b.data = ob("A").data
        for name, c in zip("AB", "abab"[n % 2:]):
            ob(name)[idmap.UID_PROP] = f"{c}{n:031d}"
    return share


def test_shared_mesh_deleted():
    for n in range(20):
        replay(_shared(n), ("Subdivide A", lambda: subdivide("A")), remove_data("A"), move("Z"))


def test_shared_mesh_of_two_scenes_deleted():
    """One jump writes both scenes, and only one of the two objects records the mesh: it may be in the second."""
    def setup(first):
        keys()
        b = cube("B", 9.0)
        b.data = ob("A").data
        for sc in D.scenes[1:]:
            D.scenes.remove(sc)
        away = ob("BA"[first])
        D.scenes.new("Two").collection.objects.link(away)
        C.scene.collection.objects.unlink(away)
        L.track_all()                       # the shown scene; the other one and its object too, as "Everything" does
        L.datarec.set_tracked(away, True), L.datarec.set_tracked(D.scenes["Two"], True)
    try:
        for first in 0, 1:
            replay(lambda: setup(first), remove_data("A"), move("Z"))
    finally:
        for sc in D.scenes[1:]:
            D.scenes.remove(sc)


def test_shared_mesh_deleted_after_its_first_owner():
    """A recorded the mesh and is gone; B recorded on. The mesh comes back as B knew it, not as A left it."""
    for n in range(20):
        replay(_shared(n), ("Subdivide A", lambda: subdivide("A")),
               ("Delete A", lambda: D.objects.remove(ob("A"))),
               ("Subdivide B", lambda: subdivide("B")), remove_data("B"), move("Z"))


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


def _add(data):
    o = D.objects.new("X", data)
    C.scene.collection.objects.link(o)
    C.view_layer.objects.active = o


def _hair():
    h = D.hair_curves.new("Hair")
    h.add_curves([3, 2])
    for i, p in enumerate(h.points):
        p.position = (i, 0.5, 0)
    _add(h)


def _points():
    pc = D.pointclouds.new("Pts")
    if hasattr(pc, "resize"):          # Blender 4.2 has no way to give it points here
        pc.resize(4)
    for i, p in enumerate(pc.points):
        p.co = (i, 0.5, 0)
    _add(pc)


def _prop(d):
    d["note"] = 1.0
    drive(d, '["note"]')


def test_hair_data_deleted():
    replay(_other(_hair, _prop), move("X"), remove_data("X"), move("Z"))


def test_point_cloud_data_deleted():
    replay(_other(_points, _prop), move("X"), remove_data("X"), move("Z"))


def test_bring_back_keeps_what_was_changed_since():
    """Bring Back doesn't move the timeline: a material and an action that others use too keep the later changes."""
    from hindsight.bl import datarec, idmap
    L.fresh_scene()
    for o in list(D.objects):
        D.objects.remove(o)
    a, z = cube("A"), cube("Z", 5.0)
    red = D.materials.new("Red")
    a.data.materials.append(red)
    z.data.materials.append(red)
    a.keyframe_insert("location", index=2, frame=1)
    act = a.animation_data.action
    act.use_fake_user = True
    keys()
    L.track_all()
    L.tick_like("baseline")
    uid = idmap.uid_of(ob("A"))
    remove_data("A")[1]()
    L.tick_like("Delete the data of A")
    red.diffuse_color, red.roughness, act["note"] = (0.0, 1.0, 0.0, 1.0), 0.9, 5
    L.tick_like("Change Red")
    datarec.bring_back(uid)
    assert len(ob("A").data.shape_keys.key_blocks) == 3, "A came back without its shape keys"
    assert ob("A").data.materials[0] == red
    got = _r(red.diffuse_color), round(red.roughness, 4), act.get("note")
    assert got == ([0.0, 1.0, 0.0, 1.0], 0.9, 5), f"changed since, written over: {got}"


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
           # as the X in the panel does: constraints.remove() on a driven one can crash Blender 4.4+ by itself
           ("Remove the constraint", lambda: (select("A"), bpy.ops.constraint.delete(
               constraint="Copy Location", owner="OBJECT"))),
           ("Remove the modifier", lambda: ob("A").modifiers.remove(ob("A").modifiers["Subd"])),
           ("Remove the node", lambda: D.materials["M"].node_tree.nodes.remove(
               D.materials["M"].node_tree.nodes["Principled BSDF"])), move("Z"))


def test_modifier_drivers_when_the_list_changes():
    def setup():
        ob("A").modifiers.new("Subd", "SUBSURF")
        drive(ob("A"), 'modifiers["Subd"].levels', "1")
    replay(setup, ("Add a modifier", lambda: ob("A").modifiers.new("Bevel", "BEVEL")),
           ("Modifier first", lambda: ob("A").modifiers.move(1, 0)),
           ("Remove the other", lambda: ob("A").modifiers.remove(ob("A").modifiers["Bevel"])), move("Z"))


def test_shape_key_drivers_when_the_list_changes():
    replay(lambda: drive(keys(), 'key_blocks["Key 1"].value'),
           ("Add a key", lambda: ob("A").shape_key_add(name="Key 3", from_mix=False)),
           ("Remove a key", lambda: ob("A").shape_key_remove(ob("A").data.shape_keys.key_blocks["Key 2"])), move("Z"))


def test_rig_comes_back_whole():
    """A bone's constraints with their targets and values, its own property and collection, and the drivers on them."""
    def rig():
        o = ob("X")
        tip = o.pose.bones["Bone"]
        return (tip.get("grip"), [c.name for c in o.data.bones["Bone"].collections],
                [(c.type, getattr(c.target, "name", None), round(c.influence, 4)) for c in tip.constraints],
                sorted((f.data_path, f.driver.expression, f.driver.variables[0].targets[0].id.name)
                       for f in o.animation_data.drivers))

    def setup():
        bpy.ops.object.armature_add()
        C.active_object.name = "X"
        b = ob("X").pose.bones["Bone"]
        b.constraints.new("COPY_LOCATION").target = ob("Z")
        b.constraints.new("IK").target = ob("A")
        b.constraints["IK"].influence = 0.25
        b["grip"] = 0.0
        ob("X").data.collections.new("Face").assign(ob("X").data.bones["Bone"])
        drive(ob("X"), 'pose.bones["Bone"].constraints["Copy Location"].influence')
        drive(ob("X"), 'pose.bones["Bone"]["grip"]', "0.75")
        C.view_layer.update()
        want.append(rig())
    want = []

    def pose():
        ob("X").pose.bones["Bone"].rotation_mode = "XYZ"
        ob("X").pose.bones["Bone"].rotation_euler.x = 0.5
    replay(setup, ("Pose", pose), remove_data("X"), move("Z"))
    first = min(e.seq for h in L.runtime.reg().histories.values() for e in h.entries)
    for at in (first, L.max_seq(), first - 1):
        L.goto_after(at)
        C.view_layer.update()
        assert at == L.max_seq() or rig() == want[0], (at, rig(), want[0])


def test_lists_come_back_in_their_order():
    """Names in no order of their own, and enough of them: a set or a sorted list of them is another one."""
    names = ["Zeta", "Beta", "Mid", "Alpha", "Omega", "Chi"]

    def lists():
        a, x, m = ob("A"), ob("X"), ob("A").data
        return {"bones": [(b.name, b.parent and b.parent.name) for b in x.data.bones],
                "bone collections": [c.name for c in x.data.collections_all],
                "a bone's collections": [[c.name for c in b.collections] for b in x.data.bones],
                "constraints": [[c.name for c in o.constraints] for o in (a, x, x.pose.bones["Bone"])],
                "groups": [g.name for g in a.vertex_groups], "UV maps": [u.name for u in m.uv_layers],
                "UV map in use": (m.uv_layers.active.name, [u.name for u in m.uv_layers if u.active_render]),
                "colours": [c.name for c in m.color_attributes], "slots": [s.name for s in a.material_slots],
                "keys": [k.name for k in m.shape_keys.key_blocks], "modifiers": [d.name for d in a.modifiers]}

    def setup():
        bpy.ops.object.armature_add()
        C.active_object.name = "X"
        a, x, m = ob("A"), ob("X"), ob("A").data
        bpy.ops.object.mode_set(mode="EDIT")
        for i, n in enumerate(names):
            b = x.data.edit_bones.new(n)
            b.head, b.tail = (i, 0, 0), (i, 0, 1)
            b.parent = x.data.edit_bones["Zeta"] if n in ("Mid", "Chi") else None
        bpy.ops.object.mode_set(mode="OBJECT")
        for n in names:
            x.data.collections.new(n).assign(x.data.bones["Bone"])
            for o in (a, x, x.pose.bones["Bone"]):
                o.constraints.new("COPY_LOCATION").name = n
            a.vertex_groups.new(name=n)
            m.uv_layers.new(name="UV " + n)
            m.color_attributes.new("Colour " + n, "FLOAT_COLOR", "POINT")
            m.materials.append(D.materials.new(n))
            a.modifiers.new(n, "WELD")
            a.shape_key_add(name=n, from_mix=False)
        m.uv_layers.active_index = 2
        m.uv_layers[3].active_render = True
        want.append(lists())
    want = []
    seen = replay(setup, move("Z"), remove_data("A"), remove_data("X"), move("Z"))
    for i in (1, 4, 0):
        L.goto_after(seen[i][0])
        C.view_layer.update()
        bad = i < 2 and _diff({"at": want[0]}, {"at": lists()})
        assert not bad, (i, bad)


def test_bone_constraint_driver():
    path = 'pose.bones["Bone"].constraints["Copy Location"]'

    def setup():
        bpy.ops.object.armature_add()
        C.active_object.name = "X"
        ob("X").pose.bones["Bone"].constraints.new("COPY_LOCATION")
        drive(ob("X"), path + ".influence", "0")

    def remove():
        b = ob("X").pose.bones["Bone"]
        for f in list(ob("X").animation_data.drivers):      # first: see membership._write_constraints
            ob("X").animation_data.drivers.remove(f)
        b.constraints.remove(b.constraints["Copy Location"])
    replay(setup, ("Add a constraint", lambda: ob("X").pose.bones["Bone"].constraints.new("LIMIT_SCALE")),
           ("Remove the constraint", remove), move("Z"))


def test_absolute_keys_over_a_topology_change():
    """Absolute shape keys have a time of their own: the points between two keys hang on it."""
    def setup():
        k = keys()
        k.use_relative, k.eval_time = False, 15.0
    replay(setup, move("A"), ("Subdivide A", lambda: subdivide("A")), move("Z"))


def test_a_driver_that_reads_the_shape_keys():
    def setup():
        k = keys()
        dr = ob("Z").driver_add("scale", 0).driver
        v = dr.variables.new()
        v.name = "x"
        v.targets[0].id_type, v.targets[0].id = "KEY", k
        v.targets[0].data_path = 'key_blocks["Key 1"].value'
        dr.expression = "1 + x"
    replay(setup, move("A"), ("Subdivide A", lambda: subdivide("A")), move("Z"))


def test_keys_without_groups_deleted_after_an_edit():
    replay(keys, ("Subdivide A", lambda: subdivide("A")),
           ("Move a key's point", lambda: setattr(ob("A").data.shape_keys.key_blocks[1].data[0].co, "x", 4.0)),
           remove_data("A"), move("Z"))


def test_a_driven_constraint_the_slider_takes_away():
    """Ten rounds: Blender 4.4+ can crash at the evaluation after constraints.remove() of a driven one."""
    def add():
        ob("A").constraints.new("COPY_LOCATION").target = ob("Z")
        drive(ob("A"), 'constraints["Copy Location"].influence')
    for _ in range(10):
        replay(nothing, ("Add a driven constraint", add), move("Z"))


def test_a_rig_whose_bones_were_not_recorded_stays_away():
    """An older file: without its bones the rig would come back empty, and nothing would say so."""
    from hindsight.bl import idmap
    from hindsight.bl.adapters.keys import BONES, DATA_PREFIX
    L.fresh_scene()
    cube("Z", 5.0)
    bpy.ops.object.armature_add()
    C.active_object.name = "X"
    L.track_all()
    L.tick_like("baseline")
    first, uid = L.max_seq(), idmap.uid_of(ob("X"))
    remove_data("X")[1]()
    L.tick_like("Delete the data of X")
    del L.runtime._STATES[uid].values[("object", DATA_PREFIX + BONES)]
    L.goto_after(first)
    assert "X" not in D.objects or len(ob("X").data.bones) == 1, "X came back without its bones"


def test_scene_camera_deleted():
    def setup():
        bpy.ops.object.camera_add()
        C.active_object.name = "Cam"
        C.scene.camera = ob("Cam")
    replay(setup, move("A"), ("Delete Cam", lambda: D.objects.remove(ob("Cam"))), move("Z"))


def test_keyed_group_of_a_deleted_mesh():
    """Two walks over the deletion: no step nobody made, and the keyed number of the group is what each place recorded."""
    from hindsight.bl import datarec
    L.fresh_scene()
    cube("A")
    cube("Z", 5.0)
    L.track_all()
    L.tick_like("baseline")
    places = []

    def tick():
        L.runtime._tick_once()
        datarec.tick()

    def value():
        return D.node_groups["G"].nodes["Value"].outputs[0]

    def did(label, act):
        act()
        C.view_layer.update()
        L.tick_like(label)
        tick()
        g = D.node_groups.get("G")
        places.append((L.max_seq(), g and round(value().default_value, 3)))

    def key(v, frame):
        value().default_value = v
        value().keyframe_insert("default_value", frame=frame)

    def paint():
        m = D.materials.new("M")
        m.use_nodes = True
        ob("A").data.materials.append(m)

    def put():
        D.materials["M"].node_tree.nodes.new("ShaderNodeGroup").node_tree = D.node_groups["G"]

    def steps():
        return [(e.seq, e.meta.get("label")) for h in L.runtime.reg().histories.values() for e in h.entries]

    did("Paint", paint)
    did("Group", lambda: D.node_groups.new("G", "ShaderNodeTree").nodes.new("ShaderNodeValue"))
    did("Put", put)
    did("Key 1", lambda: key(0.3, 1))
    did("Key 20", lambda: key(0.9, 20))
    did("Delete A", lambda: D.meshes.remove(ob("A").data))
    did("Move Z", lambda: setattr(ob("Z").location, "x", 7.0))
    was = steps()
    for seq, number in (places[::-1] + places) * 2:
        L.goto_after(seq)
        tick()
        assert steps() == was, f"the slider made or cut a step: {set(steps()) ^ set(was)}"
        if number in (0.3, 0.9):
            assert round(value().default_value, 3) == number, (number, value().default_value)
    for x in (8.0, 9.0):        # a person goes on: one step each
        n = len(steps())
        did("Move Z", lambda: setattr(ob("Z").location, "x", x))
        assert len(steps()) == n + 1


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    H.finish()
