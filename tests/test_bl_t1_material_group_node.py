"""#15 sweep triage (vrm): one operation that turns a fresh material into a node-group material, the way vrm's
`mtoon1.enabled` does (use nodes on 4.2, clear the tree, a new shader group, a group node using it, an input value).
Going back must take the group node away and going forward must bring it back with its group and value: vrm reads
its settings from that node, and they came back wrong in the add-on harness's sweep on 4.2 and 5.3.
On the global timeline a jump back also deletes the node groups made in that step (nothing uses them there), so going
forward must make them again, nested ones too, with their names (vrm finds its groups by name). The jump deletes
them when the scene is part of it: vrm's step also makes a group nothing uses (the scene's loose inventory)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

NODE = "HS Output"


def state(m):
    nt = m.node_tree if (bpy.app.version >= (5, 0, 0) or m.use_nodes) else None
    n = nt.nodes.get(NODE) if nt else None
    if n is None:
        return (nt is not None, None)
    return (True, getattr(n.node_tree, "name", None), round(n.inputs["Factor"].default_value, 5) if "Factor" in n.inputs else "no input")


def convert(m):
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    g = bpy.data.node_groups.new("HS Output Group", "ShaderNodeTree")
    g.interface.new_socket("Factor", in_out="INPUT", socket_type="NodeSocketFloat")
    g.nodes.new("NodeGroupInput")
    n = nt.nodes.new("ShaderNodeGroup")
    n.name = NODE
    n.node_tree = g
    n.inputs["Factor"].default_value = 0.75
    inner = bpy.data.node_groups.new("HS Inner Group", "ShaderNodeTree")
    inner.interface.new_socket("Strength", in_out="INPUT", socket_type="NodeSocketFloat")
    gi = g.nodes.new("ShaderNodeGroup")
    gi.name = "HS Inner"
    gi.node_tree = inner
    gi.inputs["Strength"].default_value = 0.25


def nested(m):
    """state(m), and the group node inside the group: its group's name and its input value."""
    nt = m.node_tree if (bpy.app.version >= (5, 0, 0) or m.use_nodes) else None
    n = nt.nodes.get(NODE) if nt else None
    gi = n.node_tree.nodes.get("HS Inner") if (n is not None and n.node_tree is not None) else None
    if gi is None:
        return (state(m), None)
    return (state(m), getattr(gi.node_tree, "name", None),
            round(gi.inputs["Strength"].default_value, 5) if "Strength" in gi.inputs else "no input")


def test_group_node_made_in_one_step_comes_back():
    L.fresh_scene()
    m = bpy.data.materials.new("HS Mat")
    a = bpy.data.objects["A"]
    a.data.materials.append(m)
    L.track_all()
    states = [state(m)]
    convert(m)
    L.tick_like("convert")
    states.append(state(m))
    assert states[1] == (True, "HS Output Group", 0.75), states
    h = runtime.history_of(a)
    runtime._goto_history(h, 0, True)
    assert state(m) == states[0], ("back", state(m), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert state(m) == states[1], ("forward", state(m), states[1])


def test_group_node_comes_back_on_the_global_timeline():
    L.fresh_scene()
    m = bpy.data.materials.new("HS Mat")
    bpy.data.objects["A"].data.materials.append(m)
    L.track_all()
    sp = bpy.context.scene.hindsight
    sp.use_global = True
    try:
        seqs, states = [L.max_seq()], [nested(m)]
        convert(m)
        bpy.data.node_groups.new("HS Loose Group", "ShaderNodeTree")    # vrm makes one nothing uses: a scene step too
        L.tick_like("convert")
        seqs.append(L.max_seq())
        states.append(nested(m))
        assert states[1] == ((True, "HS Output Group", 0.75), "HS Inner Group", 0.25), states
        assert seqs[1] != seqs[0], seqs
        L.goto_after(seqs[0])
        assert nested(m) == states[0], ("back", nested(m), states[0])
        L.goto_after(seqs[1])
        assert nested(m) == states[1], ("forward", nested(m), states[1])
    finally:
        sp.use_global = False


if __name__ == "__main__":
    H.run(test_group_node_made_in_one_step_comes_back)
    H.run(test_group_node_comes_back_on_the_global_timeline)
    H.finish()
