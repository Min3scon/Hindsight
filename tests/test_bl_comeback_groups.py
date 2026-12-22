"""#360: a deleted node group comes back whole, in the modifiers, materials and groups that used it, and goes again
going forward. As in test_bl_comeback_data.py every position is visited back and forth and the whole scene compared."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from hindsight.bl import runtime
from tests import t1_gate_lib as L
from tests.test_bl_comeback_data import D, drive, move, ob, replay


def group(name="GN", kind="GeometryNodeTree", inside=None, amount=0.25):
    """Amount in, Value out, through a Math node or the group inside; a value of its own with a driver."""
    g = D.node_groups.new(name, kind)
    g.interface.new_socket("Amount", in_out="INPUT", socket_type="NodeSocketFloat")
    g.interface.new_socket("Value", in_out="OUTPUT", socket_type="NodeSocketFloat")
    first, last = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
    if inside is None:
        mid = g.nodes.new("ShaderNodeMath")
    else:
        mid = g.nodes.new(kind.replace("Tree", "Group"))
        mid.node_tree = inside
    mid.inputs[0].default_value = amount
    g.links.new(first.outputs[0], mid.inputs[0])
    g.links.new(mid.outputs[0], last.inputs[0])
    g.nodes.new("ShaderNodeValue").name = "Own"
    drive(g, 'nodes["Own"].outputs[0].default_value')
    return g


def use(name, g):
    ob(name).modifiers.new("GN", "NODES").node_group = g


def delete(*names):
    return "Delete " + " and ".join(names), lambda: D.batch_remove([D.node_groups[n] for n in names])


def after(*left):
    """At the newest step: only the groups left there, and the jumps made no step of their own."""
    assert sorted(g.name for g in D.node_groups) == sorted(left), [g.name for g in D.node_groups]
    seq = L.max_seq()
    L.tick_like("Nothing")
    assert L.max_seq() == seq, "a step of its own after the jumps"


def test_group_of_modifiers():
    def setup():
        g = group()
        use("A", g), use("Z", g)
    replay(setup, move("A"), delete("GN"), move("Z"))
    after()


def test_group_of_a_material():
    def setup():
        m = D.materials.new("Red")
        m.use_nodes = True
        n = m.node_tree.nodes.new("ShaderNodeGroup")
        n.node_tree = group("Tint", "ShaderNodeTree")
        n.inputs[0].default_value = 0.75
        shader = next(x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
        m.node_tree.links.new(n.outputs[0], shader.inputs["Roughness"])
        ob("A").data.materials.append(m)
    replay(setup, move("A"), delete("Tint"), move("Z"))
    after()


def test_group_in_a_group():
    """Each deleted alone and both at once. Either object records the inner one: the first by name that uses it."""
    for gone, left in ((("In",), ("Out",)), (("Out",), ("In",)), (("In", "Out"), ())):
        for inner_too in ("", "A", "Z"):
            def setup():
                inner = group("In")
                use("Z" if inner_too == "A" else "A", group("Out", inside=inner))
                if inner_too:
                    use(inner_too, inner)
            print("case", gone, inner_too, flush=True)
            replay(setup, move("A"), delete(*gone), move("Z"))
            after(*left)


def test_renaming_a_node_group_is_no_step():
    """Its name is recorded to make it again with (older files have none): not a change of its own."""
    replay(lambda: use("A", group()), move("A"))
    seq = L.max_seq()
    D.node_groups["GN"].name = "Renamed"
    L.tick_like("Rename")
    assert L.max_seq() == seq
    D.batch_remove([D.node_groups["Renamed"]])
    L.tick_like("Delete the group")
    L.goto_after(seq)
    assert ob("A").modifiers["GN"].node_group.name == "Renamed"


def test_older_file():
    """Its records have no name for a group: opening it makes no step, and a group deleted from now on comes back."""
    replay(lambda: use("A", group()), move("A"))
    for st in runtime._STATES.values():
        for (_adapter, path), v in st.values.items():
            if path.startswith("@ng:"):
                assert v.pop("meta")
    seq = L.max_seq()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "older.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        L.tick_like("Nothing")
        assert L.max_seq() == seq, "opening it made a step"
        D.batch_remove([D.node_groups["GN"]])
        L.tick_like("Delete the group")
        assert L.max_seq() > seq
        L.goto_after(seq)
        assert ob("A").modifiers["GN"].node_group.name == "GN"
        assert len(ob("A").modifiers["GN"].node_group.links) == 2


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    H.finish()
