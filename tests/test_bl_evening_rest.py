import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""#793: what a slider jump leaves different by itself (what a scene records of unused data, an object's collections) is
no step, or it would cut every recorded step ahead. Few acts, then both sliders to 0, 1, 0 and the end, each followed by
Blender's whole timer."""
import bpy

import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, prefs, runtime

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


def scene_copy():
    bpy.context.scene.copy().name = "Cp"


def share():
    D.scenes["Sc"].collection.objects.link(D.objects["O"])


def move():
    D.objects["O"].location.x += 1


def rough():
    D.materials["Ma"].roughness = 0.3


def use():
    D.objects["O"].data.materials.append(D.materials["Ma"])


def unuse():
    D.objects["O"].data.materials.clear()


def bevel():
    D.objects["S"].modifiers.new("B", "BEVEL").width = 0.4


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


def test_collections():
    run(scene, share)


def test_used_material():
    run(material, use)


def test_evening():
    run(move, material, scene, share, text, move, scene_copy, rough, use, bevel, unuse, move)


if __name__ == "__main__":
    datarec._now = lambda: CLOCK[0]
    for t in (test_unused_material, test_unused_text, test_collections, test_used_material, test_evening):
        H.run(t)
    H.finish()
