"""A power cut just after a save: the .blend may not have reached the disk, only the save before it. Until it has, the
steps since that earlier save must stay in the crash journal."""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bpy
import tests.harness as H
from hindsight.bl import persistence, runtime
from tests.test_bl_recovery_faults import Book, check, make, notes, save, setup, to_object_mode

TMP = tempfile.mkdtemp(prefix="hindsight_save_order_")


def _power_cut(saves, tag):
    """Save, then `saves` more saves that never reach the disk, 2 strokes after each; the cut leaves the first save."""
    setup()
    a = make(("A",))["A"]
    book = Book()
    book.stroke(a, 0)
    path = os.path.join(TMP, tag + ".blend")
    state = save(path)
    persistence.wait_removals()
    shutil.copyfile(path, path + ".first")
    real = persistence.J.remove_when_saved
    # the engine asks the disk about a file it can't open: the answer of a disk that hasn't got the save
    persistence.J.remove_when_saved = lambda saved, old: real(saved + ".not there", old)
    try:
        for n in range(saves):
            for s in range(2):
                book.stroke(a, 10 * n + s + 1)
            save(path)
        for s in range(2):
            book.stroke(a, 90 + s)
        to_object_mode()
        persistence._close_journal()
        if hasattr(persistence, "wait_removals"):
            persistence.wait_removals()
    finally:
        persistence.J.remove_when_saved = real
    shutil.copyfile(path + ".first", path)
    return path, book, state


def test_a_power_cut_after_a_save_loses_no_step():
    path, book, state = _power_cut(1, "one")
    bpy.ops.wm.open_mainfile(filepath=path)
    h = runtime.history_of(bpy.data.objects["A"])
    assert h is not None and len(h.entries) == 5, (h, notes())
    assert not notes(), notes()
    check(book, state, "after the cut")
    # and again, if the recovered session is cut too
    persistence._close_journal()
    bpy.ops.wm.open_mainfile(filepath=path)
    assert len(runtime.history_of(bpy.data.objects["A"]).entries) == 5, notes()


def test_the_earlier_journal_goes_once_the_save_is_on_the_disk():
    setup()
    a = make(("A",))["A"]
    book = Book()
    path = os.path.join(TMP, "gone.blend")
    for s in range(3):
        book.stroke(a, s)
        t = time.perf_counter()
        save(path)
        print(f"save {1000 * (time.perf_counter() - t):.1f} ms")
    persistence.wait_removals()
    stem = os.path.basename(persistence.journal_path(path))[:-4]
    left = [f for f in os.listdir(persistence.journal_dir()) if f.startswith(stem) and f.endswith(".hsj")]
    assert left == [stem + ".hsj"], left


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_") and callable(fn):
                H.run(fn)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
