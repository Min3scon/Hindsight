"""#15 batch 3: the two harness-noise handlers of tests/addons/scenarios.py. They are narrow: only a collection linked to
no scene is linked in, and the Node Arrange step is skipped only (with the reason) where ui_scale reads 0.0."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bpy

import tests.harness as H
from tests.addons import scenarios as SC


def test_orphan_collections_are_linked_in_but_others_are_left():
    sc = bpy.context.scene
    orphan = bpy.data.collections.new("HS orphan")
    kept = bpy.data.collections.new("HS kept")
    sc.collection.children.link(kept)
    assert SC.link_orphan_collections(sc) == 1
    assert orphan in list(sc.collection.children_recursive) and kept.users == 1
    assert SC.link_orphan_collections(sc) == 0                     # nothing left to link


def test_node_arrange_skips_only_without_ui_scale():
    assert SC.skip_no_ui_scale() == "skip"
    ops = dict(SC._node_arrange(os.getcwd()))
    assert list(ops) == ["a material with three nodes", "arrange the nodes"]
    if bpy.context.preferences.system.ui_scale != 0.0:
        return                                                     # a window was open: the step really runs
    bpy.data.objects.new("A", bpy.data.meshes.new("A"))
    ops["a material with three nodes"]()
    assert ops["arrange the nodes"]() == "skip"


if __name__ == "__main__":
    H.run(test_orphan_collections_are_linked_in_but_others_are_left)
    H.run(test_node_arrange_skips_only_without_ui_scale)
    H.finish()
