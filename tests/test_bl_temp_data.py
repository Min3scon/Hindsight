"""Comparing a datablock with its recorded snapshot after a file is opened (D156) goes through bpy.data.temp_data().
Up to Blender 5.2.5 that hands out its data without counting the reference: let go after the block, it is taken from
whatever Python object has that memory by then (a dict of a step lost its keys, another crashed at its next use)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import idmap
from hindsight.bl.adapters import loose


SIZES = [n for n in range(16, 480, 16) for _ in range(1000)]


def _recorded():
    H.fresh()
    tex = bpy.data.textures.new("Kept", "CLOUDS")
    tex.use_fake_user = True
    tex.noise_scale = 0.25
    return idmap.uid_of(tex, create=True), loose._take("textures", tex, None, False)


def _reread(uid, c):
    """_same_as_recorded, made to read the snapshot through Blender. Returns its answer and the objects it took a
    reference from. The moment the block is left (the next thing is reading the file it wrote), every small piece
    of memory that is free gets an object. A reference taken from one of these shows as a changed length or byte
    (its own count sits at another place), so nothing is freed and the test itself can't crash."""
    filled, todo = [None] * len(SIZES), enumerate(SIZES)      # made before: they would take the piece themselves

    def open_(path, mode):
        if mode == "rb":
            for i, n in todo:
                filled[i] = b"\x07" * n
        return open(path, mode)
    with mock.patch.object(loose, "_digest", return_value=None), mock.patch.object(loose, "open", open_, create=True):
        same = loose._same_as_recorded(uid, c, c[1], None)
    assert None not in filled, "the snapshot was not read through Blender"
    return same, [(n, len(f)) for f, n in zip(filled, SIZES) if f != b"\x07" * n]


def test_comparing_with_a_snapshot_takes_nothing_from_other_objects():
    uid, c = _recorded()
    for i in range(20):
        _same, bad = _reread(uid, c)
        assert bad == [], f"round {i}: {len(bad)} other objects changed, (length, length now): {bad[:3]}"


def test_comparing_with_a_snapshot_still_tells_same_from_changed():
    uid, c = _recorded()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_test_"), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    tex = bpy.data.textures["Kept"]
    now = loose._take("textures", tex, None, False)
    now[1] = c[1]
    assert _reread(uid, now)[0] is True, "an unchanged texture reads as changed"
    tex.noise_scale = 0.5
    now = loose._take("textures", tex, None, False)
    now[1] = c[1]
    assert _reread(uid, now)[0] is False, "a changed texture reads as unchanged"


def test_every_kind_reads_as_unchanged_after_opening():
    """4.2 takes the fake user off what it loads and notes where it came from; 5.3 leaves the owner of a light's node
    tree empty: nothing but a brush read as unchanged there. Blender itself changes particle settings at the reading
    (trail_count 0 to 1), so for these the first, cheap comparison fails in a real file: a step nobody made. The kinds
    recorded while something uses them too, without a fake user: none may be added to these."""
    H.fresh()
    d = bpy.data
    made = {"textures": d.textures.new("K", "IMAGE"), "images": d.images.new("K", 8, 8), "palettes": d.palettes.new("K"),
            "linestyles": d.linestyles.new("K"), "masks": d.masks.new(name="K"), "particles": d.particles.new("K"),
            "actions": d.actions.new("K"), "meshes": d.meshes.new("K"), "cameras": d.cameras.new("K"),
            "lights": d.lights.new("K", "POINT"), "curves": d.curves.new("K", "CURVE"),
            "collections": d.collections.new("K"), "brushes": d.brushes.new("K", mode="SCULPT")}
    used = {"textures": d.textures.new("Used", "CLOUDS"), "images": d.images.new("Used", 8, 8),
            "palettes": d.palettes.new("Used"), "linestyles": d.linestyles.new("Used"),
            "masks": d.masks.new(name="Used"), "brushes": d.brushes.new("Used", mode="SCULPT")}
    before = {}
    for kinds, fake in ((made, True), (used, False)):
        for name, x in kinds.items():
            x.use_fake_user = fake
            if not fake:
                bpy.context.scene["uses " + name] = x
            before[name, x.name] = idmap.uid_of(x, create=True), loose._take(name, x, None, False)[1]
    path = os.path.join(tempfile.mkdtemp(prefix="hs_test_"), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    wrong = []
    for (name, called), (uid, rec) in before.items():
        x = getattr(bpy.data, name)[called]
        now = loose._take(name, x, None, False)
        if not loose._same_as_recorded(uid, now, rec, None):
            wrong.append(f"{name} {called} (as after opening)")
        if not _reread(uid, [now[0], rec, now[2], now[3]])[0]:
            wrong.append(f"{name} {called} (read through Blender)")
    assert wrong == [], wrong


if __name__ == "__main__":
    for t in [test_every_kind_reads_as_unchanged_after_opening,
              test_comparing_with_a_snapshot_still_tells_same_from_changed,
              test_comparing_with_a_snapshot_takes_nothing_from_other_objects]:
        H.run(t)
    H.finish()
