"""A copy carries its original's id until it gets one of its own. A crash record of a file saved without any step says
which datablock has which id (#592): after a crash every object has exactly its own steps and shapes, whatever was
copied, renamed, pasted, appended or deleted meanwhile.

Real processes: the child is the person's Blender and is killed; this one opens the file afterwards."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pickle
import shutil
import time

import bpy
import tests.harness as H
from hindsight.bl import datarec, idmap, persistence, prefs, runtime
from hindsight.core.types import SETTINGS
from tests import test_bl_first_crash as F
from tests import test_bl_recovery as R
from tests.test_bl_two_blenders import kill, say, wait_for

A, COPY = R.NAME, "Copy"
# the file, made without the add-on. "twice": A and a copy of it, both with the id A was recorded under in another file
FILE = """import sys, bpy
path = sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)
def grid(name):
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=38, y_subdivisions=38)
    bpy.context.object.name = name
    return bpy.context.object
grid("Other")
ob = grid(%r)
ob["_hindsight_uid"] = "0123456789abcdef"
bpy.data.libraries.write(path + ".lib.blend", {ob})
if "twice" in path:
    bpy.ops.object.duplicate()
    bpy.context.object.name = %r
else:
    del ob["_hindsight_uid"]
if "scenes" in path:
    with bpy.data.libraries.load(path + ".lib.blend", link=True) as (_there, here):
        here.objects = [ob.name]
    bpy.data.scenes.new("Second").collection.objects.link(here.objects[0])
bpy.ops.wm.save_as_mainfile(filepath=path)
""" % (A, COPY)


# ------------------------------------------------------------------ the person's Blender
def pick(ob):
    if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in bpy.context.selected_objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)


def copy_of(ob, linked=False):
    pick(ob)
    bpy.ops.object.duplicate(linked=linked)
    looked_at(bpy.context.object)
    return bpy.context.object


def looked_at(ob):
    """The panel asks for the active object's history."""
    bpy.context.view_layer.update()
    runtime.history_of(ob)


def child(role, path):
    H.fresh()
    SETTINGS.crash_recovery = "INTERRUPTED"
    if role in ("saved, visited", "one id on two"):     # with everything recorded Blender 4.2 makes a step of the visit
        prefs.FORCE["record_scope"] = "SCULPT"
    a = R.interrupt(path)
    seeds, after = iter(range(100, 200)), {}
    in_file = {o.session_uid: o.name for o in bpy.data.objects if o.library is None}
    shapes = {o.name: H.snapshot(o) for o in bpy.data.objects if o.library is None}

    def strokes(ob, n):
        pick(ob)
        H.enter(ob, "SCULPT")
        for _ in range(n):
            R.stroke(ob, next(seeds), after)
        H.enter(ob, "OBJECT")

    def visit_and_save(copies):
        """An id without a step, copies made of it, and a save without steps, in this session."""
        nonlocal in_file, shapes
        H.enter(a, "SCULPT")
        H.enter(a, "OBJECT")
        made = [copy_of(a) for _ in range(copies)]
        bpy.ops.wm.save_as_mainfile(filepath=path)
        in_file = {o.session_uid: o.name for o in bpy.data.objects}
        shapes = {o.name: H.snapshot(o) for o in bpy.data.objects}
        return made

    twice, tell = [], persistence._tell_ids

    def told(j):
        at = persistence._J["bare"] or persistence._J["named"]
        names = {s for called in at["names"].values() for s in called}
        ids = [u for s, u in idmap._session.items() if s in names]
        twice.append(len(ids) - len(set(ids)))
        tell(j)
    persistence._tell_ids = told

    if role == "stroke, copy":
        strokes(a, 2)
        strokes(copy_of(a), 1)
    elif role == "copy first":
        b = copy_of(a)
        strokes(b, 1)
        strokes(a, 2)
    elif role == "names swapped":
        strokes(a, 1)
        b = copy_of(a)
        a.name = "Before"
        b.name = A
        strokes(b, 1)
        strokes(a, 1)
    elif role == "linked copy":
        strokes(a, 2)
        strokes(copy_of(a, linked=True), 1)
    elif role == "linked copy first":
        strokes(copy_of(a, linked=True), 1)
        strokes(a, 2)
    elif role.startswith("one for another"):
        H.enter(a, "SCULPT")
        H.enter(a, "OBJECT")
        b = a.copy()                 # one action of another add-on: as many objects as before
        b.data = a.data.copy()
        b.name = COPY
        bpy.context.collection.objects.link(b)
        bpy.data.objects.remove(bpy.data.objects["Other"])
        looked_at(b)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        in_file = {o.session_uid: o.name for o in bpy.data.objects}
        shapes = {o.name: H.snapshot(o) for o in bpy.data.objects}
        strokes(b if role.endswith("copy") else a, 2)
    elif role == "pasted":
        strokes(a, 2)
        pick(a)
        bpy.ops.view3d.copybuffer()
        bpy.ops.view3d.pastebuffer()
        b = next(o for o in bpy.data.objects if o.session_uid not in in_file)
        looked_at(b)
        strokes(b, 1)
    elif role == "appended":
        strokes(a, 1)
        for _ in range(2):
            with bpy.data.libraries.load(path + ".lib.blend") as (_there, here):
                here.objects = [A]
            bpy.context.collection.objects.link(here.objects[0])
            looked_at(here.objects[0])
            strokes(here.objects[0], 1)
        strokes(a, 1)
    elif role == "original deleted":
        strokes(a, 2)
        b = copy_of(a)
        bpy.data.objects.remove(a)
        b.name = A
        strokes(b, 1)
    elif role == "scenes":
        looked_at(next(o for o in bpy.data.objects if o.library))
        strokes(a, 2)
    elif role == "twice, original":
        looked_at(bpy.data.objects[COPY])
        strokes(a, 2)
    elif role == "twice, copy":
        looked_at(a)
        strokes(bpy.data.objects[COPY], 2)
    elif role == "twice, both":
        looked_at(bpy.data.objects[COPY])
        strokes(a, 2)
        strokes(bpy.data.objects[COPY], 1)
    elif role == "twice, original deleted":
        looked_at(a)
        looked_at(bpy.data.objects[COPY])
        bpy.data.objects.remove(a)
        strokes(bpy.data.objects[COPY], 2)
    elif role == "saved, original":
        visit_and_save(1)
        strokes(a, 2)
    elif role == "saved, visited":
        visit_and_save(0)
        assert persistence._J["bare"], "a step was recorded: proves nothing about a file without any"
        strokes(a, 2)
    elif role == "saved, copy":
        b, = visit_and_save(1)
        strokes(b, 2)
    elif role == "saved, all":
        b, c = visit_and_save(2)
        strokes(a, 1)
        strokes(c, 2)
        strokes(b, 3)
    elif role == "one id on two":
        # an add-on gives two objects the same custom properties: Blender's update handler meets the id before
        # anything claims it, and the ids are written then
        two = (a, bpy.data.objects["Other"])
        prefs.FORCE["record_scope"] = None
        new = H.make_mesh(10, name="New")
        datarec._track_new(idmap.uid_of(new, create=True))
        strokes(new, 1)
        assert not [o for o in two if o.session_uid in idmap._session], "noted already: proves nothing"
        for o in two:
            o[idmap.UID_PROP] = "0123456789abcdef"
            o.update_tag()
        bpy.context.view_layer.update()
        assert all(idmap._session.get(o.session_uid) == "0123456789abcdef" for o in two), "the handler didn't see it"
        strokes(new, 1)
        idmap.claim(two[1])          # it keeps the id: the steps are its own
        strokes(two[1], 2)
        idmap.claim(a)               # gets one of its own, too late for the record
    else:
        raise ValueError(role)
    own = {}
    for o in bpy.data.objects:
        if o.library is None and o.session_uid in in_file:
            h = runtime.history_of(o)
            own[in_file[o.session_uid]] = [e.seq for e in h.entries] if h is not None else []
    with open(path + ".shapes", "wb") as fh:
        pickle.dump((shapes, own, after, twice), fh)
    persistence.drain_journal_writer()
    persistence.current_journal().flush()
    say(path + ".ready")
    time.sleep(100)                  # killed long before; never left behind


# ------------------------------------------------------------------ this one, afterwards
def crash(role, file="plain"):
    R.setup()
    path = os.path.join(R.TMP, f"own-{file}-{role.replace(', ', '-').replace(' ', '-')}.blend")
    F.plain(FILE, path)
    p = F.python(os.path.abspath(__file__), "child", role, path)
    wait_for(path + ".ready", p)
    kill(p)
    R.interrupt(path)
    with open(path + ".shapes", "rb") as fh:
        shapes, own, after, twice = pickle.load(fh)
    objects = {o.name: o for o in bpy.data.objects if o.library is None}
    assert sorted(objects) == sorted(shapes), sorted(objects)
    got = {name: R.seqs(o) if runtime.history_of(o) is not None else [] for name, o in objects.items()}
    want = {name: own.get(name, []) for name in objects}       # one deleted in the session: see below
    if role.endswith("original deleted"):
        want[A] = got[A]
        assert not any(q in got[A] for name in own for q in own[name]), f"{A} has the steps of another: {got}"
    assert got == want, f"{role}: {got}, not {want}; ids of two when written: {twice}"
    assert twice and (not any(twice) or role == "one id on two"), f"{role}: two datablocks with one id when the ids were written: {twice}"
    assert sum(map(len, own.values())) or role == "original deleted", "no step on an object of the file: proves nothing"
    for name, o in objects.items():
        H.assert_same(H.snapshot(o), shapes[name], f"{role}: {name} as opened")
        if got[name] and role != "linked copy first":     # its steps stand on one of a copy that isn't in the file
            R.check(o, after, shapes[name])
            H.enter(o, "OBJECT")


def test_copied_after_the_strokes():
    crash("stroke, copy")


def test_copied_before_the_first_stroke():
    crash("copy first")


def test_the_copy_takes_the_name():
    crash("names swapped")


def test_a_linked_copy():
    for role in ("linked copy", "linked copy first"):
        crash(role)


def test_copy_and_paste():
    crash("pasted")


def test_appended_with_an_id():
    crash("appended")


def test_the_original_deleted():
    crash("original deleted")


def test_two_scenes_and_a_library_object_of_the_same_name():
    crash("scenes", "scenes")


def test_two_with_one_id_in_the_file():
    for role in ("twice, original", "twice, copy", "twice, both", "twice, original deleted"):
        crash(role, "twice")


def test_two_with_one_id_first_seen_by_the_update_handler():
    crash("one id on two")


def test_copies_in_a_file_saved_without_steps():
    for role in ("saved, visited", "saved, original", "saved, copy", "saved, all"):
        crash(role)


def test_one_copied_and_another_deleted_in_one_action():
    for role in ("one for another, original", "one for another, copy"):
        crash(role)


if __name__ == "__main__":
    if "child" in sys.argv:
        child(*sys.argv[sys.argv.index("child") + 1:])
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(R.TMP, ignore_errors=True)
    H.finish()
