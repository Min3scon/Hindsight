"""Dyntopo as the first thing done to an object, Record Dyntopo off (the default) (#579).

The clicks of the issue: no steps yet, Dyntopo on, two real strokes, Object Mode, G X 1. The visit and the move are
two steps, and the start of the slider is the mesh from before the strokes. Then twice a visit that leaves nothing:
Dyntopo only switched on and off on a mesh of triangles, and everything taken back with Ctrl+Z.

Last, rows of clicks with Ctrl+Z and Ctrl+Shift+Z in and after visits, first in Blender without the add-on, then with
it: while the visit runs each key ends at the same mode, Dyntopo on or off, mesh and place; after it one key is one step
of the list, to that step's mesh and place. The list keeps every step. Only these:
--arg part=undo.
"""

import hashlib

import addon_utils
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


# S Sculpt Mode, O Object Mode, D Dyntopo on or off, 1 a stroke, m a move, f a mesh filter, y Symmetrize, u Ctrl+Z,
# r Ctrl+Shift+Z
ROWS = {
    "a second visit": "SD11OS1" + "ur" + "u" * 7 + "r" * 7,
    "in the first visit": "SD11" + "uurr" + "uuuu" + "rrrr",
    "one stroke": "SD1" + "uruu" + "rr",
    "a filter and Symmetrize": "SDfy" + "uu" + "rr",      # no stroke: the first Ctrl+Z reads the mesh once
    "right after Object Mode": "SD11O" + "u" * 5 + "r" * 5,
    "Sculpt Mode again": "SD11OS" + "uurr",
    "a stroke before": "S1D11OS1" + "u" * 8 + "r" * 8,
    "a stroke after": "SD11D1" + "u" * 6 + "r" * 6,
    "a move after": "SD11Om" + "u" * 6 + "r" * 6,
}
PLAYS = [("own history", False, False, tuple(ROWS)),
         ("Record Dyntopo on", True, False, ("a second visit", "in the first visit", "a stroke before", "a stroke after")),
         ("Global history", False, True, ("a second visit", "a stroke before", "a move after"))]


def _shape(d):
    """The mesh, whatever the order of its points."""
    with d.override():
        ob = bpy.context.active_object
        if ob is None:                       # Global history: undone past the making of the object
            return None
        if ob.mode == "SCULPT" and ob.use_dynamic_topology_sculpting:
            bpy.ops.ed.flush_edits()
        me = ob.data
        co = sorted(tuple(round(x, 5) for x in v.co) for v in me.vertices)
        return len(co), len(me.polygons), hashlib.sha1(repr(co).encode()).hexdigest()[:12]


def _play(d, clicks, look, out):
    """Generator: the clicks on a new sphere. out gets (mode, Dyntopo, number of the mesh, place) after each and what
    look returns. The meshes are numbered as the clicks made them, one that only Ctrl+Z or redo shows is -1."""
    win, area, reg, ui, space = d.view3d()
    ob = C.fresh_sphere(d, segments=32, rings=16)
    ts = bpy.context.scene.tool_settings.sculpt
    ts.detail_type_method, ts.detail_size = "RELATIVE", 4.0
    for _ in range(4):                       # a key too many stays at this sphere
        _push(d, "Add")
    C.frame_view(d)
    d._warmed = False                        # a new object can eat the first press too
    yield 0.4
    seen = _shape(d)
    shapes, strokes = [seen], 0
    for c in clicks:
        if c == "1":
            yield from C.real_stroke(d, strokes)
            strokes += 1
            d.check("the stroke changed the mesh", _shape(d) != seen, clicks)
        elif c == "f":                       # started from the menu, then the mouse dragged and let go
            x, y = reg.x + reg.width // 2, reg.y + reg.height // 2
            d.ev("MOUSEMOVE", x=x, y=y)
            with d.override():
                bpy.ops.sculpt.mesh_filter("INVOKE_DEFAULT", True, type="RANDOM", strength=1.0)
            for i in range(1, 9):
                yield 0.03
                d.ev("MOUSEMOVE", x=x + 20 * i, y=y)
            d.ev("LEFTMOUSE", "RELEASE", x=x + 160, y=y)
        elif c in "ur":
            d.key("Z", ctrl=True, shift=c == "r", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
        else:
            with d.override():               # True: with its undo step, as from the menu
                if c == "D":
                    bpy.ops.sculpt.dynamic_topology_toggle("EXEC_DEFAULT", True)
                elif c == "y":
                    bpy.ops.sculpt.symmetrize("EXEC_DEFAULT", True)
                elif c == "m":
                    bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(1, 0, 0))
                else:
                    bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode={"S": "SCULPT", "O": "OBJECT", "E": "EDIT"}[c])
        yield 0.7
        ob, shape = bpy.context.view_layer.objects.active, _shape(d)
        if c in "fy":
            d.check("the filter and Symmetrize changed the mesh", shape != seen, (clicks, c))
        seen = shape
        if ob is None:
            out.append((("NONE", False, -1, 0), look(ob)))
            continue
        if c not in "ur" and shape not in shapes:
            shapes.append(shape)
        out.append(((ob.mode, bool(ob.use_dynamic_topology_sculpting), shapes.index(shape) if shape in shapes else -1,
                     round(ob.location.x)), look(ob)))
    if ob is not None and ob.mode != "OBJECT":
        _mode(d, "OBJECT")
        yield 0.6


def _not_one_step(clicks, got, n):
    """The keys after a visit that lose or make a step: each has to move the place in the list by one, or stay at its end,
    and show the mesh and place the clicks made there. Global history goes back past the making of the object: judged up
    to there, the keys after it were wrong before #579 too."""
    made = {}
    for state, (pos, _names) in got[:n]:
        made.setdefault(pos, state[2:])
    bad = []
    for k in range(n, len(got)):
        (mode, *_), (was, _names) = got[k - 1]
        if mode == "NONE":
            break
        state, (pos, _names) = got[k]
        want = min(max(was + (1 if clicks[k] == "r" else -1), 0), got[n - 1][1][0])
        # in Object Mode Ctrl+Z is Blender's own: it can go back into Sculpt Mode only, at the same step
        moved = pos == want or mode == "OBJECT" and pos == was
        if not moved or state[2:] != made.get(pos, (0, 0)) and not (state[0] == "NONE" and pos not in made):
            bad.append((k, clicks[k], *state, pos, "wanted", want, made.get(pos)))
    return bad


def _undo_rows(d):
    addon_utils.disable(C.PKG)
    alone = {}
    for name, clicks in ROWS.items():
        yield from _play(d, clicks, lambda ob: None, alone.setdefault(name, []))
    addon_utils.enable(C.PKG)
    yield 1.0
    prefs = C.mod("prefs").get_prefs()
    prefs.record_scope = "EVERYTHING"

    def look(ob):
        i = C.info(d) or {}
        return i.get("pos", 0), _labels(ob)

    for what, record, use_global, names in PLAYS:
        prefs.record_dyntopo = record
        bpy.context.scene.hindsight.use_global = use_global
        for name in names:
            got, clicks = [], ROWS[name]
            yield from _play(d, clicks, look, got)
            n = min(clicks.index("u"), clicks.index("r"))
            table = [(c, *a[0], *b[0], *b[1]) for c, a, b in zip(clicks, alone[name], got)]
            d.note(f"{what}, {name}", table)
            if record:                       # each stroke is a step: Ctrl+Z goes through them, not through the modes
                d.check(f"{what}, {name}: each key at most one step, to a mesh it had",
                        all(abs(b[1][0] - a[1][0]) <= 1 and b[0][2] >= 0 for a, b in zip(got, got[1:])), table)
            elif not (got[n - 1][0][1] and clicks[n - 1] in "1fy"):
                # the visit is left and a step of the list: until #579 was done these rows went through its strokes
                bad = _not_one_step(clicks, got, n)
                d.check(f"{what}, {name}: after the visit one key is one step of the list", not bad, (bad, table))
            else:                            # the visit runs: its strokes are in Blender's undo only. From Blender 5.2 on
                #                              the second one too: Dyntopo is on again with Sculpt Mode
                d.check(f"{what}, {name}: each key as in Blender alone",
                        [a[0] for a in alone[name]] == [b[0] for b in got],
                        [(k, *t) for k, t in enumerate(table) if t[1:5] != t[5:9]])
            if use_global:                   # also past the making of the object, where other objects are active
                d.check(f"{what}, {name}: no Ctrl+Z goes forward, no redo back, and all redone is the last place",
                        all((b[1][0] - a[1][0]) * (1 if c == "r" else -1) >= 0
                            for c, a, b in zip(clicks[n:], got[n - 1:], got[n:])) and got[-1][1][0] == got[n - 1][1][0], table)
            gone = next((k for k in range(n, len(got)) if use_global and got[k][0][0] == "NONE"), len(got))
            d.check(f"{what}, {name}: Ctrl+Z and redo keep the list, and all redone is the last step",
                    all(b[1][1] == got[n - 1][1][1] for b in got[n:gone] if b[0][0] != "NONE") and (got[-1][0] != got[n - 1][0]
                                                                          or got[-1][1] == got[n - 1][1]),
                    [b[1] for b in got[n - 1:]])
    prefs.record_dyntopo = False
    bpy.context.scene.hindsight.use_global = False


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    if d.args.get("part") != "undo":
        yield from _first(d)
    yield from _undo_rows(d)
    d.check("no error in the console", "Traceback" not in d.console(), d.console()[-600:])


def _first(d):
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
    d.check("a stroke marks the visit as changed: Ctrl+Z needn't read the mesh", len(C.mod("runtime")._DYN_STROKED) == 1,
            list(C.mod("runtime")._DYN_STROKED))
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
