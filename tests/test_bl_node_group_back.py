import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""The Global slider over acts in a Geometry Nodes group makes and cuts no step (WHICH steps, not how many), and what a
node points at is there and gone where it was (#1022)."""
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded
from hindsight.bl import datarec, prefs, runtime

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


def slide(read):
    was, n, seen = which(), count(), {}
    for k in (*range(n, -1, -1), *range(n + 1), 0, n):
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


if __name__ == "__main__":
    H.run(test_what_a_node_points_at)
    H.finish()
