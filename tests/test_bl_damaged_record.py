"""#646: a crash record with damaged bytes: what comes back, and that the message says what is known."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contextlib
import glob
import io
import shutil
import struct
import subprocess
import tempfile
import types
import zlib
from unittest import mock
import bpy
import tests.harness as H
from hindsight.bl import prefs, datarec, persistence, runtime
from hindsight.core import globaltl, journal, persist
from hindsight.core.journal import headers
from hindsight.core.step import with_encoding
from tests import t1_gate_lib as L
from tests import test_bl_crash_objects as T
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


def two_objects(tag, before_saving=lambda: None, between=lambda: None):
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
    before_saving()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    for name in (R.NAME, OTHER):
        ob = bpy.data.objects[name]
        shapes[name] = {"file": H.snapshot(ob)}
        H.enter(ob, "SCULPT")
        R.stroke(ob, 2, shapes[name])
        between()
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


def opened(path, shapes, want, by=R.interrupt):
    """The file opened again: want[name] steps are there, each with its shape. -> what was said about damage"""
    by(path)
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


@contextlib.contextmanager
def unread(how, *paths, times=10 ** 6):
    """These files can't be read, the first `times` times: "held" by another program, an error in the "middle", "gone"
    for a moment, or really held by a second "program"."""
    if how == "program":
        ps = [subprocess.Popen(["powershell", "-NoProfile", "-Command", f"Set-Variable f ([IO.File]::Open('{p}', 'Open', "
              "'Read', 'None')); 'held'; [void][Console]::In.ReadLine()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
              for p in paths]
        try:
            assert all(b"held" in p.stdout.readline() for p in ps)
            yield
        finally:
            for p in ps:
                p.communicate(b"\n")
        return
    left = [times]

    class Breaks(io.BytesIO):
        def read(self, n=-1):
            if self.tell() > 60:
                raise OSError(5, "planted")
            return super().read(n)

    def opened_(p, mode="r", *a, **k):
        if mode == "rb" and left[0] > 0 and os.path.abspath(p) in paths:
            left[0] -= 1
            if how == "middle":
                with open(p, "rb") as fh:
                    return Breaks(fh.read())
            raise (PermissionError(13, "planted") if how == "held" else FileNotFoundError(2, "planted"))
        return open(p, mode, *a, **k)
    with mock.patch.object(journal, "open", opened_, create=True):
        yield


HOWS = ("held", "middle", "gone") + (("program",) if os.name == "nt" else ())


def test_a_record_that_cannot_be_read_now_brings_its_steps_back_next_time():
    for how in HOWS:
        path, shapes = two_objects(f"unread_{how}")
        R.setup()
        record = persistence.journal_path(path)
        with open(record, "rb") as fh:
            data = fh.read()
        with unread(how, record):
            R.interrupt(path)
            assert persistence.NOT_NOW_TEXT in R.notes(), (how, R.notes())
            persistence._open_journal(path)                      # as the next step does
            assert persistence.current_journal().path != record, how
        with open(record, "rb") as fh:
            assert fh.read() == data, how
        assert not opened(path, shapes, {R.NAME: 3, OTHER: 3}), how


def test_a_file_that_cannot_be_looked_at_keeps_its_record():
    """Saved without a step, its size and time say which save it is: without them nobody knows whose the steps are."""
    path, _reg, at = _beside(("own",))
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    with open(at["own"], "rb") as fh:
        data = fh.read()
    with mock.patch.object(persistence, "_bare_file", return_value=None):
        bpy.ops.wm.open_mainfile(filepath=path)
    with open(at["own"], "rb") as fh:
        assert data and fh.read() == data
    assert persistence.NOT_NOW_TEXT in R.notes(), R.notes()


def test_a_record_nobody_may_look_at_does_not_count_as_empty():
    """Refused both to read it and to say whether it is there: only a record that is not there is empty."""
    for refused, kept in ((PermissionError, True), (FileNotFoundError, False)):
        with mock.patch.object(journal, "headers", side_effect=refused), \
                mock.patch.object(os.path, "isfile", return_value=False):
            assert persistence._others_steps("a.hsj") is kept, refused


def _beside(names=("own", "beside", "window", "kept")):
    """Records with one unsaved step each, of another session: (path, registry of their save, {name: record})"""
    persistence._close_journal()
    path = os.path.join(tempfile.mkdtemp(dir=F.TMP), "a.blend")
    own, beside = persistence.journal_path(path, False), persistence.journal_path(path, True)
    at = {"own": own, "beside": beside, "window": beside[:-4] + "-1.hsj", "kept": own[:-4] + "-kept1.hsj"}
    for i, n in enumerate(names):
        with journal.Journal(at[n]) as j:
            j.append("SAVE", {"save_id": "c" * 16, "s": "S9"})
            j.append("STEP", {"hist": "a" * 16, "at": 0, "s": "S9"}, bytes([i]) * 50)
    reg = persistence.Registry()
    reg.save_id = "c" * 16
    return path, reg, {n: at[n] for n in names}


def _all_there(at, why):
    there = [open(p, "rb").read() for n in ("own", "beside")       # not the records of other files in the folder
             for p in glob.glob(glob.escape(at[n][:-4]) + "*.hsj")]
    for i in range(len(at)):
        assert any(bytes([i]) * 50 in b for b in there), (why, list(at)[i], "is gone")


def test_a_record_beside_or_set_aside_that_cannot_be_read_is_kept_and_said():
    R.setup()
    for how in HOWS:
        for times in (10 ** 6,) if how == "program" else (1, 10 ** 6):
            for what in ("beside", "own", "window", "kept", "save"):
                path, reg, at = _beside()
                runtime.load_notes.clear()
                hit = [at["own"], at["beside"]] if what == "save" else [at[what]]
                with unread(how, *hit, times=times):
                    if what == "save":
                        persistence._J["beside"] = path          # its steps did not come back, and the file is saved
                        persistence._end_beside(path)
                        assert persistence.KEPT_FROM_5_TEXT in R.notes(), (how, times, what)
                    elif what == "kept":
                        persistence._names(path, reg)
                        assert persistence.NOT_NOW_TEXT in R.notes(), (how, times, what)
                    else:
                        try:
                            persistence._pick_record(path, reg, False, False)
                        except OSError:
                            pass                                 # on_load_post says it
                        else:
                            assert what == "window" and persistence.NOT_NOW_TEXT in R.notes(), (how, times, what)
                persistence._J["beside"] = None
                _all_there(at, (how, times, what))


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


def test_with_a_shared_mesh_everything_after_the_damage_stays_away():
    """Until #722 is in: as before #646, also the steps of an object that has a mesh of its own."""
    def twin():
        ob = bpy.data.objects[R.NAME].copy()
        ob.name = "Twin"
        bpy.context.scene.collection.objects.link(ob)
    path, shapes = two_objects("shared", twin)

    def how(data):
        second = [r for r in records(data) if r[0] == "STEP" and b'"data ' in data[r[1]:r[2]]][-1]
        data[(second[2] + second[3]) // 2] ^= 0xFF
    change(path, how)
    said = opened(path, shapes, {R.NAME: 2, OTHER: 1})
    assert persistence.CRASH_SOME_TEXT.format(folder=persistence.journal_dir()) in said, said


def test_nothing_is_said_when_nothing_is_missing():
    path, shapes = two_objects("nothing")

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][-1]
        data[step[2] - 2] ^= 0xFF                                   # its header: the step says itself that it is whole
    change(path, how)
    assert opened(path, shapes, {R.NAME: 3, OTHER: 3}) == [], R.notes()


def test_a_damaged_record_of_an_opening_is_said():
    """What an opening after a crash adds, before a change made without Hindsight: nobody can say that all of it is there.
    Where only its length is damaged (5) its checksum says it: nothing is missing, nothing is said."""
    for hit in (0, 4, 5, HEAD.size, HEAD.size + 7):
        path, shapes = two_objects(f"opening{hit}")
        assert opened(path, shapes, {R.NAME: 3, OTHER: 3}) == [], R.notes()

        def how(data):
            data[[r[1] for r in records(data) if data[r[1] + HEAD.size:].startswith(b'{"resync":')][-1] + hit] ^= 1
        change(path, how)
        said = opened(path, shapes, {R.NAME: 3, OTHER: 3})
        assert said == ([] if hit == 5 else [persistence.CRASH_SOME_TEXT.format(folder=persistence.journal_dir())]), (hit, said)


def family():
    """Both objects have the same parent, so the steps of both name their ties."""
    bpy.data.objects[R.NAME].parent = bpy.data.objects[OTHER].parent = leader("EMPTY")


def hit(nth, field, by=0xFF):
    """Changes one byte of the nth step's header: the third behind the start of this field."""
    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][nth]
        data[data.index(b'"%s"' % field, step[1], step[2]) + 2] ^= by
    return how


def test_a_whole_step_comes_back_whatever_byte_of_its_header_is_wrong():
    for n, field in enumerate((b"hist", b"at", b"s", b"no", b"under", b"after", b"tied", b"op", b"len")):
        path, shapes = two_objects(f"field{n}", family)
        change(path, hit(3, field))
        assert opened(path, shapes, {R.NAME: 3, OTHER: 3}) == [], (field, R.notes())


def test_a_step_whose_ties_can_no_longer_be_read_stops_the_other_too():
    """Only its last step says them: the wrong byte in the key must not read as "it has none"."""
    path, shapes = two_objects("key", between=family)
    change(path, hit(1, b"tied"))
    assert opened(path, shapes, {R.NAME: 2, OTHER: 1}), "nothing said"


def test_a_half_written_end_is_no_damage():
    path, shapes = two_objects("half")

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][0]
        data += data[step[1]:step[1] + 200]
    persistence._close_journal()            # a crash: nothing is written behind it
    record = change(path, how)
    said = opened(path, shapes, {R.NAME: 3, OTHER: 3})
    assert said == ["The crash record was cut short: at least one unsaved step is missing"], said      # half a step was lost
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


def unreadable(i):
    """The i-th step has a wrong byte, and its record's checksum is right."""
    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][i]
        blob = bytearray(data[step[2]:step[3] - 4])
        blob[len(blob) // 2] ^= 0xFF
        respell(data, step, blob)
    return how


def test_a_whole_record_with_a_step_that_cannot_be_read_costs_its_object_only():
    for i, want in ((0, {R.NAME: 1, OTHER: 3}), (1, {R.NAME: 2, OTHER: 3}), (3, {R.NAME: 3, OTHER: 2})):
        path, shapes = two_objects(f"unreadable{i}")
        record = change(path, unreadable(i))
        said = opened(path, shapes, want)
        obj = R.NAME if i < 2 else OTHER
        assert said == [persistence.CRASH_DAMAGED_TEXT.format(obj=obj, folder=persistence.journal_dir())], said
        assert not [t for t in R.notes() if "Update Hindsight" in t], R.notes()
        opened(path, shapes, want)              # a second crash: the same steps
        kept_when_saved(record)


def test_a_record_with_a_step_that_cannot_be_read_is_kept_after_off_and_on():
    """Every checksum in it is right: only what its opening wrote into it says that a step is missing."""
    for again in (False, True):                 # again: a step before the save
        path, shapes = two_objects(f"unreadable_off{again}")
        record = change(path, unreadable(1))
        opened(path, shapes, {R.NAME: 2, OTHER: 3})
        sys.modules["hindsight"].unregister()
        sys.modules["hindsight"].register()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        if again:
            ob = bpy.data.objects[OTHER]
            H.enter(ob, "SCULPT")
            R.stroke(ob, 9, {})
            H.enter(ob, "OBJECT")
            persistence.current_journal().flush()
        kept_when_saved(record)


def test_a_whole_record_whose_names_are_no_names_costs_nothing():
    for i, bad in enumerate((b'"tied":[7]', b'"was":[[7]]', b'"tied":null', b'"was":7', b'"tied":"data 7"', b'"op":[1]')):
        path, shapes = two_objects(f"names{i}")

        def how(data):
            _t, start, at, end = [r for r in records(data) if r[0] == "STEP"][1]
            head = bytes(data[start + HEAD.size:at - 1]) + b"," + bad + b"}"
            rec = data[start:start + 5] + struct.pack("<IQ", len(head), end - 4 - at) + head + data[at:end - 4]
            data[start:end] = rec + struct.pack("<I", zlib.crc32(rec))
        record = change(path, how)
        assert not opened(path, shapes, {R.NAME: 3, OTHER: 3}), (bad, R.notes())
        assert not [n for n in R.notes() if "recovery" in n], (bad, R.notes())
        opened(path, shapes, {R.NAME: 3, OTHER: 3})      # a second crash: the same steps
        kept_when_saved(record)


def test_a_damaged_length_of_any_record_costs_nothing():
    """Not only of a step: of a slider move, of a cut (alone, and before the step that replaces) and of a cleared history.
    After a crash the history is cleared; closed without saving its saved step is there (#670)."""
    def work():
        ob, other = bpy.data.objects[R.NAME], bpy.data.objects[OTHER]
        bpy.context.view_layer.objects.active = ob
        runtime.goto(bpy.context, 2)
        H.enter(ob, "SCULPT")
        R.stroke(ob, 4, shapes[R.NAME])
        R.stroke(ob, 5, shapes[R.NAME])
        H.enter(ob, "OBJECT")
        runtime.goto(bpy.context, len(runtime.history_of(ob).entries) - 1)
        assert H.old_cut(runtime.history_of(ob)) == 1
        bpy.context.view_layer.objects.active = other
        runtime.reset_history(bpy.context, other)
        persistence.current_journal().flush()
        ids = R.seqs(ob)
        assert len(ids) == 5 and globaltl.back_number(runtime.history_of(ob).entries[3]) is not None, ids  # 3, Back to step 2, a stroke
        return ids, F.count(other)

    n, tried = 0, set()
    while True:
        path, shapes = two_objects(f"length{n}")
        want = work()

        def how(data):
            tail = [r for r in records(data) if r[0] in ("CURSOR", "TRUNC", "RESET")]
            if n < 2 * len(tail):
                kind, start, _at, _end = tail[n // 2]
                data[start + (5, 9)[n % 2]] ^= 1            # of its header, of its payload
                tried.add(kind)
                how.hit = True
        how.hit = False
        change(path, how)
        if not how.hit:
            break
        said = opened(path, shapes, {R.NAME: 5}, R.crash)
        assert (R.seqs(bpy.data.objects[R.NAME]), F.count(bpy.data.objects[OTHER]), said) == (*want, []), (n, want, said)
        path, shapes = two_objects(f"length{n}closed")
        want = work()
        change(path, how)
        assert not (said := opened(path, shapes, {R.NAME: 5, OTHER: 1})), (n, "closed", said)
        assert R.seqs(bpy.data.objects[R.NAME]) == want[0], (n, "closed", want)
        n += 1
    assert tried == {"CURSOR", "TRUNC", "RESET"}, tried


def test_names_that_cannot_be_read_beside_other_damage():
    """Nobody knows what that step is tied to, so the damage stops the other object too: less comes back, and it is said."""
    path, shapes = two_objects("names beside")

    def how(data):
        steps = [r for r in records(data) if r[0] == "STEP"]
        data[(steps[1][2] + steps[1][3]) // 2] ^= 0xFF          # the second unsaved stroke of the first object
        _t, start, at, end = steps[2]                           # the first one of the other
        head = bytes(data[start + HEAD.size:at - 1]) + b',"tied":[7]}'
        rec = data[start:start + 5] + struct.pack("<IQ", len(head), end - 4 - at) + head + data[at:end - 4]
        data[start:end] = rec + struct.pack("<I", zlib.crc32(rec))
    record = change(path, how)
    said = opened(path, shapes, {R.NAME: 2, OTHER: 1})
    assert persistence.CRASH_SOME_TEXT.format(folder=persistence.journal_dir()) in said, said
    kept_when_saved(record)


def test_a_step_of_a_newer_version_is_no_damage():
    """The whole record waits for the newer Hindsight, damaged or not: nothing of it comes back here, it is kept complete,
    and what is done from here on is recorded."""
    for tag in ("alone", "with damage", "in a damaged record"):
        path, shapes = two_objects("newer " + tag)

        def how(data):
            steps = [r for r in records(data) if r[0] == "STEP"]
            respell(data, steps[1], with_encoding(bytes(data[steps[1][2]:steps[1][3] - 4]), 200))
            if tag == "with damage":
                data[(steps[0][2] + steps[0][3]) // 2] ^= 0xFF
            elif tag == "in a damaged record":
                data[steps[1][2] - 3] ^= 0xFF           # in its header
        record = change(path, how)
        with open(record, "rb") as fh:
            before = fh.read()
        assert opened(path, shapes, {R.NAME: 1, OTHER: 1}) == [], (tag, R.notes())
        assert persistence.NOT_READ_TEXT in R.notes(), (tag, R.notes())
        kept = glob.glob(glob.escape(record[:-4]) + "-kept*.hsj")
        assert len(kept) == 1 and not aside(record), (tag, kept, aside(record))
        with open(kept[0], "rb") as fh:
            assert fh.read().startswith(before), tag
        ob = bpy.data.objects[OTHER]
        H.enter(ob, "SCULPT")
        R.stroke(ob, 4, shapes[OTHER])
        persistence.current_journal().flush()
        opened(path, {}, {})
        assert F.count(bpy.data.objects[OTHER]) == 2, (tag, "the step made after it is gone")


def test_a_damaged_record_of_blender_45_keeps_its_name():
    path, _shapes = two_objects("beside")
    kept = persistence.journal_path(path, True)[:-4] + "-damaged-0123abcd.hsj"
    shutil.copyfile(persistence.current_journal().path, kept)
    with open(kept, "rb") as fh:
        before = fh.read()
    R.interrupt(path)
    assert os.path.isfile(kept), "the damaged record was put away under another name"
    with open(kept, "rb") as fh:
        assert fh.read() == before


def test_the_damage_is_said_at_every_opening_until_the_file_is_saved():
    path, shapes = two_objects("again")

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][1]
        data[(step[2] + step[3]) // 2] ^= 0xFF
    change(path, how)
    text = persistence.CRASH_DAMAGED_TEXT.format(obj=R.NAME, folder=persistence.journal_dir())
    for _ in range(3):
        assert opened(path, shapes, {R.NAME: 2, OTHER: 3}) == [text], R.notes()
    bpy.ops.wm.save_mainfile()
    assert opened(path, shapes, {R.NAME: 2, OTHER: 3}) == [], R.notes()


def test_a_record_nobody_can_read_is_kept_and_said():
    """A power cut can leave zeros in the place of what was written: all of it, or the first of it with the save's name."""
    for tag, size in (("zeros", None), ("firstzeros", 1024)):
        path, shapes = two_objects(tag)
        persistence._close_journal()

        def how(data):
            n = size or len(data)
            data[:n] = bytes(n)
        record = change(path, how)
        with open(record, "rb") as fh:
            before = fh.read()
        assert opened(path, shapes, {R.NAME: 1, OTHER: 1}) == [
            persistence.CRASH_UNREAD_TEXT.format(folder=persistence.journal_dir())], R.notes()
        assert not [t for t in R.notes() if "another save" in t], R.notes()
        kept = aside(record)
        assert len(kept) == 1, kept
        with open(kept[0], "rb") as fh:
            assert fh.read() == before


def test_an_empty_record_says_nothing():
    path, shapes = two_objects("empty")
    persistence._close_journal()
    record = persistence.journal_path(path)
    os.truncate(record, 0)
    assert opened(path, shapes, {R.NAME: 1, OTHER: 1}) == [], R.notes()
    assert not R.notes() and not aside(record), R.notes()


def test_a_step_nobody_can_read_counts_as_unsaved():
    path, _shapes = two_objects("count")
    record = persistence.current_journal().path

    def unsaved():
        return persist.unsaved_steps(runtime.reg(), headers(record, payloads=True))
    assert unsaved() == 0                   # the session holds them all

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][1]
        blob = bytearray(data[step[2]:step[3] - 4])
        blob[len(blob) // 2] ^= 0xFF
        respell(data, step, blob)
    change(path, how)
    assert unsaved() == 1


def test_the_second_object_is_named_when_it_lost_steps():
    path, shapes = two_objects("second")

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][3]
        data[(step[2] + step[3]) // 2] ^= 0xFF                  # the second unsaved stroke of the second object
    change(path, how)
    said = opened(path, shapes, {R.NAME: 3, OTHER: 2})
    assert said == [persistence.CRASH_DAMAGED_TEXT.format(obj=OTHER, folder=persistence.journal_dir())], said


def test_a_step_says_what_its_object_is_tied_to_now():
    two_objects("ties")
    a, b = bpy.data.objects[R.NAME], bpy.data.objects[OTHER]
    seeds = iter(range(20, 40))

    def tied(ob):
        """What the record of a new stroke says; it has the number of its operation too."""
        H.enter(ob, "SCULPT")
        R.stroke(ob, next(seeds), {})
        H.enter(ob, "OBJECT")
        persistence.drain_journal_writer()
        h = runtime.history_of(ob)
        said = [x for t, x, *_p in headers(persistence.current_journal().path) if t == "STEP"][-1]
        assert said["hist"] == h.uid, said
        assert said.get("op") == persist._group(h.entries[-1]), said
        return said.get("tied", [])
    assert tied(a) == [] and tied(b) == []
    b.parent = a
    assert tied(b) == [runtime.history_of(a).uid, f"object {a.session_uid}"] and tied(a) == []
    b.parent = None
    assert tied(b) == []
    own, b.data = b.data, a.data
    assert tied(a) == [f"data {a.data.session_uid}"]
    b.data = own
    assert tied(a) == []


def leader(kind):
    """A new object that is no mesh, in the scene."""
    data = {"EMPTY": lambda: None, "ARMATURE": lambda: bpy.data.armatures.new("d"), "LATTICE": lambda: bpy.data.lattices.new("d"),
            "CURVE": lambda: bpy.data.curves.new("d", "CURVE"), "LIGHT": lambda: bpy.data.lights.new("d", "POINT"),
            "CAMERA": lambda: bpy.data.cameras.new("d")}[kind]()
    ob = bpy.data.objects.new(kind, data)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def recorded(what):
    """Blender's timer until the change is recorded and written."""
    datarec.finish_operation(what)
    for _ in range(3):
        bpy.context.view_layer.update()
        runtime._tick_once()
        datarec.tick()
    persistence.drain_journal_writer()


def own_tied(uid):
    """The ties of a step that is alone in its operation."""
    own_tied.op += 1
    return set(persistence._tied(uid, own_tied.op))


own_tied.op = 100


def test_a_parent_of_any_kind_ties_its_family():
    two_objects("kinds")
    a, b = bpy.data.objects[R.NAME], bpy.data.objects[OTHER]
    ua, ub = runtime.history_of(a).uid, runtime.history_of(b).uid
    for kind in ("EMPTY", "ARMATURE", "LATTICE", "CURVE", "LIGHT", "CAMERA"):
        a.parent, b.parent = leader(kind), a
        assert own_tied(ua) and own_tied(ua) < own_tied(ub), kind      # b hangs on a too
        b.parent = leader(kind)
        assert own_tied(ua).isdisjoint(own_tied(ub)), kind


def test_a_family_under_an_empty_or_an_armature_stops_together():
    def chain():
        bpy.data.objects[R.NAME].parent, bpy.data.objects[OTHER].parent = leader("EMPTY"), bpy.data.objects[R.NAME]

    def rig():
        bpy.data.objects[R.NAME].parent = bpy.data.objects[OTHER].parent = leader("ARMATURE")
    for family in (chain, rig):
        for bad, left in enumerate(((1, 1), (2, 1), (3, 1), (3, 2))):
            path, shapes = two_objects(f"{family.__name__}{bad}", family)

            def how(data):
                step = [r for r in records(data) if r[0] == "STEP"][bad]
                data[(step[2] + step[3]) // 2] ^= 0xFF
            change(path, how)
            opened(path, shapes, dict(zip((R.NAME, OTHER), left)))


def tie_ends(kind, old, bad, hit="step"):
    """B hangs on A, A on G (kind "alone": nobody hangs on anybody, B is joined into A), saved; the tie ends, then A and G move; step number bad is damaged, the file opened again.
    -> the objects at a place they never had, None without such a step. old: A has steps from before.
    hit: "step", "whose" (the header's object can't be told), both of them, or "" (all must be back)."""
    H.fresh()
    R.setup()
    for i, name in enumerate((*"ABCG", R.NAME)):
        H.make_mesh(60, name=name, location=(3 * i, 0, 0))
    L.track_all()
    ob, seen = bpy.data.objects, []

    def pick(*names):
        bpy.ops.object.select_all(action="DESELECT")
        for n in names:
            ob[n].select_set(True)
            bpy.context.view_layer.objects.active = ob[n]

    def done():
        L.tick_like("change")
        for _ in range(3):
            bpy.context.view_layer.update()
            runtime._tick_once()
            datarec.tick()
        seen.append(places())

    def places():
        return {o.name: [round(x, 3) + 0.0 for v in (o.matrix_world.translation, *(v.co for v in o.data.vertices)) for x in v]
                for o in bpy.context.scene.objects}

    def move(name):
        pick(name)
        bpy.ops.transform.translate(value=(.1, .5, 0))
        if kind == "mesh":
            done()
            H.enter(ob[name], "SCULPT")
            R.stroke(ob[name], 50, {})
            H.enter(ob[name], "OBJECT")
        done()

    def other_mesh():
        ob["B"].data = ob["A"].data
        bpy.ops.object.shade_smooth()

    def both():
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
        pick("A")
        bpy.ops.transform.translate(value=(.2, .5, 0))
    if kind == "mesh":
        ob["B"].data = ob["G"].data
    done()
    for child, parent in ("AG", "BA") if kind not in ("mesh", "alone") else ():
        pick(child, parent)
        bpy.ops.object.parent_set(type="OBJECT", keep_transform=True)
        done()
    if old:
        move("A")
    path = os.path.join(F.TMP, f"end_{kind}{old:d}{bad}{len(hit)}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    pick(*{"other": "BC", "gone": "A", "join": "BA", "alone": "BA"}.get(kind, "B"))
    {"keep": lambda: bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM"), "clear": lambda: bpy.ops.object.parent_clear(type="CLEAR"),
     "other": lambda: bpy.ops.object.parent_set(type="OBJECT", keep_transform=True), "gone": bpy.ops.object.delete,
     "join": bpy.ops.object.join, "alone": bpy.ops.object.join, "mesh": other_mesh, "both": both}[kind]()
    done()
    for name in "AG" if "A" in ob and kind != "mesh" else "G":
        move(name)
    persistence.drain_journal_writer()
    persistence.current_journal().flush()

    def how(data):
        step = [r for r in records(data) if r[0] == "STEP"][bad]
        mid = (step[2] + step[3]) // 2
        at = data.rindex(b'{"hist":"', 0, mid) + 9
        for i in (at + 4, at + 12) if "whose" in hit else ():      # half of its id is as good as the whole
            data[i] ^= 3
        if "step" in hit:
            data[mid] ^= 0xFF
    try:
        change(path, how)
    except IndexError:
        return None
    R.interrupt(path)
    runtime.global_goto(bpy.context, len(globaltl.global_groups(runtime.reg(), runtime._visible_uids())))
    bpy.context.view_layer.update()
    now = places()
    half = kind in ("join", "alone") and ("B" in now) == (len(now["A"]) > len(seen[0]["A"]))       # B is there twice, or not at all
    return ["half a join"] * half + [n for n, at in now.items() if at not in [p.get(n) for p in (seen if hit else seen[-1:])]]


def test_a_tie_that_a_damaged_step_ended_stops_both_sides():
    wrong = []
    for kind in ("keep", "clear", "other", "gone", "join", "alone", *["mesh"] * 3):  # its two steps come in either order
        for old in (False, True):
            for bad in range(9):
                if (names := tie_ends(kind, old, bad)) is None:
                    break
                wrong += [(kind, old, bad, names)] if names else []
            assert bad > 1, kind
    assert not wrong, wrong


def test_a_damaged_step_whose_object_cannot_be_told_stops_its_ties():
    """One operation takes B off A and moves A. The step itself still says whose it is, else what it was tied to does."""
    wrong = [(kind, bad, hit, names) for kind in ("both", "both", "mesh") for hit in ("whose", "whose, step") for bad in range(3)
             if (names := tie_ends(kind, False, bad, hit))]
    assert not wrong, wrong


def test_a_record_that_does_not_say_what_was_tied_before_reads_as_ever():
    real, persistence._was_tied = persistence._was_tied, lambda *_a: []           # as builds before this one wrote it
    try:
        assert [tie_ends(kind, True, 0, "") for kind in ("keep", "other", "mesh")] == [[], [], []]
        assert not R.notes(), R.notes()
    finally:
        persistence._was_tied = real


def test_a_step_is_written_when_its_ties_cannot_be_told():
    two_objects("raises")
    ob, real, emit, said = bpy.data.objects[R.NAME], persistence._tied, persistence.log._emit, []

    def steps():
        persistence.drain_journal_writer()
        return [x for t, x, *_p in headers(persistence.current_journal().path) if t == "STEP"]

    def broken(*_a):
        raise RuntimeError("planted")
    n = len(steps())
    persistence._tied, persistence.log._emit = broken, lambda level, text, *a: said.append(text)
    try:
        H.enter(ob, "SCULPT")
        for seed in (50, 51):
            R.stroke(ob, seed, {})
    finally:
        persistence._tied, persistence.log._emit = real, emit
    new = steps()[n:]
    assert [x.get("tied") for x in new] == [["data unknown"]] * 2, new
    assert len([t for t in said if "ties error: planted" in t]) == 1, said


def test_an_object_removed_inside_a_frame_is_not_found():
    H.fresh()
    R.setup()
    obs = [H.make_mesh(8, name="O%d" % i) for i in range(2)]
    uids = [persistence.idmap.claim(ob) for ob in obs]
    with persistence.idmap.frame():
        for _ in range(persistence.idmap._IDX_AFTER + 1):          # the frame's index is made
            assert [persistence.idmap.find(u) for u in uids] == obs
        bpy.data.objects.remove(obs[0])
        assert [persistence.idmap.find(u) for u in uids] == [None, obs[1]]


def test_a_deletion_of_many_tied_objects_is_recorded_whole():
    """While it is recorded, an object made for a moment has the name of a deleted one and is in the frame's index."""
    H.fresh()
    R.setup()
    obs = [H.make_mesh(60, name="O%d" % i) for i in range(12)]
    for ob in obs:
        ob.data.name = ob.name
    L.track_all()

    def done():
        L.tick_like("change")
        for _ in range(3):
            bpy.context.view_layer.update()
            runtime._tick_once()
            datarec.tick()
    done()
    for ob in obs[1:]:
        ob.parent = obs[0]
    done()
    said, real = [], persistence.log.error_once
    persistence.log.error_once = lambda _key, text, *_a: said.append(text)
    try:
        for i, ob in enumerate(obs):
            ob.select_set(i not in (1, 11))
        bpy.ops.object.delete()
        done()
    finally:
        persistence.log.error_once = real
    persistence.drain_journal_writer()
    steps = [x for t, x, *_p in headers(persistence.current_journal().path) if t == "STEP"]
    last = [x for x in steps if x.get("op") == steps[-1].get("op")]
    print("RESULT", said, len(steps), [(len(x.get("tied", ())), len(x.get("was", ()))) for x in steps[-4:]])
    assert not said, said
    op = "op %d" % steps[-1]["op"]
    assert len(last) > 1 and all(op in x["tied"] for x in last), last          # damage in one stops them all
    assert len(last[0]["was"]) > 9 and not any(x.get("was") for x in last[1:]), last       # said once is enough


def test_the_deletion_of_many_parents_looks_up_each_of_them_a_few_times():
    """And doesn't write all of them into each step."""
    H.fresh()
    R.setup()
    parents = [bpy.data.objects.new("P%d" % i, None) for i in range(40)]
    for i, p in enumerate(parents):
        bpy.context.scene.collection.objects.link(p)
        H.make_mesh(8, name="C%d" % i).parent = p
    L.track_all()
    L.tick_like("change")
    persistence.drain_journal_writer()
    before, looked, find, was = len(headers(persistence.current_journal().path)), [], persistence.idmap.find, persistence._was_tied

    def counted(*a):
        persistence.idmap.find = lambda u: looked.append(u) or find(u)
        try:
            return was(*a)
        finally:
            persistence.idmap.find = find
    persistence._was_tied = counted
    try:
        bpy.ops.object.select_all(action="DESELECT")
        for p in parents:
            p.select_set(True)
        bpy.ops.object.delete()
        recorded("delete")
    finally:
        persistence._was_tied = was
    steps = [x for t, x, *_p in headers(persistence.current_journal().path)[before:] if t == "STEP"]
    names = sum(len(x.get("tied", ())) + len(x.get("was", ())) for x in steps)
    print("RESULT", len(steps), "steps,", len(looked), "look-ups,", names, "names")
    assert len(steps) > 40 and len(looked) <= 3 * len(steps) and names <= 6 * len(steps)


def test_a_step_that_ends_a_pointer_says_what_it_pointed_at():
    """A Boolean's, constraint's or driver's target: else it moves on under an object that never got rid of it."""
    for kind in ("modifier", "collection", "constraint", "driver"):
        two_objects("ends_" + kind)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        L.track_all()
        recorded("start")
        a, b = bpy.data.objects[R.NAME], bpy.data.objects[OTHER]
        if kind == "constraint":
            con = b.constraints.new("COPY_LOCATION")
            con.target = a
        elif kind == "driver":
            b.driver_add("location", 2).driver.variables.new().targets[0].id = a
        else:
            mod, cut = b.modifiers.new("m", "BOOLEAN"), bpy.data.collections.new("Cut")
            bpy.context.scene.collection.children.link(cut)
            cut.objects.link(a)
            mod.operand_type = "OBJECT" if kind == "modifier" else "COLLECTION"
            setattr(mod, "object" if kind == "modifier" else "collection", a if kind == "modifier" else cut)
        recorded("tie")
        name = f"collection {cut.session_uid}" if kind == "collection" else f"object {a.session_uid}"
        assert name in own_tied(runtime.history_of(b).uid), kind
        b.constraints.remove(con) if kind == "constraint" else b.driver_remove("location", 2) if kind == "driver" else b.modifiers.remove(mod)
        recorded("end")
        last = [x for t, x, *_p in headers(persistence.current_journal().path) if t == "STEP"][-1]
        assert name in last.get("was", ()) and name not in last.get("tied", ()), (kind, last)
        del prefs.FORCE["record_scope"]


def test_a_step_says_what_it_links_or_points_at():
    """B is cut by the collection Cut (In is in it): what comes into it, leaves it or is deleted in it changes B's shape,
    so that step stops with B's. The same for a parent, target or operand that B gets."""
    missing = []
    for kind in ("link", "unlink", "nest", "unnest", "link in In", "new", "gone", "parent", "constraint", "modifier"):
        two_objects("links_" + kind.replace(" ", "_"))
        prefs.FORCE["record_scope"] = "EVERYTHING"
        a, b = bpy.data.objects[R.NAME], bpy.data.objects[OTHER]
        cut, inner = bpy.data.collections.new("Cut"), bpy.data.collections.new("In")
        mod, con, op = b.modifiers.new("m", "BOOLEAN"), b.constraints.new("COPY_LOCATION"), b.modifiers.new("n", "BOOLEAN")
        bpy.context.scene.collection.children.link(cut)
        (bpy.context.scene.collection if kind == "nest" else cut).children.link(inner)
        mod.operand_type, mod.collection = "COLLECTION", cut
        if kind in ("unlink", "nest", "unnest", "gone"):
            (cut if kind in ("unlink", "gone") else inner).objects.link(a)
        L.track_all()
        recorded("start")
        ties = own_tied(runtime.history_of(b).uid)
        count = len(headers(persistence.current_journal().path))
        if kind in ("parent", "constraint", "modifier"):
            ties = {runtime.history_of(a).uid}
            setattr(*{"parent": (b, "parent", a), "constraint": (con, "target", a), "modifier": (op, "object", a)}[kind])
        elif kind == "new":
            cut.objects.link(bpy.data.objects.new("New", a.data.copy()))
        elif kind == "gone":
            bpy.data.objects.remove(a)
        elif kind in ("nest", "unnest"):
            getattr(cut.children, "link" if kind == "nest" else "unlink")(inner)
        else:
            getattr((inner if kind == "link in In" else cut).objects, "unlink" if kind == "unlink" else "link")(a)
        recorded(kind)
        steps = [x for t, x, *_p in headers(persistence.current_journal().path)[count:] if t == "STEP"]
        if not steps or not any(ties & {*x.get("tied", ()), *x.get("was", ())} for x in steps):
            missing.append((kind, len(steps)))
        del prefs.FORCE["record_scope"]
    assert not missing, missing


def test_an_object_of_a_collection_is_named_before_its_first_step():
    """Else it moves on under a Boolean whose object lost steps."""
    two_objects("quiet")
    b, cut, new = bpy.data.objects[OTHER], bpy.data.collections.new("Cut"), bpy.data.objects.new("New", None)
    cut.objects.link(new)
    uid = persistence.idmap.claim(new)
    mod = b.modifiers.new("m", "BOOLEAN")
    mod.operand_type, mod.collection = "COLLECTION", cut
    assert uid in own_tied(runtime.history_of(b).uid)


def test_the_steps_of_an_operation_that_changed_the_scene_are_tied():
    """A join or a separate: its step of the scene comes first, the ones of its objects have the same number."""
    two_objects("apart")
    a, find = runtime.history_of(bpy.data.objects[R.NAME]).uid, persistence.idmap.find
    histories = runtime.reg().histories
    histories["scene"] = types.SimpleNamespace(members=["scene"])
    persistence.idmap.find = lambda u: bpy.context.scene if u == "scene" else find(u)
    try:
        assert persistence._tied(a, 7) == []
        assert persistence._tied("scene", 7) == ["op 7"] == persistence._tied(a, 7)
        assert persistence._tied(a, 8) == []
    finally:
        persistence.idmap.find = find
        del histories["scene"]


def test_an_object_is_tied_to_what_its_constraints_modifiers_and_drivers_point_at():
    """Its place or shape comes from them, so it must not go on when they stop. Also through one more object."""
    two_objects("leans")
    ob, last = bpy.data.objects[R.NAME], bpy.data.objects.new("Last", None)
    a, targets = runtime.history_of(ob).uid, [bpy.data.objects.new("Target%d" % i, None) for i in range(3)]
    con, mod = ob.constraints.new("COPY_LOCATION"), ob.modifiers.new("m", "MIRROR")
    var = ob.driver_add("location", 2).driver.variables.new()
    assert not own_tied(a)
    con.target, mod.mirror_object, var.targets[0].id, targets[0].parent = *targets, last
    want = {f"object {o.session_uid}" for o in (*targets, last)}
    assert want <= own_tied(a)
    last.constraints.new("COPY_LOCATION").target = ob          # round in a circle
    assert want <= own_tied(a)


def test_a_nodes_modifier_with_a_value_of_its_own_ties_what_it_points_at():
    """4.2 gives its values as a view, not a list."""
    two_objects("nodes")
    ob, group = bpy.data.objects[R.NAME], bpy.data.node_groups.new("G", "GeometryNodeTree")
    keys = [group.interface.new_socket(n, in_out="INPUT", socket_type="NodeSocket" + n).identifier for n in ("Object", "Float")]
    mod = ob.modifiers.new("m", "NODES")
    mod.node_group = group
    for key, value in zip(keys, (bpy.data.objects[OTHER], 2.5)):
        if hasattr(mod, "properties"):
            getattr(mod.properties.inputs, key).value = value
        else:
            mod[key] = value
    assert f"object {bpy.data.objects[OTHER].session_uid}" in own_tied(runtime.history_of(ob).uid)


def test_a_step_whose_ties_cannot_be_looked_up_is_never_free():
    """Whether it is so for the steps of both objects, or only for those of the one whose record is whole."""
    real = persistence._was_tied
    for broken in ((OTHER,), (R.NAME, OTHER)):
        persistence._was_tied = lambda *a: 1 / 0 if bpy.context.object.name in broken else real(*a)
        try:
            path, shapes = two_objects(f"unknown{len(broken)}")
        finally:
            persistence._was_tied = real
        said = [h.get("tied") == ["data unknown"] for t, h, *_p in headers(persistence.current_journal().path) if t == "STEP"]
        change(path, unreadable(0))
        opened(path, shapes, {R.NAME: 1, OTHER: 1})
        assert said == [n in broken for n in (R.NAME, R.NAME, OTHER, OTHER)], said


def test_the_parent_of_four_objects_cleared_at_once_comes_back_for_all_or_none():
    """One operation, a step for each object. Only the length of a record damaged: its step is whole, nothing is lost."""
    H.fresh()
    R.setup()
    top, family, *kids = [H.make_mesh(60, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("GFBCDE")]
    for ob, parent in ((family, top), *((k, family) for k in kids)):
        ob.parent = parent

    def tick():
        for _ in range(3):
            bpy.context.view_layer.update()
            runtime._tick_once()
            datarec.tick()
    path = os.path.join(F.TMP, "four.blend")
    with mock.patch.dict(prefs.FORCE, record_scope="EVERYTHING"):
        tick()
        bpy.ops.wm.save_as_mainfile(filepath=path)
        T.opened(path)
        tick()
        for n in "BCDE":
            bpy.data.objects[n].parent = None
        tick()
        datarec.commit("clear")
        tick()
        persistence.current_journal().flush()
        with open(persistence.current_journal().path, "rb") as fh:
            whole = fh.read()
        for i, (_t, start, body, end) in enumerate([r for r in records(whole) if r[0] == "STEP"][-4:]):
            for at, want in ((start + HEAD.size - 1, "BCDE"), ((body + end) // 2, "")):
                data = bytearray(whole)
                data[at] ^= 0x40
                persistence._close_journal()
                copy = os.path.join(F.TMP, f"four{i}{want}.blend")
                shutil.copy2(path, copy)          # with its time: another time is another save
                with open(persistence.journal_path(copy), "wb") as fh:
                    fh.write(data)
                T.opened(copy)
                tick()
                free = "".join(n for n in "BCDE" if bpy.data.objects[n].parent is None)
                assert free == want, (i, at - start, free)


def test_damage_behind_the_steps_of_a_record_never_makes_it_an_empty_one():
    """Steps, a crash, an opening that recorded a change made without Hindsight, a crash, and a damaged byte in what that
    opening wrote. In the record beside the file's own (its steps come back), and in the own one while the other has more
    to offer (it is put away with its steps)."""
    path, _shapes = two_objects("behind")
    many = {n: len(runtime.history_of(bpy.data.objects[n]).entries) for n in (R.NAME, OTHER)}
    with open(persistence.current_journal().path, "rb") as fh:
        data = fh.read()
    steps = [data[at:end] for kind, _start, at, end in records(data) if kind == "STEP"]
    save = data[:next(r[3] for r in records(data) if r[0] == "SAVE")]
    own, beside = persistence.journal_path(path, False), persistence.journal_path(path, True)

    def write(record, *parts):
        with open(record, "wb") as fh:
            fh.write(b"".join(parts))

    write(own + ".tmp")
    with journal.Journal(own + ".tmp") as j:
        j.append("META", {"resync": True, "s": "S2", "ties": 1})
        j.append("STEP", {"hist": "0" * 16, "at": 0, "s": "S2"}, b"outside")
        j.append("META", {"saved": {"0" * 16: 1}, "s": "S2"})
        j.append("STEP", {"hist": "1" * 16, "at": 0, "s": "S3"}, b"more")
    with open(own + ".tmp", "rb") as fh:
        opening = fh.read()
    os.remove(own + ".tmp")
    more = [r for r in records(opening)][-1]
    for hit in (0, 4, HEAD.size + 14):              # its first bytes, its type, its header
        for hurt, other, rest in ((beside, own, b""), (own, beside, opening[more[1]:])):
            persistence._close_journal()
            for old in glob.glob(glob.escape(own[:-4]) + "-*.hsj"):
                os.remove(old)
            bad = bytearray(opening[:more[1]])
            bad[hit] ^= 1
            write(hurt, data, bad)
            write(other, save, rest * 9)
            R.interrupt(path)
            persistence.drain_journal_writer()
            there = b"".join(open(p, "rb").read() for p in glob.glob(os.path.join(os.path.dirname(own), "*.hsj")))
            assert all(step in there for step in steps), (hit, hurt == own, "a record with steps is gone")
            if hurt == beside:
                now = {n: len(runtime.history_of(bpy.data.objects[n]).entries) for n in many}
                assert now == many, (hit, now, many)
            else:
                assert R.notes(), (hit, "nothing said")


def test_a_step_before_the_damage_counts_when_an_opening_went_on_behind_it():
    """What an opening recorded by itself is left out, back to the damage and no further: that may have been the opening."""
    step, hurt = ("STEP", {"hist": "a" * 16}, b"made"), ("DAMAGED", {"head": b"", "raw": b""}, b"")
    outside = [("STEP", {"hist": "b" * 16}, b"outside"), ("META", {"saved": {"b" * 16: 1}}, b"")]
    assert persistence._made_since_save([("SAVE", {}, b""), step, hurt, *outside]) == [step, hurt]


def test_a_record_whose_damage_is_before_its_last_save_is_never_an_empty_one():
    save, hurt = ("SAVE", {}, b""), ("DAMAGED", {"head": b"", "raw": b""}, b"")
    assert persistence._made_since_save([save, hurt, save]) == [hurt]


def test_a_save_in_blender_45_keeps_the_damaged_record_of_another_window():
    """Another program held the damaged record as its window saved, so the save went behind the damage (Journal.truncate).
    That window is closed, and this one saves: the damaged record is the only one with that step."""
    R.setup()
    path, _reg, at = _beside(("own", "beside"))
    with journal.Journal(at["beside"]) as j:
        j.append("SAVE", {"save_id": "d" * 16, "s": "S9"})
    with open(at["beside"], "rb") as fh:
        data = bytearray(fh.read())
    data[data.index(bytes([1]) * 50) + 49] ^= 1
    with open(at["beside"], "wb") as fh:
        fh.write(data)
    fd, _sure = journal.hold(at["beside"])                  # as a living Blender does
    try:
        persistence._J["beside"] = path
        assert persistence._open_journal(path).path != at["beside"]
        os.close(fd)
        persistence._end_beside(path)
    finally:
        persistence._J["beside"] = None
        persistence._close_journal()
    there = [open(p, "rb").read() for p in glob.glob(glob.escape(at["beside"][:-4]) + "*.hsj")]
    assert any(bytes([1]) * 49 in b for b in there), "the damaged record is gone"


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(F.TMP, ignore_errors=True)
    H.finish()
