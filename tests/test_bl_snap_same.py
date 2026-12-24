"""#602: two snapshots of a datablock nobody changed are equal (D154: the piece of a .blend a file-level datablock is
recorded as), for every kind Hindsight snapshots; and one real change of each kind is still seen. Written twice, the
bytes hold other memory addresses, so they can't be compared as they are: a jump undone with Ctrl+Z wasn't recognised."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile

import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_t1_file_datablocks import KINDS
from hindsight.bl import adapters, idmap
from hindsight.bl.adapters import loose
from hindsight.bl.adapters.keys import SNAP_PREFIX


def _made(kind):
    return getattr(bpy.data, kind)["Made"]


def _record(kind, recorded=None):
    """(path, the record) of the datablock, read as if for the first time (so not the record kept from before)."""
    loose.forget_snapshots()
    out = {}
    loose._file_snapshots(out, [], recorded)
    path = SNAP_PREFIX + idmap.uid_of(_made(kind))
    return path, out[path]


def _differs(a, b):
    return adapters.ADAPTERS["scene"].changed(a[0], a[1], b[1]) or a[0] != b[0]


def _make(kind):
    make, _state, change, *setup = KINDS[kind]
    L.fresh_scene()
    for s in setup:
        s()
    L.track_all()
    make()
    _made(kind).use_fake_user = True        # or the file wouldn't keep it
    bpy.ops.ed.undo_push(message="made")
    return change


def _unrelated_undo(kind):
    bpy.ops.object.empty_add()
    bpy.ops.ed.undo_push(message="empty")
    bpy.ops.ed.undo()
    bpy.ops.ed.redo()


def _object_added(kind):
    bpy.ops.mesh.primitive_uv_sphere_add()


def _deleted_and_undone(kind):              # what #602 does: a jump takes it away, Ctrl+Z brings it back
    bpy.data.batch_remove([_made(kind)])
    bpy.ops.ed.undo_push(message="deleted")
    bpy.ops.ed.undo()


WAYS = (_unrelated_undo, _object_added, _deleted_and_undone)


def test_an_unchanged_datablock_has_an_equal_snapshot():
    bad = []
    for kind in KINDS:
        _make(kind)
        first = _record(kind)
        for way in WAYS:
            way(kind)
            if kind == "brushes" and "Made" not in bpy.data.brushes:
                assert way is _deleted_and_undone and bpy.app.version >= (4, 3, 0)     # its undo leaves brushes out
            elif _differs(first, _record(kind)):
                bad.append((kind, way.__name__))
    assert not bad, bad


def _save_and_open(name="snap_same.blend"):
    path = os.path.join(tempfile.gettempdir(), name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)


def test_an_unchanged_datablock_has_an_equal_snapshot_after_opening():
    bad = []
    for kind in KINDS:
        _make(kind)
        first = _record(kind)
        dna = dict(loose._DNA)
        _save_and_open()
        rec = {first[0]: first[1], **{loose.DNA_PREFIX + k: v for k, v in dna.items()}}
        if _differs(first, _record(kind, rec.get)):
            bad.append(kind)
    assert not bad, bad


def test_a_real_change_is_seen_in_every_kind():
    bad = []
    for kind in KINDS:
        change = _make(kind)
        first = _record(kind)
        change(_made(kind))
        if kind == "fonts":
            assert _made(kind).filepath.endswith("Inter.woff2")
        if not _differs(first, _record(kind)):
            bad.append(kind)
    assert not bad, bad


def _is_seen(kind, change):
    first = _record(kind)
    change(_made(kind))
    return _differs(first, _record(kind))


def test_a_change_beside_what_is_left_out_is_seen():
    """One in each struct a field is left out of, and in what Blender fills in when it reads a datablock."""
    for kind in KINDS:                                      # ID: its undo field and `runtime`
        _make(kind)
        assert _is_seen(kind, lambda x: x.asset_mark()), kind
    _make("particles")                                      # a trail of 0 reads as 1
    _save_and_open()
    assert _is_seen("particles", lambda x: setattr(x, "trail_count", 2))
    _make("brushes")                                        # no cavity curve reads as the default one
    first = _record("brushes")
    _save_and_open()
    assert not _differs(first, _record("brushes"))
    curve = getattr(_made("brushes"), "automasking_cavity_curve", None)
    if curve is not None:
        curve.curves[0].points[0].location = (0.0, 0.25)
    else:                   # 5.3 fills it in too, but shows it to nobody: a field beside it
        _made("brushes").hardness = 0.75
    assert _differs(first, _record("brushes")), "a brush somebody changed"


def test_a_path_is_the_file_it_names():
    folder = tempfile.gettempdir()
    for kind in ("sounds", "movieclips", "fonts", "cache_files", "images"):
        _make(kind)
        _save_and_open()
        if kind == "images":
            _made(kind).source = "FILE"

        def as_(path):
            _made(kind).filepath = path
            return _record(kind)
        whole = as_(os.path.join(folder, "a.dat"))
        assert not _differs(whole, as_("//a.dat")), kind
        for other in ("//b.dat", "//sub/a.dat", "//../a.dat", os.path.join(folder, "b.dat"), ""):
            assert _differs(whole, as_(other)), (kind, other)
        if kind == "movieclips":                            # a missing clip gets another `source` when its path is set
            continue
        beside = as_("//a.dat")                             # the folder moved with its files: nobody changed the path
        _save_and_open(os.path.join("moved", "snap_same.blend"))
        assert not _differs(beside, as_("//a.dat")), kind


def test_a_record_that_cant_be_read_is_a_change():
    _make("palettes")
    path, rec = _record("palettes")
    for body in ("", "not base64!", rec[2][:40]):
        assert _differs((path, rec), (path, [*rec[:2], body, *rec[3:]])), body
    assert _differs((path, rec), (path, [*rec[:3], "Other", rec[4]])), "a name"
    assert _differs((path, rec), (path, [*rec[:4], not rec[4]])), "a fake user"


TESTS = [test_an_unchanged_datablock_has_an_equal_snapshot, test_an_unchanged_datablock_has_an_equal_snapshot_after_opening,
         test_a_real_change_is_seen_in_every_kind,
         test_a_change_beside_what_is_left_out_is_seen, test_a_path_is_the_file_it_names, test_a_record_that_cant_be_read_is_a_change]


if __name__ == "__main__":
    for t in TESTS:
        H.run(t)
    H.finish()
