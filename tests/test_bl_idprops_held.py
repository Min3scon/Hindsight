"""A jump writes into another add-on's settings group and never frees it: a reference the add-on's panel or
script holds still works afterwards (the same fault as #324)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from hindsight.bl.adapters import idprops


class HELD_PG_item(bpy.types.PropertyGroup):
    size: bpy.props.FloatProperty()


class HELD_PG_settings(bpy.types.PropertyGroup):
    amount: bpy.props.IntProperty(default=3)
    label: bpy.props.StringProperty()
    target: bpy.props.PointerProperty(type=bpy.types.Object)
    item: bpy.props.PointerProperty(type=HELD_PG_item)
    items: bpy.props.CollectionProperty(type=HELD_PG_item)


def _object():
    H.fresh()
    ob = bpy.data.objects.new("Held", None)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _fill(ob, n):
    s = ob.held
    s.amount, s.label, s.item.size, s.target = n, f"n{n}", n / 2, ob
    if not len(s.items):
        s.items.add()
    s.items[0].size = n


def _works(ob, held, item):
    """The add-on's own references, taken before the jump, still are its settings."""
    assert (ob.held.as_pointer(), ob.held.item.as_pointer()) == (held.as_pointer(), item.as_pointer()), \
        "the add-on's group was freed"
    held.amount, item.size = 41, 8.5
    assert (ob.held.amount, ob.held.item.size) == (41, 8.5), "a write of the add-on was lost"


def test_a_jump_to_other_values_keeps_the_group():
    ob = _object()
    _fill(ob, 5)
    then = idprops.id_props(ob)
    _fill(ob, 9)
    held, item, row = ob.held, ob.held.item, ob.held.items[0].as_pointer()
    idprops.write_id_props(ob, then)
    assert idprops.id_props(ob) == then
    s = ob.held
    assert (s.amount, s.label, s.item.size, s.items[0].size, s.target) == (5, "n5", 2.5, 5.0, ob)
    assert s.items[0].as_pointer() == row, "a collection's item was freed"
    _works(ob, held, item)


def test_a_jump_to_before_the_group_was_set_keeps_it_empty():
    ob = _object()
    then = idprops.id_props(ob)
    _fill(ob, 9)
    held, item = ob.held, ob.held.item
    idprops.write_id_props(ob, then)
    assert idprops.id_props(ob) == then, "the emptied group reads as a change"
    assert (ob.held.amount, ob.held.label, ob.held.item.size, len(ob.held.items)) == (3, "", 0.0, 0)
    _works(ob, held, item)


def test_a_plain_custom_property_still_comes_and_goes():
    ob = _object()
    before = idprops.id_props(ob)
    ob["mine"] = {"a": 1, "b": {"c": 2.0}}
    then = idprops.id_props(ob)
    ob["mine"] = 7
    idprops.write_id_props(ob, then)
    assert ob["mine"].to_dict() == {"a": 1, "b": {"c": 2.0}}
    idprops.write_id_props(ob, before)
    assert "mine" not in ob.keys(), "an empty custom property was left"


bpy.utils.register_class(HELD_PG_item)
bpy.utils.register_class(HELD_PG_settings)
bpy.types.Object.held = bpy.props.PointerProperty(type=HELD_PG_settings)
for fn in (test_a_jump_to_other_values_keeps_the_group, test_a_jump_to_before_the_group_was_set_keeps_it_empty,
           test_a_plain_custom_property_still_comes_and_goes):
    H.run(fn)
H.finish()
