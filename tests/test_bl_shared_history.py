"""Objects that share one mesh share one history, reachable from both sliders (global history off). Design: the follow-up of #409."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tempfile
import bpy
import tests.harness as H
from tests import t1_gate_lib as L, test_bl_shared_jump as J
from hindsight.bl import runtime

C = bpy.context
ob = lambda n: bpy.data.objects[n]
xs = lambda n: tuple(round(v.co.x, 4) for v in ob(n).data.vertices)
at = lambda n: round(ob(n).location.x, 4)


def slider(name):
    J.sel(name)
    i = runtime.scrub_info(C) or {"pos": 0, "len": 0}
    return i["pos"], i["len"]


def go(name, pos):
    J.sel(name)
    runtime.goto(C, pos)
    L.tick_like("tick")


def move(name, x):
    ob(name).location.x = x
    L.tick_like("Move")


def stroke(name, i):
    me = ob(name).data
    me.vertices[i].co.x += 0.25
    me.update()
    runtime.commit(ob(name), label="Stroke", mode="SCULPT")
    L.tick_like("Stroke")


def pair():
    """E and F on one mesh, each with a move of its own, then a stroke through each. Returns the meshes before, between, after"""
    J.build("")
    assert not runtime.use_global(C)
    move("E", 1.0)
    move("F", 5.0)
    looks = [xs("E")]
    for n, i in (("E", 0), ("F", 1)):
        stroke(n, i)
        looks.append(xs("E"))
    assert len(set(looks)) == 3
    return looks


def test_a_stroke_through_either_object_is_on_both_sliders():
    for name in ("E", "F"):
        looks = pair()
        pos, n = slider(name)
        assert pos == n, (name, pos, n)
        for back in (1, 2):
            go(name, n - back)
            assert xs("E") == xs("F") == looks[2 - back], f"{name}'s slider, {back} back: not the mesh before that stroke"
        go(name, n)
        assert xs("E") == looks[2] and slider(name) == (n, n), (name, slider(name))


def test_a_jump_moves_the_mesh_and_only_its_own_objects_values():
    for name, other, x in (("E", "F", 5.0), ("F", "E", 1.0)):
        looks = pair()
        assert slider(name)[1] == 3, f"{name}'s slider: {slider(name)[1]} steps, not its own move and the two strokes"
        go(name, 0)
        assert xs("E") == looks[0] and at(name) == 0 and at(other) == x, (name, at("E"), at("F"))


def test_both_sliders_at_the_start_give_the_start():
    bad = []
    for script in ("eLBe", "eLBf", "fLBe", "eLe", "eLf"):
        for order in (("E", "F"), ("F", "E")):
            shapes, pos = J.build(script, J.do_menu)
            for where, p in (("start", pos[0]), ("end", pos[-1])):
                for k, n in enumerate(order):
                    go(n, 0 if where == "start" else slider(n)[1])
                    # one mesh at both ends (the script has a B): the first slider alone moves it there
                    if (k or "B" in script) and (w := shapes.wrong(p)):
                        bad.append((script, order[:k + 1], where, sorted({d.split("/")[1].split(":")[0] for d in w})))
    assert not bad, bad


def test_single_user_splits_the_history_and_joining_puts_it_together():
    looks = pair()
    J.do_menu("L", 0)
    L.tick_like("Make Single User")
    f, e = slider("F"), xs("E")
    stroke("E", 2)
    assert slider("F") == f, f"E's stroke on its own mesh is on F's slider: {f} -> {slider('F')}"
    n = slider("E")[1]
    go("E", n - 1)
    assert xs("E") == e and xs("F") == looks[2], "E's slider, one back, moves its own mesh only"
    go("E", n)
    J.do_menu("B", 0)
    L.tick_like("Link Object Data")
    assert xs("E") == xs("F") == looks[2]
    stroke("F", 3)
    for name in ("E", "F"):
        n = slider(name)[1]
        go(name, n - 1)
        assert xs("E") == xs("F") == looks[2], f"joined: {name}'s slider doesn't undo F's stroke"
        go(name, n)


def test_a_saved_file_opens_with_every_step():
    looks = pair()
    was = [slider(n) for n in ("E", "F")]
    steps = sum(len(h.entries) for h in runtime.reg().histories.values())
    path = os.path.join(tempfile.mkdtemp(), "shared.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert sum(len(h.entries) for h in runtime.reg().histories.values()) == steps
    assert [slider(n) for n in ("E", "F")] == was, (was, [slider(n) for n in ("E", "F")])
    for name in ("E", "F"):
        n = slider(name)[1]
        go(name, n - 2)
        assert xs("E") == xs("F") == looks[0], f"{name}'s slider after opening: not the mesh before the strokes"
        go(name, n)


if __name__ == "__main__":
    for t in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        H.run(t)
    H.finish()
