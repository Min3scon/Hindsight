"""Comparing a datablock with its recorded snapshot after a file is opened (D156) goes through bpy.data.temp_data().
Up to Blender 5.2.0 that hands out its data without counting the reference: let go after the block, it is taken from
whatever Python object has that memory by then (a dict of a step lost its keys, another crashed at its next use)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import idmap, multires
from hindsight.bl.adapters import loose


def fill():
    """Objects in every small block that is free now. A reference taken from one shows as a changed length or
    byte (its own count sits at another place), so nothing is freed and the test itself can't crash."""
    return [b"\x07" * n for n in range(16, 480, 16) for _ in range(1000)]


def damaged(filled):
    want = [b"\x07" * n for n in range(16, 480, 16) for _ in range(1000)]
    return [(len(w), len(f)) for f, w in zip(filled, want) if f != w]


def _recorded():
    H.reset(verify=False)
    mat = bpy.data.materials.new("Kept")
    mat.use_fake_user = True
    mat.diffuse_color = (0.25, 0.5, 0.75, 1.0)
    return idmap.ensure(mat), mat, loose._take("materials", mat, None, False)


def _reread(uid, c):
    """_same_as_recorded, made to read the snapshot through Blender. Returns its answer and what it damaged."""
    filled, digest, blocks, first = [], loose._digest, multires.blend_blocks, []

    def differs_at_first(*a):
        return digest(*a) if first else first.append(1)

    def and_fill(raw):
        filled.append(fill())
        return blocks(raw)
    with mock.patch.object(loose, "_digest", differs_at_first), mock.patch.object(multires, "blend_blocks", and_fill):
        same = loose._same_as_recorded(uid, c, c[1], lambda path: loose._DNA.get(path[len(loose.DNA_PREFIX):]))
    return same, [d for f in filled for d in damaged(f)]


def test_comparing_with_a_snapshot_takes_nothing_from_other_objects():
    uid, _mat, c = _recorded()
    for i in range(20):
        _same, bad = _reread(uid, c)
        assert bad == [], f"round {i}: {len(bad)} other objects changed, (length, length now): {bad[:3]}"


def test_comparing_with_a_snapshot_still_tells_same_from_changed():
    uid, mat, c = _recorded()
    assert _reread(uid, c)[0] is True, "an unchanged material reads as changed"
    mat.diffuse_color = (0.25, 0.5, 0.5, 1.0)
    now = loose._take("materials", mat, None, False)
    now[1] = c[1]
    assert _reread(uid, now)[0] is False, "a changed material reads as unchanged"


if __name__ == "__main__":
    for t in [test_comparing_with_a_snapshot_still_tells_same_from_changed,
              test_comparing_with_a_snapshot_takes_nothing_from_other_objects]:
        H.run(t)
    H.finish()
