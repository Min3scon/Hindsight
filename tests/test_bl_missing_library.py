import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A linked node group whose file is missing at the opening: Blender doesn't crash, no step goes or comes, the panel says
so, and the group is there again once the file is back (also after a save without it)."""
import bpy
import tests.harness as H
from tests import test_bl_auto_smooth as T
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import act, goto, look, move, seeded
from hindsight.bl import datarec, prefs, warnings

D, C, O = bpy.data, bpy.context, bpy.ops
AWAY = T.LIB + ".away"


def off():
    D.objects["O"].modifiers.clear()


def opened():
    O.wm.open_mainfile(filepath=T.FILE)
    look()


def case(saved, **how):
    H.fresh()
    D.node_groups.new("G", "GeometryNodeTree").use_fake_user = True
    O.wm.save_as_mainfile(filepath=T.LIB)
    H.fresh()
    seeded(0)
    prefs.FORCE["record_scope"] = "EVERYTHING"
    O.mesh.primitive_cube_add()
    C.object.name = "O"
    L.track_all()
    datarec.finish_operation("start")
    C.scene.hindsight.use_global = True
    look()
    seen = {T.count(): T.mods()}
    for f in (T.from_file(T.LIB, link=True, **how), move, off, move):
        act(f)
        seen[T.count()] = T.mods()
    was, places = T.which(), sorted(seen)
    goto("global", places[saved])
    O.wm.save_as_mainfile(filepath=T.FILE)
    os.rename(T.LIB, AWAY)
    packed = bool(how)              # (a packed group is in the file itself: nothing is missing)
    try:
        for turn in range(2):
            opened()
            assert T.which() == was, ("opened", turn, was ^ T.which())
            for k in (*places[::-1], *places, places[0], places[1]):
                goto("global", k)
                C.view_layer.update()
                assert T.which() == was, (turn, k, was ^ T.which())
                assert T.mods() == ([(n, packed and g or None) for n, g in seen[k]]), (turn, k, T.mods())
            said = [n[1] for n in warnings.everything_notes(C, D.objects["O"])]
            assert any("G, which can't be found" in t for t in said) != packed, said
            O.wm.save_as_mainfile(filepath=T.FILE)       # saved without the file: the step still means the group
    finally:
        os.rename(AWAY, T.LIB)
    opened()
    for k in (*places[::-1], *places):
        goto("global", k)
        assert (T.which(), T.mods()) == (was, seen[k]), ("back", k, was ^ T.which(), T.mods(), seen[k])


def test_missing_library():
    bad = []
    for how in ({}, T.PACK) if T.PACK else ({},):
        for saved in (0, 1, -1):
            print("RESULT case", how, saved, flush=True)
            try:
                case(saved, **how)
            except Exception as e:
                bad.append((how, saved, repr(e)[:300]))
                print("RESULT", *bad[-1], flush=True)
    assert not bad, len(bad)


if __name__ == "__main__":
    H.run(test_missing_library)
    H.finish()
