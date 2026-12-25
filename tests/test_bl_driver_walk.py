"""A value that a driver sets is never the person's: when what the driver reads moves, by hand or by the slider, the
driven object gets no step, and no step after its place is lost. What the person changes beside it is still a step."""
import os, sys, time; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C, D = bpy.context, bpy.data
NODES = lambda: D.materials["Paint"].node_tree
GN = 'modifiers["GN"].properties.inputs.Socket_%d.value' if bpy.app.version >= (5, 2) else 'modifiers["GN"]["Socket_%d"]'
TARGETS = {          # what is driven -> datablock, path, item
    "Value node": (NODES, 'nodes["Value"].outputs[0].default_value'),
    "Value node by name": (NODES, 'nodes["Value"].outputs["Value"].default_value'),
    "input": (NODES, 'nodes["Math"].inputs[0].default_value'),
    "input by name": (NODES, 'nodes["Math"].inputs["Value"].default_value'),
    "one item of RGB by name": (NODES, 'nodes["RGB"].outputs["Color"].default_value', 1),
    "Bevel": (lambda: D.objects["A"], 'modifiers["Bevel"].width'),
    "Bevel in percent": (lambda: D.objects["A"], 'modifiers["Bevel"].width_pct'),
    "Solidify": (lambda: D.objects["A"], 'modifiers["Solidify"].thickness'),
    "Geometry Nodes input": (lambda: D.objects["A"], GN % 1),
    "roughness": (lambda: D.materials["Paint"], "roughness"),
}
KNOWN = {"roughness": 716}            # the material's own values
BESIDE = {           # a value nobody drives, next to the driven one
    "Value node": 'nodes["Math"].inputs[1].default_value', "input": 'nodes["Math"].inputs[1].default_value',
    "one item of RGB by name": 'nodes["RGB"].outputs[0].default_value[0]', "Bevel": 'modifiers["Bevel"].segments',
    "Solidify": 'modifiers["Solidify"].offset', "Geometry Nodes input": GN % 2,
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
    for t, n in (("ShaderNodeValue", "Value"), ("ShaderNodeMath", "Math"), ("ShaderNodeRGB", "RGB")):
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


if __name__ == "__main__":
    H.run(test_what_a_driver_reads_moves_and_the_driven_object_gets_no_step)
    H.run(test_what_the_person_changes_beside_a_driver_is_a_step)
    H.finish()


def test_a_file_from_before_715_loses_no_step():
    """Its steps hold the numbers the drivers had set: read as then, walked as now."""
    from hindsight.bl.adapters import materials, modifiers
    now = materials._driven_sockets, modifiers.driven_slots
    bad = []
    for name in ("Value node", "input", "Bevel", "Geometry Nodes input"):
        scene()
        materials._driven_sockets, modifiers.driven_slots = lambda nt: {}, lambda ob: {}
        materials._MAT_CACHE.clear()
        try:
            do("Add driver", lambda: drive(name))
            do("Move E", lambda: D.objects["E"].location.__setitem__(0, 4))
            do("Move A", lambda: D.objects["A"].location.__setitem__(2, 2))
        finally:
            materials._driven_sockets, modifiers.driven_slots = now
            materials._MAT_CACHE.clear()
        want = steps("A")
        for k in [*range(len(want), -1, -1), *range(1, len(want) + 1)]:
            go("A", k)
        if steps("A") != want or abs(value(name) - 1) > 1e-6:
            bad.append((name, want, steps("A"), value(name)))
    assert not bad, bad
