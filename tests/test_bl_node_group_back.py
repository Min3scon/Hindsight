import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""The Global slider over acts in a Geometry Nodes group makes and cuts no step (WHICH steps, not how many), and what a
node points at is there and gone where it was (#1022)."""
import tempfile
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded
from hindsight.bl import datarec, prefs, runtime
from hindsight.bl.adapters import modifiers

D, C, O = bpy.data, bpy.context, bpy.ops
which = lambda: {(h.uid, e.seq, e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries}
count = lambda: len(runtime._groups(runtime._visible_uids()))


def start(seed):
    H.fresh()
    seeded(seed)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    for n in "OP":
        O.mesh.primitive_cube_add()
        C.object.name = n
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    look()


def group():
    g = D.node_groups.new("G", "GeometryNodeTree")
    for name, io in (("A", "INPUT"), ("gone", "INPUT"), ("B", "OUTPUT"), ("C", "INPUT")):
        g.interface.new_socket(name, in_out=io, socket_type="NodeSocketGeometry")
    g.interface.remove(g.interface.items_tree["gone"])
    D.objects["O"].modifiers.new("N", "NODES").node_group = g


def slide(read, first=0):
    was, n, seen = which(), count(), {}
    for k in (*range(n, first - 1, -1), *range(first, n + 1), first, n):
        goto("global", k)
        datarec.finish_operation("Change")
        look()
        assert which() == was, (k, n, sorted(x[2] for x in was - which()), sorted(x[2] for x in which() - was))
        assert seen.setdefault(k, read()) == read(), (k, seen[k], read())
    return seen


def test_what_a_node_points_at():
    for kind, sock, target in (("GeometryNodeObjectInfo", "Object", lambda: D.objects["P"]),
                               ("GeometryNodeSetMaterial", "Material", lambda: D.materials.get("Ma") or D.materials.new("Ma"))):
        def node():
            D.node_groups["G"].nodes.new(kind).name = "X"

        def choose():
            D.node_groups["G"].nodes["X"].inputs[sock].default_value = target()

        def points_at():
            x = D.node_groups.get("G") and D.node_groups["G"].nodes.get("X")
            v = x and x.inputs[sock].default_value
            return v and v.name
        for seed in range(4):
            start(seed)
            for f in (group, node, choose, move, move):
                act(f)
            n, seen = count(), slide(points_at)
            assert [bool(seen[k]) for k in (n, n - 2, n - 3)] == [True, True, False], (kind, seen)


def test_a_node_and_the_modifiers_own_input():
    """the same choice in a node and in the modifier's own input, in one step and in two; a number, a text and a pointer
    with no name to find again (a linked one) stay as they are"""
    def ident(name):
        return next(i.identifier for i in D.node_groups["G"].interface.items_tree if i.name == name)

    def put(name, v):
        m = D.objects["O"].modifiers["N"]
        if hasattr(m, "properties"):        # Blender 5.2
            getattr(m.properties.inputs, ident(name)).value = v
        else:
            m[ident(name)] = v

    def has(name):
        m = D.objects["O"].modifiers.get("N")
        if m is None or m.node_group is None:
            return None
        v = getattr(m.properties.inputs, ident(name)).value if hasattr(m, "properties") else m[ident(name)]
        return v.name if isinstance(v, bpy.types.ID) else v

    def full():
        group()
        g = D.node_groups["G"]
        for name, t in (("mat", "Material"), ("far", "Material"), ("num", "Float"), ("text", "String")):
            g.interface.new_socket(name, in_out="INPUT", socket_type="NodeSocket" + t)
        g.nodes.new("GeometryNodeSetMaterial").name = "X"

    def fill():
        put("num", 2.5)
        put("text", "hello")
        put("far", D.materials["Far"])

    def in_node():
        D.node_groups["G"].nodes["X"].inputs["Material"].default_value = D.materials["Ma"]

    def in_modifier():
        put("mat", D.materials["Ma"])

    def both():
        in_node()
        in_modifier()

    lib = os.path.join(tempfile.mkdtemp(), "lib.blend")
    for acts in ((both,), (in_node, in_modifier), (in_modifier, in_node)):
        for seed in range(4):
            H.fresh()
            D.libraries.write(lib, {D.materials.new("Far")}, fake_user=True)
            start(seed)
            with D.libraries.load(lib, link=True) as (_a, b):
                b.materials = ["Far"]
            D.materials.new("Ma").use_fake_user = True
            look()
            act(full)
            act(fill)
            first = count()
            for f in (*acts, move, move):
                act(f)

            def read():
                x = D.node_groups.get("G") and D.node_groups["G"].nodes.get("X")
                v = x and x.inputs["Material"].default_value
                return (v and v.name, *map(has, ("mat", "far", "num", "text")))
            n, seen = count(), slide(read, first)
            keep = ("Far", 2.5, "hello")
            assert seen[n] == seen[n - 2] == ("Ma", "Ma", *keep), (acts, seen)
            assert seen[first] == (None, None, *keep), (acts, seen)
    m = D.objects["O"].modifiers["N"]
    if not hasattr(m, "properties"):        # what a record doesn't hold: only what points at something is emptied
        modifiers._set_modifier(D.objects["O"], m, {})
        assert [has(x) for x in ("mat", "far", "num", "text")] == [None, None, 2.5, "hello"]


if __name__ == "__main__":
    H.run(test_what_a_node_points_at)
    H.run(test_a_node_and_the_modifiers_own_input)
    H.finish()
