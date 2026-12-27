import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""Blender 5 copies the custom properties of a file from Blender 4 into its system properties when it reads it and saves
both; nothing brings that copy up to date. Blender 4.5 lays the copy over the custom properties when it opens the file
again: every step made in Blender 5 was gone. Hindsight's own properties must not be in that copy."""
import contextlib
import glob
import shutil
import tempfile

import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import cleanup, guard, idmap, persistence, prefs, rigmark, runtime
from hindsight.bl.adapters.idprops import _sys_group
from hindsight.core import journal
from hindsight.core.types import SETTINGS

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
    SETTINGS.crash_recovery = "INTERRUPTED"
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


def test_second_copies_an_older_build_saved_go_from_every_datablock():
    """An older Hindsight opened a file from Blender 4 in Blender 5 and saved it: the copies are in the file."""
    if bpy.app.version < (5, 0, 0):
        return
    real, cleanup.drop_second_copies = cleanup.drop_second_copies, lambda *_a: None
    keys = [getattr(persistence, n + "_PROP") for n in (
        "DATA", "DATA_BIN", "SAVE_ID", "PARTS", "SIDECAR", "SAVED_IN", "UNREADABLE", "UNREADABLE_PARTS")]
    try:
        path = opened()
        with D.libraries.load(FILE, link=True) as (_there, get):
            get.objects = ["O"]
        bpy.context.scene.collection.objects.link(get.objects[0])
        for x in (D.objects["O"], D.objects["O"].data, D.materials.new("M")):
            x.use_fake_user = True
            _sys_group(x, True)[idmap.UID_PROP] = "old"
        _sys_group(D.objects["O"], True)[rigmark.RIG_PROP] = "old"
        for k in keys:
            _sys_group(D.texts[persistence.TEXT_NAME], True)[k] = "old"
        bpy.ops.wm.save_mainfile()
        bpy.ops.wm.open_mainfile(filepath=path)
        assert len(_left(keys)) >= len(keys) + 4, _left(keys)
    finally:
        cleanup.drop_second_copies = real
    bpy.ops.wm.open_mainfile(filepath=path)
    assert any(o.library for o in D.objects) and not _left(keys), _left(keys)

    @bpy.app.handlers.persistent
    def no_history(*_args):
        D.texts.remove(D.texts[persistence.TEXT_NAME])
    bpy.app.handlers.load_post.insert(0, no_history)
    try:
        bpy.ops.wm.open_mainfile(filepath=FILE)
    finally:
        bpy.app.handlers.load_post.remove(no_history)
    assert D.version[0] == 4 and not _left(keys), _left(keys)


def _left(keys) -> list:
    return [(x.name, k) for col in cleanup._id_collections() for x in col if x.library is None
            for k in (*keys, idmap.UID_PROP, rigmark.RIG_PROP) if k in (_sys_group(x) or {}).keys()]


def test_append_into_an_opened_file_brings_no_second_id():
    opened()
    there = set(D.objects)
    with contextlib.suppress(RuntimeError):         # Blender reports the name it doesn't find, and appends the other
        bpy.ops.wm.append(directory=os.path.join(FILE, "Object") + os.sep, files=[{"name": "Not there"}, {"name": "O"}])
    new = [o for o in D.objects if o not in there]
    assert len(new) == 1, new
    for x in (new[0], new[0].data):
        assert idmap.UID_PROP not in (_sys_group(x) or {}).keys(), x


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


def test_blender_45_says_when_it_may_have_an_older_copy():
    path = opened()
    bpy.ops.wm.save_mainfile()
    real = persistence._may_be_older_copy
    persistence._may_be_older_copy = lambda *_a: True

    @bpy.app.handlers.persistent
    def newer_part(*_args):         # what Blender 4.5 leaves of a newer save: a step part the older index doesn't list
        D.texts[persistence.TEXT_NAME][persistence.PARTS_PROP]["f" * 32] = {"0": b"steps"}
    try:
        for seen in (False, True, False):
            if seen:
                bpy.app.handlers.load_post.insert(0, newer_part)
            elif newer_part in bpy.app.handlers.load_post:
                bpy.app.handlers.load_post.remove(newer_part)
            bpy.ops.wm.open_mainfile(filepath=path)
            told = " ".join(t for _sev, t in runtime.load_notes)
            assert "may be missing" in told and ("Don't save" in told) == seen, (seen, told)
            assert steps(), "the history itself is read as before"
    finally:
        persistence._may_be_older_copy = real
        if newer_part in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.remove(newer_part)

    bpy.ops.wm.open_mainfile(filepath=path)
    text = D.texts[persistence.TEXT_NAME]
    assert text[persistence.SAVED_IN_PROP] == bpy.app.version[0]
    text[persistence.DATA_BIN_PROP] = b"a history"
    b45, b53 = (4, 5, 92), (5, 3, 31)
    for wrote, here, saved_by, told in ((4, b45, b53, True), (None, b45, b53, True), (5, b45, b53, False),
                                        (4, b45, b45, False), (4, b53, b53, False), (4, b53, b45, False),
                                        ("x", b45, b53, True), ([1, 2], b45, b53, True), ({"a": 1}, b45, b53, True)):
        text.pop(persistence.SAVED_IN_PROP, None)
        if wrote:
            text[persistence.SAVED_IN_PROP] = wrote
        assert persistence._may_be_older_copy(text, here, saved_by) == told, (wrote, here, saved_by)
    for k in persistence._STORED:
        text.pop(k, None)
    assert not persistence._may_be_older_copy(text, b45, b53), "no history in it, so none can be older"


def test_blender_45_reads_the_history_whatever_saved_in_holds():
    path = opened()
    n, real, value = len(steps()), persistence._may_be_older_copy, [None]

    @bpy.app.handlers.persistent
    def other_value(*_args):
        D.texts[persistence.TEXT_NAME][persistence.SAVED_IN_PROP] = value[0]
    bpy.app.handlers.save_pre.append(other_value)
    persistence._may_be_older_copy = lambda text, *_a: real(text, (4, 5, 92), (5, 3, 31))
    try:
        for value[0] in ("x", [1, 2], {"a": 1}):
            bpy.ops.wm.save_mainfile()
            bpy.ops.wm.open_mainfile(filepath=path)
            assert n and len(steps()) == n, f"saved_in {value[0]!r}: {len(steps())} of {n} steps"
    finally:
        persistence._may_be_older_copy = real
        bpy.app.handlers.save_pre.remove(other_value)


def _step(x):
    n = len(steps())
    D.objects["O"].location.x = x
    tick("Move")
    assert len(steps()) == n + 1, (x, n, len(steps()))


def _interrupted_in_blender_5() -> tuple:
    """A file saved in Blender 5 with two steps after the save, and what Blender 4.5 reads in it: the save before."""
    path = opened()
    bpy.ops.wm.save_mainfile()
    shutil.copy(path, path + ".older")
    _step(4.0)
    bpy.ops.wm.save_mainfile()
    shutil.copy(path, path + ".newer")
    _step(2.0)
    _step(3.0)
    return path, steps()


def _open_as(path, which, closed=False):
    """Open what Blender 4.5 ("older") or Blender 5 ("newer") reads at this path, or a save both read the same ("same").
    The session before ends as in a crash. closed: without saving, by a person (#670)."""
    shutil.copy(f"{path}.{which}", path)
    real, left = persistence._may_be_older_copy, persistence._left
    persistence._may_be_older_copy = lambda _t, blender, _s: which == "older" or which == "newer" and blender == (4,)
    if not closed:
        persistence._left = lambda: None
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    finally:
        persistence._may_be_older_copy, persistence._left = real, left
    prefs.FORCE["record_scope"] = "EVERYTHING"


def _told() -> str:
    return " ".join(t for _sev, t in runtime.load_notes)


def test_blender_45_leaves_the_crash_record_of_blender_5():
    path, made = _interrupted_in_blender_5()
    _open_as(path, "older")
    here = len(steps())
    assert here == len(made) - 3, (here, len(made))
    assert "Do that before you save it here" in _told(), _told()
    _open_as(path, "newer")
    assert steps() == made, f"{len(steps())} of {len(made)} steps after opening in 4.5"

    # work in 4.5 without saving, and a crash there: each Blender finds its own unsaved steps
    _open_as(path, "older")
    _step(7.0)
    in_45 = steps()
    assert len(in_45) == here + 1, in_45
    _open_as(path, "older")
    assert steps() == in_45, f"{len(steps())} of {len(in_45)} steps after a crash in 4.5"
    _open_as(path, "newer")
    assert steps() == made, f"{len(steps())} of {len(made)} steps after work in 4.5"


def test_a_save_in_blender_45_says_what_it_drops():
    path, _made = _interrupted_in_blender_5()
    _open_as(path, "older")
    other = os.path.join(os.path.dirname(path), "other.blend")
    own = persistence.journal_path(path)
    _step(7.0)
    bpy.ops.wm.save_as_mainfile(filepath=other, copy=True)
    assert "did not come back before" not in _told(), "the file itself wasn't saved"
    bpy.ops.wm.save_mainfile()
    assert "did not come back before" in _told() and "Do that before you save it here" not in _told(), _told()
    assert persistence.journal_path(path) != own and not os.path.exists(own), "one crash record again"
    _step(8.0)
    now = steps()
    bpy.ops.wm.open_mainfile(filepath=path)
    assert steps() == now, f"{len(steps())} of {len(now)} steps after a crash since that save"


def test_a_save_under_another_name_leaves_the_crash_record():
    path, made = _interrupted_in_blender_5()
    _open_as(path, "older")
    _step(7.0)
    other = os.path.join(os.path.dirname(path), "other.blend")
    shutil.copy(_record(path, False), _record(other, False))        # saved over a file with a crash record of its own
    assert persistence.LEFT_IN_5_TEXT in _told(), _told()
    bpy.ops.wm.save_as_mainfile(filepath=other)
    assert "did not come back before" not in _told(), _told()
    assert persistence.LEFT_IN_5_TEXT not in _told(), "said of the new file, which has no such steps"
    _open_as(path, "newer")
    assert steps() == made, f"{len(steps())} of {len(made)} steps"


def test_blender_45_brings_back_its_own_steps_in_an_older_copy():
    path = opened()
    bpy.ops.wm.save_mainfile()
    shutil.copy(path, path + ".older")
    _step(4.0)
    made = steps()
    _open_as(path, "older")
    assert steps() == made, f"{len(steps())} of {len(made)} steps: the crash record is of this very save"


def test_a_save_that_keeps_the_last_history_keeps_the_steps_of_blender_45():
    path, _made = _interrupted_in_blender_5()
    _open_as(path, "older")
    _step(7.0)
    made, real = steps(), persistence.persist.registry_to_format5

    def full(*_a, **_k):
        raise MemoryError("planted")
    persistence.persist.registry_to_format5 = full
    try:
        bpy.ops.wm.save_mainfile()
    finally:
        persistence.persist.registry_to_format5 = real
    assert persistence.KEPT_LAST_SAVE_TEXT in _told(), _told()
    shutil.copy(path, path + ".older")
    _open_as(path, "older")
    assert steps() == made, f"{len(steps())} of {len(made)} steps after a crash since that save"


def test_blender_45_keeps_out_of_the_files_own_record():
    path, made = _interrupted_in_blender_5()
    real = persistence._read_record

    def broken(_path):
        raise OSError("planted")
    guard._FAILED.clear()
    persistence._read_record = broken
    try:
        _open_as(path, "older")
        assert "loading" in [n for n, _label, _text, _t in guard.failed()], "not told that the record can't be read"
    finally:
        persistence._read_record = real
        guard._FAILED.clear()
    _step(7.0)
    _open_as(path, "newer")
    assert steps() == made, f"{len(steps())} of {len(made)} steps of Blender 5 after its record couldn't be read"

    _drop_records(path)
    _open_as(path, "older")
    _step(8.0)
    in_45 = steps()
    _open_as(path, "newer")
    assert persistence.OTHER_SAVE_TEXT not in _told(), _told()
    _open_as(path, "older")
    assert steps() == in_45, f"{len(steps())} of {len(in_45)} steps of Blender 4.5 after Blender 5 opened the file"


def test_a_history_not_all_there_leaves_both_records():
    path, made = _interrupted_in_blender_5()
    shutil.copy(path + ".newer", path + ".same")
    own, beside = _record(path, False), _record(path, True)
    _open_as(path, "older")
    _step(9.0)
    gone = [None]

    @bpy.app.handlers.persistent
    def damage(*_args):
        text = D.texts[persistence.TEXT_NAME]
        for k in gone[0]:
            text.pop(k, None)
        if len(gone[0]) > 1:
            text[persistence.SAVE_ID_PROP] = "older"
    # an autosave without its parts, and one of an older build: a save id and no history (#57)
    for gone[0] in ((persistence.PARTS_PROP,), (persistence.DATA_PROP, persistence.DATA_BIN_PROP, persistence.PARTS_PROP)):
        for which in ("same", "older"):
            persistence._close_journal()
            was = [open(p, "rb").read() for p in (own, beside)]
            bpy.app.handlers.load_post.insert(0, damage)
            try:
                _open_as(path, which)
            finally:
                bpy.app.handlers.load_post.remove(damage)
            persistence._close_journal()
            if which == "same":
                assert [open(p, "rb").read() for p in (own, beside)] == was, (gone[0], "a record was changed")
            else:
                assert persistence.LEFT_IN_5_TEXT in _told(), (gone[0], _told())
    _open_as(path, "newer")
    assert steps() == made, f"{len(steps())} of {len(made)} steps in the file as it was"


def _kept(path) -> list:
    """What the records hold that were set aside, not emptied."""
    out = []
    for p in sorted(glob.glob(glob.escape(_record(path, False)[:-4]) + "-kept*.hsj")):
        with open(p, "rb") as fh:
            out.append(fh.read())
    return out


def _record(path, beside) -> str:
    was, persistence._J["beside"] = persistence._J["beside"], path if beside else None
    try:
        return persistence.journal_path(path)
    finally:
        persistence._J["beside"] = was


# The file's own record and the one beside it: none (-), of the save that is read (t), of another save with steps (o) or
# without (e). Then what each opening does. B: the steps come back. T: told, once, that steps belong to another save.
# F: the same for Blender 4.5's record: they come back there. L: told that Blender 5 has steps. o, b: that record (own, beside) is another save's and stays as it was. K: another
# save's record was set aside with everything in it
STATES = {        # 4.5 reads the older save, 5 the newer one, both read the same
    "--": ("", "", ""),        "-t": ("B", "B", "B"),       "-o": ("FK", "b", "FK"),
    "t-": ("B", "B", "B"),     "tt": ("B", "B", "B"),       "to": ("BFK", "Bb", "BFK"),
    "o-": ("Lo", "TK", "TK"),    "ot": ("BLo", "BTK", "BTK"), "oo": ("FLoK", "TbK", "TFKK"),
    "e-": ("o", "", ""),       "et": ("Bo", "B", "B"),      "eo": ("FoK", "b", "FK"),
}


def test_a_record_that_cannot_be_renamed_stays_and_one_kept_before_too():
    """Another program holds the crash record that is to be set aside: the opening goes on, no record loses a byte and
    the person is told again next time. Once it can be renamed it takes a free name; what was kept before stays."""
    path = opened()
    _step(4.0)
    bpy.ops.wm.save_mainfile()
    recs = {}
    for which in ("older", "newer", "same"):
        shutil.copy(path, f"{path}.{which}")
    for kind, xs in (("one", (9.0,)), ("two", (7.0, 8.0))):
        _drop_records(path)
        _open_as(path, "newer")
        for x in xs:
            _step(x)
        persistence.drain_journal_writer()
        persistence._J["journal"].flush()
        with open(persistence._J["path"], "rb") as fh:
            recs[kind] = fh.read()
    made = steps()

    def held(*_a):
        raise PermissionError(13, "held by another program")
    real, stem = os.replace, _record(path, False)[:-4]
    for kinds in (("one", "two"), ("two", "one")):
        for which in ("older", "newer", "same"):
            _drop_records(path)
            for beside, kind in zip((False, True), kinds, strict=True):
                with open(_record(path, beside), "wb") as fh:
                    fh.write(recs[kind])
            for n in (1, 2, 4):
                with open(f"{stem}-kept{n}.hsj", "wb") as fh:
                    fh.write(b"before %d" % n)
            for rename in (held, held, real):
                os.replace = rename
                try:
                    _open_as(path, which)
                finally:
                    os.replace = real
                assert steps() == made and _told().count(persistence.TWO_LEFT_TEXT) == 1, (kinds, which, _told())
                shorter = _record(path, kinds[1] == "one")
                there = os.path.isfile(shorter)
                assert there == (rename is held), (kinds, which, there)
                if there:
                    with open(shorter, "rb") as fh:
                        assert fh.read() == recs["one"], (kinds, which, "changed")
            assert _kept(path) == [b"before 1", b"before 2", recs["one"], b"before 4"], (kinds, which)


def _records_of_two_saves() -> tuple:
    """What a crash leaves of the save Blender 4.5 reads and of the one Blender 5 reads: with a step ("o") or without."""
    path, _made = _interrupted_in_blender_5()
    shutil.copy(path + ".newer", path + ".same")
    own, beside = _record(path, False), _record(path, True)
    recs, saved = {}, {}
    for which in ("older", "newer"):
        persistence._close_journal()
        for p in (own, beside):
            if os.path.exists(p):
                os.remove(p)
        _open_as(path, which)
        saved[which] = len(steps())
        for kind in ("e", "o"):
            if kind == "o":
                _step(9.0)
            persistence.drain_journal_writer()
            persistence._J["journal"].flush()
            with open(persistence._J["path"], "rb") as fh:
                recs[which, kind] = fh.read()
    return path, recs, saved


def _put(path, state, which, recs) -> dict:
    """The records of a state (see STATES) for what is opened as which. Returns what is in them."""
    this, other = ("older", "newer") if which == "older" else ("newer", "older")
    _drop_records(path)
    put = {}
    for beside, kind in zip((False, True), state, strict=True):
        if kind != "-":
            p = _record(path, beside)
            put[p] = recs[(this, "o") if kind == "t" else (other, kind)]
            with open(p, "wb") as fh:
                fh.write(put[p])
    return put


def test_every_opening_finds_its_record_and_leaves_none_behind():
    path, recs, saved = _records_of_two_saves()
    own, beside = _record(path, False), _record(path, True)
    wrong = []
    for state, row in STATES.items():
        for which, want in zip(("older", "newer", "same"), row, strict=True):
            put = _put(path, state, which, recs)
            _open_as(path, which)
            told = [t for _sev, t in runtime.load_notes]
            got = "B" * (len(steps()) > saved["older" if which == "older" else "newer"])
            got += "T" * told.count(persistence.OTHER_SAVE_TEXT) + "F" * told.count(persistence.OTHER_SAVE_45_TEXT)
            got += "L" * told.count(persistence.LEFT_IN_5_TEXT)
            for p, kind, name in zip((own, beside), state, "ob", strict=True):
                if kind in "oe" and os.path.exists(p):
                    with open(p, "rb") as fh:
                        got += name * (fh.read() == put[p])
            kept = _kept(path)
            got += "K" * len(kept)
            assert all(k in put.values() for k in kept), (state, which)
            if os.path.exists(beside) and "b" not in got and persistence._J["path"] != beside:
                got += " (left behind)"
            if got != want:
                wrong.append((state, which, got, want))
    assert not wrong, wrong


def test_a_record_another_blender_still_writes_is_left_as_it_is():
    """Its last line may be half written: reading it as a crash record would cut that off, and moving or emptying it
    takes the steps of the Blender that is still open."""
    path, recs, _saved = _records_of_two_saves()
    wrong = []
    for state in STATES:
        for which in ("older", "newer", "same"):
            for p in _put(path, state, which, recs):
                with open(p, "ab") as fh:
                    fh.write(b"HSJ")
                with open(p, "rb") as fh:
                    was = fh.read()
                hold = journal.hold(p)
                try:
                    _open_as(path, which)
                    if not os.path.isfile(p) or os.path.getsize(p) != len(was):
                        wrong.append((state, which, "beside" if p == _record(path, True) else "own", "changed"))
                    if was in _kept(path):
                        wrong.append((state, which, "moved"))
                finally:
                    os.close(hold[0])
                _put(path, state, which, recs)
    assert not wrong, wrong


def test_what_further_windows_of_blender_45_left_is_kept_once_the_file_is_saved():
    """Two windows of Blender 4.5 had the file open and both crashed; then it was saved in Blender 5. Neither record is
    read there, so both are kept, the person is told, and they come back with the earlier file in Blender 4.5. One that
    a living Blender writes stays where it is."""
    path, recs, saved = _records_of_two_saves()
    beside = _record(path, True)
    for first in (True, False):          # the first window may have been closed before the others crashed
        _put(path, "-o" if first else "--", "same", recs)
        left = [f"{beside[:-4]}-{n}.hsj" for n in (1, 2, 3)]
        for p, kind in zip(left, "oeo", strict=True):
            with open(p, "wb") as fh:
                fh.write(recs["older", kind])
        hold = journal.hold(left[2])
        try:
            _open_as(path, "same")
            assert len(steps()) == saved["newer"], (first, steps())
            assert _told().count(persistence.OTHER_SAVE_45_TEXT) == 1, (first, _told())
            assert _kept(path) == [recs["older", "o"]] * (1 + first), (first, len(_kept(path)))
            assert not os.path.exists(left[0]) and os.path.getsize(left[2]) == len(recs["older", "o"]), first
        finally:
            os.close(hold[0])
        os.remove(left[2])
        _open_as(path, "older")
        assert len(steps()) == saved["older"] + 1, (first, steps())


def test_kept_steps_come_back_as_the_message_says():
    """Every message about kept steps says when they come back: the earlier saved file under this file's name, opened in
    the Blender it names. In between the file is saved, so nothing but the kept record holds them."""
    path, recs, saved = _records_of_two_saves()
    shutil.copy(path + ".older", path + ".earlier")          # read the same by both
    for state, text, back in (("o-", persistence.OTHER_SAVE_TEXT, "earlier"),
                              ("-o", persistence.OTHER_SAVE_45_TEXT, "older")):
        _put(path, state, "same", recs)
        _open_as(path, "same")
        assert [t for _s, t in runtime.load_notes if "kept on this computer" in t] == [text], (state, _told())
        _step(6.0)
        bpy.ops.wm.save_mainfile()
        _open_as(path, back)
        assert len(steps()) == saved["older"] + 1, (state, len(steps()), saved)
        assert "kept on this computer" not in _told(), (state, _told())
    path, made = _interrupted_in_blender_5()
    _open_as(path, "older")
    bpy.ops.wm.save_mainfile()
    assert persistence.KEPT_FROM_5_TEXT in _told(), _told()
    shutil.copy(path, path + ".same")
    _open_as(path, "same")
    assert steps() != made and "kept on this computer" not in _told(), ("told again", _told())
    _open_as(path, "newer")
    assert steps() == made, (len(steps()), len(made))


def _off_and_on(meanwhile=lambda: None):
    """Hindsight is turned off as when Blender quits; the next opening is a new Blender's."""
    sys.modules["hindsight"].unregister()
    try:
        meanwhile()
    finally:
        sys.modules["hindsight"].register()
    prefs.FORCE["record_scope"] = "EVERYTHING"


def _saved_after_off_and_on(path, damage=False, full=False) -> list:
    """Blender 4.5 opens its older copy and makes two steps (one byte of the second is damaged), Hindsight is turned
    off and on, and the file is saved before another step. -> the steps before the save"""
    _open_as(path, "older")
    _step(7.0)
    _step(8.0)
    made, real = steps(), persistence.persist.registry_to_format5
    persistence.current_journal().flush()

    def off():
        if damage:
            with open(_record(path, True), "r+b") as fh:
                data = bytearray(fh.read())
                data[data.rindex(b'{"hist":') + 200] ^= 0xFF
                fh.seek(0)
                fh.write(data)

    def no_room(*_a, **_k):
        raise MemoryError("planted")
    _off_and_on(off)
    persistence.persist.registry_to_format5 = no_room if full else real
    try:
        bpy.ops.wm.save_mainfile()
    finally:
        persistence.persist.registry_to_format5 = real
    return made


def _damaged(path) -> list:
    return glob.glob(glob.escape(os.path.dirname(_record(path, True))) + "/*-damaged-*.hsj")


def test_off_and_on_before_a_save_that_keeps_the_last_history_keeps_the_steps():
    path, _made = _interrupted_in_blender_5()
    _saved_after_off_and_on(path, full=True)
    assert persistence.KEPT_LAST_SAVE_TEXT in _told(), _told()
    _step(9.0)                                  # the session goes on after that save
    made = steps()
    shutil.copy(path, path + ".same")
    _open_as(path, "same")
    assert steps()[:len(made)] == made, f"{steps()} after a crash since that save, made {made}"


def test_off_and_on_before_a_save_keeps_a_damaged_record():
    path, _made = _interrupted_in_blender_5()
    before = set(_damaged(path))
    _saved_after_off_and_on(path, damage=True)
    assert len(set(_damaged(path)) - before) == 1, "the damaged record is gone without a copy"


def test_off_and_on_before_a_save_leaves_no_record_whose_steps_are_saved():
    path, _made = _interrupted_in_blender_5()
    before, kept = set(_damaged(path)), len(_kept(path))
    _saved_after_off_and_on(path)
    assert set(_damaged(path)) == before and len(_kept(path)) == kept + 1, "only the record of Blender 5 is kept"
    assert not os.path.isfile(_record(path, True)), "a whole record whose steps are all saved stays"


def _two_saves_changed_without_hindsight() -> str:
    """Two saves of a file ("older" and "newer", also as "first" and "second" of one Blender), each with a change made
    without Hindsight after it: opening one records that change."""
    path = opened()
    for x, names in ((4.0, ("older", "first")), (6.0, ("newer", "second"))):
        _step(x)
        bpy.ops.wm.save_mainfile()

        def change(x=x):
            D.objects["O"].location.x = x + 1.0
            bpy.ops.wm.save_mainfile()
        _off_and_on(change)
        for name in names:
            shutil.copy(path, f"{path}.{name}")
    return path


def _drop_records(path):
    persistence._close_journal()
    for p in glob.glob(glob.escape(_record(path, False)[:-4]) + "*.hsj") + [_record(path, True)]:
        if os.path.exists(p):
            os.remove(p)


def test_a_step_brought_back_before_an_outside_change_is_still_told():
    path = _two_saves_changed_without_hindsight()
    _drop_records(path)
    _open_as(path, "first")
    _step(9.0)
    mine = steps()

    @bpy.app.handlers.persistent
    def moved(*_args):
        D.objects["O"].location.y += 5.0
    bpy.app.handlers.load_post.insert(0, moved)
    try:
        _open_as(path, "first")
    finally:
        bpy.app.handlers.load_post.remove(moved)
    assert steps()[:-1] == mine and steps()[-1][1] == runtime.OUTSIDE_LABEL, steps()
    _open_as(path, "second")
    assert persistence.OTHER_SAVE_TEXT in _told(), _told()


def test_only_steps_somebody_made_are_told_as_not_brought_back():
    path = _two_saves_changed_without_hindsight()
    wrong = []
    for first, then in (("older", "second"), ("newer", "older"), ("first", "second")):
        for quits in (False, True):
            for made in (0, 1):
                _drop_records(path)
                _open_as(path, first)
                assert steps()[-1][1] == runtime.OUTSIDE_LABEL, steps()
                if made:
                    _step(9.0)
                if quits:
                    _off_and_on()
                _open_as(path, then)
                told = [t for _sev, t in runtime.load_notes]
                if then == "older":
                    bpy.ops.wm.save_mainfile()
                    told += [t for _sev, t in runtime.load_notes if t == persistence.KEPT_FROM_5_TEXT]
                    want = [persistence.LEFT_IN_5_TEXT, persistence.KEPT_FROM_5_TEXT] * made
                    shutil.copy(f"{path}.{then}", path)
                else:
                    want = [persistence.OTHER_SAVE_45_TEXT if first == "older" else persistence.OTHER_SAVE_TEXT] * made
                got = [t for t in told if t in (persistence.OTHER_SAVE_TEXT, persistence.OTHER_SAVE_45_TEXT,
                                                persistence.LEFT_IN_5_TEXT, persistence.KEPT_FROM_5_TEXT)]
                if got != want:
                    wrong.append((first, then, "quit" if quits else "crash", made, [t[:40] for t in got]))
    assert not wrong, wrong


def test_a_record_that_holds_one_thing_done_is_used_and_stays():
    """A jump, a cleared history, or a step after a change made without Hindsight: the record is this save's, so it is
    the one used, also in place of another save's with a step in it."""
    def jump():
        runtime.global_goto(bpy.context, steps()[0][0])

    def clear():
        runtime.reset_history(bpy.context, D.objects["O"])
    for act, kind in ((jump, "CURSOR"), (clear, "RESET"), (lambda: _step(9.0), "STEP")):
        if kind == "STEP":
            path = _two_saves_changed_without_hindsight()
            _open_as(path, "newer")
            _step(8.0)
        else:
            path, _made = _interrupted_in_blender_5()
        shutil.copy(path + ".older", path + ".same")
        _open_as(path, "older")
        was = steps()
        act()
        made, held = steps(), None
        for which in ("", "older", "older", "same"):
            if which:
                _open_as(path, which)
            assert persistence._J["beside"] == path, (kind, which, "the other record is used")
            assert steps() == made, (kind, which, len(steps()), len(made))
            persistence.drain_journal_writer()
            persistence._J["journal"].flush()
            there = [r[0] for r in persistence._read_record(_record(path, True))]
            held = held or there.count(kind)
            assert held and there.count(kind) == held, (kind, which, there)
        _open_as(path, "older")
        _open_as(path, "older", closed=True)           # #670: a cleared history nobody saved is there as saved
        assert steps() == (made if kind == "STEP" else was), (kind, "closed", len(steps()), len(made), len(was))


def test_two_records_of_one_save_lose_no_step_without_a_word():
    """Blender 4.5 opened the file with a change made without Hindsight in it, then the save before was put back from a
    copy: both crash records can be of that save. The one with somebody's steps is used, whatever opening recorded in
    the other. Have both of them steps, the shorter one is set aside and the person is told; the same steps in both are
    not told as missing."""
    path = opened()
    _step(4.0)
    bpy.ops.wm.save_mainfile()

    def change():
        bpy.ops.wm.save_mainfile()
        for which in ("older", "newer", "same"):
            shutil.copy(path, f"{path}.{which}")
        D.objects["O"].location.x = 5.0
        bpy.ops.wm.save_mainfile()
    _off_and_on(change)
    shutil.copy(path, path + ".changed")
    recs, made = {}, {}
    for kind, which, xs in (("change", "changed", ()), ("one", "newer", (9.0,)), ("two", "newer", (7.0, 8.0))):
        _drop_records(path)
        _open_as(path, which)
        for x in xs:
            _step(x)
        persistence.drain_journal_writer()
        persistence._J["journal"].flush()
        with open(persistence._J["path"], "rb") as fh:
            recs[kind], made[kind] = fh.read(), steps()
    assert made["change"][-1][1] == runtime.OUTSIDE_LABEL, made["change"]
    wrong = []
    for kinds, used, kept in ((("one", "change"), "one", None), (("change", "one"), "one", None),
                              (("one", "two"), "two", "one"), (("two", "one"), "two", "one"),
                              (("one", "one"), "one", None)):
        for which in ("older", "newer", "same"):
            _drop_records(path)
            for beside, kind in zip((False, True), kinds, strict=True):
                with open(_record(path, beside), "wb") as fh:
                    fh.write(recs[kind])
            for opening in ("first", "again"):          # and again after a crash: nothing is told twice
                _open_as(path, which)
                told = [t for _sev, t in runtime.load_notes if "kept on this computer" in t]
                got = (steps() == made[used], len(told), _kept(path) == ([recs[kept]] if kept else []))
                if got != (True, int(kept is not None and opening == "first"), True):
                    wrong.append((kinds, which, opening, got, [t[:50] for t in told]))
                assert not told or told == [persistence.TWO_LEFT_TEXT], told
            if kept:                # "come back when this save is put back": saved over, then a copy of it put there
                bpy.ops.wm.save_mainfile()
                _open_as(path, which)
                if steps() != made[kept]:
                    wrong.append((kinds, which, "put back", len(steps()), len(made[kept])))
    assert not wrong, wrong


def test_steps_come_back_after_a_save_with_hindsight_off():
    """Blender 4.5 goes on beside Blender 5's record; the save made without Hindsight is one both Blenders read."""
    path, _made = _interrupted_in_blender_5()
    _open_as(path, "older")
    _step(7.0)
    sys.modules["hindsight"].unregister()
    try:
        bpy.ops.wm.save_mainfile()
    finally:
        sys.modules["hindsight"].register()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    shutil.copy(path, path + ".same")
    _step(8.0)
    _step(9.0)
    made = steps()
    for _again in range(2):
        _open_as(path, "same")
        assert steps() == made, f"{len(steps())} of {len(made)} steps"
    bpy.ops.wm.save_mainfile()
    assert not os.path.exists(_record(path, True)), "a record is left beside the file's own"


def test_removing_the_data_removes_both_records():
    path, _made = _interrupted_in_blender_5()
    _open_as(path, "older")
    _step(7.0)
    os.remove(_record(path, False))         # as where each Blender version has a folder of its own for the records
    cleanup.remove()
    assert not [p for p in (_record(path, False), _record(path, True)) if os.path.exists(p)]


for t in (test_only_steps_somebody_made_are_told_as_not_brought_back,
          test_a_step_brought_back_before_an_outside_change_is_still_told,
          test_a_record_that_holds_one_thing_done_is_used_and_stays,
          test_two_records_of_one_save_lose_no_step_without_a_word,
          test_a_record_that_cannot_be_renamed_stays_and_one_kept_before_too,
          test_a_record_another_blender_still_writes_is_left_as_it_is, test_kept_steps_come_back_as_the_message_says,
          test_what_further_windows_of_blender_45_left_is_kept_once_the_file_is_saved,
          test_every_opening_finds_its_record_and_leaves_none_behind, test_steps_come_back_after_a_save_with_hindsight_off,
          test_removing_the_data_removes_both_records, test_steps_made_in_blender_5_are_there_in_blender_45, test_a_copy_made_in_blender_5_keeps_its_own_id,
          test_the_history_is_held_once_after_opening, test_an_appended_object_brings_no_second_id,
          test_only_hindsights_own_keys_go, test_blender_45_says_when_it_may_have_an_older_copy,
          test_blender_45_reads_the_history_whatever_saved_in_holds, test_blender_45_leaves_the_crash_record_of_blender_5,
          test_a_save_in_blender_45_says_what_it_drops, test_a_save_under_another_name_leaves_the_crash_record,
          test_blender_45_brings_back_its_own_steps_in_an_older_copy,
          test_second_copies_an_older_build_saved_go_from_every_datablock, test_append_into_an_opened_file_brings_no_second_id,
          test_a_save_that_keeps_the_last_history_keeps_the_steps_of_blender_45,
          test_off_and_on_before_a_save_that_keeps_the_last_history_keeps_the_steps,
          test_off_and_on_before_a_save_keeps_a_damaged_record,
          test_off_and_on_before_a_save_leaves_no_record_whose_steps_are_saved,
          test_blender_45_keeps_out_of_the_files_own_record, test_a_history_not_all_there_leaves_both_records):
    H.run(t)
H.finish()
