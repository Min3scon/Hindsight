"""#592: a crash in a file that was saved without any step. Such a file holds nothing of Hindsight's (D29), no ids and
no save id, and its steps come back all the same, onto that very file only.
Blender's own autosave can only be made in a window: tests_ui/scenarios/s_first_crash.py.

Real processes: the children are the person's Blender and are killed; this one opens the file afterwards."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import glob
import pickle
import shutil
import subprocess
import time
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import cleanup, datarec, idmap, persistence, prefs, runtime
from hindsight.core import journal, persist
from hindsight.core.types import SETTINGS
from tests import test_bl_recovery as R
from tests.test_bl_two_blenders import kill, say, wait_for

TMP = R.TMP
PLAIN = """import sys, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
for name in "Other", %r:
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=38, y_subdivisions=38)
    bpy.context.object.name = name
if "linked" in sys.argv[-1]:
    lib = sys.argv[-1] + ".lib.blend"
    bpy.context.object["_hindsight_uid"] = "0123456789abcdef"      # recorded in its own file
    bpy.data.libraries.write(lib, {bpy.context.object})
    del bpy.context.object["_hindsight_uid"]
    with bpy.data.libraries.load(lib, link=True) as (_there, here):
        here.objects = [name]
    bpy.context.collection.objects.link(here.objects[0])
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
""" % R.NAME
AGAIN = """import sys, bpy
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1])
bpy.data.objects[%r].location.x = 5
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1] + ".again", copy=True)
""" % R.NAME

TWIN = PLAIN + """
import shutil
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1], compress=False)      # compressed, the size would tell them apart
shutil.copy2(sys.argv[-1], sys.argv[-1] + ".twin")
bpy.context.object.data.vertices[700].co.z += 1
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1], compress=False)
"""


# ------------------------------------------------------------------ the person's Blender
def child(role, path, n):
    """Opens path or, if it isn't there, saves a new file as it; then n strokes, and waits to be killed."""
    ready = path + ".ready"
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    if os.path.exists(path):
        ob = R.interrupt(path)
    else:
        ob = H.make_mesh(1500, name=R.NAME)
        runtime.set_global(bpy.context, True)       # a record of the file while it has no name
        runtime.set_global(bpy.context, False)
        R.save(ob, path)
    first = {}
    if role == "global":
        runtime.set_global(bpy.context, True)
    elif role == "one":
        datarec.set_tracked(ob, True)
    elif role == "renamed":
        ob.name = "Another name"
    elif role == "swapped":
        other = bpy.data.objects["Other"]
        ob.name = "for now"
        other.name = R.NAME
        ob.name = "Other"
    elif role == "replaced":
        bpy.data.objects.remove(ob)
        ob = H.make_mesh(1500, name=R.NAME)
    elif role == "more":
        ob = bpy.data.objects["Other"]
    elif role == "both":
        H.enter(ob, "SCULPT")
        R.stroke(ob, 1, {})
        H.enter(ob, "OBJECT")
        ob = bpy.data.objects["Other"]
    elif role == "saved":
        H.enter(ob, "SCULPT")
        R.stroke(ob, 1, first)
        R.save(ob, path)
    elif role == "names fail":
        append, left = journal.Journal.append, [1]

        def broken(self, rtype, header, payload=b""):
            if left and header.get("ids"):      # handed out, and then not written down
                raise OSError("planted %d" % left.pop())
            return append(self, rtype, header, payload)
        journal.Journal.append = broken
    elif role == "linked":
        runtime.history_of(next(o for o in bpy.data.objects if o.library))      # the panel asks for the active object's
    elif role in ("later", "seen"):
        prefs.FORCE["record_scope"] = "SCULPT"
        path = path + ".later.blend"
        bpy.ops.wm.open_mainfile(filepath=path)
        ob = bpy.data.objects[R.NAME]
        H.enter(ob, "SCULPT")
        R.stroke(ob, 1, {})
        H.enter(ob, "OBJECT")
        ob = bpy.data.objects["Other"]
        assert ob.get(idmap.UID_PROP) is None, "has its id already: proves nothing"
        if role == "seen":
            u = ob[idmap.UID_PROP] = idmap.new_uid()
            assert ob.session_uid not in idmap._session, "noted already: proves nothing"
            assert idmap.uid_seen(ob) == u          # as the update handler calls it
    elif role == "reopened":
        first["file"] = H.snapshot(ob)
        H.enter(ob, "SCULPT")
        R.stroke(ob, 1, first)
        persistence._close_journal()
    elif role == "saved as":
        H.enter(ob, "SCULPT")
        R.stroke(ob, 1, {})
        nothing_left()
        path += ".as.blend"
        R.save(ob, path)
    elif role == "copy":
        bpy.ops.wm.save_as_mainfile(filepath=path + ".copy.blend", copy=True)
    H.enter(ob, "SCULPT")
    after = {"file": H.snapshot(ob), **first}
    for s in range(int(n)):
        R.stroke(ob, 20 + s, after)
    if int(n):
        with open(path + ".shapes", "wb") as fh:
            pickle.dump(after, fh)
        persistence.current_journal().flush()
    say(ready)
    time.sleep(100)                  # killed long before; never left behind


def nothing_left():
    """The next save is one without steps."""
    runtime.reg().histories.clear()
    runtime.reg().by_object.clear()


def python(script, *args):
    exe = bpy.app.binary_path        # empty in the bpy module
    return subprocess.Popen([exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python", script, "--", *args]
                            if exe else [sys.executable, script, *args])


def session(path, n, role="plain"):
    """A Blender that has made n strokes in path and still runs."""
    if os.path.exists(path + ".ready"):
        os.remove(path + ".ready")
    p = python(os.path.abspath(__file__), "child", role, path, str(n))
    wait_for(path + ".ready", p)
    return p


def crash(path, n, role="plain"):
    kill(session(path, n, role))


# ------------------------------------------------------------------ this one, afterwards
def new(tag, without_hindsight=False):
    R.setup()
    path = os.path.join(TMP, f"{tag}.blend")
    if without_hindsight:
        plain(PLAIN, path)
        assert os.path.exists(path)
    return path


def plain(code, path):
    """A Blender without Hindsight."""
    script = os.path.join(TMP, "plain.py")
    with open(script, "w") as fh:
        fh.write(code)
    assert python(script, path).wait(90) == 0


def set_aside(path):
    ob = R.interrupt(path)
    assert count(ob) == 0, "steps of another file"
    assert len(kept(path)) == 1, "the record isn't set aside"
    assert persistence.OTHER_SAVE_TEXT in R.notes(), R.notes()


def count(ob):
    h = runtime.history_of(ob)
    return len(h.entries) if h is not None else 0


def back(path, n):
    """The file, opened again, has the n steps, each with the shape it had."""
    before = open(path, "rb").read()
    ob = R.interrupt(path)
    assert count(ob) == n, f"{count(ob)} of {n} steps came back"
    with open(path + ".shapes", "rb") as fh:
        after = pickle.load(fh)
    R.check(ob, after, after["file"])
    assert open(path, "rb").read() == before, "opening the file wrote into it"
    return ob


def kept(path):
    return glob.glob(glob.escape(persistence.journal_path(path, False)[:-4]) + "-kept*.hsj")


def test_a_file_from_before_hindsight():
    for n in (1, 3, 50):
        path = new(f"old{n}", without_hindsight=True)
        crash(path, n)
        back(path, n)


def test_a_new_file_saved_once():
    path = new("new")
    crash(path, 3)
    back(path, 3)


def test_one_object_recorded_global_history_and_another_name():
    for role in ("one", "global", "renamed"):
        path = new(role, without_hindsight=True)
        crash(path, 3, role)
        back(path, 3)


def test_a_second_crash_before_anything_was_done():
    path = new("twice")
    crash(path, 3)
    crash(path, 0)
    back(path, 3)


def test_another_file_at_the_same_path_gets_none():
    path, other = new("mine"), new("other", without_hindsight=True)
    crash(path, 3)
    shutil.copy2(path, path + ".mine")
    shutil.copy2(other, path)
    set_aside(path)
    shutil.copy2(path + ".mine", path)          # the file they belong to is back
    back(path, 3)


def test_the_file_saved_again_without_hindsight_gets_none():
    for same_time in (False, True):
        path = new(f"again{same_time}", without_hindsight=True)
        with open(path, "ab") as fh:
            fh.write(bytes(1 << 20))            # Blender stops reading before it; the next save may be bigger
        crash(path, 3)
        shutil.copy2(path, path + ".mine")
        plain(AGAIN, path)
        with open(path + ".again", "rb") as fh:
            data = fh.read()
        t = os.stat(path)
        assert len(data) <= t.st_size, "can't be made the same size"
        with open(path, "wb") as fh:
            fh.write(data.ljust(t.st_size, b"\0"))
        if same_time:
            os.utime(path, ns=(t.st_mtime_ns, t.st_mtime_ns))
        set_aside(path)
        shutil.copy2(path + ".mine", path)
        back(path, 3)


def test_a_disk_that_keeps_the_time_in_steps_of_two_seconds():
    path = new("fat")
    crash(path, 3)
    t = os.stat(path).st_mtime_ns // 2_000_000_000 * 2_000_000_000
    os.utime(path, ns=(t, t))
    back(path, 3)


def test_steps_stay_with_the_object_of_the_file():
    for role in ("swapped", "linked"):
        path = new(role, without_hindsight=True)
        crash(path, 3, role)
        back(path, 3)
        assert count(bpy.data.objects["Other"]) == 0
        given = {ob.get(idmap.UID_PROP) for ob in bpy.data.objects if ob.library}
        assert given <= {"0123456789abcdef"}, "a linked object got the id of the file's own"
    path = new("replaced", without_hindsight=True)
    crash(path, 3, "replaced")          # by a new object of the same name, which isn't in the file
    assert count(R.interrupt(path)) == 0, "steps of another object"
    assert sum(len(h.entries) for h in runtime.reg().all()) == 3, "steps dropped"


def test_a_second_crash_after_steps_on_another_object():
    path = new("more", without_hindsight=True)
    crash(path, 3)
    crash(path, 2, "more")
    assert count(R.interrupt(path)) == 3
    assert count(bpy.data.objects["Other"]) == 2


def test_a_copy_in_another_folder_gets_none_and_the_file_keeps_them():
    path = new("copied")
    crash(path, 3)
    os.makedirs(os.path.join(TMP, "elsewhere"), exist_ok=True)
    copy = shutil.copy2(path, os.path.join(TMP, "elsewhere", "copied.blend"))
    assert count(R.interrupt(copy)) == 0
    back(path, 3)


def test_two_blenders():
    path = new("both", without_hindsight=True)
    theirs = session(path, 3)
    try:
        assert count(R.interrupt(path)) == 0, "steps of a living Blender"
    finally:
        kill(theirs)
    back(path, 3)


def test_a_save_without_steps_starts_the_record_again():
    for sculpting in (False, True):             # saved in Sculpt Mode the object keeps its id
        path = new(f"again_{sculpting}")
        ob = H.make_mesh(1500, name=R.NAME)
        R.save(ob, path)
        R.stroke(ob, 1, {})
        nothing_left()
        if sculpting:
            bpy.ops.wm.save_as_mainfile(filepath=path)
            file_state = H.snapshot(ob)
        else:
            file_state = R.save(ob, path)
        after = {}
        R.stroke(ob, 2, after)
        ob = R.interrupt(path)
        assert count(ob) == 1, (sculpting, count(ob))
        R.check(ob, after, file_state)


def test_an_object_that_gets_its_id_later():
    path = new("later", without_hindsight=True)
    shutil.copy2(path, path + ".later.blend")
    crash(path, 2, "later")
    assert count(R.interrupt(path + ".later.blend")) == 1
    assert count(bpy.data.objects["Other"]) == 2


def test_a_record_closed_and_opened_again_in_one_session():
    path = new("reopened", without_hindsight=True)
    crash(path, 3, "reopened")
    back(path, 4)


def test_saved_under_another_name_without_steps():
    path = new("as", without_hindsight=True)
    crash(path, 3, "saved as")
    back(path + ".as.blend", 3)


def test_an_older_copy_whose_data_was_removed():
    """Blender 4.5 reads an older history in what Blender 5 saved, and writes beside the file's own record until the
    next save (#451). After a save without steps the next opening looks for the file's own."""
    path = new("older_copy")
    ob = H.make_mesh(1500, name=R.NAME)
    R.save(ob, path)
    R.stroke(ob, 1, {})
    R.save(ob, path)
    shutil.copy(path, path + ".older")
    R.stroke(ob, 4, {})
    R.save(ob, path)                        # Blender 5's, which the file's own record goes with
    shutil.copy(path + ".older", path)      # what Blender 4.5 reads in it
    with mock.patch.object(persistence, "_may_be_older_copy", return_value=True):
        ob = R.interrupt(path)
    assert count(ob) == 1 and persistence._J["beside"]
    cleanup.remove()
    file, after = R.save(ob, path), {}
    assert bpy.data.texts.get(persistence.TEXT_NAME) is None, "a save with a history: not this test's case"
    for seed in 2, 3:
        R.stroke(ob, seed, after)
    ob = R.interrupt(path)
    assert count(ob) == 2, f"{count(ob)} of 2 steps came back"
    R.check(ob, after, file)


def test_the_sample_reads_all_of_a_small_file_and_all_over_a_big_one():
    path = os.path.join(TMP, "sample")
    for mb in (3, 40):
        size = mb << 20
        with open(path, "wb") as fh:
            fh.truncate(size)
        seen = {persistence._sample(path)}
        for n in range(64):
            with open(path, "r+b") as fh:
                fh.seek(n * (size // 64))
                fh.write(b"x")
            seen.add(persistence._sample(path))
        assert len(seen) == 65, (mb, len(seen))


def test_ids_are_no_steps_and_are_written_in_turn():
    ids = ("META", {"ids": {"u": ["objects", "x"]}, "s": "a"}, b"")
    assert persistence._since_save([("SAVE", {}, b""), ids]) == []
    order = mock.Mock()
    with mock.patch.dict(persistence._J, bare={"names": {"objects": {1: "x"}}}, told=False), \
            mock.patch.object(idmap, "given", return_value={1: "u"}), \
            mock.patch.object(persistence, "drain_journal_writer", order.drain):
        persistence._tell_ids(order)
    assert [c[0] for c in order.mock_calls] == ["drain", "append"], order.mock_calls


NAMES = {          # damaged in the crash record, where {id: [collection, name]} was
    "a list": lambda ids: [[u, *n] for u, n in ids.items()],
    "an empty list": lambda ids: [],
    "a text": lambda ids: "names",
    "one too few": lambda ids: {u: n[:1] for u, n in ids.items()},
    "one too many": lambda ids: {u: [*n, "x"] for u, n in ids.items()},
    "a text for the two": lambda ids: dict.fromkeys(ids, "ab"),
    "a number for the name": lambda ids: {u: [n[0], 5] for u, n in ids.items()},
    "a list for the collection": lambda ids: {u: [[n[0]], n[1]] for u, n in ids.items()},
    "no such collection": lambda ids: {u: ["filepath", n[1]] for u, n in ids.items()},
    "a name twice": lambda ids: {**ids, **{u[::-1]: n for u, n in ids.items()}},
}


def test_damaged_names_never_cost_the_steps():
    """They come back, or their record is set aside and the person is told; never in the history without their object."""
    bad = []
    for role, saved in (("plain", 0), ("saved", 1)):
        path = new("damaged " + role, without_hindsight=True)
        crash(path, 3, role)
        rec = persistence.journal_path(path, False)
        good = journal.headers(rec, payloads=True)
        for what, damage in NAMES.items():
            H.fresh()
            persistence._close_journal()
            for p in glob.glob(glob.escape(rec[:-4]) + "*.hsj"):
                os.remove(p)
            with journal.Journal(rec, discard=True) as j:
                for t, h, p in good:
                    j.append(t, {**h, "ids": damage(h["ids"])} if h.get("ids") else h, p)
            n = count(R.interrupt(path)) - saved
            aside = [persist.unsaved_steps(runtime.reg(), journal.headers(p, payloads=True)) for p in kept(path)]
            told = persistence.NOT_READ_TEXT in R.notes()
            print("NAMES", role, "|", what, "|", n, "back,", len(aside), "set aside", aside, "told" if told else R.notes(), flush=True)
            if not (n == 3 and not aside or n == 0 and len(aside) == 1 and told):
                bad.append((role, what, n, len(aside), told))
    assert not bad, bad


def test_names_that_cannot_be_written_never_stop_the_steps():
    path = new("names fail", without_hindsight=True)
    crash(path, 3, "names fail")
    back(path, 3)


def test_two_objects_worked_on_in_one_session():
    path = new("two", without_hindsight=True)
    crash(path, 2, "both")
    assert count(R.interrupt(path)) == 1
    assert count(bpy.data.objects["Other"]) == 2


def test_an_id_the_update_handler_sees_first_is_handed_out():
    R.setup()
    ob = H.make_mesh(10, name=R.NAME)
    idmap.given(True)
    u = ob[idmap.UID_PROP] = idmap.new_uid()
    assert ob.session_uid not in idmap._session, "noted already: proves nothing"
    assert idmap.uid_seen(ob) == u
    assert idmap.given(False) == {ob.session_uid: u}
    assert idmap.uid_seen(ob) == u and idmap.given(False) == {}, "handed out twice"


def test_an_id_given_after_the_record_began_is_handed_out():
    R.setup()
    ob = H.make_mesh(10, name=R.NAME)
    idmap.given(True)
    u = idmap.uid_of(ob, create=True)
    assert idmap.given(False) == {ob.session_uid: u}, "the record would not name it: its steps have nothing to go onto"


def test_an_id_the_update_handler_sees_first():
    """#500 with #592: the record has to name this object too, or its steps have nothing to go onto"""
    path = new("seen", without_hindsight=True)
    shutil.copy2(path, path + ".later.blend")
    crash(path, 2, "seen")
    assert count(R.interrupt(path + ".later.blend")) == 1
    assert count(bpy.data.objects["Other"]) == 2


def test_a_save_with_steps_and_strokes_after_it():
    path = new("saved", without_hindsight=True)
    crash(path, 3, "saved")
    back(path, 4)


def test_a_copy_saved_before_the_strokes():
    path = new("copy", without_hindsight=True)
    crash(path, 3, "copy")
    assert count(R.interrupt(path + ".copy.blend")) == 0
    back(path, 3)


def test_two_saves_that_differ_in_one_vertex():
    path = new("twin")
    plain(TWIN, path)
    crash(path, 3)
    t = os.stat(path)
    assert os.path.getsize(path + ".twin") == t.st_size, "not the same size"
    shutil.copy2(path, path + ".mine")
    shutil.copy(path + ".twin", path)
    os.utime(path, ns=(t.st_mtime_ns, t.st_mtime_ns))
    set_aside(path)
    shutil.copy2(path + ".mine", path)
    back(path, 3)


def test_size_time_and_content_each_tell_a_file_apart():
    reg, s = persistence.Registry(), 1_000_000_000
    reg.file = [1000, 5 * s, "ab"]
    for file, same in (([1000, 5 * s, "ab"], True), ([1000, 3 * s, "ab"], True), ([1000, 7 * s, "ab"], True),
                       ([1001, 5 * s, "ab"], False), ([1000, 5 * s, "ac"], False), ([1000, 5 * s], False),
                       ([1000, 3 * s - 1, "ab"], False), ([1000, 7 * s + 1, "ab"], False), (None, False)):
        assert persist.journal_belongs(reg, [("SAVE", {"file": file}, b"")]) is same, file


if __name__ == "__main__":
    if "child" in sys.argv:
        child(*sys.argv[sys.argv.index("child") + 1:])
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
