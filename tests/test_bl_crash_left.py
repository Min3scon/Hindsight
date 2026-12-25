"""#637: sessions in one crash record that crashed (C), were closed without saving (L), were a script that ended (S), or
saved (V), in every order of two and three. A branch (slider back below the save, a stroke) comes back after a crash, also
when a script ended since, and never after the person closed without saving; no saved step goes for one that wasn't kept.
One process: a crash is the record as it was before this Blender closed it. `all` as argument: every kind of work too."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import itertools
import shutil
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from tests import test_bl_first_crash as F
from tests import test_bl_recovery as R
from tests.test_bl_crash_branch import NAMES, Window

SHOWN = []


def begin(path, script):
    persistence.bpy = bpy if script else Window()
    SHOWN.clear()
    bpy.ops.wm.open_mainfile(filepath=path)
    for h in runtime.reg().all():
        if any(e.seq in SHOWN for e in h.entries[h.cursor:]):       # what show_recovered's timer does
            h.waits = False
            runtime._goto_history(h, len(h.entries), True)


def now():
    """The steps of each object; those of a branch that waits, not the file's own."""
    hs = {n: runtime.history_of(bpy.data.objects[n]) for n in NAMES}
    return {n: [e.seq for e in (getattr(h, "branch", None) or (0, h.entries))[1]] for n, h in hs.items()}


def work(what, known):
    for name in what:
        ob = bpy.data.objects[name]
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.context.view_layer.objects.active = ob
        H.enter(ob, "SCULPT")
        if name == "A" and not runtime.history_of(ob).waits:
            runtime.goto(bpy.context, 1)
        R.stroke(ob, 10 + len(known) * 7, known)


def end(path, how):
    if how == "V":
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.wm.save_mainfile()
    seen, record = now(), persistence.current_journal()
    record.flush()
    kept = None
    if how == "C":
        with open(record.path, "rb") as fh:
            kept = fh.read()
    bpy.ops.wm.read_homefile(use_empty=True)
    if kept is not None:
        with open(record.path, "wb") as fh:
            fh.write(kept)
    return seen


def play(first, order, works, known):
    """What is wrong at the first opening in a window that isn't right, else None."""
    path = f"{first[:-6]}_{''.join(order)}_{'_'.join(works)}.blend"      # each its own crash record
    shutil.copyfile(first, path)
    known = dict(known)
    saved = {"A": [1, 2, 3], "B": [4]}
    want, own = dict(saved), dict(saved)            # own: the file's steps and those after them
    for how, what in zip((*order, ""), (*works, "")):
        begin(path, how == "S")
        if how != "S":
            if now() != want:
                return f"{now()}, not {want}, before {how or 'the end'}"
            for name in NAMES:
                ob = bpy.data.objects[name]
                h = runtime.history_of(ob)
                H.assert_same(H.snapshot(ob), known[h.entries[h.cursor - 1].seq], f"{order} {works}: {name} at {h.cursor}")
                if want[name][:len(saved[name])] != saved[name] and h.cursor != len(h.entries):
                    return f"the branch of {name} isn't shown: {h}, before {how or 'the end'}"
        if not how:
            return None
        work(what, known)
        seen = end(path, how)
        for name in NAMES:
            on = seen[name][:len(saved[name])] == saved[name]        # no branch
            if how == "V":
                saved[name] = seen[name]
            if how in "CV" or on:
                want[name] = seen[name]
            elif how == "L" or want[name][:len(saved[name])] == saved[name]:
                want[name] = own[name]
            if on or how == "V":
                own[name] = seen[name]


def first(tag):
    R.setup()
    path, known = F.new(tag), {}
    for name, n in zip(NAMES, (3, 1)):
        ob = H.make_mesh(400, name=name)
        H.enter(ob, "SCULPT")
        for i in range(n):
            R.stroke(ob, 10 + 10 * len(known), known)
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path, known


def table(full=False, limit=None):
    path, known = first("left_table")
    show, runtime.show_recovered = runtime.show_recovered, lambda seqs, left=(): SHOWN.extend(seqs)
    wrong, n = [], 0
    try:
        for length in (2, 3):
            for order in itertools.product("CLSV", repeat=length):
                kinds = itertools.product(("A", "B", "", "AB"), repeat=length) if full else [("A", "B", "B")[:length]]
                for works in kinds:
                    n += 1
                    bad = play(path, order, works, known)
                    if bad:
                        wrong.append(f"{''.join(order)} {'/'.join(works)}: {bad}")
    finally:
        runtime.show_recovered, persistence.bpy = show, bpy
    return n, wrong


def test_sessions_that_crashed_were_left_or_saved_in_every_order():
    n, wrong = table("all" in sys.argv)
    print(f"RESULT {bpy.app.version_string} {n - len(wrong)} of {n} orders right")
    assert not wrong, "\n".join(wrong[:12])


def test_global_history_plays_only_what_the_crash_left():
    """What a script made and didn't save stays ahead on the slider, not played along with the crash's branch."""
    (path, known), timers = first("left_global"), []
    runtime._scene_props(bpy.context).use_global = True
    bpy.ops.wm.save_mainfile()
    try:
        for how, what in ("C", "A"), ("S", "B"):
            begin(path, how == "S")
            work(what, known)
            end(path, how)
        with mock.patch.object(bpy.app.timers, "register", lambda fn, **_k: timers.append(fn)):
            begin(path, False)
            assert [fn() for fn in timers if fn.__name__ == "later"] == [None]
    finally:
        persistence.bpy = bpy
    a, b = (runtime.history_of(bpy.data.objects[n]) for n in NAMES)
    assert now() == {"A": [1, 5], "B": [4, 6]} and (a.cursor, b.cursor) == (2, 1), (now(), a.cursor, b.cursor)
    H.assert_same(H.snapshot(bpy.data.objects["A"]), known[5], "the crash's branch")
    H.assert_same(H.snapshot(bpy.data.objects["B"]), known[4], "as saved")


if __name__ == "__main__":
    H.run(test_sessions_that_crashed_were_left_or_saved_in_every_order)
    H.run(test_global_history_plays_only_what_the_crash_left)
    H.finish()
