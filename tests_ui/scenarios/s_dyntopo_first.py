"""Dyntopo as the first thing done to an object, Record Dyntopo off (the default) (#579).

The clicks of the issue: no steps yet, Dyntopo on, two real strokes, Object Mode, G X 1. The visit and the move are
two steps, and the start of the slider is the mesh from before the strokes. Then twice a visit that leaves nothing:
Dyntopo only switched on and off on a mesh of triangles, and everything taken back with Ctrl+Z.
"""

import bpy

import common as C


def _labels(ob):
    h = C.mod("runtime").history_of(ob)
    return [e.load().label for e in h.entries] if h is not None else []


def _push(d, text):
    """A click ends with an undo step, the same operator called by a script doesn't: without it Ctrl+Z goes back past
    this object, and Blender 4.2 crashed there (with the add-on from before #579 too)."""
    with d.override():
        bpy.ops.ed.undo_push(message=text)


def _mode(d, mode):
    C.set_mode(d, mode)
    _push(d, mode)


def _toggle(d):
    with d.override():
        bpy.ops.sculpt.dynamic_topology_toggle()
        ts = bpy.context.scene.tool_settings.sculpt
        ts.detail_type_method = "RELATIVE"
        ts.detail_size = 4.0
    _push(d, "Dyntopo on")


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    prefs = C.mod("prefs").get_prefs()
    prefs.record_dyntopo = False
    prefs.record_scope = "EVERYTHING"
    win, area, reg, ui, space = d.view3d()
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2

    # 1. the clicks of the issue
    ob = C.fresh_sphere(d, segments=32, rings=16) or bpy.context.view_layer.objects.active
    _push(d, "Add")
    C.frame_view(d)
    yield 0.6
    before = C.dyntopo_state(d)
    _mode(d, "SCULPT")
    yield 0.6
    _toggle(d)
    yield 0.8
    for k in range(2):
        yield from C.real_stroke(d, k)
        yield 0.4
    d.check("no step while the visit goes on", _labels(ob) == [], _labels(ob))
    _mode(d, "OBJECT")
    yield 1.0
    after = C.dyntopo_state(d)
    d.check("the strokes changed the mesh", after[1] > before[1], (before, after))
    d.check("Object Mode: the visit is one step", _labels(ob) == ["Dyntopo"], _labels(ob))
    x = ob.location.x
    d.ev("MOUSEMOVE", x=cx, y=cy)
    d.key("G", x=cx, y=cy)
    yield 0.2
    C.type_text(d, "x1")
    d.key("RET")
    yield 1.0
    d.check("G X 1 is the second step", _labels(ob) == ["Dyntopo", "Move"] and abs(ob.location.x - x - 1) < 1e-4,
            (_labels(ob), ob.location.x))
    for pos in (1, 0, 1, 2, 0, 2):
        yield from C.drag_slider_to(d, pos)
        yield 0.6
        got, dx = C.dyntopo_state(d), ob.location.x - x
        want = before if pos == 0 else after
        d.check(f"slider to {pos}: the mesh and the place of that step",
                C.info(d)["pos"] == pos and got == want and abs(dx - (pos == 2)) < 1e-4, (C.info(d), got, want, dx))

    # 2. only looked: Dyntopo on and off without a stroke
    with d.override():
        bpy.data.objects.remove(ob)
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4, radius=1.2)
        ob = bpy.context.active_object
    _push(d, "Add")
    yield 0.6
    before = C.dyntopo_state(d)
    _mode(d, "SCULPT")
    yield 0.6
    _toggle(d)
    yield 0.8
    _mode(d, "OBJECT")
    yield 1.0
    got = C.dyntopo_state(d)
    # Blender 4.2 gives the vertices back in another order: that is another mesh for the steps after it
    d.check("Dyntopo on and off without a stroke: no step, unless Blender renumbered the vertices",
            _labels(ob) == ([] if got == before else ["Dyntopo"]) and got[:2] == before[:2],
            (_labels(ob), before, got))

    # 3. two strokes, and Ctrl+Z out of the visit
    with d.override():
        bpy.data.objects.remove(ob)
    ob = C.fresh_sphere(d, segments=32, rings=16) or bpy.context.view_layer.objects.active
    _push(d, "Add")
    yield 0.6
    before = C.dyntopo_state(d)
    _mode(d, "SCULPT")
    yield 0.6
    _toggle(d)
    yield 0.8
    for k in range(2):
        yield from C.real_stroke(d, k)
        yield 0.4
    n = 0
    stops = []
    # until Dyntopo is off and the mesh is the first one: Blender 5.2.6 stops once at the mesh cut into triangles, with
    # Dyntopo off, before that. The recorder's timer runs many times at each stop.
    while n < 8 and (C.dyntopo_state(d) != before or ob.mode == "SCULPT" and ob.use_dynamic_topology_sculpting):
        d.key("Z", ctrl=True, x=cx, y=cy)
        yield 1.0
        ob, n = bpy.context.view_layer.objects.active, n + 1
        stops.append((ob.mode, ob.use_dynamic_topology_sculpting, *C.dyntopo_state(d)[:2], _labels(ob)))
    d.note("ctrl_z", n)
    d.note("stops", stops)
    d.check("no Ctrl+Z on the way made a step", stops and all(x[4] == [] for x in stops), stops)
    got = C.dyntopo_state(d)
    d.check("Ctrl+Z takes Dyntopo and the strokes back", got == before, (n, before, got))
    if ob.mode != "OBJECT":
        _mode(d, "OBJECT")
    yield 1.0
    d.check("a visit taken back with Ctrl+Z is no step and nothing is held for it",
            _labels(ob) == [] and not C.mod("runtime")._PAUSED, (_labels(ob), C.mod("runtime")._PAUSED))
    d.check("no error in the console", "Traceback" not in d.console(), d.console()[-600:])
