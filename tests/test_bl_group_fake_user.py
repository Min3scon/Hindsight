"""A node group nothing uses, kept with a Fake User: every place of the slider shows the Fake User it had there,
and no jump makes or cuts a step (only the record of the scene holds it, and nothing wrote it)."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime

D = bpy.data


def ids():
    return {e.seq for h in runtime.reg().histories.values() for e in h.entries if "brush" not in repr(e.meta)}


def tick():
    bpy.context.view_layer.update()
    runtime._tick_once()
    datarec.tick()


def test_a_loose_group_keeps_its_fake_user_at_every_place():
    L.fresh_scene()
    H.make_mesh(200, name="Z")
    L.track_all()
    bpy.context.scene.hindsight.use_global = True
    L.tick_like("baseline")
    tick()

    def move():
        D.objects["Z"].location.x += 1
    places = []
    for f in (lambda: D.node_groups.new("H", "ShaderNodeTree"), lambda: setattr(D.node_groups["H"], "use_fake_user", True),
              move, lambda: setattr(D.node_groups["H"], "use_fake_user", False), move):
        f()
        L.tick_like("act")
        tick()
        g = D.node_groups.get("H")
        places.append((L.max_seq(), g and g.use_fake_user))
    assert [p[1] for p in places] == [False, True, True, False, False], places
    had = ids()
    for i in [*range(5)][::-1] + [*range(5)] + [1, 4, 2, 0, 2, 4]:
        L.goto_after(places[i][0])
        tick()
        assert D.node_groups["H"].use_fake_user == places[i][1], (i, places)
        assert ids() == had, (i, "made", ids() - had, "cut", had - ids())
    n = len(ids())                         # and the work goes on
    move()
    L.tick_like("on")
    tick()
    assert len(ids()) == n + 1, (n, len(ids()))


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            H.run(f)
    H.finish()
