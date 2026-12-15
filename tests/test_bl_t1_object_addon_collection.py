"""#262 (MeasureIt's "add segment"): an add-on's CollectionProperty registered on Object (Object.MeasureGenerator)
whose items have an IntProperty counter and a CollectionProperty of their own; a step adds the object's first item
and a segment to it and counts it. Going back and forward to the step and a save and reopen must show the item, its
count and its segment again (MeasureIt read measureit_num 0 where the step recorded 1): the collection was recorded
as each item's keys only. Add-on free: a PropertyGroup this test registers stands in for MeasureIt's Object.MeasureGenerator."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L


class HSMeasItem(bpy.types.PropertyGroup):
    glidea: bpy.props.IntProperty()
    size: bpy.props.FloatProperty(default=1.0)


class HSMeasGen(bpy.types.PropertyGroup):
    num: bpy.props.IntProperty(default=0)
    segs: bpy.props.CollectionProperty(type=HSMeasItem)


def state():
    return tuple((g.num, tuple((s.name, s.glidea, round(s.size, 4)) for s in g.segs))
                 for g in bpy.data.objects["A"].hs_meas)


def add_segment():
    gens = bpy.data.objects["A"].hs_meas
    g = gens[0] if len(gens) else gens.add()     # as MeasureIt: the object's one generator, made by the first segment
    s = g.segs.add()
    s.name = "seg %d" % g.num
    s.glidea = 7
    s.size = 2.5
    g.num += 1


def test_object_addon_collection_item_goes_back_forward_and_reloads():
    bpy.utils.register_class(HSMeasItem)
    bpy.utils.register_class(HSMeasGen)
    bpy.types.Object.hs_meas = bpy.props.CollectionProperty(type=HSMeasGen)
    L.fresh_scene()
    L.track_all()
    try:
        seqs, states = [L.max_seq()], [state()]
        add_segment()
        L.tick_like("add segment")
        seqs.append(L.max_seq())
        states.append(state())
        assert states == [(), ((1, (("seg 0", 7, 2.5),)),)], states
        L.goto_after(seqs[0])
        assert state() == states[0], ("back", state(), states[0])
        L.goto_after(seqs[1])
        assert state() == states[1], ("forward", state(), states[1])
        path = os.path.join(tempfile.mkdtemp(prefix="hs_t1_obj_coll_"), "coll.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        assert state() == states[1], ("reopened", state(), states[1])
        L.goto_after(seqs[0])
        assert state() == states[0], ("reopened, back", state(), states[0])
        L.goto_after(seqs[1])
        assert state() == states[1], ("reopened, forward", state(), states[1])
    finally:
        del bpy.types.Object.hs_meas
        bpy.utils.unregister_class(HSMeasGen)
        bpy.utils.unregister_class(HSMeasItem)


if __name__ == "__main__":
    H.run(test_object_addon_collection_item_goes_back_forward_and_reloads)
    H.finish()
