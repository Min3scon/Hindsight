"""Throwaway: Dyntopo sessions, one per run (--arg case=...). Every new step's mesh is noted, then the slider goes over all."""
import hashlib
import os
import tempfile

import bpy

import common as C

FILE = os.path.join(tempfile.gettempdir(), "dyn_visits.blend")


class T:
    def __init__(self, d):
        self.d, self.want, self.ob = d, [], None


def rt():
    return C.mod("runtime")


def labels(ob):
    h = rt().history_of(ob)
    return [e.load().label for e in h.entries] if h is not None else []


def cur(ob):
    h = rt().history_of(ob)
    return h.cursor if h is not None else 0


def S(d, ob):
    with d.override():
        if ob.mode == "SCULPT" and ob.use_dynamic_topology_sculpting:
            bpy.ops.ed.flush_edits()
    me = ob.data
    co = [tuple(round(x, 4) + 0.0 for x in v.co) for v in me.vertices]
    fs = [tuple(p.vertices) for p in me.polygons]
    shape = (sorted(co), sorted(tuple(sorted(co[i] for i in f)) for f in fs))
    keys = [(k.name, [tuple(round(x, 4) for x in p.co) for p in k.data]) for k in me.shape_keys.key_blocks] if me.shape_keys else []
    h = lambda x: hashlib.sha1(repr(x).encode()).hexdigest()[:8]
    return (len(co), len(fs), h(shape), h((co, fs)), h(keys))


def push(d, text):
    with d.override():
        bpy.ops.ed.undo_push(message=text)


def mode(d, m):
    C.set_mode(d, m)
    push(d, m)


def toggle(d, size=4.0):
    with d.override():
        r = bpy.ops.sculpt.dynamic_topology_toggle()
        ts = bpy.context.scene.tool_settings.sculpt
        ts.detail_type_method = "RELATIVE"
        ts.detail_size = size
    push(d, "Dyntopo")
    return r


def active(d, ob):
    with d.override():
        for o in bpy.context.view_layer.objects:
            o.select_set(o == ob)
        bpy.context.view_layer.objects.active = ob


def note(t):
    """A new step: the mesh it must lead to is the mesh now."""
    n = len(labels(t.ob))
    while len(t.want) < n:
        t.want.append(None)
    if n and len(t.want) == n:
        t.want.append(S(t.d, t.ob))


def strokes(t, *ks):
    for k in ks:
        yield from C.real_stroke(t.d, k)
        yield 0.5
        note(t)


def walk(t, steps=None, tag=""):
    d, ob = t.d, t.ob
    ls = labels(ob)
    if steps is not None:
        d.check(tag + "steps", ls == steps, ls)
    n = len(ls)
    bad = []
    for pos in ([n] if n else []) + list(range(n)) + list(range(n, -1, -1)) + ([n] if n else []):
        yield from C.drag_slider_to(d, pos)
        yield 0.6
        got, want = S(d, ob), t.want[pos] if pos < len(t.want) else None
        if cur(ob) != pos:
            bad.append((pos, "cursor", cur(ob)))
        elif want is None:
            bad.append((pos, "no mesh noted"))
        elif got != want:
            what = "SHAPE" if got[:3] != want[:3] else "KEYS" if got[4] != want[4] else "order only"
            bad.append((pos, what, got, want))
    d.check(tag + "slider over every position", not bad, (ls, bad[:4]))
    d.check(tag + "nothing left behind", labels(ob) == ls and not rt()._PAUSED, (labels(ob), rt()._PAUSED))


def start(t, name="Blob"):
    t.ob = C.fresh_sphere(t.d, name=name, segments=32, rings=16) or bpy.context.view_layer.objects.active
    push(t.d, "Add")
    C.frame_view(t.d)
    yield 0.8
    t.want = [S(t.d, t.ob)]


def c_first(t):
    yield from start(t)
    mode(t.d, "SCULPT"); yield 0.6
    toggle(t.d); yield 0.8
    yield from strokes(t, 0, 1)
    mode(t.d, "OBJECT"); yield 1.0
    note(t)
    yield from walk(t, ["Dyntopo"])


def c_ctrlz(t):
    d = t.d
    yield from c_ctrlz_start(t)
    first, rows = t.want[0], []

    def row(what):
        ob = t.ob = bpy.context.view_layer.objects.active
        s = S(d, ob)
        rows.append((what, ob.mode, bool(ob.use_dynamic_topology_sculpting), s[:2], s[:3] == first[:3], labels(ob), cur(ob),
                     len(rt()._PAUSED)))
    row("start")
    win, area, reg, ui, space = d.view3d()
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2
    for k in range(6):
        if t.ob.mode == "OBJECT":
            break
        d.key("Z", ctrl=True, x=cx, y=cy)
        yield float(d.spec["args"].get("wait", 1.0))
        row(f"undo{k + 1}")
    for r in rows:
        d.log("ROW", r)
    d.note("rows", rows)
    d.check("Ctrl+Z: the first mesh is back", rows[-1][4], rows[-1])
    if t.ob.mode != "OBJECT":
        mode(d, "OBJECT")
    yield 1.0
    row("object")
    d.check("Ctrl+Z: no step nobody made", rows[-1][5] == [] and not rt()._PAUSED, rows[-1])


def c_ctrlz_start(t):
    yield from start(t)
    mode(t.d, "SCULPT"); yield 0.6
    toggle(t.d); yield 0.8
    yield from strokes(t, 0, 1)


def c_two(t):
    d = t.d
    lock = d.spec["args"].get("lock", "1") == "1"
    yield from start(t, "A")
    bpy.context.scene.tool_settings.lock_object_mode = lock
    with d.override():
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1.2, location=(6, 0, 0))
        b = bpy.context.active_object
        b.name = "B"
    push(d, "Add")
    ta, tb = t, T(d)
    tb.ob, tb.want = b, [S(d, b)]
    for x in (ta, tb, ta):
        if lock and bpy.context.object.mode != "OBJECT":
            mode(d, "OBJECT")
            yield 0.6
        active(d, x.ob)
        C.frame_view(d)
        push(d, "Select")
        yield 0.6
        if x.ob.mode != "SCULPT":
            mode(d, "SCULPT"); yield 0.6
        if not x.ob.use_dynamic_topology_sculpting:
            toggle(d); yield 0.8
        yield from strokes(x, 0)
        note(ta); note(tb)
    for x in (ta, tb):
        active(d, x.ob)
        yield 0.5
        if x.ob.mode != "OBJECT":
            mode(d, "OBJECT")
        yield 1.0
        note(ta); note(tb)
    for x in (ta, tb):
        active(d, x.ob)
        C.frame_view(d)
        yield 0.8
        yield from walk(x, None, x.ob.name + ": ")
        d.check(x.ob.name + ": only visits", labels(x.ob) and set(labels(x.ob)) == {"Dyntopo"}, labels(x.ob))


def c_sym(t):
    d = t.d
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    toggle(d)
    t.ob.data.use_mirror_x = True
    yield 0.8
    yield from strokes(t, 0)
    ts = bpy.context.scene.tool_settings.sculpt
    ts.detail_size = 9.0
    yield from strokes(t, 1)
    n = len(t.ob.data.polygons)
    with d.override():
        ts.detail_type_method = "CONSTANT"
        ts.constant_detail_resolution = 12.0
        r = bpy.ops.sculpt.detail_flood_fill()
        push(d, "Flood fill")
    yield 1.0
    note(t)
    yield from strokes(t, 2)
    with d.override():
        with __import__("contextlib").suppress(Exception):
            d.log("symmetrize", bpy.ops.sculpt.symmetrize())
            push(d, "Symmetrize")
    yield 1.0
    s = S(d, t.ob)
    d.check("flood fill changed it", s[1] != n, (r, n, s))
    mode(d, "OBJECT"); yield 1.0
    note(t)
    yield from walk(t, ["Dyntopo"])


def c_onoff(t):
    d = t.d
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    yield from strokes(t, 0)
    toggle(d); yield 1.0
    note(t)
    yield from strokes(t, 1, 2)
    toggle(d); yield 0.8
    yield from strokes(t, 3)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    ls = labels(t.ob)
    d.check("visit, stroke, stroke, visit", len(ls) == 4 and ls[0] == ls[3] == "Dyntopo", ls)
    yield from walk(t)


def c_save(t):
    d = t.d
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    yield from strokes(t, 0)
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=FILE)
    yield 1.0
    note(t)
    yield from strokes(t, 1)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    d.check("saved in the middle: two steps", labels(t.ob) == ["Dyntopo", "Dyntopo"], labels(t.ob))
    with d.override():
        bpy.ops.wm.save_mainfile()
    yield 1.0
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=FILE)
    yield 2.0
    t.ob = bpy.context.view_layer.objects.active
    yield from walk(t, ["Dyntopo", "Dyntopo"])


def c_limit(t):
    d = t.d
    rt().DYNTOPO_TRIS_MAX = 5000
    C.mod("prefs").get_prefs().record_dyntopo = True
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    note(t)
    for k in range(4):
        yield from strokes(t, k)
        d.log("LIMIT", k, S(d, t.ob)[:2], labels(t.ob))
    mode(d, "OBJECT"); yield 1.0
    note(t)
    left = S(d, t.ob)
    d.note("left", left)
    yield from walk(t)


def c_recsw(t):
    d = t.d
    p = C.mod("prefs").get_prefs()
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    for k, on in enumerate((False, True, False)):
        p.record_dyntopo = on
        yield 0.5
        note(t)
        yield from strokes(t, k)
        d.log("SWITCH", on, labels(t.ob))
    mode(d, "OBJECT"); yield 1.0
    note(t)
    yield from walk(t)


def c_keys(t):
    d = t.d
    yield from start(t)
    with d.override():
        t.ob.shape_key_add(name="Basis")
        k = t.ob.shape_key_add(name="Up")
        for p in k.data:
            p.co.z += 0.5
    push(d, "Keys")
    yield 0.6
    t.want = [S(d, t.ob)]
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    yield from strokes(t, 0, 1)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    yield from walk(t)


def c_linked(t):
    d = t.d
    yield from start(t)
    b = t.ob.copy()
    bpy.context.scene.collection.objects.link(b)
    b.location.x = 6
    push(d, "Linked copy")
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    yield from strokes(t, 0, 1)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    active(d, b); yield 1.0
    active(d, t.ob); yield 0.6
    yield from walk(t, ["Dyntopo"])


def c_multires(t):
    d = t.d
    yield from start(t)
    with d.override():
        t.ob.modifiers.new("Multires", "MULTIRES")
        bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
    push(d, "Multires")
    mode(d, "SCULPT"); yield 0.6
    try:
        d.log("toggle", toggle(d))
    except RuntimeError as e:
        d.log("toggle refused", str(e)[:200])
    yield 0.8
    d.log("dyntopo on", t.ob.use_dynamic_topology_sculpting)
    yield from strokes(t, 0)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    yield from walk(t)


def c_remesh(t):
    d = t.d
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    yield from strokes(t, 0)
    toggle(d)
    t.ob.data.remesh_voxel_size = 0.12
    with d.override():
        bpy.ops.object.voxel_remesh()
    push(d, "Remesh")
    yield 1.5
    note(t)
    yield from strokes(t, 1)
    toggle(d); yield 0.8
    yield from strokes(t, 2)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    yield from walk(t)


def c_addon(t):
    d = t.d
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    toggle(d); yield 0.8
    yield from strokes(t, 0)
    with d.override():
        bpy.ops.object.mode_set(mode="OBJECT")
        for v in t.ob.data.vertices:
            v.co.z *= 1.5
        t.ob.data.update()
        bpy.ops.object.mode_set(mode="SCULPT")
        if not t.ob.use_dynamic_topology_sculpting:
            bpy.ops.sculpt.dynamic_topology_toggle()
    yield 1.0
    note(t)
    yield from strokes(t, 1)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    yield from walk(t)


def c_pause(t):
    d = t.d
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    yield from strokes(t, 0)
    with d.override():
        rt().turn_off(bpy.context, t.ob)
    yield 0.5
    toggle(d); yield 0.8
    yield from strokes(t, 1)
    with d.override():
        rt().turn_on(bpy.context, t.ob)
    yield 1.0
    note(t)
    d.check("resumed with Dyntopo on: the stroke is a step", len(labels(t.ob)) == 2, labels(t.ob))
    yield from strokes(t, 2)
    mode(d, "OBJECT"); yield 1.0
    note(t)
    d.check("then the rest of the visit", len(labels(t.ob)) == 3, labels(t.ob))
    yield from walk(t)


def c_kill1(t):
    d = t.d
    yield from start(t)
    mode(d, "SCULPT"); yield 0.6
    yield from strokes(t, 0)
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=FILE)
    yield 1.0
    toggle(d); yield 0.8
    yield from strokes(t, 1)
    d.log("KILL", labels(t.ob), t.want)
    with open(FILE + ".txt", "w") as f:
        f.write(repr(t.want))
    yield 6.0
    os.kill(os.getpid(), 9)


def c_kill2(t):
    d = t.d
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=FILE)
    yield 3.0
    t.ob = bpy.context.view_layer.objects.active
    t.want = eval(open(FILE + ".txt").read())
    d.check("the saved step is there", labels(t.ob)[:1] == ["Draw"] or len(labels(t.ob)) == 1, labels(t.ob))
    yield from walk(t)


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    p = C.mod("prefs").get_prefs()
    p.record_dyntopo = False
    p.record_scope = "EVERYTHING"
    t = T(d)
    yield from globals()["c_" + d.spec["args"]["case"]](t)
    d.check("no error in the console", "Traceback" not in d.console(), d.console()[-300:] if "Traceback" in d.console() else "")
