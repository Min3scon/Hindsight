"""#640: what a crash record holds comes back or is said: an error while the file opens, a slider move after it, a record cut short.
The child is the person's Blender and is killed; this one opens copies of its file and its crash record."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import shutil

import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from hindsight.core import journal, persist
from tests import test_bl_crash_branch as B
from tests import test_bl_first_crash as F

J, MADE = journal.Journal, {}


def copy(tag, cut=None):
    """(a copy of the file with its crash record, up to byte `cut` of it; the steps of A and B with all of it back)"""
    if not MADE:
        B.R.setup()
        first = B.crashes("kept", "sA sB sA save sA sB 1 sA sB")
        with open(persistence.journal_path(first, False), "rb") as fh:
            MADE.update(raw=fh.read(), first=first)
        MADE["all"] = copy("whole")[1]
    path = F.new(tag)
    shutil.copyfile(MADE["first"], path)
    with open(persistence.journal_path(path, False), "wb") as fh:
        fh.write(MADE["raw"][:cut])
    return path, MADE["all"] if "all" in MADE else again(path)[0]


def again(path):
    bpy.ops.wm.read_homefile(use_empty=True)
    B.opened(path)
    return B.state(), [t for _s, t in runtime.load_notes]


def failing(path, where, name, error, when=lambda *a: True):
    was = getattr(where, name)

    def fails(*a, **k):
        if when(*a):
            raise error
        return was(*a, **k)
    setattr(where, name, fails)
    try:
        return again(path)
    finally:
        setattr(where, name, was)


def test_an_error_at_the_new_sessions_first_records():
    for n, (name, error, when) in enumerate((
            ("append", MemoryError(), lambda j, t, h, *a: "last" in h), ("append", ValueError(), lambda j, t, h, *a: "last" in h),
            ("flush", MemoryError(), lambda j, *a: True), ("append", MemoryError(), lambda j, t, h, *a: "resync" in h))):
        path, steps = copy(f"first{n}")
        got, told = failing(path, J, name, error, when)
        assert got == steps or persistence.NOT_NOW_TEXT in told, (n, got, steps, told)
        for _ in range(2):
            assert again(path)[0] == steps, (n, B.state(), steps)


def test_a_slider_move_after_a_recovery_that_failed():
    path, steps = copy("slider")
    got, told = failing(path, persist, "replay", MemoryError())
    assert got != steps and persistence.NOT_NOW_TEXT in told, (got, told)
    h = runtime.history_of(bpy.data.objects["A"])
    for i in (1, len(h.entries)):
        runtime._goto_history(h, i, True)
    for _ in range(3):
        assert again(path)[0] == steps, (B.state(), steps, runtime.load_notes)
    bpy.ops.wm.save_mainfile()
    assert again(path) == (steps, []), (B.state(), steps, runtime.load_notes)


def test_a_record_cut_in_the_middle_says_so():
    copy("cuts")
    with open(MADE["first"] + ".cut", "wb") as fh:
        fh.write(MADE["raw"])
    with open(MADE["first"] + ".cut", "rb") as fh:
        rows = [r[:3] for r in journal._scan(fh, len(MADE["raw"]), False)]
    for n, (start, end, code) in enumerate(rows):
        for cut in (start + 3, (start + end) // 2, end - 1):
            told = again(copy(f"cut{n}-{cut}", cut)[0])[1]
            step = journal.RTYPE_NAMES[code] == "STEP" and cut > start + 4
            assert any(("at least one" in t) == step for t in told if "cut short" in t), (n, cut, step, told)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            H.run(fn)
    H.finish()
