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


def _open_as(path, which):
    """Open what Blender 4.5 ("older") or Blender 5 ("newer") reads at this path, or a save both read the same ("same").
    The session before ends as in a crash."""
    shutil.copy(f"{path}.{which}", path)
    real = persistence._may_be_older_copy
    persistence._may_be_older_copy = lambda _t, blender, _s: which == "older" or which == "newer" and blender == (4,)
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    finally:
        persistence._may_be_older_copy = real
    prefs.FORCE["record_scope"] = "EVERYTHING"


def _told() -> str:
    return " ".join(t for _sev, t in runtime.load_notes)


def test_blender_45_leaves_the_crash_record_of_blender_5():
    path, made = _interrupted_in_blender_5()
    _open_as(path, "older")
    here = len(steps())
    assert here == len(made) - 3, (here, len(made))
    assert "Saving it here first loses them" in _told(), _told()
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
    assert "are lost" not in _told(), "the file itself wasn't saved"
    bpy.ops.wm.save_mainfile()
    assert "are lost" in _told() and "Saving it here first" not in _told(), _told()
    assert persistence.journal_path(path) != own and not os.path.exists(own), "one crash record again"
    _step(8.0)
    now = steps()
    bpy.ops.wm.open_mainfile(filepath=path)
    assert steps() == now, f"{len(steps())} of {len(now)} steps after a crash since that save"


def test_a_save_under_another_name_leaves_the_crash_record():
    path, made = _interrupted_in_blender_5()
    _open_as(path, "older")
    _step(7.0)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(path), "other.blend"))
    assert "are lost" not in _told(), _told()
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


def _record(path, beside) -> str:
    was, persistence._J["beside"] = persistence._J["beside"], path if beside else None
    try:
        return persistence.journal_path(path)
    finally:
        persistence._J["beside"] = was


# The file's own record and the one beside it: none (-), of the save that is read (t), of another save with steps (o) or
# without (e). Then what each opening does. B: the steps come back. T: told, once, that steps belong to another save.
# L: told that Blender 5 has steps. o, b: that record (own, beside) is another save's and stays as it was
STATES = {        # 4.5 reads the older save, 5 the newer one, both read the same
    "--": ("", "", ""),        "-t": ("B", "B", "B"),       "-o": ("T", "b", "T"),
    "t-": ("B", "B", "B"),     "tt": ("B", "B", "B"),       "to": ("BT", "Bb", "BT"),
    "o-": ("Lo", "T", "T"),    "ot": ("BLo", "BT", "BT"),   "oo": ("TLo", "Tb", "T"),
    "e-": ("o", "", ""),       "et": ("Bo", "B", "B"),      "eo": ("To", "b", "T"),
}


def test_every_opening_finds_its_record_and_leaves_none_behind():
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
    wrong = []
    for state, row in STATES.items():
        for which, want in zip(("older", "newer", "same"), row, strict=True):
            this, other = ("older", "newer") if which == "older" else ("newer", "older")
            persistence._close_journal()
            put = {}
            for p, kind in zip((own, beside), state, strict=True):
                if os.path.exists(p):
                    os.remove(p)
                if kind != "-":
                    put[p] = recs[(this, "o") if kind == "t" else (other, kind)]
                    with open(p, "wb") as fh:
                        fh.write(put[p])
            _open_as(path, which)
            told = [t for _sev, t in runtime.load_notes]
            got = "B" * (len(steps()) > saved[this]) + "T" * told.count(persistence.OTHER_SAVE_TEXT)
            got += "L" * told.count(persistence.LEFT_IN_5_TEXT)
            for p, kind, name in zip((own, beside), state, "ob", strict=True):
                if kind in "oe" and os.path.exists(p):
                    with open(p, "rb") as fh:
                        got += name * (fh.read() == put[p])
            if os.path.exists(beside) and "b" not in got and persistence._J["path"] != beside:
                got += " (left behind)"
            if got != want:
                wrong.append((state, which, got, want))
    assert not wrong, wrong


def _off_and_on(meanwhile=lambda: None):
    """Hindsight is turned off as when Blender quits; the next opening is a new Blender's."""
    sys.modules["hindsight"].unregister()
    try:
        meanwhile()
    finally:
        sys.modules["hindsight"].register()
    prefs.FORCE["record_scope"] = "EVERYTHING"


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
    for p in (_record(path, False), _record(path, True)):
        if os.path.exists(p):
            os.remove(p)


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
                    told += [t for _sev, t in runtime.load_notes if t == persistence.LOST_IN_5_TEXT]
                    want = [persistence.LEFT_IN_5_TEXT, persistence.LOST_IN_5_TEXT] * made
                    shutil.copy(f"{path}.{then}", path)
                else:
                    want = [persistence.OTHER_SAVE_TEXT] * made
                got = [t for t in told if t in (persistence.OTHER_SAVE_TEXT, persistence.LEFT_IN_5_TEXT,
                                                persistence.LOST_IN_5_TEXT)]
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
    cleanup.remove()
    assert not [p for p in (_record(path, False), _record(path, True)) if os.path.exists(p)]


for t in (test_only_steps_somebody_made_are_told_as_not_brought_back,
          test_a_record_that_holds_one_thing_done_is_used_and_stays,
          test_every_opening_finds_its_record_and_leaves_none_behind, test_steps_come_back_after_a_save_with_hindsight_off,
          test_removing_the_data_removes_both_records, test_steps_made_in_blender_5_are_there_in_blender_45, test_a_copy_made_in_blender_5_keeps_its_own_id,
          test_the_history_is_held_once_after_opening, test_an_appended_object_brings_no_second_id,
          test_only_hindsights_own_keys_go, test_blender_45_says_when_it_may_have_an_older_copy,
          test_blender_45_reads_the_history_whatever_saved_in_holds, test_blender_45_leaves_the_crash_record_of_blender_5,
          test_a_save_in_blender_45_says_what_it_drops, test_a_save_under_another_name_leaves_the_crash_record,
          test_blender_45_brings_back_its_own_steps_in_an_older_copy):
    H.run(t)
H.finish()
