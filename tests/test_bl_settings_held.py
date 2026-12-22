"""#324, #325: a reference to a scene's Hindsight settings still works after a save, and a file whose settings
nobody changed gets none, also when the sidebar was drawn."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy

import tests.harness as H
from hindsight.bl import cleanup, props, runtime, ui_panel

TMP = tempfile.mkdtemp(prefix="hs_held_")


def _save(name):
    path = os.path.join(TMP, name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=False)
    return path


def test_a_reference_held_across_a_save_still_works():
    H.fresh()
    sc = bpy.context.scene
    sh = sc.hindsight                       # as a script holds it, every setting at its default
    where = sh.as_pointer()
    _save("held")
    assert sc.hindsight.as_pointer() == where, "the save freed the settings"
    sh.frames_per_step = 7
    assert sc.hindsight.frames_per_step == 7, "a write after the save was lost"


def test_drawing_and_reading_store_nothing_in_the_file():
    H.fresh()
    sc = bpy.context.scene
    sh = ui_panel._scene_props(bpy.context)         # what the sidebar draws
    assert sh.frames_per_step == 2 and sh.filter_mode == "NONE" and not sh.movie_mode
    assert props.settings(sc).preserve_modes is True
    runtime._scrub_key(bpy.context)
    assert not props.stored(sc), "reading made Blender store the settings"
    path = _save("drawn")
    assert b"frames_per_step" not in open(path, "rb").read() and not props.stored(sc)


def test_a_setting_changed_in_the_sidebar_goes_to_the_scene():
    H.fresh()
    sc = bpy.context.scene
    sh = ui_panel._scene_props(bpy.context)
    _save("clicked")                                # a button drawn before the save, clicked after it
    sh.use_global = True
    sh.frames_per_step = 5
    assert sc.hindsight.use_global and sc.hindsight.frames_per_step == 5
    assert runtime.reg().use_global
    props._let_go()
    assert ui_panel._scene_props(bpy.context) == sc.hindsight
    assert sc.hindsight.use_global and sc.hindsight.frames_per_step == 5


def test_after_a_load_and_a_removal_the_settings_work():
    H.fresh()
    sc = bpy.context.scene
    held = sc.hindsight
    held.use_global = True
    path = _save("loaded")
    del held        # Blender frees the old file's groups itself: a write to one crashes it, also without Hindsight
    bpy.ops.wm.open_mainfile(filepath=path)
    sc = bpy.context.scene
    assert sc.hindsight.use_global
    cleanup.remove()
    assert not props.stored(sc) and not props.settings(sc).use_global
    sc.hindsight.use_global = True
    assert sc.hindsight.use_global


def test_a_reference_held_across_a_removal_still_works():
    H.fresh()
    sc = bpy.context.scene
    sh = sc.hindsight
    sh.frames_per_step = 7
    sh.filter_mode = "BLACKLIST"
    sh.filter_collections.add()
    cleanup.remove()
    assert props.stored(sc), "the removal freed the settings a script holds"
    assert not props._group(sc).keys(), "a setting is still in the file"
    assert sh.frames_per_step == 2 and sh.filter_mode == "NONE" and not sh.filter_collections
    sh.frames_per_step = 5
    assert sc.hindsight.frames_per_step == 5, "a write after the removal was lost"
    del sh
    cleanup.remove()
    assert not props.stored(sc), "nobody holds the settings, and they are still in the file"


def test_a_filter_row_held_across_a_removal_still_works():
    H.fresh()
    sc = bpy.context.scene
    coll = bpy.data.collections.new("held row")
    row = sc.hindsight.filter_collections.add()
    row.collection = coll
    cleanup.remove()
    rows = props._group(sc) and props._group(sc).get("filter_collections")
    assert rows is not None and len(rows) == 1, "the removal freed the filter row a script holds"
    assert not rows[0].keys(), "the row's collection is still in the file"
    assert ui_panel._scene_props(bpy.context) != sc.hindsight, "the sidebar draws settings that are on their way out"
    assert row.collection is None
    row.collection = coll
    assert sc.hindsight.filter_collections[0].collection == coll, "a write after the removal was lost"
    del row, rows
    cleanup.remove()
    assert not props.stored(sc), "nobody holds the row, and it is still in the file"


def test_the_reference_count_rises_only_while_the_settings_are_held():
    """What drop_empty relies on, on every Blender version."""
    H.fresh()
    sc = bpy.context.scene
    seen = {"start": list(props._REFS), "fresh": props._refs()}
    sc.hindsight.filter_collections.add().collection = bpy.data.collections.new("counted")
    sc.hindsight.use_global = True
    seen["written"] = props._refs()
    ui_panel._scene_props(bpy.context).frames_per_step
    seen["drawn"] = props._refs()
    path = _save("counted")
    seen["saved"] = props._refs()
    bpy.ops.wm.open_mainfile(filepath=path)
    seen["loaded"] = props._refs()
    sc = bpy.context.scene
    held = sc.hindsight
    seen["settings held"] = props._refs()
    del held
    row = sc.hindsight.filter_collections[0]
    seen["row held"] = props._refs()
    del row
    cleanup.remove()
    seen["removed"] = props._refs()
    print("  reference counts", seen)
    for k, n in seen.items():
        assert n == [seen["start"][0] + (k == "settings held"), seen["start"][1] + (k == "row held")], (k, seen)


for fn in (test_a_reference_held_across_a_save_still_works, test_a_reference_held_across_a_removal_still_works,
           test_a_filter_row_held_across_a_removal_still_works,
           test_the_reference_count_rises_only_while_the_settings_are_held,
           test_drawing_and_reading_store_nothing_in_the_file,
           test_a_setting_changed_in_the_sidebar_goes_to_the_scene,
           test_after_a_load_and_a_removal_the_settings_work):
    H.run(fn)
H.finish()
