"""#607: a file with a history holds ids only for what was recorded. After a crash every object gets its own steps back all
the same, also one whose first step was made after the save; steps of an object that isn't in the file are kept, and nobody
is told that they came back.

Real processes: the children are the person's Blender and are killed; this one opens the file afterwards."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import glob
import pickle
import re
import shutil
import time
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, persistence, prefs, runtime
from hindsight.core import journal, persist
from hindsight.core.types import SETTINGS
from tests import test_bl_first_crash as F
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


def record(label):
    bpy.context.view_layer.update()
    assert datarec.commit(label), "nothing recorded: proves nothing"


# ------------------------------------------------------------------ the person's Blender
def bare(role, path):
    """A file saved without Hindsight, with everything recorded by default: D is added, moved and sculpted."""
    new = "Other" if role == "recreated" else "D"
    if role == "appended":
        bpy.data.libraries.write(path + ".lib.blend", {H.make_mesh(300, name=new)})
    if role == "sculpting only":
        prefs.FORCE["record_scope"] = "SCULPT"
    bpy.ops.wm.open_mainfile(filepath=path)
    assert datarec.file_tracked() == (role != "sculpting only"), "not what is recorded by default: proves nothing"
    if role == "off first":
        datarec.set_file_tracked(False)
    if role == "one on":
        datarec.set_file_tracked(False)
        bpy.ops.wm.save_mainfile()
        ob = bpy.data.objects[F.R.NAME]
        datarec.set_tracked(ob, True)
        strokes(ob)
        return leave(path, {F.R.NAME: H.snapshot(ob)})
    if role == "recreated":
        bpy.data.objects.remove(bpy.data.objects[new])
        record("Delete")
    if role == "appended":
        with bpy.data.libraries.load(path + ".lib.blend") as (_there, here):
            here.objects = [new]
        d = here.objects[0]
        bpy.context.collection.objects.link(d)
    else:
        d = H.make_mesh(300, name=new)
    if role not in ("sculpting only", "off first"):
        record("Add")
        d.location.x = 7
        record("Move")
    strokes(d)
    if role == "off later":
        datarec.set_file_tracked(False)
    done = {new: H.snapshot(d)}
    if role == "deleted":
        bpy.data.objects.remove(d)
        record("Delete")
        done = {}
    leave(path, done)


def many(role, path):
    """#623: one of each kind is added and moved, the meshes are sculpted, one of them in a collection of its own. "many
    full": the file has a history of several objects before."""
    bpy.ops.wm.open_mainfile(filepath=path)
    assert datarec.file_tracked(), "not what is recorded by default: proves nothing"
    if role == "many full":
        old = [H.make_mesh(300, name=n) for n in ("P", "Q")]
        record("Add")
        for ob in old:
            strokes(ob, 1)
        bpy.ops.wm.save_mainfile()
        strokes(old[0], 1)
        bpy.data.objects.remove(old[1])
        record("Delete")
    coll = bpy.data.collections.new("Own")
    bpy.context.scene.collection.children.link(coll)
    record("Add")
    data = {"D": None, "E": None, "Light": bpy.data.lights.new("Light", "POINT"),
            "Camera": bpy.data.cameras.new("Camera"), "Empty": None, "Still": None}
    for name in NEW + ("Still",):
        if name in "DE":
            ob = H.make_mesh(300, name=name)
        else:
            ob = bpy.data.objects.new(name, data[name])
            bpy.context.collection.objects.link(ob)
        if name == "E":
            coll.objects.link(ob)
            bpy.context.collection.objects.unlink(ob)
        record("Add")
        if name == "Still":         # no step of its own
            continue
        ob.location.x = 7
        record("Move")
        if name in "DE":
            strokes(ob)
        if name == "Light":
            ob.hide_set(True)           # tells nobody
            assert datarec.commit("Hide", [idmap.uid_of(ob)]), "nothing recorded: proves nothing"
    leave(path, {n: H.snapshot(bpy.data.objects[n]) for n in "DE"})


def kept(role, path):
    """#628: three objects with 2 saved and 2 unsaved steps each, C on A as its parent."""
    obs = [H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC")]
    obs[2].parent = obs[0]
    runtime.set_global(bpy.context, "global" in role)
    for ob in obs:
        strokes(ob)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    with open(path + ".saved", "wb") as fh:
        pickle.dump({ob.name: H.snapshot(ob) for ob in obs}, fh)
    for ob in obs:
        strokes(ob)
    leave(path, {ob.name: H.snapshot(ob) for ob in obs})


NEW = ("D", "E", "Light", "Camera", "Empty")


def child(role, path):
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    prefs.FORCE["record_scope"] = "EVERYTHING"
    if role.startswith("bare "):
        return bare(role[5:], path)
    if role.startswith("many"):
        return many(role, path)
    if role.startswith("kept"):
        return kept(role, path)
    if role == "part":                  # saved while a copy's mesh has its original's id, which it loses after the strokes
        prefs.FORCE["record_scope"] = "SCULPT"
        a = H.make_mesh(300, name="A")
        strokes(a)
        for f in a.data.polygons:
            f.select = f.center.x < 0
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE")
        bpy.ops.mesh.separate(type="SELECTED")
        bpy.ops.object.mode_set(mode="OBJECT")
        runtime._tick_once()
        b = next(ob for ob in bpy.data.objects if ob != a)
        b.name = "B"
        runtime.set_global(bpy.context, True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        strokes(b)
        prefs.FORCE["record_scope"] = "EVERYTHING"
        datarec.set_tracked(b, True)        # reads which mesh it uses: the copy gets an id of its own
        datarec.set_tracked(b, False)
        return leave(path, {ob.name: H.snapshot(ob) for ob in (a, b)})
    if role == "again":                 # opened after a crash; the steps are shown, and C is sculpted
        opened(path)
        a, b, c = (bpy.data.objects[n] for n in "ABC")
        strokes(c)
        return leave(path, {ob.name: H.snapshot(ob) for ob in (a, b, c)})
    a, b, c = (H.make_mesh(300, name=n, location=(3 * i, 0, 0)) for i, n in enumerate("ABC"))
    c.data.name = "Ccc"
    b.data.materials.append(bpy.data.materials.new("M"))
    lamp = bpy.data.objects.new("L", bpy.data.lights.new("L", "POINT"))
    bpy.context.collection.objects.link(lamp)
    datarec.set_file_tracked(False)
    datarec.set_tracked(b, True)
    strokes(b, 1)
    if role in ("scene", "scene too"):  # another one than D is added to: its steps don't know D
        datarec.set_tracked(bpy.data.scenes.new("Other"), True)
    if role == "removed":
        datarec.set_tracked(bpy.context.scene, True)
    if role == "forward":               # saved with the slider before the step that added D
        datarec.set_tracked(bpy.context.scene, True)
        runtime.set_global(bpy.context, True)
        H.make_mesh(300, name="D")
        record("Add")
        n = len(runtime._groups(runtime._visible_uids()))
        runtime.goto(bpy.context, n - 1)
        assert "D" not in bpy.data.objects, "D is in the file: proves nothing"
    if role == "library":
        bpy.data.libraries.write(path + ".lib.blend", {a})
        with bpy.data.libraries.load(path + ".lib.blend", link=True) as (_there, here):
            here.objects = ["A"]
        bpy.context.collection.objects.link(here.objects[0])
        a = bpy.data.objects["A", None]
    if role == "appended":
        bpy.data.libraries.write(path + ".lib.blend", {b})
    if role == "copy":
        a = b.copy()                    # carries its original's id until it is recorded
        a.data = b.data.copy()
        a.name = "A2"
        bpy.context.collection.objects.link(a)
    how = {"compress": False} if "badname" in path else {}         # that test looks for a name in the bytes
    bpy.ops.wm.save_as_mainfile(filepath=path, **how)
    assert persistence.TEXT_NAME in bpy.data.texts, "no history in the file: proves nothing"
    if role not in ("copy", "removed", "forward"):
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
    elif role == "forward":
        runtime.goto(bpy.context, n)
        done = [bpy.data.objects["D"]]
        name[done[0]] = "D"
    elif role in ("added", "added too", "scene", "scene too"):
        d = H.make_mesh(300, name="D")
        name[d] = "D"
        done = [a, d] if role.endswith("too") else [d]
    elif role == "appended":            # comes with B's id
        done = [b]
        with bpy.data.libraries.load(path + ".lib.blend") as (_there, here):
            here.objects = ["B"]
        d = here.objects[0]
        bpy.context.collection.objects.link(d)
        assert d[idmap.UID_PROP] == b[idmap.UID_PROP], "it has an id of its own: proves nothing"
        runtime.history_of(d)
        strokes(d)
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
    leave(path, {name[ob]: H.snapshot(ob) for ob in (a, b, c)})


def leave(path, shapes):
    with open(path + ".shapes", "wb") as fh:
        pickle.dump(shapes, fh)
    persistence.current_journal().flush()
    say(path + ".ready")
    time.sleep(100)                  # killed long before; never left behind


# ------------------------------------------------------------------ this one, afterwards
def crash(role, path=None):
    R.setup()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    path = path or os.path.join(TMP, f"{role}.blend")
    if os.path.exists(path + ".ready"):
        os.remove(path + ".ready")
    p = python(os.path.abspath(__file__), "child", role, path)
    wait_for(path + ".ready", p)
    kill(p)
    named = {}              # whichever of two with one id finds the steps first, the record may not name both
    for rec in journal.headers(persistence.journal_path(path)):
        for u, name in (rec[1].get("ids") or {}).items():
            assert named.setdefault(u, name) == name, f"the crash record gives {u} to {named[u]} and {name}"
    return path


def opened(path, first=lambda: None):
    """Opened as in a window: the steps that came back are shown (first: called just before)."""
    late, register, show = [], bpy.app.timers.register, runtime.show_recovered
    with mock.patch.object(bpy.app.timers, "register", lambda f, **k: late.append(f)
                           if f.__qualname__.startswith("show_recovered") else register(f, **k)), \
            mock.patch.object(runtime, "keep_recovered", show):
        bpy.ops.wm.open_mainfile(filepath=path)
        first()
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
    assert re.findall(r"(\d+) unsaved steps? (?:was|were) brought back", text) == ([str(n)] if n else []), text
    assert (f"{gone} unsaved steps were kept, but can't be shown" in text) == bool(gone), text
    assert text.count("can't be shown") == bool(gone), text          # said once, and not of the steps that are shown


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


def test_one_object_switched_on_after_everything_was_switched_off():
    """Everything off, saved, one object on, a crash: the others stay off, as the person chose."""
    path = F.new("bare one on", without_hindsight=True)
    crash("bare one on", path)
    opened(path)
    told(2)
    assert steps(F.R.NAME) == (2, 2), steps(F.R.NAME)
    shapes(path)
    on = [ob.name for ob in bpy.data.objects if datarec.is_tracked(ob)]
    assert on == [F.R.NAME] and not datarec.is_tracked(bpy.context.scene), f"recorded after the crash: {on}"


def test_global_history():
    every_object("global", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_two_new_objects():
    every_object("two", {"A": (2, 2), "B": (1, 1), "C": (2, 2)}, 4)


def test_renamed_after_the_save():
    every_object("renamed", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_two_objects_swapped_their_names():
    every_object("swapped", {"A": (2, 2), "B": (1, 1), "C": (0, 0)}, 2)


def test_the_strokes_on_a_copys_mesh_are_reached_after_a_crash():
    path = crash("part")
    opened(path)
    ob, h = bpy.data.objects["B"], runtime.history_of(bpy.data.objects["B"])
    assert (h.cursor, h.reach(), len(h.entries)) == (2, (0, 2), 2), f"at {h.cursor}, to reach {h.reach()} of {len(h.entries)}: {R.notes()}"
    shapes(path)
    bpy.context.view_layer.objects.active = ob
    runtime.set_global(bpy.context, False)
    for p in (0, 2):
        runtime.goto(bpy.context, p)
        assert runtime.history_of(ob).cursor == p, f"the slider stays at {runtime.history_of(ob).cursor}, not {p}"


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


def test_an_object_added_to_a_file_from_before_hindsight():
    """The scene's own steps bring it, so its steps are shown; and the file is recorded as before the crash (#621)."""
    bad = []
    for role, n, gone, on in (("added", 4, 0, True), ("recreated", 5, 0, True), ("appended", 4, 0, True),
                              ("deleted", 5, 0, True), ("off later", 4, 0, False),
                              ("off first", 0, 2, False), ("sculpting only", 0, 2, False)):
        path = F.new("bare " + role, without_hindsight=True)
        crash("bare " + role, path)
        if role == "sculpting only":
            prefs.FORCE["record_scope"] = "SCULPT"
        opened(path)
        new = "Other" if role == "recreated" else "D"
        try:
            told(n, gone)
            assert (new in bpy.data.objects) == (n > 0 and role != "deleted"), "the object"
            if new in bpy.data.objects and not gone:
                assert steps(new) == (n - (role == "recreated"),) * 2 or steps(new) == (3, 3), steps(new)
                assert bpy.data.objects[new].location.x == 7
            shapes(path, (new,) if gone else ())
            m = total()
            assert m == n + gone, f"{m} steps in the history"
            bpy.context.view_layer.update()
            assert not datarec.commit("Change"), "a step nobody made"
            assert datarec.file_tracked() == on, "what is recorded"
            bpy.data.objects[F.R.NAME].location.x = 3
            bpy.context.view_layer.update()
            assert bool(datarec.commit("Move")) == on, "another object, moved after the crash"
            assert total() == m + on
            print("BARE", role, "ok", flush=True)
        except AssertionError as e:
            print("BARE", role, "RED", str(e)[:200], flush=True)
            bad.append(role)
    assert not bad, bad


def test_the_slider_keeps_the_steps_that_came_back():
    """#623: the slider of an object the steps brought back, dragged to its start and to its end again: no step goes and
    none is made. The next change of an object without a step of its own is recorded."""
    bad = []

    def look(where):
        bpy.context.view_layer.update()
        made = datarec.commit("Change")         # as the timer does
        if made or {h.uid: [e.seq for e in h.entries] for h in runtime.reg().all()} != there:
            raise AssertionError(f"{where}: {len(made)} step(s) nobody made, {total()} of {n}")
    for role in ("many", "many full"):
        path = F.new(role, without_hindsight=True)
        crash(role, path)
        for name in NEW + ("",):            # last: it adds a step to the record
            opened(path)
            there = {h.uid: [e.seq for e in h.entries] for h in runtime.reg().all()}
            n = total()
            try:
                look("opened")
                told(19 if role == "many full" else 17)         # P sculpted and Q deleted after the save, too
                shapes(path)
                if not name:
                    bpy.data.objects["Still"].location.x = 5
                    bpy.context.view_layer.update()
                    assert datarec.commit("Move"), "the first change after the crash isn't recorded"
                    continue
                ob = bpy.data.objects[name]
                assert ob.location.x == 7, "its steps aren't shown"
                bpy.context.view_layer.objects.active = ob
                end = len(runtime.history_of(ob).entries)
                assert end == {"D": 3, "E": 3, "Light": 2}.get(name, 1), end
                for pos in range(end, -1, -1):
                    runtime.goto(bpy.context, pos, final=not pos, compared=pos != end)
                    look(f"slider at {pos}")
                assert ob.location.x == 0, "not at its start: proves nothing"
                runtime.goto(bpy.context, end)
                look("slider at the end")
                assert ob.location.x == 7
                shapes(path)
            except AssertionError as e:
                print("KEPT", role, name, "RED", str(e)[:200], flush=True)
                bad.append((role, name))
            else:
                print("KEPT", role, name, "ok", flush=True)
    assert not bad, bad


def test_saved_again_without_hindsight_under_other_names():
    path = crash("one")
    plain(RENAMED, path)
    opened(path)
    assert steps("A") == steps("Z") == (0, 0), "steps of another object"
    assert total() == 3
    told(0, 2)


def test_an_object_added_while_another_scene_is_recorded():
    for role, n in (("scene", 0), ("scene too", 2)):
        path = crash(role)
        opened(path)
        assert "D" not in bpy.data.objects
        shapes(path)
        told(n, 2)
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


def test_an_appended_object_with_the_id_of_another():
    path = crash("appended")
    opened(path)
    assert steps("B") == (3, 3) and total() == 5, (steps("B"), total())
    shapes(path)
    told(2, 2)


def test_a_second_crash_with_steps_on_another_object():
    path = crash("one")
    crash("again", path)
    opened(path)
    got = {n: steps(n) for n in "ABC"}
    assert got == {"A": (2, 2), "B": (1, 1), "C": (2, 2)}, got
    shapes(path)


def again(path, write):
    """The file opened with another crash record in the place of its own, as `write` makes it."""
    H.fresh()
    persistence._close_journal()
    rec = persistence.journal_path(path, False)
    for p in glob.glob(glob.escape(rec[:-4]) + "*.hsj"):
        os.remove(p)
    write(rec)
    opened(path)
    aside = [persist.unsaved_steps(runtime.reg(), journal.headers(p, payloads=True)) for p in F.kept(path)]
    text = " | ".join(R.notes())
    assert steps("B") == (1, 1) and steps("C") == (0, 0), f"steps of another object: B {steps('B')}, C {steps('C')}"
    shapes(path, () if steps("A") == (2, 2) else "A")
    return total() - 1, aside, text


def names(damage):
    return lambda recs: [(t, {**h, "ids": damage(h["ids"])} if h.get("ids") else h, p) for t, h, p in recs]


def more(ids):
    """One more record of names after the first."""
    def add(recs):
        i, h, u = next((i, h, u) for i, (_t, h, _p) in enumerate(recs)
                       for u, name in (h.get("ids") or {}).items() if name == ["objects", "A"])
        return [*recs[:i + 1], ("META", {**h, "ids": ids(u)}, b""), *recs[i + 1:]]
    return add


RECORDS = {**{what: names(damage) for what, damage in F.NAMES.items()},
           "no names": lambda recs: [r for r in recs if not r[1].get("ids")],
           "empty names": names(lambda ids: {}),
           "names of no file": lambda recs: [(t, {k: v for k, v in h.items() if k != "file" or not h.get("ids")}, p)
                                             for t, h, p in recs],
           "a name twice, in two records": more(lambda u: {u[::-1]: ["objects", "A"]}),
           "an id twice, in two records": more(lambda u: {u: ["objects", "C"]})}


def test_damaged_names_in_a_file_with_a_history():
    """Every step is in the history or in a record set aside, on its own object or on none, and the person is told."""
    path = crash("one", os.path.join(TMP, "damaged.blend"))     # its own file: this Blender holds the record of "one"
    good = journal.headers(persistence.journal_path(path, False), payloads=True)
    bad = []
    for what, damage in RECORDS.items():
        def write(rec, damage=damage):
            with journal.Journal(rec, discard=True) as j:
                for r in damage(good):
                    j.append(*r)
        try:
            n, aside, text = again(path, write)
            ok = (n == 2 and not aside and ("brought back" in text if steps("A") == (2, 2) else "can't be shown" in text)
                  or n == 0 and aside == [2] and persistence.NOT_READ_TEXT in text)
            print("RECORD", what, "|", n, "in the history, A", steps("A"), "| set aside", aside, "|", text[:90], flush=True)
        except AssertionError as e:
            ok = False
            print("RECORD", what, "|", e, flush=True)
        if not ok:
            bad.append(what)
    assert not bad, bad


def test_a_half_written_record():
    """The computer went off while the record was written: what is whole comes back, on its own object."""
    path = crash("one", os.path.join(TMP, "half.blend"))
    with open(persistence.journal_path(path, False), "rb") as fh:
        raw = fh.read()
    got = []
    for size in (len(raw), len(raw) - 1, *(len(raw) * k // 12 for k in range(11, 0, -1))):
        def write(rec, size=size):
            with open(rec, "wb") as fh:
                fh.write(raw[:size])
        n, aside, text = again(path, write)
        got.append(n)
        assert not aside and (n == 0 or "brought back" in text or "can't be shown" in text), (size, n, aside, text)
        assert steps("A")[1] in (n, 0), (size, n, steps("A"))
    print("HALF", len(raw), got, flush=True)
    assert got[0] == 2 and got == sorted(got, reverse=True) and got[1] >= 1, got


def test_a_name_that_is_not_utf8():
    """It costs nothing but itself: the history loads, the crash's steps come back, and a save goes on."""
    path = crash("one", os.path.join(TMP, "badname.blend"))
    with open(path, "rb") as fh:
        raw = fh.read()
    assert raw.count(b"MECcc") == 1, f"the name is {raw.count(b'MECcc')} times in the file ({raw[:7]}): proves nothing"
    st = os.stat(path)
    rec = persistence.journal_path(path, False)
    # the record knows the file by a sample of its bytes, so the name is damaged and the record told of it
    with open(path, "wb") as fh:
        fh.write(raw.replace(b"MECcc", b"MEC\xffc"))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    now = [st.st_size, os.stat(path).st_mtime_ns, persistence._sample(path)]
    recs = [(t, {**h, "file": now} if h.get("ids") else h, p) for t, h, p in journal.headers(rec, payloads=True)]
    with journal.Journal(rec, discard=True) as j:
        for r in recs:
            j.append(*r)
    opened(path)
    try:
        bpy.data.meshes.keys()
    except Exception:
        pass
    else:
        raise AssertionError("every name can be read: proves nothing")
    assert (steps("A"), steps("B")) == ((2, 2), (1, 1)), (steps("A"), steps("B"), R.notes())
    strokes(bpy.data.objects["B"], 1)
    bpy.ops.wm.save_mainfile()
    assert persistence._J["named"], "the save knows no names"
    for n in "AB":              # or their steps after this save have nobody to go to after the next crash
        me = bpy.data.objects[n].data
        assert persistence._J["named"]["names"]["meshes"].get(me.session_uid) == me.name, f"the bad name cost {me.name} its own"
    assert persistence.current_journal().size() < 1000, "the record didn't start again at the save"
    opened(path)
    assert (steps("A"), steps("B")) == ((2, 2), (2, 2)), (steps("A"), steps("B"))


def test_an_error_in_the_names_costs_no_history_and_no_save():
    """Each part of #607 that runs at opening or saving fails: the history is there, the steps too, and a save goes on."""
    path = crash("one", os.path.join(TMP, "error.blend"))
    with open(persistence.journal_path(path, False), "rb") as fh:
        raw = fh.read()
    with open(path, "rb") as fh:
        blend, st = fh.read(), os.stat(path)

    def write(rec):
        with open(rec, "wb") as fh:
            fh.write(raw)
    bad = []
    for owner, name in ((persistence, "_bare_file"), (persistence, "_sample"), (idmap, "given"), (runtime, "say_nowhere")):
        with open(path, "wb") as fh:
            fh.write(blend)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        try:
            with mock.patch.object(owner, name, side_effect=RuntimeError("planted")):
                n, aside, text = again(path, write)
                assert n == 2 and not aside, (n, aside, text)
                strokes(bpy.data.objects["B"], 1)
                bpy.ops.wm.save_mainfile()
            opened(path)
            assert steps("B") == (2, 2) and total() == 4, (steps("B"), total())
        except AssertionError as e:
            bad.append((name, str(e)))
    assert not bad, bad


def test_a_step_does_not_go_through_every_id():
    """10,000 objects: given() looks only at what is new since the last step."""
    H.fresh()
    a, b = H.make_mesh(20, name="A"), H.make_mesh(20, name="B")

    class Closed(dict):
        def _no(self, *_a):
            raise AssertionError("a step went through every id")
        __iter__ = keys = values = items = _no
    idmap.claim(a)
    copy = a.copy()
    idmap.note(copy, copy[idmap.UID_PROP])          # carries A's id: waits until it has its own
    assert a.session_uid in idmap.given(True)
    with mock.patch.object(idmap, "_session", Closed(idmap._session)):
        assert idmap.given(False) == {} and not idmap._fresh, idmap._fresh
        u = idmap.claim(b)
        assert idmap.given(False) == {b.session_uid: u}
        u = idmap.claim(copy)
        assert u != a[idmap.UID_PROP] and idmap.given(False) == {copy.session_uid: u}
        assert idmap.given(False) == {} and not idmap._fresh and not idmap._waits


def test_who_waits_for_an_id_gets_it_when_it_is_its_own():
    """Two carry one id: the crash record names neither, until one of them owns it. Without its name there the steps of
    that one can't be shown after a crash."""
    H.fresh()
    a, c = H.make_mesh(300, name="A"), H.make_mesh(300, name="C")
    u = "00000000deadbeef"
    for ob in (a, c):
        ob[idmap.UID_PROP] = u
        idmap.note(ob, u)
    assert not {a.session_uid, c.session_uid} & set(idmap.given(False)), "named before anybody owns it"
    assert idmap.claim(a) == u
    assert idmap.given(False).get(a.session_uid) == u, "it owns the id, and the record never names it"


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


def test_an_object_whose_adding_was_undone_at_the_save():
    path = crash("forward")
    opened(path)
    assert "D" in bpy.data.objects and steps("D") == (2, 2), "the strokes on D aren't on screen"
    shapes(path)
    told(2)


def failing(names):
    """A step ahead of the saved ones is written, then fails, on these objects."""
    real = runtime._write_state

    def write(ob, *a, **k):
        real(ob, *a, **k)
        if ob.name in names and runtime.history_of(ob).cursor > 2:
            raise RuntimeError("planted")
    return mock.patch.object(runtime, "_write_state", write)


def test_an_object_that_cannot_be_shown_costs_only_itself():
    """#628: the error at the first, a later one, or all; the others are whole, and every step of theirs is in reach."""
    for role in ("kept", "kept global"):
        for bad in ("A", "B", "C", "ABC"):
            path, why = crash(role), (role, bad)
            with failing(bad):
                opened(path)
            assert runtime.use_global() == ("global" in role), why
            with open(path + ".saved", "rb") as fh:
                saved = pickle.load(fh)
            shapes(path, bad)
            for n in "ABC":
                h = runtime.history_of(bpy.data.objects[n])
                assert (h.cursor, len(h.entries), h.reach()) == ((2, 4, (0, 2)) if n in bad else (4, 4, (0, 4))), (why, n, h, h.reach())
                if n in bad:
                    H.assert_same(H.snapshot(bpy.data.objects[n]), saved[n], f"{why} {n}: as the file has it")
            text = " | ".join(R.notes())
            good = 2 * (3 - len(bad))
            assert (f"{good} unsaved steps were brought back" in text) == bool(good), (why, text)
            assert f"{2 * len(bad)} unsaved steps of '{bad[0]}'" in text, (why, text)
            with failing(bad):          # the slider goes through all of them
                if "global" in role:
                    top = len(runtime._groups(runtime._visible_uids()))
                    assert top == 6 + good, (why, top)
                    runtime.goto(bpy.context, 0)
                    assert [runtime.history_of(bpy.data.objects[n]).cursor for n in "ABC"] == [0, 0, 0], why
                    runtime.goto(bpy.context, top)
                else:
                    for n in "ABC":
                        bpy.context.view_layer.objects.active = bpy.data.objects[n]
                        runtime.goto(bpy.context, 0)
                        runtime.goto(bpy.context, 4)
            shapes(path, bad)
            for n in bad:
                H.assert_same(H.snapshot(bpy.data.objects[n]), saved[n], f"{why} {n}: after the slider")


def test_a_change_on_an_object_that_cannot_be_shown_cuts_nothing():
    """#628: from an older saved step too, after a second crash and after a save."""
    for back in (False, True):
        for saved in (False, True):
            path, why = crash("kept"), (back, saved)
            with failing("A"):
                opened(path)
            a = bpy.data.objects["A"]
            live = [e.seq for e in runtime.history_of(a).entries]
            bpy.context.view_layer.objects.active = a
            if back:
                runtime.goto(bpy.context, 1)
            if saved:
                bpy.ops.wm.save_mainfile()
                bpy.ops.wm.open_mainfile(filepath=path)
                a = bpy.data.objects["A"]
            strokes(a, 1)
            shape, now = H.snapshot(a), [e.seq for e in runtime.history_of(a).entries]
            assert now[:4] == live and len(now) > 4, (why, live, now)
            persistence.current_journal().flush()
            with mock.patch.object(persistence, "_left", lambda: None):
                opened(path)
            a = bpy.data.objects["A"]
            assert [e.seq for e in runtime.history_of(a).entries][:len(now)] == now, (why, "after a second crash")
            H.assert_same(H.snapshot(a), shape, f"{why}: after a second crash")


def numbers(uid):
    h = runtime.reg().history_for(uid)
    return [e.seq for e in h.entries] if h is not None else []


def test_work_on_the_others_cuts_nothing_of_the_one_that_cannot_be_shown():
    """#628, global history: a new object, a step on B, the slider back over it, another one (which replaces it), and A
    deleted. A's 4 steps stay in memory, in the file and after a second crash, and once the error is gone they are shown."""
    for saved in (False, True):
        for deleted in (False, True):
            path, why = crash("kept global"), (saved, deleted)
            with failing("A"):
                opened(path)
                a, b = (bpy.data.objects[n] for n in "AB")
                ua, ub = idmap.uid_of(a), idmap.uid_of(b)
                live = numbers(ua)
                assert len(live) == 4, why
                d = H.make_mesh(300, name="D")
                record("Add")
                strokes(d)
                assert numbers(ua) == live, (why, "a new object")
                strokes(b, 1)
                was = numbers(ub)
                runtime.goto(bpy.context, len(runtime._groups(runtime._visible_uids())) - 1)
                assert len(was) == 5 and steps("B") == (4, 5), (why, steps("B"))
                strokes(b, 1)
                assert len(numbers(ub)) == 5 and numbers(ub)[:4] == was[:4] and numbers(ub) != was, (why, was, numbers(ub))
                assert numbers(ua) == live, (why, "a step on B")
                if deleted:
                    bpy.data.objects.remove(a)
                    record("Delete")
                    assert numbers(ua) == live, (why, "deleted")
                if saved:
                    bpy.ops.wm.save_mainfile()
                    bpy.ops.wm.open_mainfile(filepath=path)
                    assert numbers(ua) == live, (why, "in the saved file")
                persistence.current_journal().flush()
            with mock.patch.object(persistence, "_left", lambda: None):
                opened(path)
            assert numbers(ua) == live, (why, "after a second crash")
            top = len(runtime._groups(runtime._visible_uids()))
            if deleted:
                assert "A" not in bpy.data.objects, why
                runtime.goto(bpy.context, top - 1)
                top = len(runtime._groups(runtime._visible_uids())) - 1
            runtime.goto(bpy.context, top)
            assert steps("A") == (4, 4), (why, steps("A"))
            shapes(path, "B")


def test_once_the_error_is_gone_every_step_is_in_reach_again():
    """#628: the object was changed while its steps couldn't be shown; the slider failing on them cuts nothing."""
    for reopened in (False, True):
        path = crash("kept")
        with failing("A"):
            opened(path)
            if reopened:
                bpy.ops.wm.save_mainfile()
                bpy.ops.wm.open_mainfile(filepath=path)
                bpy.context.view_layer.objects.active = bpy.data.objects["A"]
                assert steps("A") == (2, 4), steps("A")
                try:
                    runtime.goto(bpy.context, 4)
                except RuntimeError:
                    pass
                assert steps("A") == (2, 4), steps("A")
            a = bpy.data.objects["A"]
            live = numbers(idmap.uid_of(a))
            strokes(a, 1)
            shape = H.snapshot(a)
            assert numbers(idmap.uid_of(a))[:4] == live, (reopened, numbers(idmap.uid_of(a)), live)
            bpy.ops.wm.save_mainfile()
        bpy.ops.wm.open_mainfile(filepath=path)
        a = bpy.data.objects["A"]
        bpy.context.view_layer.objects.active = a
        h = runtime.history_of(a)
        assert h.reach() == (0, len(h.entries)) and h.cursor == len(h.entries) > 4, (reopened, h, h.reach())
        H.assert_same(H.snapshot(a), shape, f"{reopened}: as it was left")
        runtime.goto(bpy.context, 4)
        shapes(path, "BC")
        with open(path + ".saved", "rb") as fh:
            saved = pickle.load(fh)
        runtime.goto(bpy.context, 2)
        H.assert_same(H.snapshot(a), saved["A"], f"{reopened}: as saved before the crash")
        runtime.goto(bpy.context, len(h.entries))
        H.assert_same(H.snapshot(a), shape, f"{reopened}: at the end again")


def test_what_else_can_fail():
    """#628: the way back too; the steps can't be played in memory either (a wall)."""
    for case in ("way back", "memory"):
        path = crash("kept global")
        real, tripped = runtime._write_state, []

        def write(ob, *a, **k):
            if case == "way back" and ob.name == "A" and (tripped or runtime.history_of(ob).cursor > 2):
                tripped.append(1)
                raise RuntimeError("planted")
            return real(ob, *a, **k)
        with mock.patch.object(runtime, "_write_state", write), failing("" if case == "way back" else "A"):
            opened(path)
        assert bool(tripped) == (case == "way back"), case
        with open(path + ".saved", "rb") as fh:
            saved = pickle.load(fh)
        a = bpy.data.objects["A"]
        ua = idmap.uid_of(a)
        live = numbers(ua)
        assert len(live) >= 4 and "2 unsaved steps of 'A'" in " | ".join(R.notes()), (case, live, R.notes())
        shapes(path, "A")
        H.assert_same(H.snapshot(a), saved["A"], case + ": what is on screen stays")
        cross = type(runtime.history_of(a)).cross

        def crossing(h, order, *args):
            if case == "memory" and h.members[0] == ua and any(i >= 2 for i in order):
                raise ValueError("planted")
            return cross(h, order, *args)
        with mock.patch.object(type(runtime.history_of(a)), "cross", crossing):
            strokes(a, 1)
        assert numbers(ua)[:4] == live and len(numbers(ua)) > 4, (case, live, numbers(ua))
        assert (runtime.history_of(a).reach()[0] > 0) == (case == "memory"), (case, "a wall only when nothing else works")
        shape, now = H.snapshot(a), numbers(ua)
        persistence.current_journal().flush()
        with mock.patch.object(persistence, "_left", lambda: None):
            opened(path)
        assert numbers(ua)[:len(now)] == now, (case, "after a second crash")
        H.assert_same(H.snapshot(bpy.data.objects["A"]), shape, case + ": after a second crash")
        shapes(path, "A")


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
