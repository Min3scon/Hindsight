"""A value that a driver sets is never the person's: when what the driver reads moves, by hand or by the slider, the
driven object gets no step, and no step after its place is lost. By number and by name, on nodes and a Bevel."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl import datarec, prefs, runtime

C, D = bpy.context, bpy.data
NODES = lambda: D.materials["Paint"].node_tree
TARGETS = {
    "Value node": (NODES, 'nodes["Value"].outputs[0].default_value'),
    "Value node by name": (NODES, 'nodes["Value"].outputs["Value"].default_value'),
    "input": (NODES, 'nodes["Math"].inputs[0].default_value'),
    "input by name": (NODES, 'nodes["Math"].inputs["Value"].default_value'),
    "Bevel": (lambda: D.objects["A"], 'modifiers["Bevel"].width'),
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


def run(name):
    get, path = TARGETS[name]
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    C.scene.hindsight.use_global = False
    for n, x in (("E", 0), ("A", 3)):
        bpy.ops.mesh.primitive_cube_add(location=(x, 0, 0))
        C.object.name = n
    a = D.objects["A"]
    a.modifiers.new("Bevel", "BEVEL")
    m = D.materials.new("Paint")
    m.use_nodes = True
    for t, n in (("ShaderNodeValue", "Value"), ("ShaderNodeMath", "Math")):
        m.node_tree.nodes.new(t).name = n
    a.data.materials.append(m)
    datarec.set_file_tracked(True)
    timer()
    datarec.finish_operation("Start")
    timer()

    def drive():
        f = get().driver_add(path)
        v = f.driver.variables.new()
        v.name, v.type = "far", "TRANSFORMS"
        v.targets[0].id = D.objects["E"]
        f.driver.expression = "far*0.25"
        get().update_tag()
    was = {o: len(steps(o)) for o in "AE"}
    do("Add driver", drive)
    do("Move E", lambda: D.objects["E"].location.__setitem__(0, 4))
    do("Move A", lambda: D.objects["A"].location.__setitem__(2, 2))
    want = {o: steps(o) for o in "AE"}
    assert [len(want[o]) - was[o] for o in "AE"] == [2, 1], (name, want)
    go("A", was["A"] + 1)            # one step back on A, then E back and forward
    for k in (was["E"], was["E"] + 1):
        go("E", k)
    assert {o: steps(o) for o in "AE"} == want, (name, want, {o: steps(o) for o in "AE"})
    assert abs(get().path_resolve(path) - 1) < 1e-6, name


def test_what_a_driver_reads_moves_and_the_driven_object_gets_no_step():
    bad = []
    for name in TARGETS:
        try:
            run(name)
        except AssertionError as e:
            bad.append(str(e)[:200])
    assert not bad, bad


if __name__ == "__main__":
    H.run(test_what_a_driver_reads_moves_and_the_driven_object_gets_no_step)
    H.finish()
