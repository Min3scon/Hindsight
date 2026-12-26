"""False and 0, True and 1 are not the same: a person's change from one to the other is a step and the slider gives the
right type back. A file that saves one as the other makes no step by opening it."""
import os, sys, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
import tests.test_bl_driver_walk as W
from hindsight.bl import prefs

D = bpy.data
PAIRS = ((0, False), (False, 0), (1, True), (True, 1))
PLACES = {"object": lambda: D.objects["A"], "data": lambda: D.objects["A"].data, "nested": lambda: D.objects["A"]["g"]["in"]}


def put(place, i, v):
    g = PLACES[place]()
    if f"p{i}" in g:
        del g[f"p{i}"]          # (Blender 5 keeps the type it has)
    g[f"p{i}"] = v
    D.objects["A"].update_tag()
    D.objects["A"].data.update_tag()


def changes(turn, bad):
    """Each pair (turned round if turn) at each place: one step, and the type one step back and forward again."""
    for place in PLACES:
        for i, pair in enumerate(PAIRS):
            a, b = pair[::-1] if turn else pair
            t, n = W.total(), len(W.steps("A"))
            W.do("Type", lambda: put(place, i, b))
            got = [W.total() - t]
            for k in (n, n + 1):
                W.go("A", k)
                got.append(PLACES[place]()[f"p{i}"])
            if [*map(repr, got)] != [*map(repr, (1, a, b))] or W.total() != t + 1:
                bad.append((turn, place, a, b, got, W.total() - t))


def test_bool_and_int_differ_and_opening_makes_no_step():
    bad = []
    for driver in (False, True):
        W.scene()
        ob = D.objects["A"]
        ob["g"] = {"in": {"x": 2}}
        for place in PLACES:
            for i, (a, _b) in enumerate(PAIRS):
                put(place, i, a)
        if driver:
            ob["d"] = 0.5
            ob.driver_add('["d"]').driver.expression = "0.25"
        W.do("Start values", lambda: ob.update_tag())
        changes(False, bad)
        t, n = W.total(), len(W.steps("A"))
        f = os.path.join(tempfile.mkdtemp(), "x.blend")
        bpy.ops.wm.save_as_mainfile(filepath=f)
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        bpy.ops.wm.open_mainfile(filepath=f)
        W.timer()
        made = [W.total() - t]
        for k in (n - 1, n):
            W.go("A", k)
            made.append(W.total() - t)
        if made != [0, 0, 0]:
            bad.append(("opened", driver, made))
        changes(True, bad)
    print("RESULT wrong", len(bad), "of 50", flush=True)
    assert not bad, bad


if __name__ == "__main__":
    H.run(test_bool_and_int_differ_and_opening_makes_no_step)
    H.finish()
