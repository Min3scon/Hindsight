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
            if _differs(first, _record(kind)):
                bad.append((kind, way.__name__))
    assert not bad, bad


def test_an_unchanged_datablock_has_an_equal_snapshot_after_opening():
    bad = []
    path = os.path.join(tempfile.gettempdir(), "snap_same.blend")
    for kind in KINDS:
        _make(kind)
        first = _record(kind)
        dna = dict(loose._DNA)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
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


def test_a_record_that_cant_be_read_is_a_change():
    _make("palettes")
    path, rec = _record("palettes")
    for body in ("", "not base64!", rec[2][:40]):
        assert _differs((path, rec), (path, [*rec[:2], body, *rec[3:]])), body
    assert _differs((path, rec), (path, [*rec[:3], "Other", rec[4]])), "a name"
    assert _differs((path, rec), (path, [*rec[:4], not rec[4]])), "a fake user"


TESTS = [test_an_unchanged_datablock_has_an_equal_snapshot, test_an_unchanged_datablock_has_an_equal_snapshot_after_opening,
         test_a_real_change_is_seen_in_every_kind, test_a_record_that_cant_be_read_is_a_change]


if __name__ == "__main__":
    for t in TESTS:
        H.run(t)
    H.finish()
