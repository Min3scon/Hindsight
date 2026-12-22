import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Blender 5 copies the custom properties of a file from Blender 4 into its system properties when it reads it and saves
both; nothing brings that copy up to date. Blender 4.5 lays the copy over the custom properties when it opens the file
again: every step made in Blender 5 was gone. Hindsight's own properties must not be in that copy."""
import shutil
import tempfile

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import cleanup, idmap, persistence, prefs, runtime
from hindsight.bl.adapters.idprops import _sys_group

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


@bpy.app.handlers.persistent
def as_blender_45_reads_it(*_args):
    for col in cleanup._id_collections():
        for idb in col:
            copy = _sys_group(idb) if idb.library is None else None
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
    H.fresh()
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


def test_the_history_is_held_once_after_opening():
    opened()
    text = D.texts[persistence.TEXT_NAME]
    assert persistence.PARTS_PROP not in (_sys_group(text) or {}).keys(), "an autosave would give Blender 4.5 the last save's history"


def test_an_appended_object_brings_no_second_id():
    H.fresh()
    bpy.ops.wm.append(directory=os.path.join(FILE, "Object") + os.sep, filename="O")
    for x in (D.objects["O"], D.objects["O"].data):
        assert idmap.UID_PROP in x.keys() and idmap.UID_PROP not in (_sys_group(x) or {}).keys(), x


def test_a_copy_of_a_linked_object_made_local_keeps_its_own_id():
    def both():
        return [D.objects[x].get(idmap.UID_PROP) for x in ("O", "Copy")]
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    bpy.ops.wm.link(directory=os.path.join(FILE, "Object") + os.sep, filename="O")
    tick("Link")
    o = D.objects["O"].make_local()
    o.data.make_local()
    if o.name not in bpy.context.scene.collection.all_objects:
        bpy.context.scene.collection.objects.link(o)
    bpy.ops.ed.undo_push(message="Make Local")
    tick("Make Local")
    c = o.copy()
    c.name = "Copy"
    bpy.context.scene.collection.objects.link(c)
    bpy.ops.ed.undo_push(message="Duplicate")
    tick("Duplicate")
    c.location.x = 5.0
    bpy.ops.ed.undo_push(message="Move")
    tick("Move the copy")
    n = len(steps())
    ids = both()
    assert ids[0] and ids[1] and ids[0] != ids[1], ids
    bpy.ops.ed.undo()           # back to "Duplicate": pushed before the copy got its own id
    assert both() == ids, ("after undo", both(), ids)
    second = [(_sys_group(D.objects[x]) or {}).get(idmap.UID_PROP) for x in ("O", "Copy")]
    assert second[0] in (None, ids[0]) and second[1] is None, (second, ids)
    bpy.ops.ed.redo()
    assert both() == ids, ("after redo", both(), ids)
    path = os.path.join(tempfile.mkdtemp(prefix="hs_b4_"), "local.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    reopen(path)
    assert both() == ids, ("after opening", both(), ids)
    assert len(steps()) == n, (n, steps())


def test_only_hindsights_own_keys_go():
    if bpy.app.version < (5, 0, 0):
        return
    H.fresh()
    o = H.make_mesh(8, name="O")
    copy = o.bl_system_properties_get(do_create=True).id_properties_ensure()
    copy["another_addon"], copy["mine"], copy[idmap.UID_PROP] = 5, "kept", "old"
    o["mine"] = "kept too"
    cleanup.drop_second_copies([o])
    copy = _sys_group(o)
    assert (copy["another_addon"], copy["mine"], o["mine"]) == (5, "kept", "kept too")
    assert idmap.UID_PROP not in copy.keys()


def test_dont_save_yet_only_when_a_newer_save_was_seen():
    path = opened()
    bpy.ops.wm.save_mainfile()
    real = persistence._may_be_older_copy
    persistence._may_be_older_copy = lambda *_a: True

    @bpy.app.handlers.persistent
    def newer_part(*_args):         # what Blender 4.5 leaves of a newer save: a step part the older index doesn't list
        D.texts[persistence.TEXT_NAME][persistence.PARTS_PROP]["f" * 32] = {"0": b"steps"}
    try:
        for seen in (False, True):
            if seen:
                bpy.app.handlers.load_post.insert(0, newer_part)
            bpy.ops.wm.open_mainfile(filepath=path)
            told = " ".join(t for _sev, t in runtime.load_notes)
            assert "may be missing" in told and ("Don't save" in told) == seen, (seen, told)
            assert steps(), "the history itself is read as before"
    finally:
        persistence._may_be_older_copy = real
        if newer_part in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.remove(newer_part)


def test_blender_45_says_when_it_may_have_an_older_copy():
    opened()
    text = D.texts[persistence.TEXT_NAME]
    bpy.ops.wm.save_mainfile()
    path = bpy.data.filepath
    bpy.ops.wm.open_mainfile(filepath=path)
    text = D.texts[persistence.TEXT_NAME]
    assert text[persistence.SAVED_IN_PROP] == bpy.app.version[0]
    text[persistence.DATA_BIN_PROP] = b"a history"
    b45, b53 = (4, 5, 92), (5, 3, 31)
    for wrote, here, saved_by, told in ((4, b45, b53, True), (None, b45, b53, True), (5, b45, b53, False),
                                        (4, b45, b45, False), (4, b53, b53, False), (4, b53, b45, False)):
        text.pop(persistence.SAVED_IN_PROP, None)
        if wrote:
            text[persistence.SAVED_IN_PROP] = wrote
        assert persistence._may_be_older_copy(text, here, saved_by) == told, (wrote, here, saved_by)


for t in (test_steps_made_in_blender_5_are_there_in_blender_45, test_a_copy_made_in_blender_5_keeps_its_own_id,
          test_the_history_is_held_once_after_opening, test_an_appended_object_brings_no_second_id,
          test_a_copy_of_a_linked_object_made_local_keeps_its_own_id, test_only_hindsights_own_keys_go,
          test_dont_save_yet_only_when_a_newer_save_was_seen, test_blender_45_says_when_it_may_have_an_older_copy):
    H.run(t)
H.finish()
