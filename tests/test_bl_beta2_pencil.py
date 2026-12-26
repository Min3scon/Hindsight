import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#809: a file of beta 2's own with Grease Pencil objects (one drawn on, one deleted; made by
tests/fixtures/beta2/make_beta2_pencil.py). The Global slider goes to every place, the file is saved and opened at both
ends: no step is cut, and every object beta 2 shows at a place is there, with its strokes and materials."""
import shutil
import tempfile

import bpy

import tests.harness as H
from hindsight.core import globaltl
from hindsight.bl import datarec, prefs, runtime
from tests.fixtures.beta2.make_beta2_pencil import look, steps, tick

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "beta2")
TMP = tempfile.mkdtemp(prefix="hindsight_beta2_pencil_")
C = bpy.context
# what beta 2 shows after opening its file: object -> x (it records no drawing: the pencil has its two strokes at every place)
SHOWN = [{"O": 0}, {"O": 0, "Stroke": 0}, {"O": 0, "Pen": 0}, *[{"O": 0, "Pen": 2}] * 3,
         {"O": 0, "Pen": 2, "Cube": 0}, {"O": 0, "Pen": 2, "Cube": 4}]
VISITED = set()


ADDED_AT_0 = []


def check(place, was, what):
    VISITED.add(place)
    now, shown = look(), dict(SHOWN[min(place, len(SHOWN) - 1)])
    if bpy.app.version >= (4, 3):       # #848: the deleted pencil object of a 4.2 file isn't there at place 1, and
        if place == 1 and "Stroke" not in now:          # it is said, and is no error
            assert any("Stroke can't be brought back: its data is gone" in t for _s, t in runtime.load_notes), (what, runtime.load_notes)
        now.pop("Stroke", None); shown.pop("Stroke", None)
        if VISITED & {0, 1} and "Pen" not in now:       # Pen, converted under a new id, not after a place without it
            shown.pop("Pen", None)
    assert steps() == was, (what, place, "steps", was, steps())
    if ADDED_AT_0 and place >= ADDED_AT_0[0]:       # #848: saved at place 0 without Pen, the place that opening adds shows that
        return                                      # place, not the end (the merged version does the same)
    assert {n: x[0] for n, x in now.items()} == shown, (what, place, {n: x[0] for n, x in now.items()})
    for name in {"Pen", "Stroke"} & set(now):
        _x, layers, mats = now[name]
        assert sorted(n for f in layers.values() for n in f) == [3, 175], (what, place, layers)
        assert mats == ["Black", "White", "Red", "Green", "Blue", "Grey"], (what, place, mats)


def go(place):
    runtime.global_goto(C, place)
    tick()
    datarec.commit(label="Change", uids=None, mesh=True, settled=True)      # the timer, once a jump's updates settled
    tick()


def walks(file):
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    blend = shutil.copy(file, os.path.join(TMP, os.path.basename(file)))
    bpy.ops.wm.open_mainfile(filepath=blend)
    tick()
    was = steps()
    top = globaltl.global_length(runtime.reg(), runtime._visible_uids())
    mine = [[x for x in h if x != "Changes Outside Hindsight"] for h in was]        # what beta 2 didn't record, after its steps
    assert mine[:3] == [["Add", "Add", "Delete", "Add"], ["Draw", "Move"], ["Move"]] and top >= len(SHOWN) - 1, was
    check(top, was, "opened")
    for at_top in (True, False, True):
        end = top if at_top else 0
        for place in [*range(top, -1, -1), *range(1, top + 1), 0, top, end]:
            go(place)
            check(place, was, f"before the save at {end}")
        bpy.ops.wm.save_mainfile()
        bpy.ops.wm.open_mainfile(filepath=blend)
        tick()
        if bpy.app.version >= (4, 3) and "Pen" not in look():       # #848: Pen is really out of the saved file: opening may
            new = steps()                                           # record that, after every step there was, and nothing else
            assert len(new) == len(was) and all(
                n[:len(h)] == h and set(n[len(h):]) <= {"Changes Outside Hindsight"} for n, h in zip(new, was)), (end, was, new)
            if not at_top and new != was:
                ADDED_AT_0[:] = [top + 1]
            was, top = new, globaltl.global_length(runtime.reg(), runtime._visible_uids())
        check(end, was, f"saved and opened at {end}")


def test_every_place_of_beta2s_file():
    walks(os.path.join(FIX, "pencil_42.blend"))


if __name__ == "__main__":
    try:
        H.run(test_every_place_of_beta2s_file)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    H.finish()
