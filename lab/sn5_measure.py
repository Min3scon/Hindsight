"""Measurement: five trims with every tick, update and commit noted; then Multires after Dyntopo and Expand."""
import time

import bpy
import numpy as np

import common as C

LOG = []


def note(*a):
    LOG.append("%.3f %s" % (time.time() % 1000, " ".join(str(x) for x in a)))


def ops():
    o = bpy.context.window_manager.operators
    return (len(o), o[-1].bl_idname if len(o) else None)


def wrap(rt, dr):
    commit, dirty, dep = rt.commit, rt._commit_dirty, rt._on_depsgraph
    last = [None]

    def mark(then):
        return "same" if dr._ops_marker() == then else "NEW"

    def w_commit(obj, *a, **k):
        uid = rt.obj_uid(obj) if obj else None
        pre = (uid in rt._STROKE_SEEN, mark(rt._OPS_THEN[0]), ops())
        r = commit(obj, *a, **k)
        note("COMMIT stroked/marker/last", pre, "->", type(r).__name__, r.meta.get("label") if hasattr(r, "meta") else r, sorted(k))
        return r

    def w_dirty(wait):
        o = (dr._ops_marker(), bool(rt._DIRTY))
        if o != last[0]:
            note("tick dirty", len(rt._DIRTY), "seen", len(rt._STROKE_SEEN), "marker", mark(rt._OPS_THEN[0]), ops())
        dirty(wait)
        last[0] = (dr._ops_marker(), bool(rt._DIRTY))

    def w_dep(scene, dg=None):
        n = len(rt._DIRTY)
        dep(scene, dg)
        if len(rt._DIRTY) > n:
            note("update made it dirty; seen", len(rt._STROKE_SEEN), "marker", mark(rt._OPS_THEN[0]), ops())
    rt.commit, rt._commit_dirty, rt._on_depsgraph = w_commit, w_dirty, w_dep


def co(ob):
    a = np.empty(len(ob.data.vertices) * 3, "f")
    ob.data.vertices.foreach_get("co", a)
    return a


def run(d):
    rt, dr = C.mod("runtime"), C.mod("datarec")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    ob = C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)

    def op(o, *run, **kw):
        with d.override():
            return o(*(run or ("EXEC_DEFAULT",)), True, **kw)

    def names():
        h = rt.history_of(ob)
        return [e.meta["label"] for e in h.entries] if h else []

    def started(o):
        reg = d.view3d()[2]
        d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
        yield 0.2
        op(o, "INVOKE_DEFAULT")

    op(bpy.ops.object.mode_set, mode="SCULPT")
    yield 0.6
    yield from C.real_stroke(d, 0)
    op(bpy.ops.sculpt.mask_from_cavity)
    yield 0.8
    wrap(rt, dr)
    for k in range(5):
        yield from C.real_stroke(d, k)
        yield 0.3
        LOG.clear()
        old, n = len(names()), len(ob.data.vertices)
        yield from started(bpy.ops.sculpt.trim_box_gesture)
        yield 0.1
        reg = d.view3d()[2]
        yield from d.drag(reg, [(reg.width * (0.42 + 0.04 * k + 0.002 * i), reg.height * (0.5 + 0.02 * i)) for i in range(14)], step_wait=0.03)
        yield 0.8
        d.note(f"trim{k}", f"{names()[old:]} verts {n}->{len(ob.data.vertices)} | " + " | ".join(LOG)[:1100])
    op(bpy.ops.paint.mask_flood_fill, mode="VALUE", value=0.0)
    yield 0.6
    for what in ("plain", "after Dyntopo", "after Dyntopo and Expand"):
        op(bpy.ops.object.mode_set, mode="OBJECT")
        ob = C.fresh_sphere(d, segments=48, rings=24)
        C.frame_view(d)
        yield 0.5
        op(bpy.ops.object.mode_set, mode="SCULPT")
        yield 0.5
        if what != "plain":
            op(bpy.ops.sculpt.dynamic_topology_toggle)
            yield 0.6
            yield from C.real_stroke(d, 0)
            op(bpy.ops.sculpt.dynamic_topology_toggle)
            yield 0.8
        if "Expand" in what:
            yield from started(bpy.ops.sculpt.expand)
            reg = d.view3d()[2]
            x, y = reg.x + reg.width // 2, reg.y + reg.height // 2
            for i in range(8):
                d.ev("MOUSEMOVE", x=x + 12 * i, y=y)
                yield 0.05
            d.ev("LEFTMOUSE", "PRESS", x=x + 90, y=y)
            yield 0.05
            d.ev("LEFTMOUSE", "RELEASE", x=x + 90, y=y)
            yield 0.6
        op(bpy.ops.object.mode_set, mode="OBJECT")
        md = ob.modifiers.new("Multires", "MULTIRES")
        op(bpy.ops.object.multires_subdivide, modifier=md.name)
        yield 0.8

        def shape():
            e = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
            a = np.empty(len(e.data.vertices) * 3, "f")
            e.data.vertices.foreach_get("co", a)
            return a
        a, old = shape(), len(names())
        op(bpy.ops.object.mode_set, mode="SCULPT")
        yield 0.6
        yield from C.real_stroke(d, 0)
        yield from C.real_stroke(d, 1)
        op(bpy.ops.object.mode_set, mode="OBJECT")
        yield 1.0
        b = shape()
        d.note(f"multires {what}", f"levels {md.total_levels} moved {float(np.abs(a - b).max()) if len(a) == len(b) else 'other size'} "
               f"steps {names()[old:]} of {len(names())} before {names()[:old][-4:]}")
    d.check("ran to the end", True, "")
