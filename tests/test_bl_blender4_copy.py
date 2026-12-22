import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Blender 5 copies the custom properties of a file from Blender 4 into its system properties when it reads it and saves
both; nothing brings that copy up to date. Blender 4.5 lays the copy over the custom properties when it opens the file
again: every step made in Blender 5 was gone. Hindsight's own properties must not be in that copy."""
import shutil
import tempfile

import bpy

import hindsight
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import cleanup, idmap, persistence, prefs, runtime

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "old_records", "land_bpy42.blend")
D = bpy.data


def steps() -> list:
    return sorted((e.seq, e.meta.get("label")) for h in runtime.reg().histories.values() for e in h.entries)


def tick(label="Change"):
    bpy.context.view_layer.update()
    L.tick_like(label)


def everywhere() -> list:
    """What each step gives: the place, the modifiers and the lamp, from the first step to the last."""
    out = []
    for n in [0] + [seq for seq, _label in steps()]:
        runtime.global_goto(bpy.context, n)
        o = D.objects["O"]
        out.append((n, [round(v, 4) for v in o.location], [(m.name, round(getattr(m, "width", 0), 4)) for m in o.modifiers],
                    D.objects["Lamp"].data.energy))
    return out


def _over(copy, props):
    for k in copy.keys():
        v = copy[k]
        if hasattr(v, "keys") and k in props.keys():
            _over(v, props[k])
            continue
        if k in props.keys():
            del props[k]
        props[k] = v.to_dict() if hasattr(v, "to_dict") else v


def as_blender_45_reads_it(*_args):
    for col in cleanup._id_collections():
        for idb in col:
            get = getattr(idb, "bl_system_properties_get", None)
            copy = get() if get is not None and idb.library is None else None
            if copy is not None:
                _over(copy, idb)


def reopen(path):
    bpy.app.handlers.load_post.insert(0, as_blender_45_reads_it)
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    finally:
        bpy.app.handlers.load_post.remove(as_blender_45_reads_it)
    prefs.FORCE["record_scope"] = "EVERYTHING"


def opened() -> str:
    path = os.path.join(tempfile.mkdtemp(prefix="hs_b4_"), "scene.blend")
    shutil.copy(FILE, path)
    bpy.ops.wm.open_mainfile(filepath=path)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    tick()
    return path


def test_steps_made_in_blender_5_are_there_in_blender_45():
    path = opened()
    n = len(steps())
    D.objects["O"].location.z = 4.0
    tick("Move up")
    assert len(steps()) == n + 1, steps()
    before, shapes = steps(), everywhere()
    bpy.ops.wm.save_mainfile()
    reopen(path)
    assert steps() == before, f"{len(before)} steps saved, {len(steps())} found: {steps()}"
    now = everywhere()
    assert now == shapes, [(a, b) for a, b in zip(shapes, now) if a != b]


def test_a_copy_made_in_blender_5_keeps_its_own_id():
    path = opened()
    o = D.objects["O"]
    c = o.copy()
    c.name = "Copy"
    bpy.context.scene.collection.objects.link(c)
    tick("Duplicate")
    ids = [x.get(idmap.UID_PROP) for x in (o, c)]
    assert ids[0] and ids[1] and ids[0] != ids[1], ids
    bpy.ops.wm.save_mainfile()
    reopen(path)
    assert [D.objects[x].get(idmap.UID_PROP) for x in ("O", "Copy")] == ids, "the copy has the id of the first again"


def test_an_object_appended_from_a_blender_4_file():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    with D.libraries.load(FILE) as (_src, dst):
        dst.objects = ["O"]
    bpy.context.scene.collection.objects.link(D.objects["O"])
    tick("Append")
    D.objects["O"].location.z = 4.0
    tick("Move up")
    before = D.objects["O"].get(idmap.UID_PROP), steps()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_b4_"), "scene.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    left = [idb.name for idb in cleanup._ids_with_uid() if hasattr(idb, "bl_system_properties_get")
            and idmap.UID_PROP in (idb.bl_system_properties_get() or {}).keys()]
    assert not left, f"the id of the other file is still in the second copy: {left}"
    reopen(path)
    assert (D.objects["O"].get(idmap.UID_PROP), steps()) == before


def test_the_history_is_held_once_after_opening():
    opened()
    text = D.texts[persistence.TEXT_NAME]
    copy = text.bl_system_properties_get() if hasattr(text, "bl_system_properties_get") else None
    assert persistence.PARTS_PROP not in (copy or {}).keys(), "an autosave would give Blender 4.5 the last save's history"


hindsight.register()
for t in (test_steps_made_in_blender_5_are_there_in_blender_45, test_a_copy_made_in_blender_5_keeps_its_own_id,
          test_an_object_appended_from_a_blender_4_file, test_the_history_is_held_once_after_opening):
    H.run(t)
H.finish()
