"""#646: a crash record with damaged bytes: what comes back, and that the message says what is known."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import glob
import shutil
import struct
import zlib
import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core import journal, persist
from hindsight.core.step import with_encoding
from tests import test_bl_first_crash as F
from tests import test_bl_recovery as R

HEAD = struct.Struct("<4sBIQ")
OTHER = "Other"


def records(data):
    """(type, start, start of the payload, end) of every record."""
    from hindsight.core.journal import RTYPE_NAMES
    at = 0
    while at < len(data):
        _m, code, hlen, plen = HEAD.unpack_from(data, at)
        end = at + HEAD.size + hlen + plen + 4
        yield RTYPE_NAMES[code], at, at + HEAD.size + hlen, end
        at = end


def two_objects(tag):
    """A saved file with two objects, and two unsaved strokes on each: (path, {name: shapes})."""
    H.fresh()
    R.setup()
    path = os.path.join(F.TMP, f"{tag}.blend")
    shapes = {}
    for name in (R.NAME, OTHER):
        ob = H.make_mesh(400, name=name)
        H.enter(ob, "SCULPT")
        R.stroke(ob, 1, {})
        H.enter(ob, "OBJECT")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    for name in (R.NAME, OTHER):
        ob = bpy.data.objects[name]
        shapes[name] = {"file": H.snapshot(ob)}
        H.enter(ob, "SCULPT")
        R.stroke(ob, 2, shapes[name])
        R.stroke(ob, 3, shapes[name])
        H.enter(ob, "OBJECT")
    persistence.current_journal().flush()
    return path, shapes


def change(path, how):
    """how(bytes of the crash record) -> its new bytes, in the file the session still has open."""
    record = persistence.current_journal().path if persistence.current_journal() else persistence.journal_path(path)
    with open(record, "rb") as fh:
        data = bytearray(fh.read())
    how(data)
    with open(record, "r+b") as fh:
        fh.write(data)
    return record


def opened(path, shapes, want):
    """The file opened again: want[name] steps are there, each with its shape. -> what was said about damage"""
    R.interrupt(path)
    said = [n for n in R.notes() if "crash record" in n]
    for name, n in want.items():
        ob = bpy.data.objects[name]
        assert F.count(ob) == n, (name, F.count(ob), n)
        after = shapes[name]
        for i in range(2, n + 1):
            bpy.context.view_layer.objects.active = ob
            runtime.goto(bpy.context, i)
            H.assert_same(H.snapshot(ob), after[runtime.history_of(ob).entries[i - 1].seq], f"{name} {i}")
        runtime.goto(bpy.context, 1)
        H.assert_same(H.snapshot(ob), after["file"], f"{name} as saved")
    return said


def aside(record):
    return glob.glob(glob.escape(record[:-4]) + "-damaged-*.hsj")


def test_the_object_that_lost_steps_is_named():
    path, shapes = two_objects("named")

    def how(data):
        steps = [r for r in records(data) if r[0] == "STEP"]
        data[(steps[1][2] + steps[1][3]) // 2] ^= 0xFF          # the second unsaved stroke of the first object
    record = change(path, how)
    said = opened(path, shapes, {R.NAME: 2, OTHER: 3})
    assert said == [persistence.CRASH_DAMAGED_TEXT.format(obj=R.NAME, folder=persistence.journal_dir())], said
    with open(record, "rb") as fh:
        before = fh.read()
    bpy.ops.wm.save_mainfile()
    kept = aside(record)
    assert len(kept) == 1, kept
    with open(kept[0], "rb") as fh:
        assert fh.read().startswith(before), "the damaged record isn't kept"
    assert not opened(path, shapes, {R.NAME: 2, OTHER: 3}), R.notes()


def test_some_may_be_missing_when_nobody_can_say_whose():
    path, shapes = two_objects("some")

    def how(data):
        at = [r for r in records(data) if r[0] == "STEP"][2]
        data[at[1]:at[2] + 2000] = bytes(at[2] + 2000 - at[1])      # its header and the start of the step
    change(path, how)
    said = opened(path, shapes, {R.NAME: 3, OTHER: 1})
    assert said == [persistence.CRASH_SOME_TEXT.format(folder=persistence.journal_dir())], said


def test_nothing_is_said_when_nothing_is_missing():
    path, shapes = two_objects("nothing")

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][-1]
        data[step[2] - 2] ^= 0xFF                                   # its header: the step says itself that it is whole
    change(path, how)
    assert opened(path, shapes, {R.NAME: 3, OTHER: 3}) == [], R.notes()


def test_a_half_written_end_is_no_damage():
    path, shapes = two_objects("half")

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][0]
        data += data[step[1]:step[1] + 200]
    persistence._close_journal()            # a crash: nothing is written behind it
    record = change(path, how)
    assert opened(path, shapes, {R.NAME: 3, OTHER: 3}) == [], R.notes()
    bpy.ops.wm.save_mainfile()
    assert not aside(record)


def test_a_file_never_saved_with_history_whose_first_record_is_damaged():
    for n, place in enumerate((30, 0.5, -10)):
        path = F.new(f"bare{n}", without_hindsight=True)
        F.crash(path, 3)
        record = persistence.journal_path(path)
        with open(record, "r+b") as fh:
            data = bytearray(fh.read())
            kind, start, _payload, end = next(r for r in records(data) if r[0] == "SAVE")
            data[start + place if n == 0 else (start + end) // 2 if n == 1 else end + place] ^= 0xFF
            fh.seek(0)
            fh.write(data)
        F.back(path, 3)
        assert not [t for t in R.notes() if "crash record" in t], R.notes()


def respell(data, step, blob):
    """Put blob in the place of a STEP record's bytes (same length) and make the record's own checksum right."""
    _t, start, at, end = step
    assert len(blob) == end - 4 - at
    data[at:end - 4] = blob
    data[end - 4:end] = struct.pack("<I", zlib.crc32(data[start:end - 4]))


def kept_when_saved(record):
    with open(record, "rb") as fh:
        before = fh.read()
    bpy.ops.wm.save_mainfile()
    kept = aside(record)
    assert len(kept) == 1, kept
    with open(kept[0], "rb") as fh:
        assert fh.read().startswith(before), "the record with the step nobody could read isn't kept"


def test_a_whole_record_with_a_step_that_cannot_be_read_costs_its_object_only():
    for i, want in ((0, {R.NAME: 1, OTHER: 3}), (1, {R.NAME: 2, OTHER: 3}), (3, {R.NAME: 3, OTHER: 2})):
        path, shapes = two_objects(f"unreadable{i}")

        def how(data):
            step = [r for r in records(data) if r[0] == "STEP"][i]
            blob = bytearray(data[step[2]:step[3] - 4])
            blob[len(blob) // 2] ^= 0xFF
            respell(data, step, blob)
        record = change(path, how)
        said = opened(path, shapes, want)
        obj = R.NAME if i < 2 else OTHER
        assert said == [persistence.CRASH_DAMAGED_TEXT.format(obj=obj, folder=persistence.journal_dir())], said
        assert not [t for t in R.notes() if "Update Hindsight" in t], R.notes()
        opened(path, shapes, want)              # a second crash: the same steps
        kept_when_saved(record)


def test_a_step_of_a_newer_version_says_so_and_costs_its_object_only():
    path, shapes = two_objects("newer")

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][1]
        respell(data, step, with_encoding(bytes(data[step[2]:step[3] - 4]), 200))
    record = change(path, how)
    assert not opened(path, shapes, {R.NAME: 2, OTHER: 3}), R.notes()
    assert persistence.NEWER_STEP_TEXT.format(obj=R.NAME) in R.notes(), R.notes()
    kept_when_saved(record)


def test_another_failure_shows_nothing_half_and_keeps_the_record():
    path, _shapes = two_objects("memory")
    record = persistence.current_journal().path
    real, calls = persist._journal_entry, []

    def full(*a):
        calls.append(1)
        if len(calls) == 3:
            raise MemoryError
        return real(*a)
    persist._journal_entry = full
    try:
        R.interrupt(path)
    finally:
        persist._journal_entry = real
    assert len(calls) == 3 and persistence.NOT_NOW_TEXT in R.notes(), (calls, R.notes())
    assert [F.count(bpy.data.objects[n]) for n in (R.NAME, OTHER)] == [1, 1]
    kept = glob.glob(glob.escape(record[:-4]) + "*.hsj")
    assert [p for p in kept if sum(r[0] == "STEP" for r in journal.headers(p)) == 4], kept


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(F.TMP, ignore_errors=True)
    H.finish()
