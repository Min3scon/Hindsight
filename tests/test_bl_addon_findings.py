"""What the checks of #295 and #304 found: values under a driver that went invalid, and node groups in use."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy

import tests.harness as H
from tests import t1_gate_lib as L

C = bpy.context


class HSShake(bpy.types.PropertyGroup):
    influence: bpy.props.FloatProperty(default=0.4)


def _register():
    bpy.utils.register_class(HSShake)
    bpy.types.Object.hs_shake = bpy.props.PointerProperty(type=HSShake)


def _unregister():
    del bpy.types.Object.hs_shake
    bpy.utils.unregister_class(HSShake)


def _evaluate():
    for o in bpy.data.objects:
        o.update_tag()
    C.scene.frame_set(C.scene.frame_current)
    C.view_layer.update()


def _driver_goes_invalid(owner, prop, index, read, write):
    """An add-on's property drives owner.prop; the add-on goes off: no step. Then an edit by hand: a step that walks.
    Then it comes on again: no step."""
    def drive():
        fc = owner().driver_add(*((prop,) if index is None else (prop, index)))
        v = fc.driver.variables.new()
        v.targets[0].id = bpy.data.objects["A"]
        v.targets[0].data_path = "hs_shake.influence"
        fc.driver.expression = v.name
        return fc
    on = True
    _register()
    try:
        fc = drive()
        idb, path, i = fc.id_data, fc.data_path, fc.array_index
        _evaluate(); L.tick_like("driver added")
        assert fc.driver.is_valid, "the driver works while the add-on is on"
        s0 = L.max_seq()
        _unregister(); on = False
        _evaluate(); L.tick_like("add-on off")
        assert not fc.driver.is_valid, "the driver should be invalid with the add-on off"
        assert L.max_seq() == s0, "turning the add-on off made a step"
        old = read()
        write(); new = read()
        assert new != old
        L.tick_like("edit"); s1 = L.max_seq()
        assert s1 > s0, f"no step for the edit {old} -> {new}"
        C.scene.hindsight.use_global = True
        L.goto_after(s0); assert read() == old, (read(), old)
        L.goto_after(s1); assert read() == new, (read(), new)
        _register(); on = True
        fc = idb.animation_data.drivers.find(path, index=i)      # a walk may have made it again
        fc.driver.expression = fc.driver.expression          # clears the invalid mark, as enabling the add-on does
        _evaluate(); L.tick_like("add-on on")
        assert L.max_seq() == s1, "turning the add-on on made a step"
    finally:
        if on:
            _unregister()


def test_driver_invalid_on_a_vector_item():
    L.fresh_scene(); L.track_all(); L.tick_like("baseline")
    b = bpy.data.objects["B"]
    _driver_goes_invalid(lambda: b, "delta_location", 1, lambda: round(b.delta_location[1], 4),
                         lambda: setattr(b, "delta_location", (0, 0.2, 0)))


def test_driver_invalid_on_a_constraint():
    L.fresh_scene()
    b = bpy.data.objects["B"]
    b.constraints.new("COPY_LOCATION").target = bpy.data.objects["C"]
    L.track_all(); L.tick_like("baseline")
    _driver_goes_invalid(lambda: b.constraints[0], "influence", None, lambda: round(b.constraints[0].influence, 4),
                         lambda: setattr(b.constraints[0], "influence", 0.6))


def _group_in_use(tree=None):
    g = bpy.data.node_groups.new("G", "ShaderNodeTree")
    g.interface.new_socket("V", in_out="INPUT", socket_type="NodeSocketFloat")
    n = tree.nodes.new("ShaderNodeGroup")
    n.name, n.node_tree = "gn", g
    n.inputs[0].default_value = 0.4
    return g


def _material():
    L.fresh_scene()
    m = bpy.data.materials.new("M")
    if bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    bpy.data.objects["A"].data.materials.append(m)
    return m


def _edit_walks(change, read):
    L.track_all(); L.tick_like("baseline")
    C.scene.hindsight.use_global = True
    s0, old = L.max_seq(), read()
    change(); new = read()
    L.tick_like("change"); s1 = L.max_seq()
    assert s1 > s0, f"no step for {old} -> {new}"
    L.goto_after(s0); assert read() == old, f"going back leaves {read()}, want {old}"
    L.goto_after(s1); assert read() == new, f"going forward gives {read()}, want {new}"


def test_renaming_a_group_in_use_walks():
    g = _group_in_use(_material().node_tree)
    _edit_walks(lambda: setattr(g, "name", "Renamed"), lambda: g.name)


def test_fake_user_of_a_group_in_use_walks():
    g = _group_in_use(_material().node_tree)
    _edit_walks(lambda: setattr(g, "use_fake_user", True), lambda: g.use_fake_user)


def test_property_of_a_group_in_use_walks():
    g = _group_in_use(_material().node_tree)
    g["version"] = 1
    _edit_walks(lambda: g.__setitem__("version", 2), lambda: g["version"])


def test_world_using_a_group_made_in_the_step():
    L.fresh_scene()
    w = C.scene.world = bpy.data.worlds.new("W")
    if bpy.app.version < (5, 0, 0):
        w.use_nodes = True

    def read():
        n = C.scene.world.node_tree.nodes.get("gn")
        return n and (n.node_tree and n.node_tree.name, [round(i.default_value, 2) for i in n.inputs])
    _edit_walks(lambda: _group_in_use(w.node_tree), read)


def _two_materials():
    ma = _material()
    mb = bpy.data.materials.new("M2")
    if bpy.app.version < (5, 0, 0):
        mb.use_nodes = True
    bpy.data.objects["B"].data.materials.append(mb)
    return ma, mb


def _loose():
    bpy.data.node_groups.new("Loose", "ShaderNodeTree")       # in the scene's record: going back deletes the groups


def _group_values(*mats):
    return [(n.node_tree and n.node_tree.name, [(i.name, round(i.default_value, 2)) for i in n.inputs])
            for m in mats for n in bpy.data.materials[m].node_tree.nodes if n.bl_idname == "ShaderNodeGroup"]


def test_input_value_of_a_group_whose_socket_was_removed():
    m = _material()

    def make():
        g = bpy.data.node_groups.new("G", "ShaderNodeTree")
        old = g.interface.new_socket("Old", in_out="INPUT", socket_type="NodeSocketFloat")
        g.interface.new_socket("Keep", in_out="INPUT", socket_type="NodeSocketFloat")
        g.interface.remove(old)
        n = m.node_tree.nodes.new("ShaderNodeGroup")
        n.node_tree = g
        n.inputs["Keep"].default_value = 0.75
        _loose()
    _edit_walks(make, lambda: _group_values("M"))


def _panel_rows():
    g = bpy.data.node_groups.get("G")
    return g and [(i.item_type, i.name, getattr(i.parent, "name", "")) for i in g.interface.items_tree]


def _paneled_group(m):
    g = _group_in_use(m.node_tree)
    for name, socks in (("Colours", ("Tint", "Shade")), ("More", ("Extra",))):
        p = g.interface.new_panel(name)
        for s in socks:
            g.interface.new_socket(s, in_out="INPUT", socket_type="NodeSocketFloat", parent=p)
    return g


def test_panels_of_a_group_made_again():
    m = _material()
    _edit_walks(lambda: (_paneled_group(m), _loose()), _panel_rows)


def test_panels_changed_on_a_group_in_use():
    g = _paneled_group(_material())
    it = g.interface.items_tree

    def change():
        g.interface.move_to_parent(it["Tint"], it["More"], 0)
        g.interface.remove(it["Colours"])
        g.interface.new_panel("Last")
    _edit_walks(change, _panel_rows)


def test_nested_groups_go_when_walking_back():
    """Groups used only by each other: the inner ones are free once the outer one is gone."""
    _material()

    def make():
        prev = None
        for i in range(3):
            g = bpy.data.node_groups.new(f"D{i}", "ShaderNodeTree")
            if prev is not None:
                g.nodes.new("ShaderNodeGroup").node_tree = prev
            prev = g
    _edit_walks(make, lambda: sorted(g.name for g in bpy.data.node_groups))


def test_nested_groups_two_objects_share():
    """Written in the order of random ids: several times, so that each order comes up."""
    for _ in range(6):
        ma, mb = _two_materials()

        def make():
            prev = None
            for i in range(3):
                g = bpy.data.node_groups.new(f"D{i}", "ShaderNodeTree")
                g.interface.new_socket("V", in_out="INPUT", socket_type="NodeSocketFloat")
                if prev is not None:
                    n = g.nodes.new("ShaderNodeGroup")
                    n.node_tree, n.inputs[0].default_value = prev, 0.25 * i
                prev = g
            for m in (ma, mb):
                n = m.node_tree.nodes.new("ShaderNodeGroup")
                n.node_tree, n.inputs[0].default_value = prev, 0.9
            _loose()

        def read():
            inner = [(g.name, [(n.node_tree and n.node_tree.name, [round(i.default_value, 2) for i in n.inputs])
                               for n in g.nodes]) for g in bpy.data.node_groups]
            return _group_values("M", "M2"), sorted(inner)
        _edit_walks(make, read)


def _cutter_comes_back(mesh_goes):
    L.fresh_scene()
    b = bpy.data.objects["B"]
    b.vertex_groups.new(name="vg").add([0, 1], 0.5, "REPLACE")
    b.shape_key_add(name="Basis")
    k = b.shape_key_add(name="K")
    k.data[3].co.x += 1
    k.value = 0.4
    L.track_all(); L.tick_like("baseline")
    C.scene.hindsight.use_global = True

    def read():
        o = bpy.data.objects["B"]
        return ([(g.name, [round(g.weight(i), 2) for i in (0, 1)]) for g in o.vertex_groups],
                [(x.name, round(x.value, 2), round(x.data[3].co.x, 3)) for x in o.data.shape_keys.key_blocks]
                if o.data.shape_keys else None)
    want, s0, me = read(), L.max_seq(), b.data
    bpy.data.objects.remove(b)
    if mesh_goes == "in the step":
        bpy.data.meshes.remove(me)
    L.tick_like("cut")
    if mesh_goes == "later":
        bpy.data.meshes.remove(me)
    L.goto_after(s0)
    assert read() == want, f"got {read()} want {want}"


def test_vertex_groups_and_shape_keys_when_the_mesh_went_too():
    _cutter_comes_back("in the step")


def test_vertex_groups_and_shape_keys_when_the_mesh_went_later():
    """As in a saved file: a mesh nothing uses isn't in it."""
    _cutter_comes_back("later")


if __name__ == "__main__":
    for t in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        H.run(t)
    H.finish()
