"""#253 follow-up (vrm): a node group made in a step, deleted by a jump back and made again going forward (from its
`@lx:` row) must come back with its add-on properties. vrm keeps `vrm_addon_extension.addon_version` in a
PropertyGroup registered on ShaderNodeTree; the group made again had the defaults, so vrm's sweep still failed.
Add-on free: a PropertyGroup this test registers stands in for vrm's."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L

NODE = "HS Ext Node"
GROUP = "HS Ext Group"


class HSExtProps(bpy.types.PropertyGroup):
    version: bpy.props.IntVectorProperty(size=3)
    label: bpy.props.StringProperty()


def state(m):
    nt = m.node_tree if (bpy.app.version >= (5, 0, 0) or m.use_nodes) else None
    n = nt.nodes.get(NODE) if nt else None
    g = n.node_tree if n is not None else None
    if g is None:
        return (n is not None, None)
    return (True, g.name, tuple(g.hs_ext.version), g.hs_ext.label)


def convert(m):
    g = bpy.data.node_groups.new(GROUP, "ShaderNodeTree")
    g.hs_ext.version = (4, 10, 5)
    g.hs_ext.label = "made in the step"
    n = m.node_tree.nodes.new("ShaderNodeGroup")
    n.name = NODE
    n.node_tree = g


def test_group_made_again_keeps_its_addon_properties():
    bpy.utils.register_class(HSExtProps)
    bpy.types.ShaderNodeTree.hs_ext = bpy.props.PointerProperty(type=HSExtProps)
    L.fresh_scene()
    m = bpy.data.materials.new("HS Ext Mat")
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True        # (4.2: a tree from before the step, so going back takes the group node out of it)
    bpy.data.objects["A"].data.materials.append(m)
    L.track_all()
    sp = bpy.context.scene.hindsight
    sp.use_global = True
    try:
        seqs, states = [L.max_seq()], [state(m)]
        convert(m)
        bpy.data.node_groups.new("HS Ext Loose", "ShaderNodeTree")    # as vrm: a group nothing uses, a scene step too
        L.tick_like("convert")
        seqs.append(L.max_seq())
        states.append(state(m))
        assert states[1] == (True, GROUP, (4, 10, 5), "made in the step"), states
        L.goto_after(seqs[0])
        assert state(m) == states[0], ("back", state(m), states[0])
        assert GROUP not in bpy.data.node_groups, "the jump back did not delete the group: nothing is made again"
        L.goto_after(seqs[1])
        assert state(m) == states[1], ("forward", state(m), states[1])
    finally:
        sp.use_global = False
        del bpy.types.ShaderNodeTree.hs_ext
        bpy.utils.unregister_class(HSExtProps)


if __name__ == "__main__":
    H.run(test_group_made_again_keeps_its_addon_properties)
    H.finish()
