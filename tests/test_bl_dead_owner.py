"""#899: who plays an action is counted from the datablocks that exist. Blender's slot.users() still lists the node tree of a
deleted material, and touching that crashes."""
import gc, glob, os, re, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from hindsight.bl.adapters import animation, idprops, materials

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


def shared_action():
    """An object and its shape key play a slot each of one action (#810)."""
    H.fresh()
    ob = D.objects.new("O", D.meshes.new("O"))
    bpy.context.collection.objects.link(ob)
    ob.shape_key_add(name="Basis"); ob.shape_key_add(name="K")
    ob.keyframe_insert("location", frame=1)
    k, a = ob.data.shape_keys, ob.animation_data.action
    ad = k.animation_data_create(); ad.action = a; ad.action_slot = a.slots.new(id_type="KEY", name="K")
    k.key_blocks["K"].keyframe_insert("value", frame=1)
    return ob, k, a


def players(a):
    n = [animation.slot_players(a, s) for s in a.slots]
    assert n == [len(s.users()) for s in a.slots], n        # Blender's own list: right while nothing was deleted
    return n


def test_one_that_does_not_play_the_slot_does_not_count():
    if "slots" not in bpy.types.Action.bl_rna.properties:       # (4.2)
        return
    for way in ("constraint", "bone", "property", "strip", "meta"):
        ob, k, a = shared_action()
        p = D.objects.new("P", D.armatures.new("P") if way == "bone" else None)
        bpy.context.collection.objects.link(p)
        if way == "property":
            p["held"] = a
        elif way in ("strip", "meta"):
            tr = p.animation_data_create().nla_tracks.new()
            tr.strips.new("S", 1, a).action_slot = a.slots[0]
        else:
            if way == "bone":
                bpy.context.view_layer.objects.active = p
                bpy.ops.object.mode_set(mode="EDIT")
                p.data.edit_bones.new("B").tail = 0, 0, 1
                bpy.ops.object.mode_set(mode="OBJECT")
            c = (p.pose.bones["B"] if way == "bone" else p).constraints.new("ACTION")
            c.action = a; c.action_slot = a.slots[0]
        if way == "meta":
            in_metas(p, 2)
        assert players(a) == [1 if way == "property" else 2, 1], way
        assert recorded(k), way             # its keys: nobody else plays them


def in_metas(ob, depth):
    """Puts the object's strips into a meta strip, and that one into another."""
    win = bpy.context.window or bpy.context.window_manager.windows[0]
    area = win.screen.areas[0]
    was, area.type = area.type, "NLA_EDITOR"
    bpy.context.view_layer.objects.active = ob; ob.select_set(True)
    with bpy.context.temp_override(window=win, area=area, region=[r for r in area.regions if r.type == "WINDOW"][0]):
        for _ in range(depth):
            for t in ob.animation_data.nla_tracks:
                for s in t.strips:
                    s.select = True
            bpy.ops.nla.meta_add()
    area.type = was
    s, n = ob.animation_data.nla_tracks[0].strips[0], 0
    while s.type == "META":
        s, n = s.strips[0], n + 1
    assert n == depth and s.action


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
