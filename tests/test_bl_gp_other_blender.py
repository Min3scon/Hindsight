import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A Grease Pencil history made in another Blender opens here with every step (#306). 4.3 to 4.5 keep Grease Pencil in
bpy.data.grease_pencils_v3 and annotations in grease_pencils; 5.0 on keeps them in grease_pencils and annotations.

tests/fixtures/other_blender holds, for Blender 4.5 and 5.3, gp_<version>.blend (history embedded) and gp_<version>.json
(what read() gave after each step there: the oracle). Made by this file, in each of the two:

    blender -b --factory-startup --python tests/test_bl_gp_other_blender.py -- make

Run: blender -b --factory-startup --python tests/test_bl_gp_other_blender.py (or tests/run_tests.py).
"""
import glob
import json

import bpy

import tests.harness as H
import tests.t1_gate_lib as L
from hindsight.bl import prefs, runtime
from hindsight.core.types import SETTINGS
from tests.test_bl_t1_loose_data import datarec_resolve

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "other_blender")
D = bpy.data


def pencils():
    return D.grease_pencils_v3 if hasattr(D, "grease_pencils_v3") else D.grease_pencils


def notes():
    return D.annotations if hasattr(D, "annotations") else D.grease_pencils


def _r(v):
    return round(v, 4)


def _strokes(g):
    return [[l.name, _r(l.opacity), [[f.frame_number, [[[_r(x) for x in p.position] for p in s.points]
                                                       for s in f.drawing.strokes]] for f in l.frames]]
            for l in g.layers]


def read() -> dict:
    """The strokes of the object "Pen"; "Kept" (Grease Pencil data no object uses) and "Marks" (an annotation)."""
    k, m = pencils().get("Kept"), notes().get("Marks")
    return {"Pen": _strokes(D.objects["Pen"].data),
            "scene": [k and [_strokes(k), k.get("note"), k.use_fake_user],
                      m and [len(m.layers), _r(m.layers[0].annotation_opacity), m.get("note"), m.use_fake_user]]}


def _draw(g, layer, points):
    l = g.layers.get(layer) or g.layers.new(layer)
    f = l.frames[0] if len(l.frames) else l.frames.new(1)
    f.drawing.add_strokes([len(points)])
    for p, co in zip(f.drawing.strokes[-1].points, points):
        p.position = co


def _make(coll, name):
    g = coll.new(name)
    g.use_fake_user = True
    return g


def _move_point():
    D.objects["Pen"].data.layers[0].frames[0].drawing.strokes[0].points[1].position = (0.5, 0.25, 2.0)
    D.objects["Pen"].data.update_tag()


def _second_stroke():
    _draw(D.objects["Pen"].data, "Ink", [(0, 1, 0), (1, 1, 0)])
    D.objects["Pen"].data.update_tag()


# (whose history the step is in, what it does)
OPS = [("Pen", _move_point),
       ("scene", lambda: _draw(_make(pencils(), "Kept"), "Lines", [(0, 0, 1), (0, 0, 2), (0, 1, 2)])),
       ("scene", lambda: (pencils()["Kept"].__setitem__("note", "changed"),
                          setattr(pencils()["Kept"].layers[0], "opacity", 0.5))),
       ("scene", lambda: _make(notes(), "Marks").layers.new("Notes")),
       ("scene", lambda: (notes()["Marks"].__setitem__("note", "changed"),
                          setattr(notes()["Marks"].layers[0], "annotation_opacity", 0.5))),
       ("Pen", _second_stroke),
       ("scene", lambda: D.batch_remove([pencils()["Kept"]])),
       ("scene", lambda: D.batch_remove([notes()["Marks"]]))]


def make():
    L.fresh_scene()
    g = pencils().new("Pen")
    _draw(g, "Ink", [(0, 0, 0), (1, 0, 0), (2, 0, 0)])
    bpy.context.scene.collection.objects.link(D.objects.new("Pen", g))
    L.track_all()
    L.tick_like("baseline")
    now = read()
    states = {k: [now[k]] for k in now}
    for i, (whose, fn) in enumerate(OPS):
        fn()
        bpy.context.view_layer.update()
        L.tick_like(f"step {i}")
        now = read()
        assert now[whose] != states[whose][-1], (i, now[whose])
        states[whose].append(now[whose])
        assert now == {k: v[-1] for k, v in states.items()}, (i, now)
    for whose, h in histories().items():
        assert len(h.entries) == len(states[whose]) - 1, (whose, [e.label for e in h.entries])
    SETTINGS.save_mode = "EMBED"
    os.makedirs(FIX, exist_ok=True)
    path = os.path.join(FIX, "gp_%d.%d" % bpy.app.version[:2])
    bpy.ops.wm.save_as_mainfile(filepath=path + ".blend", compress=True)
    with open(path + ".json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"blender": list(bpy.app.version), "states": states}, fh)


def histories():
    return {"Pen": runtime.history_of(D.objects["Pen"]), "scene": runtime.history_of(bpy.context.scene)}


def opens(path):
    with open(path[:-6] + ".json", encoding="utf-8") as fh:
        want = json.load(fh)
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    except RuntimeError as e:
        if list(bpy.app.version) >= want["blender"] or "newer" not in str(e):
            raise
        print(f"    Blender itself doesn't open a file this new: {str(e).strip()}")
        return
    for whose, h in histories().items():
        states = want["states"][whose]
        n = len(states) - 1
        assert h is not None and len(h.entries) >= n, (whose, h and len(h.entries), n)
        assert read()[whose] == states[-1], ("as opened", whose, read()[whose], states[-1])
        for pos in [*range(n, -1, -1), *range(n + 1)]:
            runtime._goto_history(h, pos, True)
            datarec_resolve()
            assert read()[whose] == states[pos], (whose, pos, read()[whose], states[pos])


def _test(path):
    def t():
        opens(path)
    t.__name__ = "test_made_in_" + os.path.basename(path)[3:-6].replace(".", "_")
    return t


TESTS = [_test(p) for p in sorted(glob.glob(os.path.join(FIX, "gp_*.blend")))]

if __name__ == "__main__":
    if "make" in sys.argv:
        make()
    else:
        assert TESTS, "tests/fixtures/other_blender has no files"
        if hasattr(D, "grease_pencils_v3") or hasattr(D, "annotations"):
            for t in TESTS:
                H.run(t)
        else:
            print("Blender 4.2 has the older Grease Pencil and opens neither file")
        H.finish()
