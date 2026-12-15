"""#15 sweep triage (vrm): one operation that turns a fresh material into a node-group material, the way vrm's
`mtoon1.enabled` does (use nodes on 4.2, clear the tree, a new shader group, a group node using it, an input value).
Going back must take the group node away and going forward must bring it back with its group and value: vrm reads
its settings from that node, and they came back wrong in the add-on harness's sweep on 4.2 and 5.3."""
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


if __name__ == "__main__":
    H.run(test_group_node_made_in_one_step_comes_back)
    H.finish()
