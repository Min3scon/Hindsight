"""A value that a driver sets is never the person's: when what the driver reads moves, by hand or by the slider, the
driven object gets no step, and no step after its place is lost. What the person changes beside it is still a step."""
import os, sys, tempfile, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from types import SimpleNamespace
import bpy
import hindsight
import tests.harness as H
from hindsight.core import globaltl
from hindsight.bl import datarec, prefs, runtime
from hindsight.bl.adapters import animation, core

C, D = bpy.context, bpy.data
NODES = lambda: D.materials["Paint"].node_tree
GN = 'modifiers["GN"].properties.inputs.Socket_%d.value' if bpy.app.version >= (5, 2) else 'modifiers["GN"]["Socket_%d"]'
TARGETS = {          # what is driven -> datablock, path, item
    "Value node": (NODES, 'nodes["Value"].outputs[0].default_value'),
    "Value node by name": (NODES, 'nodes["Value"].outputs["Value"].default_value'),
    "input": (NODES, 'nodes["Math"].inputs[0].default_value'),
    "input by name": (NODES, 'nodes["Math"].inputs["Value"].default_value'),
    "one item of RGB by name": (NODES, 'nodes["RGB"].outputs["Color"].default_value', 1),
    "one item of an input": (NODES, 'nodes["Vec"].inputs[0].default_value', 1),
    "one item of the only input": (NODES, 'nodes["Sep"].inputs[0].default_value', 1),
    "Bevel": (lambda: D.objects["A"], 'modifiers["Bevel"].width'),
    "Bevel in percent": (lambda: D.objects["A"], 'modifiers["Bevel"].width_pct'),
    "Solidify": (lambda: D.objects["A"], 'modifiers["Solidify"].thickness'),
    "Geometry Nodes input": (lambda: D.objects["A"], GN % 1),
    "roughness": (lambda: D.materials["Paint"], "roughness"),
    "ramp input": (NODES, 'nodes["Ramp"].inputs[0].default_value'),
    "ramp handle": (NODES, 'nodes["Ramp"].color_ramp.elements[1].position'),
    "one item of a ramp handle": (NODES, 'nodes["Ramp"].color_ramp.elements[1].color', 1),
    "one item of a Normal node": (NODES, 'nodes["Normal"].outputs[0].default_value', 1),
}
KNOWN = {"roughness": 716}            # the material's own values
BESIDE = {           # a value nobody drives, next to the driven one
    "Value node": 'nodes["Math"].inputs[1].default_value', "input": 'nodes["Math"].inputs[1].default_value',
    "one item of RGB by name": 'nodes["RGB"].outputs[0].default_value[0]',
    "one item of an input": 'nodes["Vec"].inputs[0].default_value[0]', "Bevel": 'modifiers["Bevel"].segments',
    "Solidify": 'modifiers["Solidify"].offset', "Geometry Nodes input": GN % 2,
    "ramp input": 'nodes["Ramp"].color_ramp.elements[0].color[0]', "ramp handle": 'nodes["Ramp"].color_ramp.elements[1].color[0]',
    "one item of a ramp handle": 'nodes["Ramp"].color_ramp.elements[1].color[0]',
}


def timer():
    for _ in range(3):
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick()


def do(label, fn):
    fn()
    C.view_layer.update()
    datarec.finish_operation(label)
    timer()


def steps(o):
    h = runtime.history_of(D.objects[o])
    return [h.step(i).label for i in range(len(h.entries))] if h else []


def go(o, k):
    C.view_layer.objects.active = D.objects[o]
    runtime.goto(C, k)
    timer()


def total():
    return sum(len(h.entries) for h in runtime.reg().all())


def drive(name, expression="far*0.25"):
    get, path, *item = TARGETS[name]
    f = get().driver_add(path, *item)
    v = f.driver.variables.new()
    v.name, v.type = "far", "TRANSFORMS"
    v.targets[0].id = D.objects["E"]
    f.driver.expression = expression
    get().update_tag()


def value(name):
    get, path, *item = TARGETS[name]
    v = get().path_resolve(path)
    return v[item[0]] if item else v


def scene(use_global=False):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = use_global
    for n, x in (("E", 0), ("A", 3)):
        bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0))
        C.object.name = n
    a = D.objects["A"]
    a.modifiers.new("Bevel", "BEVEL")
    a.modifiers.new("Solidify", "SOLIDIFY")
    g = D.node_groups.new("G", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    for n in ("Size", "Other"):
        g.interface.new_socket(n, in_out="INPUT", socket_type="NodeSocketFloat")
    a.modifiers.new("GN", "NODES").node_group = g
    m = D.materials.new("Paint")
    m.use_nodes = True
    for t, n in (("ShaderNodeValue", "Value"), ("ShaderNodeMath", "Math"), ("ShaderNodeRGB", "RGB"),
                 ("ShaderNodeVectorMath", "Vec"), ("ShaderNodeSeparateXYZ", "Sep"), ("ShaderNodeValToRGB", "Ramp"),
                 ("ShaderNodeRGBCurve", "Curve"), ("ShaderNodeNormal", "Normal")):
        m.node_tree.nodes.new(t).name = n
    a.data.materials.append(m)
    datarec.set_file_tracked(True)
    timer()
    datarec.finish_operation("Start")
    timer()


def run(name):
    scene()
    was = {o: len(steps(o)) for o in "AE"}
    do("Add driver", lambda: drive(name))
    do("Move E", lambda: D.objects["E"].location.__setitem__(0, 4))
    do("Move A", lambda: D.objects["A"].location.__setitem__(2, 2))
    want = {o: steps(o) for o in "AE"}
    assert [len(want[o]) - was[o] for o in "AE"] == [2, 1], (name, want)
    go("A", was["A"] + 1)            # one step back on A, then E back and forward
    for k in (was["E"], was["E"] + 1):
        go("E", k)
    for k in (was["A"], len(want["A"])):         # to before the driver, and forward again
        go("A", k)
    assert {o: steps(o) for o in "AE"} == want, (name, want, {o: steps(o) for o in "AE"})
    assert abs(value(name) - 1) < 1e-6, name


def test_what_a_driver_reads_moves_and_the_driven_object_gets_no_step():
    bad = []
    for name in TARGETS:
        try:
            run(name)
        except AssertionError as e:
            if name not in KNOWN:
                bad.append(str(e)[:200])
        else:
            if name in KNOWN:
                bad.append(f"{name} is right now: take it off KNOWN (#{KNOWN[name]})")
    assert not bad, bad


def test_what_the_person_changes_beside_a_driver_is_a_step():
    bad = []
    for use_global in (False, True):
        for name, path in BESIDE.items():
            scene(use_global)
            get, driven, *item = TARGETS[name]
            fcurve = lambda: get().animation_data.drivers[0]
            n = 2.0

            def beside():
                nonlocal n
                n += 1
                exec(f"x.{path} = {int(n) if 'segments' in path else n / 10}", {"x": get()})
                get().update_tag()

            def check(what, fn, steps=1):
                t = total()
                do(what, fn)
                if total() - t != steps:
                    bad.append((name, "Global" if use_global else "own", what, total() - t))

            def both():
                D.objects["E"].location[0] += 1
                beside()
            check("driver", lambda: drive(name))
            check("beside", beside)
            check("beside, in the tick in which E moves", both, 2)
            for wait in (0.1, 0.3, 1.0):
                h = runtime.history_of(D.objects["A"])
                vis = runtime._visible_uids()
                end = runtime._gpos(vis, runtime._groups(vis)) if use_global else h.cursor
                for k in (end - 1, end):
                    C.view_layer.objects.active = D.objects["A"]
                    runtime.goto(C, k)
                time.sleep(wait)
                check(f"beside, {wait} s after a jump", beside)
            check("expression", lambda: (setattr(fcurve().driver, "expression", "far*0.5"), get().update_tag()))
            check("mute", lambda: (setattr(fcurve(), "mute", True), get().update_tag()))
            check("unmute", lambda: (setattr(fcurve(), "mute", False), get().update_tag()))
            check("remove", lambda: (get().driver_remove(driven, *item), get().update_tag()))
            check("keyframe", lambda: get().keyframe_insert(driven, index=item[0] if item else -1, frame=1))
    print("RESULT person", 2 * len(BESIDE) * 11 - len(bad), "of", 2 * len(BESIDE) * 11)
    assert not bad, bad


def test_a_file_from_before_715_loses_no_step():
    """Its steps hold the numbers the drivers had set: read as then, walked as now."""
    from hindsight.bl.adapters import materials, modifiers
    now = materials.driven_sockets, modifiers.driven_slots
    bad = []
    for name in ("Value node", "input", "one item of an input", "one item of the only input", "Bevel", "Geometry Nodes input"):
        scene()
        materials.driven_sockets, modifiers.driven_slots = lambda nt, anim: {}, lambda ob: {}
        materials._MAT_CACHE.clear()
        try:
            do("Add driver", lambda: drive(name))
            do("Move E", lambda: D.objects["E"].location.__setitem__(0, 4))
            do("Move A", lambda: D.objects["A"].location.__setitem__(2, 2))
        finally:
            materials.driven_sockets, modifiers.driven_slots = now
            materials._MAT_CACHE.clear()
        want = steps("A")
        for k in [*range(len(want), -1, -1), *range(1, len(want) + 1)]:
            go("A", k)
        if steps("A") != want or abs(value(name) - 1) > 1e-6:
            bad.append((name, want, steps("A"), value(name)))
    assert not bad, bad


def test_a_modifiers_own_property_with_a_driver_comes_back_with_its_modifier():
    """4.2: the modifier removed and one step back: it has its property again, and the driver sets it."""
    if bpy.app.version >= (5, 0):
        return                       # Blender takes no property of one's own on a modifier there
    scene()
    mods = D.objects["A"].modifiers
    mods["GN"]["mine"] = 0.5
    TARGETS["mine"] = (lambda: D.objects["A"], 'modifiers["GN"]["mine"]')
    do("Property", lambda: None)
    do("Move E", lambda: D.objects["E"].location.__setitem__(0, 4))
    do("Add driver", lambda: drive("mine"))
    do("Remove", lambda: mods.remove(mods["GN"]))
    want = steps("A")
    for k in (len(want) - 1, len(want), len(want) - 1):
        go("A", k)
        assert "GN" not in mods if k == len(want) else mods["GN"].get("mine") == 1.0, (k, mods["GN"].get("mine"), [f.driver.is_valid for f in D.objects["A"].animation_data.drivers])
    assert steps("A") == want, (want, steps("A"))


def test_a_driver_that_reads_its_own_material_comes_back_and_the_walk_cuts_nothing():
    """bpy.data doesn't list a material's own node tree: the driver came back without what it reads, its value 0, and the
    next jump took that for a step. (A copy of the material has a tree of its own.)"""
    scene()
    m = D.materials["Paint"]
    nodes = m.node_tree.nodes

    def add():
        f = m.node_tree.driver_add('nodes["Vec"].inputs[0].default_value', 1)
        v = f.driver.variables.new()
        v.name = "far"
        v.targets[0].id_type, v.targets[0].id = "NODETREE", m.node_tree
        v.targets[0].data_path = 'nodes["Math"].inputs[0].default_value'
        f.driver.expression = "far"
        m.node_tree.update_tag()

    do("Add driver", add)
    for x in (0.25, 0.75):
        do("Type", lambda: nodes["Vec"].inputs[0].default_value.__setitem__(0, x))
    want, n = steps("A"), len(steps("A"))
    for k in [*range(n - 1, -1, -1), *range(1, n + 1)]:
        go("A", k)
        if k > n - 3:
            now = [round(x, 5) for x in nodes["Vec"].inputs[0].default_value][:2]
            assert now == [(0.0, 0.25, 0.75)[k - n + 2], 0.5], (k, now)
    assert steps("A") == want, (want, steps("A"))
    idmap = datarec.idmap
    trees = m.node_tree, m.copy().node_tree
    uids = [idmap.claim(t) for t in trees]
    assert uids[0] != uids[1] and [idmap.find(u) for u in uids] == list(trees), uids


def test_a_value_typed_after_opening_a_file_with_a_broken_driver_is_a_step():
    """The driver broke before the file was saved: what the person types first is theirs, not the break."""
    bad = []
    for use_global in (False, True):
        for name in TARGETS.keys() - {"mine"}:
            scene(use_global)
            do("Move E", lambda: D.objects["E"].location.__setitem__(0, 1))
            do("Add driver", lambda: drive(name, "1/far"))
            do("Broke", lambda: D.objects["E"].location.__setitem__(0, 0))
            f = os.path.join(tempfile.mkdtemp(), "x.blend")
            bpy.ops.wm.save_as_mainfile(filepath=f)
            H.fresh()
            prefs.FORCE["record_scope"] = "EVERYTHING"
            bpy.ops.wm.open_mainfile(filepath=f)
            timer()
            get, path, *item = TARGETS[name]
            made = []
            for v in (0.7, 0.4):
                t = total()
                do("Typed", lambda: exec(f"x{'' if path[0] == '[' else '.'}{path}{item or ''} = {v}", {"x": get()}))
                made.append((total() - t, round(value(name), 3)))
            if made != [(1, 0.7), (1, 0.4)]:
                bad.append((name, use_global, made))
    assert not bad, bad


LISTS = {            # a value that is a list or stands in one -> its datablock, the driven item, the one the person changes
    "constraint": (lambda: D.objects["A"], ("constraints[0].min_x", -1), "constraints[0].max_x"),
    "next constraint": (lambda: D.objects["A"], ("constraints[0].min_x", -1), "constraints[1].influence"),
    "bone": (lambda: D.objects["Rig"], ('pose.bones["Bone"].location', 0), 'pose.bones["Bone"].location[1]'),
    "bone's constraint": (lambda: D.objects["Rig"], ('pose.bones["Bone"].constraints[0].min_x', -1),
                          'pose.bones["Bone"].constraints[0].max_x'),
    "modifier": (lambda: D.objects["A"], ('modifiers["Array"].relative_offset_displace', 0),
                 'modifiers["Array"].relative_offset_displace[1]'),
    "scene": (lambda: C.scene, ("gravity", 0), "gravity[1]"),
    "scene, another value": (lambda: C.scene, ("audio_volume", -1), "gravity[1]"),
    "world": (lambda: C.scene.world, ("color", 0), "color[1]"),
    "light": (lambda: D.objects["Lamp"].data, ("color", 0), "color[1]"),
}


def list_scene(use_global):
    scene(use_global)
    bpy.ops.object.light_add(type="POINT", location=(0, 5, 0))
    C.object.name = "Lamp"
    bpy.ops.object.armature_add(location=(0, 9, 0))
    C.object.name = "Rig"
    for owner in (D.objects["A"], D.objects["Rig"].pose.bones["Bone"]):
        for _ in range(2):
            owner.constraints.new("LIMIT_LOCATION")
    D.objects["A"].modifiers.new("Array", "ARRAY")
    C.scene.world = C.scene.world or D.worlds.new("World")
    do("Start", lambda: None)


def test_a_stroke_after_going_far_back_in_global_is_the_only_new_step():
    """#647, #715: the later steps stay, and the object a driver sets gets no step nobody made."""
    scene(True)
    do("Add driver", lambda: drive("Bevel"))
    e = D.objects["E"]
    for i in range(12):
        do("Move E", lambda: e.location.__setitem__(0, i + 1))
        H.enter(e, "SCULPT")
        H.fake_stroke(e, i, n=3)
        assert runtime.commit(e) is not None, i
        timer()
    was = {o: steps(o) for o in "AE"}
    runtime.global_goto(C, 4, True)
    timer()
    assert e.location[0] < 12 and {o: steps(o) for o in "AE"} == was
    H.fake_stroke(e, 7, n=3)
    assert runtime.commit(e) is not None
    timer()
    now = {o: steps(o) for o in "AE"}
    print("RESULT far stroke in Global", {o: (len(was[o]), len(now[o])) for o in "AE"})
    assert now["A"] == was["A"] and now["E"][:-2] == was["E"] and now["E"][-2:] == ["Back to step 4", "Sculpt"], (was, now)
    for k in (0, 4, len(globaltl.global_groups(runtime.reg()))):
        runtime.global_goto(C, k, True)
        timer()
        assert {o: steps(o) for o in "AE"} == now, k
        assert k < 4 or abs(value("Bevel") - e.location[0] * 0.25) < 1e-6, (k, value("Bevel"), e.location[0])


def test_what_the_person_changes_in_a_list_with_a_driven_item_is_a_step():
    bad = []
    for use_global in (False, True):
        for name, (get, slot, path) in LISTS.items():
            list_scene(use_global)

            def driver():
                f = get().driver_add(*slot)
                v = f.driver.variables.new()
                v.name, v.type = "far", "TRANSFORMS"
                v.targets[0].id = D.objects["E"]
                f.driver.expression = "far*0.25"
            do("Add driver", driver)
            for i, val in enumerate((0.25, 0.75)):       # alone, and in the tick in which the driver sets its item anew
                t = total()

                def change():
                    if i:
                        D.objects["E"].location[0] += 1
                    exec(f"x.{path} = {val}", {"x": get()})
                do("Beside", change)
                if total() - t != 1 + i:
                    bad.append((name, "Global" if use_global else "own", i, total() - t))
            if use_global:                               # back over the last and forward again: both values come back
                vis = runtime._visible_uids()
                end, t, seen = runtime._gpos(vis, runtime._groups(vis)), total(), []
                for k in (end - 1, end):
                    runtime.goto(C, k)
                    timer()
                    seen.append(eval(f"x.{path}", {"x": get()}))
                if [round(x, 4) for x in seen] != [0.25, 0.75] or total() != t:
                    bad.append((name, "walked", seen, total() - t))
    print("RESULT lists", 4 * len(LISTS) - len(bad), "of", 4 * len(LISTS))
    assert not bad, bad


KEYED = {            # a list with one item keyed -> its datablock, path, the keyed item (the person changes the next one)
    "location": (lambda: D.objects["A"], "location", 0),
    "object colour": (lambda: D.objects["A"], "color", 0),
    "material": (lambda: D.materials["Paint"], "diffuse_color", 0),
    "RGB node": (NODES, 'nodes["RGB"].outputs[0].default_value', 0),
    "input": (NODES, 'nodes["Vec"].inputs[0].default_value', 0),
    "colour input": (NODES, 'nodes["Principled BSDF"].inputs["Base Color"].default_value', 0),
    **{k: (get, *slot) for k, (get, slot, _) in LISTS.items() if slot[1] == 0},
}


def test_what_the_person_changes_in_a_list_with_a_keyed_item_is_a_step():
    bad = []
    for use_global in (False, True):
        for name, (get, path, item) in KEYED.items():
            list_scene(use_global)
            C.scene.frame_set(1)

            def put(i, val):
                get().path_resolve(path)[i] = val

            def key():
                for frame, val in ((1, 0.1), (21, 0.9)):
                    put(item, val)
                    get().keyframe_insert(path, index=item, frame=frame)
                C.scene.frame_set(1)
            do("Key", key)
            wrong, seen = [], []
            for what, frame, val, want in (("nothing", None, None, 0), ("alone", None, 0.25, 1),
                                           ("another frame", 11, None, 0), ("both", 16, 0.75, 1)):
                t, was = total(), get().path_resolve(path)[item]

                def change():
                    if frame:
                        C.scene.frame_set(frame)
                    if val:
                        put(item + 1, val)
                do("Beside", change)
                if total() - t != want or (frame and get().path_resolve(path)[item] == was):
                    wrong.append((what, total() - t))
            if use_global:                               # back over the last and forward again: both values come back
                vis = runtime._visible_uids()
                end, t = runtime._gpos(vis, runtime._groups(vis)), total()
                for k in (end - 1, end):
                    runtime.goto(C, k)
                    timer()
                    seen.append(round(get().path_resolve(path)[item + 1], 4))
                if seen != [0.25, 0.75] or total() != t:
                    wrong.append(("walked", seen, total() - t))
            if wrong:
                bad.append((name, "Global" if use_global else "own", *wrong))
    print("RESULT keyed", 2 * len(KEYED) - len(bad), "of", 2 * len(KEYED))
    assert not bad, bad


def test_a_broken_or_muted_driver_leaves_the_value_to_the_person():
    """A driver whose expression fails, or a muted one, sets nothing: what the person changes under it is a step, and
    every place keeps its value, its driver and its label, back and forward, also in the file opened again."""
    bad = []
    for use_global in (False, True):
        for name in ("Value node", "one item of an input", "Bevel", "Solidify", "Geometry Nodes input"):
            get, path, *item = TARGETS[name]
            scene(use_global)

            def curves():
                return [f for f in get().animation_data.drivers] if get().animation_data else []

            def put(v):
                st, _dot, last = path.rpartition(".")
                if item:
                    get().path_resolve(path)[item[0]] = v
                elif st:
                    setattr(get().path_resolve(st), last, v)
                else:                                   # 'modifiers["GN"]["Socket_1"]', before 5.2
                    get().modifiers["GN"]["Socket_1"] = v
                get().update_tag()

            def each(attr, v):
                for f in curves():
                    setattr(f if attr == "mute" else f.driver, attr, v)
                get().update_tag()

            def now():
                return round(value(name), 4), [(f.driver.expression, f.mute) for f in curves()]

            def pos():
                if use_global:
                    vis = runtime._visible_uids()
                    return runtime._gpos(vis, runtime._groups(vis))
                return runtime.history_of(D.objects["A"]).cursor

            wrong, places = [], {}
            for label, fn in (("Broken", lambda: drive(name, "1/0")), ("By hand", lambda: put(0.5)),
                              ("Repaired", lambda: each("expression", "0.25")), ("Broken 2", lambda: each("expression", "(")),
                              ("Removed", lambda: get().driver_remove(path, *item)), ("After", lambda: put(0.75)),
                              ("Driven", lambda: drive(name, "0.25")), ("Muted", lambda: each("mute", True)),
                              ("By hand 2", lambda: put(0.5)), ("Heard", lambda: each("mute", False))):
                t = total()
                do(label, fn)
                if total() - t != 1:
                    wrong.append((label, total() - t))
                places[pos()] = now()
            for when in ("", "opened "):
                if when:
                    f = os.path.join(tempfile.mkdtemp(), "x.blend")
                    bpy.ops.wm.save_as_mainfile(filepath=f)
                    H.fresh()
                    prefs.FORCE["record_scope"] = "EVERYTHING"
                    bpy.ops.wm.open_mainfile(filepath=f)
                    timer()
                labels = steps("A")
                for k in sorted(places)[::-1] + sorted(places)[1:]:
                    go("A", k)
                    if (pos(), now()) != (k, places[k]):
                        wrong.append((when, k, pos(), now(), places[k]))
                if steps("A") != labels:
                    wrong.append((when, "steps", steps("A")))
            if wrong:
                bad.append((name, "Global" if use_global else "own", len(wrong), *wrong[:3]))
    print("RESULT broken", 10 - len(bad), "of", 10)
    assert not bad, bad


def test_the_value_set_after_a_light_loses_its_driver_is_a_step():
    """4.2 tells nobody that a driver is removed: the light's kept record still called the value driven, and what the
    person set next was no step. The same for a driver in its nodes."""
    for use_global, in_nodes in ((False, False), (True, False), (False, True), (True, True)):
        scene(use_global)
        light = bpy.data.lights.new("Lamp", "POINT")
        light.use_nodes = in_nodes
        owner, path = (light.node_tree, 'nodes["Emission"].inputs[1].default_value') if in_nodes else (light, "energy")
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("Lamp", light))
        do("Light", lambda: None)

        def add():
            owner.driver_add(path).driver.expression = "0.375"
            owner.update_tag()
        do("Add", add)
        do("Remove", lambda: owner.driver_remove(path))
        n = total()
        do("By hand", lambda: exec(f"x.{path} = 0.5", {"x": owner}))
        assert total() == n + 1, ("Global" if use_global else "own", in_nodes, total() - n)
        k = total() if use_global else len(steps("Lamp"))
        for place, want in ((k - 1, 0.375), (k, 0.5)):      # what the driver left stays the value before it
            go("Lamp", place)
            lamp = D.objects["Lamp"].data
            now = (lamp.node_tree if in_nodes else lamp).path_resolve(path)
            assert now == want, ("Global" if use_global else "own", in_nodes, place, now, want)
    print("RESULT light 4 of 4")


def test_a_jump_that_puts_drivers_back_updates_the_scene_once():
    """However many drivers come back: once per object made a jump over 1,000 of them take many times as long."""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = True
    bpy.ops.mesh.primitive_cube_add()
    obs = [bpy.data.objects.new(f"D{i}", C.object.data) for i in range(6)]
    for o in obs:
        C.scene.collection.objects.link(o)
    datarec.set_file_tracked(True)
    timer()
    do("Start", lambda: None)

    def add():
        for o in obs:
            o.driver_add("location", 0).driver.expression = "0.375"
            o.update_tag()

    def place():
        vis = runtime._visible_uids()
        return runtime._gpos(vis, runtime._groups(vis))
    before = place()
    do("Drive", add)
    after = place()
    runtime.goto(C, before)
    timer()
    assert not any(o.animation_data and o.animation_data.drivers for o in obs)
    updates, inside, real = [], [False], datarec.let_drivers_run
    asked, blender = [], datarec.bpy        # (an update that finds nothing to do tells no handler: the asking counts too)
    layer = SimpleNamespace(update=lambda: asked.append(C.view_layer.update()))
    fake = SimpleNamespace(**{n: getattr(bpy, n) for n in ("app", "data", "ops", "props", "types", "utils")},
                           context=SimpleNamespace(view_layer=layer, scene=C.scene))

    def count(*_):
        if inside[0]:
            updates.append(1)

    def watched():
        inside[0], datarec.bpy = True, fake
        try:
            real()
        finally:
            inside[0], datarec.bpy = False, blender
    bpy.app.handlers.depsgraph_update_post.append(count)
    datarec.let_drivers_run = watched
    try:
        runtime.goto(C, after)
    finally:
        datarec.let_drivers_run = real
        bpy.app.handlers.depsgraph_update_post.remove(count)
    print("RESULT scene updates for 6 drivers put back:", len(updates), flush=True)
    assert all(len(o.animation_data.drivers) == 1 for o in obs)
    assert len(updates) == len(asked) == 1, (len(updates), len(asked))


def test_a_jump_goes_onto_blenders_undo_after_its_drivers_have_run():
    """Blender runs a broken driver once and that writes 0: Blender's own undo must get the scene after that is put right."""
    push, stops, bad = datarec.push_undo, runtime._multires_stops, []
    for way in ("own", "in parts", "Global"):
        scene(way == "Global")
        a = D.objects["A"]
        do("Broken driver", lambda: (setattr(a.driver_add("location", 0).driver, "expression", "nobody"), a.update_tag()))
        do("By hand", lambda: a.location.__setitem__(0, 7))
        vis = runtime._visible_uids()
        end = runtime._gpos(vis, runtime._groups(vis)) if way == "Global" else len(steps("A"))
        go("A", end - 2)
        seen = []

        def watched():
            seen.append((len(datarec._PLAYED), D.objects["A"].location[0], len(D.objects["A"].animation_data.drivers)))
            return push()
        datarec.push_undo = watched
        if way == "in parts":
            left = [1]
            runtime._multires_stops = lambda h, pos: [pos] if left and left.pop() else []
        try:
            C.view_layer.objects.active = D.objects["A"]
            runtime.goto(C, end)
        finally:
            datarec.push_undo, runtime._multires_stops = push, stops
        if seen != [(0, 7, 1)] or D.objects["A"].location[0] != 7:
            bad.append((way, seen, D.objects["A"].location[0]))
    print("RESULT before Blender's undo", 3 - len(bad), "of 3", flush=True)
    assert not bad, bad


def test_only_the_adapters_asked_for_are_read():
    scene()
    whole = datarec.capture(D.objects["A"])
    some = datarec.capture(D.objects["A"], ("rna",))
    assert some == {k: v for k, v in whole.items() if k[0] == "rna"} and 0 < len(some) < len(whole)


def test_a_driver_that_breaks_by_itself_leaves_the_value_to_the_person():
    """1/far with far = 0: breaking is no step, what the person types then is, and the slider keeps it. Before the driver
    the value is what it was. Set again with far = 1 it runs again, in no step."""
    bad = []
    for use_global in (False, True):
        for name, (get, slot, _path) in LISTS.items():
            if name == "scene, another value" or not use_global and name in ("scene", "world"):
                continue
            if "constraint" in name:
                continue                 # #763: a step at the break
            list_scene(use_global)
            path = slot[0] + (f"[{slot[1]}]" if slot[1] >= 0 else "")
            now = lambda: round(eval(f"x.{path}", {"x": get()}), 3)
            do("Move E", lambda: D.objects["E"].location.__setitem__(0, 1))
            was, start = now(), total()

            def driver():
                f = get().driver_add(*slot)
                v = f.driver.variables.new()
                v.name, v.type = "far", "TRANSFORMS"
                v.targets[0].id = D.objects["E"]
                f.driver.expression = "1/far"
            do("Add driver", driver)
            made = [total() - start]
            for fn in (lambda: D.objects["E"].location.__setitem__(0, 0), lambda: exec(f"x.{path} = 0.7", {"x": get()}),
                       lambda: exec(f"x.{path} = 0.4", {"x": get()})):
                t = total()
                do("Change", fn)
                made.append(total() - t)
            seen, t = [], total()
            if use_global:
                vis = runtime._visible_uids()
                end = runtime._gpos(vis, runtime._groups(vis))
                back = lambda k: (runtime.goto(C, k), timer())
            else:
                o = "Rig" if name.startswith("bone") else "Lamp" if name == "light" else "A"
                end, back = len(steps(o)), lambda k: go(o, k)
            for k in (end - 1, end, end - (4 if use_global else 3), end):
                back(k)
                seen.append(now())
            if made != [1, 1, 1, 1] or seen != [0.7, 0.4, was, 0.4] or total() != t:
                bad.append((name, "Global" if use_global else "own", made, seen, was, total() - t))
                continue
            t = total()
            D.objects["E"].location[0] = 1
            f = get().animation_data.drivers[0]
            f.driver.expression = f.driver.expression
            do("Runs again", lambda: None)
            if total() - t != 1 or now() != 1:
                bad.append((name, "runs again", total() - t, now()))
    print("RESULT broken by itself, bad:", len(bad), bad[:4])
    assert not bad, bad


def test_a_driver_that_breaks_and_runs_again_makes_no_step_and_hides_none():
    """1/far by turns: only what the person does is a step: under the broken driver, after going back there, and beside."""
    bad = []
    for name in ("one item of an input", "Bevel", "Geometry Nodes input"):
        scene()
        get, path, *item = TARGETS[name]
        put = lambda p, v: (exec(f"x{'' if p[0] == '[' else '.'}{p} = {v}", {"x": get()}), get().update_tag())
        far = lambda x: D.objects["E"].location.__setitem__(0, x)

        def again():
            far(1)
            f = get().animation_data.drivers[0]
            f.driver.expression = f.driver.expression
            get().update_tag()
        do("Move E", lambda: far(1))
        do("Add driver", lambda: drive(name, "1/far"))
        made = []
        for label, fn in (("breaks", lambda: far(0)), ("typed", lambda: put(path + str(item or ""), 0.7)), ("back", None),
                          ("typed there", lambda: put(path + str(item or ""), 0.3)),
                          ("beside", lambda: put(BESIDE[name], 2)), ("runs again", again), ("breaks again", lambda: far(0)),
                          ("typed again", lambda: put(path + str(item or ""), 0.6))):
            if fn is None:
                go("A", len(steps("A")) - 1)
                continue
            was = {o: list(steps(o)) for o in "AE"}
            do(label, fn)
            assert all(list(steps(o))[:len(was[o])] == was[o] for o in "AE"), (name, label, "a step went or changed")
            made.append((label, *(len(steps(o)) - len(was[o]) for o in "AE")))
        want = [("breaks", 0, 1), ("typed", 1, 0), ("typed there", 2, 0), ("beside", 1, 0), ("runs again", 0, 1),
                ("breaks again", 0, 1), ("typed again", 1, 0)]      # typed there: "Back to step 1" and the value
        at, shown = len(steps("A")), {}
        for k in (*range(at, 0, -1), *range(1, at + 1)):
            go("A", k)
            shown.setdefault(k, set()).add(round(value(name), 3))
        go("A", at - 2)
        if (made != want or round(value(name), 3) != 0.3 or len(steps("A")) != at
                or [shown[k] for k in (at - 4, at - 2, at)] != [{0.7}, {0.3}, {0.6}] or shown[at - 3] != shown[1]):
            bad.append((name, made, value(name), shown))
    assert not bad, bad


def test_a_materials_own_value_is_the_persons_again_when_its_driver_goes():
    """4.2 tells nobody that a driver is removed."""
    scene()
    do("Add driver", lambda: drive("roughness"))
    do("Remove", lambda: D.materials["Paint"].driver_remove("roughness"))
    for v in (0.7, 0.4):
        t = total()
        do("Typed", lambda: setattr(D.materials["Paint"], "roughness", v))
        assert total() - t == 1, (v, total() - t)
    go("A", len(steps("A")) - 1)
    assert abs(value("roughness") - 0.7) < 1e-6, value("roughness")


def test_a_change_made_without_hindsight_beside_a_driver():
    """The file was changed where Hindsight is not installed. A broken driver in the same material: what the person types
    after opening is a step. A driver that was added there: that it breaks later is none."""
    made, vec = {}, 'nodes["Vec"].inputs[0].default_value'
    for way in ("broken", "added"):
        scene()
        far = lambda x: D.objects["E"].location.__setitem__(0, x)

        def driver():
            f = (NODES().driver_add(vec, 1) if way == "broken" else D.objects["A"].driver_add('modifiers["Bevel"].width'))
            v = f.driver.variables.new()
            v.name, v.type, v.targets[0].id = "far", "TRANSFORMS", D.objects["E"]
            f.driver.expression = "1/far"
        do("Move E", lambda: far(1))
        if way == "broken":
            do("Add driver", driver)
            do("Broke", lambda: far(0))
        f = os.path.join(tempfile.mkdtemp(), "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f)
        hindsight.unregister()
        H._registered[0] = False
        bpy.ops.wm.open_mainfile(filepath=f)
        NODES().nodes["Math"].inputs[1].default_value = 3
        if way == "added":
            driver()
        C.view_layer.update()
        bpy.ops.wm.save_as_mainfile(filepath=f)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=f)
        timer()
        assert steps("A")[-1] == runtime.OUTSIDE_LABEL, (way, steps("A"))
        for label, fn in ((("typed", lambda: NODES().path_resolve(vec).__setitem__(1, 0.7)),) if way == "broken" else
                          (("breaks", lambda: far(0)),)):
            n = len(steps("A"))
            do(label, fn)
            made[way] = len(steps("A")) - n
    assert made == {"broken": 1, "added": 0}, made


def test_a_datablock_that_comes_back_keeps_its_identity():
    """Blender uses the address of a removed datablock again: a material's own tree that stands there now is another one."""
    scene()
    idmap, g, tree = datarec.idmap, D.node_groups["G"], D.materials["Paint"].node_tree
    u, other = idmap.claim(g), idmap.claim(tree)
    idmap._own(u, tree, tree.as_pointer())      # (played: the group stood where the tree is)
    assert (idmap.claim(g), idmap.claim(tree)) == (u, other) and u != other


def test_a_keyframe_under_a_broken_driver_shows_again():
    """A value with a keyframe and a broken driver shows the keyframe's value, also after jumps over steps beside it."""
    for use_global in (True, False):
        scene(use_global)
        a = D.objects["A"]

        def key(x):
            a.location[1] = x
            a.keyframe_insert("location", index=1, frame=1)
            a.update_tag()

        def broken():
            a.driver_add("location", 1).driver.expression = "nobody"
            a.update_tag()
        for label, fn in (("Key", lambda: key(3.0)), ("Driver", broken), ("Key", lambda: key(2.0)),
                          ("Beside", lambda: setattr(a.location, "z", 4.0)), ("Beside", lambda: setattr(a.location, "z", 5.0))):
            do(label, fn)
        C.view_layer.objects.active = a
        for back in (1, 1, 2, 1, 2):
            for turn in (bpy.ops.hindsight.step_back, bpy.ops.hindsight.step_forward):
                for _ in range(back):
                    turn()
                    timer()
                    assert abs(a.location[1] - 2.0) < 1e-4, (use_global, back, turn.idname(), a.location[1])


def typed(idb, path, item=-1):
    """The driver that "#frame/9" typed into a field makes: two keyframes and no modifier, in 4.2 too (its driver_add
    makes a modifier and no keyframes)."""
    f = idb.driver_add(path, item)
    f.driver.type, f.driver.expression = "SCRIPTED", "frame/9"
    if not len(f.keyframe_points):
        f.modifiers.remove(f.modifiers[0])
        f.extrapolation = "LINEAR"
        for x in (0, 1):
            f.keyframe_points.insert(x, x, options={"FAST"}).interpolation = "LINEAR"
        f.update()
    idb.update_tag()


def test_a_driver_typed_into_a_field_comes_back_as_it_was():
    """#806: typed at frame 1, the object moved at frame 74, then the slider: 4.2 put another curve back, which made a
    step "Change" at the end and cut the move from the place before it."""
    bad, n = [], 0
    for use_global in (False, True):
        for name in ("location", "constant", "Bevel", "input", "shape key", "custom property", "light"):
            scene(use_global)
            ob = D.objects["A"]
            if name == "light":
                ob = D.objects.new("Lamp", D.lights.new("Lamp", "POINT"))
                C.scene.collection.objects.link(ob)
            elif name == "shape key":
                ob.shape_key_add(name="Basis")
                ob.shape_key_add(name="Key 1")
            ob["mine"] = 0.5
            C.scene.frame_set(1)
            do("Ready", lambda: None)
            idb, path, *item = {"location": (ob, "location", 2), "constant": (ob, "location", 2),
                                "custom property": (ob, '["mine"]'),
                                "light": (ob.data, "energy"),
                                "shape key": (getattr(ob.data, "shape_keys", None), 'key_blocks["Key 1"].value'),
                                "Bevel": (ob, TARGETS["Bevel"][1]), "input": (NODES(), TARGETS["input"][1])}[name]
            groups = lambda: len(globaltl.global_groups(runtime.reg()))
            was = len(steps(ob.name)), groups()
            def drive_it():
                typed(idb, path, *item)
                if name == "constant":           # (set by the person in the Drivers editor)
                    f = idb.animation_data.drivers[0]
                    f.extrapolation = "CONSTANT"
                    f.update()
            do("Drive", drive_it)
            C.scene.frame_set(74)
            timer()
            do("Move", lambda: ob.location.__setitem__(1, 2))
            want, every = steps(ob.name), total()
            assert want[was[0]:] == ["Drive", "Move"] and groups() == was[1] + 2, (name, use_global, want, was, groups())
            seen = []
            for k in (0, 2, 0, 1, 2, 1, 0, 2):
                if use_global:
                    runtime.global_goto(C, was[1] + k, True)
                    timer()
                else:
                    go(ob.name, was[0] + k)
                ad = idb.animation_data
                seen.append((steps(ob.name) == want and total() == every, bool(ad and len(ad.drivers)) == (k > 0),
                             abs(ob.location[1] - 2 * (k == 2)) < 1e-6))
            n += 1
            if not all(map(all, seen)):
                bad.append((name, "Global" if use_global else "own", steps(ob.name)[was[0]:], seen.index(next(x for x in seen if not all(x)))))
    print(f"RESULT typed {n - len(bad)} of {n}")
    assert [b[:2] for b in bad] == ([("shape key", "own")] if bpy.app.version >= (5, 0) else []), bad       # known: #811


def shaped(f, how):
    """What a person does to a driver's curve in the Drivers editor."""
    f.extrapolation = "CONSTANT" if "constant" in how else "LINEAR"
    if how == "keys by hand":
        for x, y in ((5, 2), (9, 9)):
            f.keyframe_points.insert(x, y)
    elif how != "constant":
        rise = 0 if how == "flat" else 0.3
        for i in (0, -1):
            k = f.keyframe_points[i]
            k.handle_left_type = k.handle_right_type = "FREE"
            k.handle_left, k.handle_right = (k.co[0] - 0.3, k.co[1] - rise), (k.co[0] + 0.3, k.co[1] + rise)
    f.update()
    f.id_data.update_tag()


def test_a_driver_curve_shaped_by_hand_comes_back_as_it_was():
    """How a curve goes on past its ends is recorded: it was guessed from flat end handles, and stayed when the slider
    went back before the change. A modifier that driver_add makes in 4.2 stays under keyframes set by hand."""
    def seen():
        C.view_layer.update()
        a = D.objects["A"].animation_data
        f = a.drivers[0] if a and len(a.drivers) else None
        z = round(D.objects["A"].location[2], 3)
        return f and (z, f.extrapolation, len(f.modifiers), len(f.keyframe_points))
    for use_global in (False, True):
        for how in ("flat", "constant", "free constant", "keys by hand"):
            scene(use_global)
            C.scene.frame_set(74)
            place = lambda: len(globaltl.global_groups(runtime.reg())) if use_global else len(steps("A"))
            want = {place(): seen()}
            def drive_it():
                if how == "keys by hand":
                    D.objects["A"].driver_add("location", 2).driver.expression = "frame/9"
                    D.objects["A"].update_tag()
                else:
                    typed(D.objects["A"], "location", 2)
            for label, fn in (("Drive", drive_it), ("Shape", lambda: shaped(D.objects["A"].animation_data.drivers[0], how)),
                              ("Move", lambda: D.objects["A"].location.__setitem__(1, 2))):
                do(label, fn)
                want[place()] = seen()
            ks, every = sorted(want), total()
            assert len(ks) == 4, (how, use_global, want)
            for k in (ks[0], ks[3], ks[1], ks[2], ks[0], ks[2], ks[1], ks[3]):
                if use_global:
                    runtime.global_goto(C, k, True)
                    timer()
                else:
                    go("A", k)
                assert (seen(), total()) == (want[k], every), (how, use_global, ks.index(k), seen(), want[k], total(), every)
    # a record from before #717 has neither: no change by itself, and guessed when the driver is made again
    f = D.objects["A"].animation_data.drivers[0]
    now = animation._driver_values(f)
    old = {k: v for k, v in now.items() if k not in ("extrapolation", "modified")}
    assert not core._without_animated(old, now) and core._without_animated(dict(now, extrapolation="CONSTANT"), dict(now, extrapolation="LINEAR"))
    for how in ("constant", "LINEAR"):
        scene()
        ob = D.objects["A"]
        typed(ob, "location", 2)
        shaped(ob.animation_data.drivers[0], how)
        old = animation._driver_values(ob.animation_data.drivers[0])
        del old["extrapolation"]
        ob.driver_remove("location", 2)
        animation._write_drivers(ob, ob.animation_data, [old])
        assert ob.animation_data.drivers[0].extrapolation == how.upper(), how


def test_a_record_with_an_unknown_extrapolation_changes_no_driver():
    """A damaged record is refused before the drivers there are removed, not after the first one is made again."""
    scene()
    ob = D.objects["A"]
    for i in (0, 1):
        ob.driver_add("location", i).driver.expression = f"{i} + 0.25"
    now = lambda: [animation._driver_values(f) for f in ob.animation_data.drivers]
    was = now()
    for bad in ("SIDEWAYS", None, 3, ["LINEAR"]):
        want = [dict(was[0], path="scale"), dict(was[1], expression="9"), dict(was[0], path="rotation_euler", extrapolation=bad)]
        for w in (want, [dict(was[0], expression="9"), dict(was[1], extrapolation=bad)]):
            core.REFUSED.clear()
            animation.write_anim(ob, dict(animation.anim_values(ob), drivers=w))
            assert now() == was and core.REFUSED, (bad, now())
    core.REFUSED.clear()


def test_two_objects_with_a_broken_driver_show_their_own_value_after_one_jump():
    """Blender runs a broken driver once and writes 0: every object a jump put one back on gets its value again."""
    scene(True)
    was = len(globaltl.global_groups(runtime.reg()))
    for o in "AE":
        ob = D.objects[o]
        do("Break", lambda: setattr(ob.driver_add("location", 2).driver, "expression", "nope"))
        do("By hand", lambda: ob.location.__setitem__(2, 0.5))
    end, n = len(globaltl.global_groups(runtime.reg())), total()
    for k in (was, end, was, end):
        runtime.global_goto(C, k, True)
        timer()
    got = [round(D.objects[o].location[2], 4) for o in "AE"]
    print("RESULT two broken", got, total() - n)
    assert got == [0.5, 0.5] and total() == n, (got, total() - n)


if __name__ == "__main__":
    H.run(test_what_a_driver_reads_moves_and_the_driven_object_gets_no_step)
    H.run(test_what_the_person_changes_beside_a_driver_is_a_step)
    H.run(test_a_file_from_before_715_loses_no_step)
    H.run(test_a_modifiers_own_property_with_a_driver_comes_back_with_its_modifier)
    H.run(test_a_driver_that_reads_its_own_material_comes_back_and_the_walk_cuts_nothing)
    H.run(test_a_value_typed_after_opening_a_file_with_a_broken_driver_is_a_step)
    H.run(test_a_stroke_after_going_far_back_in_global_is_the_only_new_step)
    H.run(test_what_the_person_changes_in_a_list_with_a_driven_item_is_a_step)
    H.run(test_what_the_person_changes_in_a_list_with_a_keyed_item_is_a_step)
    H.run(test_a_broken_or_muted_driver_leaves_the_value_to_the_person)
    H.run(test_the_value_set_after_a_light_loses_its_driver_is_a_step)
    H.run(test_a_jump_that_puts_drivers_back_updates_the_scene_once)
    H.run(test_a_jump_goes_onto_blenders_undo_after_its_drivers_have_run)
    H.run(test_only_the_adapters_asked_for_are_read)
    H.run(test_a_driver_that_breaks_by_itself_leaves_the_value_to_the_person)
    H.run(test_a_driver_that_breaks_and_runs_again_makes_no_step_and_hides_none)
    H.run(test_a_materials_own_value_is_the_persons_again_when_its_driver_goes)
    H.run(test_a_change_made_without_hindsight_beside_a_driver)
    H.run(test_a_datablock_that_comes_back_keeps_its_identity)
    H.run(test_a_keyframe_under_a_broken_driver_shows_again)
    H.run(test_a_driver_typed_into_a_field_comes_back_as_it_was)
    H.run(test_a_driver_curve_shaped_by_hand_comes_back_as_it_was)
    H.run(test_two_objects_with_a_broken_driver_show_their_own_value_after_one_jump)
    H.finish()
