"""#637: the slider goes back past the saved state, a new stroke replaces the steps ahead, and Blender closes unexpectedly.
However often that happens, the file comes back as it was: the new stroke is there, the steps it replaced are not.
Real processes: the children are the person's Blender and are killed; this one opens the file afterwards."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pickle

import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core import journal
from tests import test_bl_first_crash as F
from tests import test_bl_recovery as R
from tests.test_bl_two_blenders import kill, say, wait_for

NAMES = "A", "B"


def state():
    out = {}
    for name in NAMES:
        h = runtime.history_of(bpy.data.objects[name])
        out[name] = [e.seq for e in h.entries] if h is not None else []
    return out


def child(path, ops):
    """ops, one word each: sA a stroke on A, 0 or 12 the slider, save, global, cut (killed before the step after it)."""
    R.setup()
    known = {}
    if os.path.exists(path):
        bpy.ops.wm.open_mainfile(filepath=path)
        with open(path + ".state", "rb") as fh:
            known = pickle.load(fh)[1]
    else:
        for name in NAMES:
            H.make_mesh(1500, name=name)
    seed = 10 + 10 * len(known)
    for op in ops.split():
        if op == "global":
            runtime.set_global(bpy.context, True)
        elif op == "save":
            bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.wm.save_as_mainfile(filepath=path)
        elif op == "cut":
            append = journal.Journal.append

            def gone(self, rtype, header, payload=b""):
                if rtype != "STEP":
                    return append(self, rtype, header, payload)
            journal.Journal.append = gone
        elif op.isdigit():
            runtime.goto(bpy.context, int(op))
        else:
            ob = bpy.data.objects[op[1]]
            if bpy.context.view_layer.objects.active is not ob:
                if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                bpy.context.view_layer.objects.active = ob
            H.enter(ob, "SCULPT")
            seed += 1
            R.stroke(ob, seed, known)
    with open(path + ".state", "wb") as fh:
        pickle.dump((state(), known), fh)
    persistence.current_journal().flush()
    say(path + ".ready")
    F.time.sleep(100)                  # killed long before; never left behind


def crashes(tag, *sessions):
    path = F.new(tag)
    for ops in sessions:
        if os.path.exists(path + ".ready"):
            os.remove(path + ".ready")
        p = F.python(os.path.abspath(__file__), "child", path, ops)
        wait_for(path + ".ready", p)
        kill(p)
    return path


class Window:
    """bpy as persistence sees it with a window; there, the steps are shown in a timer (show_recovered)."""
    app = type("app", (), {"background": False, "__getattr__": lambda self, k: getattr(bpy.app, k)})()

    def __getattr__(self, k):
        return getattr(bpy, k)


def opened(path):
    persistence.bpy, show = Window(), runtime.show_recovered
    runtime.show_recovered = lambda seqs: None
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    finally:
        persistence.bpy, runtime.show_recovered = bpy, show


def test_a_script_gets_the_file_as_saved_and_the_steps_wait():
    path = crashes("script", "sA sA sA save 1 sA")
    with open(path + ".state", "rb") as fh:
        was, known = pickle.load(fh)
    ob = lambda: bpy.data.objects["A"]
    bpy.ops.wm.open_mainfile(filepath=path)                 # in the background: a render
    H.assert_same(H.snapshot(ob()), known[3], "as saved")
    assert state()["A"] == [1, 2, 3], state()
    opened(path)                                            # then in a window
    assert state() == was, (state(), was)
    path = crashes("script_saves", "sA sA sA save 1 sA")
    bpy.ops.wm.open_mainfile(filepath=path)
    bpy.ops.wm.save_mainfile()                              # a script saves: the scene as it was, after the new stroke
    H.assert_same(H.snapshot(ob()), known[3], "as saved, by the script")
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(ob())
    assert state()["A"][:2] == was["A"] and h.cursor == len(h.entries) == 3, (state(), h.cursor)
    H.assert_same(H.snapshot(ob()), known[3], "opened again")
    runtime._goto_history(h, 2, True)
    H.assert_same(H.snapshot(ob()), known[was["A"][1]], "the new stroke")


def back(path, want=None):
    """The file, opened again in a window, has the steps it had, each with its shape."""
    with open(path + ".state", "rb") as fh:
        was, known = pickle.load(fh)
    opened(path)
    assert state() == (want or was), f"{state()}, before the crash {was}"
    assert not R.notes(), R.notes()
    for name in NAMES:
        ob = bpy.data.objects[name]
        h = runtime.history_of(ob)
        for i in range(len(h.entries) if h is not None else 0, 0, -1):
            runtime._goto_history(h, i, True)
            H.assert_same(H.snapshot(ob), known[h.entries[i - 1].seq], f"{name} at {i}")


def test_a_stroke_after_the_slider_went_back():
    back(crashes("once", "sA sA sA sA save 0 sA"))


def test_the_same_with_global_history_after_a_first_crash():
    back(crashes("twice", "global sA sA save sA sA", "save", "0 sA"))


def test_two_objects_with_global_history():
    back(crashes("objects", "global sA sB sA sB save 1 sA"))
    back(crashes("other", "global sA sA sB sB save 0 sB"))


def test_two_cuts_in_a_row_and_a_crash_after_each():
    back(crashes("cuts", "sA sA sA sA save 3 sA 1 sA sA", "2 sA", "0 sA sA"))


def test_back_on_the_slider_after_the_new_stroke():
    back(crashes("undone", "sA sA sA save 1 sA sA 1"))


def test_a_save_after_the_new_stroke():
    back(crashes("saved", "sA sA sA save 1 sA save", "0 sA"))


def test_a_crash_between_the_cut_and_the_new_stroke():
    path = crashes("between", "sA sA sA save", "1 cut sA")
    recs = journal.headers(persistence.journal_path(path, False))
    assert [r[0] for r in recs if r[0] in ("TRUNC", "STEP")] == ["TRUNC"], recs
    back(path, {"A": [1, 2, 3], "B": []})
    path = crashes("between_unsaved", "sA save sA sA 1 cut sA")
    back(path, {"A": [1, 2, 3], "B": []})


if __name__ == "__main__":
    if "child" in sys.argv:
        child(*sys.argv[sys.argv.index("child") + 1:])
    else:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and (len(sys.argv) < 2 or sys.argv[1] in name):
                H.run(fn)
        H.finish()
