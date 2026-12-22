import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
"""A Grease Pencil history made in another Blender opens here with every step (#306). 4.3 to 4.5 keep Grease Pencil in
bpy.data.grease_pencils_v3 and annotations in grease_pencils; 5.0 on keeps them in grease_pencils and annotations.

tests/fixtures/other_blender holds, for Blender 4.5 and 5.3, gp_<version>.blend (history embedded) and gp_<version>.json
(what read() gave after each step there: the oracle). gp_4.2.blend has the strokes 4.2 and older kept, and an object
"State <n>" with a copy of the drawing after each step, so the Blender that opens it converts the oracle itself.
Made by this file, in each of the three:

    blender -b --factory-startup --python tests/test_bl_gp_other_blender.py -- make

Run: blender -b --factory-startup --python tests/test_bl_gp_other_blender.py (or tests/run_tests.py).
"""
import glob
import json
import tempfile

import bpy

import tests.harness as H
import tests.t1_gate_lib as L
from hindsight.bl import adapters, idmap, log, prefs, runtime
from hindsight.bl.warnings import TXT_GP_OTHER
from hindsight.core import globaltl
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
        assert len(h.entries) == len(states[whose]) - 1, (whose, len(h.entries), len(states[whose]))
    SETTINGS.save_mode = "EMBED"
    os.makedirs(FIX, exist_ok=True)
    path = os.path.join(FIX, "gp_%d.%d" % bpy.app.version[:2])
    bpy.ops.wm.save_as_mainfile(filepath=path + ".blend", compress=True)
    with open(path + ".json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"blender": list(bpy.app.version), "states": states}, fh)


def _old_stroke(frame, points, **values):
    st = frame.strokes.new()
    st.points.add(len(points))
    for p, co in zip(st.points, points):
        p.co, p.pressure, p.strength = co, 1.0, 1.0
    for k, v in values.items():
        setattr(st, k, v)


def _old_points(g):
    for i, p in enumerate(g.layers["Ink"].frames[0].strokes[0].points):
        p.co, p.pressure, p.strength = (i, 0.25, 2.0), 0.5 + 0.25 * i, 0.9 - 0.25 * i
        p.vertex_color, p.uv_rotation = (0.1, 0.2, 0.3, 0.25 * i), 0.5


def _old_values(g):
    st = g.layers["Ink"].frames[0].strokes[0]
    st.line_width, st.hardness, st.use_cyclic, st.material_index = 60, 0.25, True, 1
    st.start_cap_mode, st.vertex_color_fill, st.aspect = "FLAT", (0.5, 0.25, 0.75, 1.0), (1.0, 2.0)


def _old_layer(g):
    l = g.layers.new("Fill")
    _old_stroke(l.frames.new(5), [(0, 0, 1), (0, 1, 1)], line_width=10)
    l.opacity, l.tint_factor, l.tint_color = 0.5, 0.25, (1.0, 0.5, 0.0)
    l.location = (1.0, 2.0, 3.0)


def _old_remove(g):
    f = g.layers["Ink"].frames[0]
    f.strokes.remove(f.strokes[0])


OLD_OPS = [_old_points, _old_values, _old_layer, _old_remove]


def make_old():
    """In Blender 4.2."""
    L.fresh_scene()
    g = D.grease_pencils.new("Pen")
    f = g.layers.new("Ink").frames.new(1)
    _old_stroke(f, [(0, 0, 0), (1, 0, 0), (2, 0, 0)], line_width=30)
    _old_stroke(f, [(0, 1, 0), (1, 1, 0)], line_width=20)
    for name in ("Line", "Other"):
        m = D.materials.new(name)
        D.materials.create_gpencil_data(m)
        g.materials.append(m)
    bpy.context.scene.collection.objects.link(D.objects.new("Pen", g))
    L.track_all()
    L.tick_like("baseline")
    kept = [g.copy()]
    for i, fn in enumerate(OLD_OPS):
        fn(g)
        g.update_tag()
        bpy.context.view_layer.update()
        L.tick_like(f"step {i}")
        kept.append(g.copy())
    n = len(runtime.history_of(D.objects["Pen"]).entries)
    assert n == len(OLD_OPS), n
    for i, k in enumerate(kept):
        bpy.context.scene.collection.objects.link(D.objects.new(f"State {i}", k))
    SETTINGS.save_mode = "EMBED"
    os.makedirs(FIX, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(FIX, "gp_4.2.blend"), compress=True)


def _pen():
    return json.loads(json.dumps(adapters._gp_record(D.objects["Pen"].data)))


def _said() -> bool:
    return any(t == TXT_GP_OTHER for _s, t in runtime.warnings_for(bpy.context, D.objects["Pen"]))


def _nothing_failed(where):
    """No restore said it failed; if one did, which Grease Pencil datablocks there are and their ids."""
    bad = [x for x in log._LINES if "could not" in x]
    assert not bad, (where, bad, [(c, d.name, d.get(idmap.UID_PROP), d.users) for c in adapters.loose._GP_COLLS
                                  for d in getattr(D, c, ())])


def _go(h, pos):
    """Jump, then let Hindsight look at the file: a jump is not a change."""
    n = len(h.entries)
    runtime._goto_history(h, pos, True)
    datarec_resolve()
    got = _pen()
    L.tick_like("look")
    assert len(h.entries) == n and h.cursor == pos, (pos, h.cursor, n, len(h.entries), str(vars(h.entries[-1]) if hasattr(h.entries[-1], "__dict__") else h.entries[-1])[:600])
    _nothing_failed(pos)
    return got


def _open_4_2():
    H.fresh()
    prefs.FORCE["record_scope"] = "EVERYTHING"
    log._LINES.clear()
    log.forget()
    bpy.ops.wm.open_mainfile(filepath=os.path.join(FIX, "gp_4.2.blend"))


def test_made_in_4_2():
    """4.2 shows every step. Later Blenders can't make 4.2's strokes exactly: the drawing stays, and it is said."""
    _open_4_2()
    h, n = histories()["Pen"], len(OLD_OPS)
    want = [json.loads(json.dumps(adapters._gp_record(D.objects[f"State {i}"].data))) for i in range(n + 1)]
    assert all(a != b for a, b in zip(want, want[1:])) and len(h.entries) >= n, len(h.entries)
    old = bpy.app.version < (4, 3)
    opened = _pen()
    _same_drawing(opened, want[n], "as opened")
    for pos in [*range(n - 1, -1, -1), *range(n + 1)]:
        _same_drawing(_go(h, pos), want[pos] if old else opened, f"step {pos}")
        assert _said() != old, pos
    if old:
        return
    g = D.objects["Pen"].data                   # a step made here: thickness, opacity, stroke times, a moved layer
    a = g.layers[0].frames[0].drawing.attributes
    for name, kind, domain in (("radius", "FLOAT", "POINT"), ("opacity", "FLOAT", "POINT"),
                               ("delta_time", "FLOAT", "POINT"), ("init_time", "FLOAT", "CURVE")):
        x = a.get(name) or a.new(name, kind, domain)
        x.data.foreach_set("value", [0.25 * (i + 1) for i in range(len(x.data))])
    g.layers[0].translation = (1.0, 2.0, 3.0)
    g.update_tag()
    bpy.context.view_layer.update()
    L.tick_like("here")
    here, last = _pen(), h.cursor
    assert here != opened and last > n, (last, n)
    for pos in (0, last, n - 1, last):
        _same_drawing(_go(h, pos), here, f"step {pos} after one made here")
        assert _said() == (pos != last), pos


def test_made_in_4_2_deleted_saved_and_brought_back():
    """The object's strokes are in the file only as 4.2 recorded them: brought back, it has its drawing."""
    _open_4_2()
    L.tick_like("look")
    opened, n = _pen(), len(histories()["Pen"].entries)
    with bpy.context.temp_override(selected_objects=[D.objects["Pen"]]):
        bpy.ops.object.delete()
    L.tick_like("Delete")
    assert "Pen" not in D.objects
    SETTINGS.save_mode = "EMBED"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = os.path.join(tmp, "deleted.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        H.fresh()
        bpy.ops.wm.open_mainfile(filepath=path)
        assert "Pen" not in D.objects
        groups = globaltl.global_groups(runtime.reg(), runtime._visible_uids())
        steps = len(groups)
        runtime.global_goto(bpy.context, steps - 1)
        datarec_resolve()
        _nothing_failed("brought back")
        assert "Pen" in D.objects and D.objects["Pen"].data is not None, (steps, [str(g)[:120] for g in groups], list(D.objects))
        _same_drawing(_pen(), opened, "brought back")
        assert len(histories()["Pen"].entries) == n, (n, len(histories()["Pen"].entries))
        H.fresh()                               # lets go of the file before its folder goes


def test_an_older_inventory_takes_no_strokes():
    """4.5's grease_pencils are annotations: a list of those doesn't say which strokes 5.x had."""
    from hindsight.bl.adapters.loose import _listed
    if hasattr(D, "annotations"):
        assert not _listed("grease_pencils", ["@grease_pencils"])
    for k in ("grease_pencils", "grease_pencils_v3", "annotations"):
        assert _listed(k, ["@grease_pencils", "@annotations"]) and _listed(k, ["@grease_pencils", "@grease_pencils_v3"])


def _same_drawing(got, want, where):
    if isinstance(want, dict) and isinstance(got, dict):
        assert got.keys() == want.keys(), (where, "has", sorted(got), "want", sorted(want))
        for k in want:
            _same_drawing(got[k], want[k], f"{where} / {k}")
    elif isinstance(want, list) and isinstance(got, list):
        assert len(got) == len(want), (where, got, want)
        for i, (a, b) in enumerate(zip(got, want)):
            _same_drawing(a, b, f"{where} / {i}")
    elif isinstance(want, float) and isinstance(got, float):
        assert abs(got - want) < 1e-5, (where, got, want)
    else:
        assert got == want, (where, got, want)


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
    log._LINES.clear()
    for whose, h in histories().items():
        states = want["states"][whose]
        n = len(states) - 1
        assert h is not None and len(h.entries) >= n, (whose, h and len(h.entries), n)
        assert read()[whose] == states[-1], ("as opened", whose, read()[whose], states[-1])
        for pos in [*range(n, -1, -1), *range(n + 1)]:
            runtime._goto_history(h, pos, True)
            datarec_resolve()
            assert read()[whose] == states[pos], (whose, pos, read()[whose], states[pos])
            bad = [x for x in log._LINES if "could not" in x]
            assert not bad, (whose, pos, bad)


def _test(path):
    def t():
        opens(path)
    t.__name__ = "test_made_in_" + os.path.basename(path)[3:-6].replace(".", "_")
    return t


TESTS = [_test(p) for p in sorted(glob.glob(os.path.join(FIX, "gp_*.blend"))) if not p.endswith("gp_4.2.blend")]

if __name__ == "__main__":
    if "make" in sys.argv:
        make_old() if bpy.app.version < (4, 3) else make()
    else:
        assert TESTS, "tests/fixtures/other_blender has no files"
        H.run(test_made_in_4_2)
        H.run(test_made_in_4_2_deleted_saved_and_brought_back)
        H.run(test_an_older_inventory_takes_no_strokes)
        if hasattr(D, "grease_pencils_v3") or hasattr(D, "annotations"):
            for t in TESTS:
                H.run(t)
        else:
            print("Blender 4.2 has the older Grease Pencil and opens neither of the newer files")
        H.finish()
