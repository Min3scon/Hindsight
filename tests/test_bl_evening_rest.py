import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#793: what a slider jump leaves different by itself (what a scene records of unused data, an object's collections) is
no step, or it would cut every recorded step ahead. Few acts, then both sliders to 0, 1, 0 and the end, each followed by
Blender's whole timer."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import adapters, datarec, idmap, prefs, runtime

D = bpy.data
CLOCK = [100.0]


def look():
    bpy.context.view_layer.update()
    for _ in range(5):
        CLOCK[0] += 0.3
        runtime._tick_once()
        datarec.tick()


def steps():
    return {h.uid: [e.seq for e in h.entries] for h in runtime.reg().histories.values() if h.entries}


def act(f):
    f()
    for x in (*D.objects, *D.scenes, *D.materials):
        x.update_tag()
    bpy.context.view_layer.update()
    datarec.finish_operation(f.__name__)
    look()


def material():
    m = D.materials.new("Ma")
    m.use_fake_user = True
    m["n"] = 1


def text():
    D.texts.new("Tx").write("hello")


def scene():
    D.scenes.new("Sc")


def share():
    D.scenes["Sc"].collection.objects.link(D.objects["O"])


def move():
    D.objects["O"].location.x += 1


def goto(tl, k):
    if tl == "global":
        runtime.global_goto(bpy.context, min(k, len(runtime._groups(runtime._visible_uids()))))
        look()
        return
    for h in sorted(runtime.reg().histories.values(), key=lambda h: not isinstance(idmap.find(h.members[0]), bpy.types.Scene)):
        if h.entries:
            runtime._goto_history(h, min(k, len(h.entries)), True)
            look()


def run(*acts):
    bad = []
    for tl in ("own", "global"):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        H.make_mesh(8, name="S")
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        bpy.context.scene.hindsight.use_global = tl == "global"
        for f in acts:
            act(f)
        want = steps()
        assert want, "nothing was recorded"
        for k in (0, 1, 0, 99):
            goto(tl, k)
            if steps() != want:
                bad.append((tl, k, want, steps()))
                break
    assert not bad, bad


def test_unused_material():
    run(material, scene)


def test_unused_text():
    run(text, scene)


def test_object_alone():
    """the object's own slider goes back into a scene that its scene's slider has taken away"""
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    H.make_mesh(8, name="O")
    bpy.context.view_layer.update()
    L.track_all()
    datarec.finish_operation("set up")
    look()
    for f in (scene, share, move):
        act(f)
    want = steps()
    of = {type(idmap.find(h.members[0])).__name__: h for h in runtime.reg().histories.values() if h.entries}
    for h, n in ((of["Scene"], 0), (of["Object"], 0), (of["Object"], len(of["Object"].entries) - 1)):
        runtime._goto_history(h, n, True)
        look()
    assert steps() == want, (want, steps())


def test_move_reads_nothing():
    """a slider over plain moves doesn't read the unused data (the price of a jump); over a new scene it does"""
    for acts, reads in ((move,), False), ((scene,), True):
        H.fresh()
        prefs.FORCE["record_scope"] = "EVERYTHING"
        H.make_mesh(8, name="O")
        bpy.context.view_layer.update()
        L.track_all()
        datarec.finish_operation("set up")
        look()
        for f in acts:
            act(f)
        assert steps(), "nothing was recorded"
        bpy.context.scene.hindsight.use_global = True
        read, calls = adapters.scene_loose, []
        adapters.scene_loose = lambda *a: calls.append(1) or read(*a)
        try:
            runtime.global_goto(bpy.context, 0)
        finally:
            adapters.scene_loose = read
        assert bool(calls) == reads, (acts, calls)


if __name__ == "__main__":
    datarec._now = lambda: CLOCK[0]
    for t in (test_unused_material, test_unused_text, test_object_alone, test_move_reads_nothing):
        H.run(t)
    H.finish()
