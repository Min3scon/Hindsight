"""#899: who plays an action is counted from the datablocks that exist. Blender's slot.users() still lists the node tree of a
deleted material, and touching that crashes."""
import gc, glob, os, re, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl.adapters import idprops, materials

D = bpy.data


def trees(n):
    """n materials whose node trees play one slot of one action."""
    H.fresh()
    ms = [D.materials.new("M%d" % i) for i in range(n)]
    for m in ms:
        m.use_nodes = True
        m.node_tree.nodes.new("ShaderNodeValue")
    ms[0].node_tree.keyframe_insert('nodes["Value"].outputs[0].default_value', frame=1)
    first = ms[0].node_tree.animation_data
    for m in ms[1:]:
        (ad := m.node_tree.animation_data_create()).action = first.action
        if hasattr(first, "action_slot"):
            ad.action_slot = first.action_slot
    return ms


def recorded(x):
    return any(k.startswith(idprops.ACT_PREFIX) for k in idprops.anim_of(x))


def test_nobody_asks_a_slot_for_its_users():
    for f in glob.glob(os.path.join(os.path.dirname(idprops.__file__), "..", "**", "*.py"), recursive=True):
        assert not re.search(r"^[^#\n\"]*\.users\(", open(f, encoding="utf8").read(), re.M), f


def test_a_deleted_material_plays_nothing():
    a, b = trees(2)
    assert not recorded(a.node_tree) and not recorded(b.node_tree)
    ad = b.node_tree.animation_data
    act, ad.action = ad.action, None
    assert recorded(a.node_tree)
    ad.nla_tracks.new().strips.new("S", 1, act)
    assert not recorded(a.node_tree)        # a strip plays it too
    D.materials.remove(b); gc.collect()
    assert recorded(a.node_tree)


def test_a_deleted_node_group_is_not_kept():
    m, = trees(1)
    (ob := D.objects.new("O", D.meshes.new("O"))).data.materials.append(m)
    m.node_tree.nodes.new("ShaderNodeGroup").node_tree = g = D.node_groups.new("G", "ShaderNodeTree")
    assert materials.groups_of(ob) == [g]
    D.node_groups.remove(g)
    assert materials.groups_of(ob) == []


if __name__ == "__main__":
    for t in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        H.run(t)
    H.finish()
