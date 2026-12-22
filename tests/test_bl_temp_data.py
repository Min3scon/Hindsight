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
    mat = bpy.data.materials.new("Kept")
    mat.use_fake_user = True
    mat.diffuse_color = (0.25, 0.5, 0.75, 1.0)
    return idmap.uid_of(mat, create=True), mat, loose._take("materials", mat, None, False)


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
    uid, _mat, c = _recorded()
    for i in range(20):
        _same, bad = _reread(uid, c)
        assert bad == [], f"round {i}: {len(bad)} other objects changed, (length, length now): {bad[:3]}"


def test_comparing_with_a_snapshot_still_tells_same_from_changed():
    uid, _mat, c = _recorded()
    path = os.path.join(tempfile.mkdtemp(prefix="hs_test_"), "a.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    mat = bpy.data.materials["Kept"]
    now = loose._take("materials", mat, None, False)
    now[1] = c[1]
    assert _reread(uid, now)[0] is True, "an unchanged material reads as changed"
    mat.diffuse_color = (0.25, 0.5, 0.5, 1.0)
    now = loose._take("materials", mat, None, False)
    now[1] = c[1]
    assert _reread(uid, now)[0] is False, "a changed material reads as unchanged"


if __name__ == "__main__":
    for t in [test_comparing_with_a_snapshot_still_tells_same_from_changed,
              test_comparing_with_a_snapshot_takes_nothing_from_other_objects]:
        H.run(t)
    H.finish()
