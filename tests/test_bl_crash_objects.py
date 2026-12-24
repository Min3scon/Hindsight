"""#607: a file with a history holds ids only for what was recorded. After a crash every object gets its own steps back all
the same, also one whose first step was made after the save; steps of an object that isn't in the file are kept, and nobody
is told that they came back.

Real processes: the children are the person's Blender and are killed; this one opens the file afterwards."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pickle
import shutil
import time
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, persistence, prefs, runtime
from hindsight.core import journal
from hindsight.core.types import SETTINGS
from tests import test_bl_recovery as R
from tests.test_bl_first_crash import plain, python
from tests.test_bl_two_blenders import kill, say, wait_for

TMP = R.TMP
RENAMED = """import sys, bpy
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1])
bpy.data.objects["A"].name = "Z"
bpy.data.objects["C"].name = "A"
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


def strokes(ob, n=2):
    bpy.context.view_layer.objects.active = ob
    H.enter(ob, "SCULPT")
    for s in range(n):
        R.stroke(ob, 20 + s, {})
    H.enter(ob, "OBJECT")


# ------------------------------------------------------------------ the person's Blender
def child(role, path):
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    prefs.FORCE["record_scope"] = "EVERYTHING"
    a, b, c = (H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC"))
    b.data.materials.append(bpy.data.materials.new("M"))
    lamp = bpy.data.objects.new("L", bpy.data.lights.new("L", "POINT"))
    bpy.context.collection.objects.link(lamp)
    datarec.set_file_tracked(False)
    datarec.set_tracked(b, True)
    strokes(b, 1)
    if role == "scene":                 # another one than D is added to: its steps don't know D
        datarec.set_tracked(bpy.data.scenes.new("Other"), True)
    if role == "removed":
        datarec.set_tracked(bpy.context.scene, True)
    if role == "library":
        bpy.data.libraries.write(path + ".lib.blend", {a})
        with bpy.data.libraries.load(path + ".lib.blend", link=True) as (_there, here):
            here.objects = ["A"]
        bpy.context.collection.objects.link(here.objects[0])
        a = bpy.data.objects["A", None]
    if role == "copy":
        a = b.copy()                    # carries its original's id until it is recorded
        a.data = b.data.copy()
        a.name = "A2"
        bpy.context.collection.objects.link(a)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    assert persistence.TEXT_NAME in bpy.data.texts, "no history in the file: proves nothing"
    if role not in ("copy", "removed"):
        assert a.get(idmap.UID_PROP) is None, "has its id already: proves nothing"
    if role in ("reopened", "global"):
        bpy.ops.wm.open_mainfile(filepath=path)
        a, b, c = (bpy.data.objects[n] for n in "ABC")
    name = {ob: ob.name for ob in (a, b, c)}         # as the file has it
    done = [a]
    if role == "global":
        runtime.set_global(bpy.context, True)
    elif role == "two":
        done = [a, c]
    elif role == "renamed":
        a.name = "Another name"
    elif role == "swapped":
        a.name, c.name, a.name = "for now", "A", "C"
    elif role in ("added", "added too", "scene"):
        d = H.make_mesh(300, name="D")
        name[d] = "D"
        done = [a, d] if role == "added too" else [d]
    elif role == "removed":
        done = []
        d = H.make_mesh(300, name="D")
        bpy.context.view_layer.update()
        assert datarec.commit("Add"), "nothing recorded: proves nothing"
        strokes(d)
        bpy.data.objects.remove(d)
        bpy.context.view_layer.update()
        assert datarec.commit("Delete"), "nothing recorded: proves nothing"
    elif role == "data":
        done = []
        datarec.set_tracked(lamp, True)
        lamp.data.energy = 77
        b.data.materials[0].diffuse_color = (0, 1, 0, 1)
        lamp.location.x = 9
        bpy.context.view_layer.update()
        assert datarec.commit("Change"), "nothing recorded: proves nothing"
    for ob in done:
        strokes(ob)
    if role == "carried":               # another add-on copies A's custom properties to C, its id with them
        c[idmap.UID_PROP] = a[idmap.UID_PROP]
        runtime.history_of(c)           # the panel looks at it
        assert idmap._session[c.session_uid] == a[idmap.UID_PROP], "nobody knows C by A's id: proves nothing"
        strokes(a)
    with open(path + ".shapes", "wb") as fh:
        pickle.dump({name[ob]: H.snapshot(ob) for ob in (a, b, c)}, fh)
    persistence.current_journal().flush()
    say(path + ".ready")
    time.sleep(100)                  # killed long before; never left behind


# ------------------------------------------------------------------ this one, afterwards
def crash(role):
    R.setup()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    path = os.path.join(TMP, f"{role}.blend")
    p = python(os.path.abspath(__file__), "child", role, path)
    wait_for(path + ".ready", p)
    kill(p)
    named = {}              # whichever of two with one id finds the steps first, the record may not name both
    for rec in journal.headers(persistence.journal_path(path)):
        for u, name in (rec[1].get("ids") or {}).items():
            assert named.setdefault(u, name) == name, f"the crash record gives {u} to {named[u]} and {name}"
    return path


def opened(path):
    """Opened as in a window: the steps that came back are shown."""
    late, register, show = [], bpy.app.timers.register, runtime.show_recovered
    with mock.patch.object(bpy.app.timers, "register", lambda f, **k: late.append(f)
                           if f.__qualname__.startswith("show_recovered") else register(f, **k)), \
            mock.patch.object(runtime, "keep_recovered", show):
        bpy.ops.wm.open_mainfile(filepath=path)
        for f in list(late):
            f()


def steps(name):
    h = runtime.history_of(bpy.data.objects[name])
    return (h.cursor, len(h.entries)) if h is not None else (0, 0)


def shapes(path, but=()):
    with open(path + ".shapes", "rb") as fh:
        for name, shape in pickle.load(fh).items():
            if name not in but:
                H.assert_same(H.snapshot(bpy.data.objects[name]), shape, name)


def total():
    return sum(len(h.entries) for h in runtime.reg().all())


def told(n, gone=0):
    text = " | ".join(R.notes())
    assert (f"{n} unsaved step" in text and "brought back" in text) if n else "brought back" not in text, text
    assert (f"{gone} unsaved steps were kept, but can't be shown" in text) == bool(gone), text


def every_object(role, want, n):
    path = crash(role)
    opened(path)
    got = {name: steps(name) for name in want}
    assert got == want, got
    shapes(path)
    told(n)


def test_first_sculpted_after_the_save():
    every_object("one", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_the_file_was_opened_first():
    every_object("reopened", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_global_history():
    every_object("global", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_two_new_objects():
    every_object("two", {"A": (2, 2), "B": (1, 1), "C": (2, 2)}, 4)


def test_renamed_after_the_save():
    every_object("renamed", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_two_objects_swapped_their_names():
    every_object("swapped", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_a_copy_that_carried_its_originals_id():
    every_object("copy", {"A2": (2, 2), "B": (1, 1)}, 2)


def test_another_object_carries_the_id_of_the_one_that_was_sculpted():
    every_object("carried", {"A": (4, 4), "B": (1, 1), "C": (0, 0)}, 4)


def test_a_lamp_and_a_material_first_changed_after_the_save():
    path = crash("data")
    opened(path)
    lamp = bpy.data.objects["L"]
    got = lamp.data.energy, lamp.location.x, tuple(bpy.data.materials["M"].diffuse_color)
    assert got == (77, 9, (0, 1, 0, 1)), got


def test_an_object_added_after_the_save():
    for role, n in (("added", 0), ("added too", 2)):
        path = crash(role)
        opened(path)
        assert total() == 3 + n
        assert "D" not in bpy.data.objects
        shapes(path)
        told(n, 2)
        bpy.ops.wm.save_mainfile()          # nothing recorded is dropped
        bpy.ops.wm.open_mainfile(filepath=path)
        assert total() == 3 + n, "the save dropped steps"


def test_saved_again_without_hindsight_under_other_names():
    path = crash("one")
    plain(RENAMED, path)
    opened(path)
    assert steps("A") == steps("Z") == (0, 0), "steps of another object"
    assert total() == 3
    told(0, 2)


def test_an_object_added_while_another_scene_is_recorded():
    path = crash("scene")
    opened(path)
    assert "D" not in bpy.data.objects
    shapes(path)
    text = " | ".join(R.notes())
    assert "2 unsaved steps were kept, but can't be shown" in text, text
    n = total()
    bpy.ops.wm.save_mainfile()
    bpy.ops.wm.open_mainfile(filepath=path)
    assert total() == n >= 3, "the save dropped steps"


def test_an_object_the_recorded_scene_took_away():
    path = crash("removed")
    opened(path)
    text = " | ".join(R.notes())
    assert "4 unsaved steps were brought back" in text and "can't be shown" not in text, text
    assert "D" not in bpy.data.objects


def test_an_object_of_a_library_has_the_same_name():
    path = crash("library")
    opened(path)
    mine = bpy.data.objects["A", None]
    linked = [o for o in bpy.data.objects if o.library is not None]
    assert [o.name for o in linked] == ["A"], "no object of a library: proves nothing"
    assert linked[0].get(idmap.UID_PROP) is None, "it got the id of the file's own"
    h = runtime.history_of(mine)
    assert h is not None and (h.cursor, len(h.entries)) == (2, 2)
    shapes(path)
    told(2)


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
