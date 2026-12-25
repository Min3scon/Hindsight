"""#655: the slider dragged back over a change of mesh in Sculpt Mode, in a real window. A move of the slider never makes
a step and never takes one away, and every place shows the same meshes each time: with Link Object Data, the mesh list
and Make Single User, ten times back and forward, then in Edit Mode, in Object Mode and after a click in the list."""
import hashlib

import bpy
import numpy as np

import common as C


def _steps():
    rt = C.mod("runtime")
    return [(e.seq, e.target, hashlib.sha1(bytes(rt.step_payload(e)() or b"")).hexdigest()[:10])
            for h in rt.reg().histories.values() for e in h.entries]


def _shapes():
    out = {}
    for o in bpy.data.objects:
        if o.type == "MESH":
            if o.mode == "EDIT":
                o.update_from_editmode()
            co = np.empty(len(o.data.vertices) * 3, np.float32)     # (the add-on's own reader refuses Edit Mode)
            o.data.vertices.foreach_get("co", co)
            out[o.name] = o.data.name, len(o.data.vertices), hashlib.sha1(co.tobytes()).hexdigest()[:10]
    return out


def _op(d, op, **kw):
    with d.override():
        op("EXEC_DEFAULT", True, **kw)


def _click(d, *names):
    with d.override():
        for o in bpy.context.view_layer.objects:
            o.select_set(o.name in names)
        bpy.context.view_layer.objects.active = bpy.data.objects[names[-1]]


def _build(d, way):
    ball = C.fresh_sphere(d, "Ball", 32, 16)
    ball.location.x = 5
    _op(d, bpy.ops.mesh.primitive_monkey_add, size=2, location=(-5, 0, 0))
    bpy.context.view_layer.objects.active.name = "Head"
    yield 0.8
    _op(d, bpy.ops.object.duplicate_move_linked, TRANSFORM_OT_translate={"value": (5, 0, 0)})
    bpy.context.view_layer.objects.active.name = "Copy"
    C.frame_view(d)
    yield 0.8
    low = C.info(d)["pos"]
    C.set_mode(d, "SCULPT")
    yield 0.6
    yield from C.real_stroke(d, 0)
    C.set_mode(d, "OBJECT")
    yield 0.6
    if way == "link":
        _click(d, "Copy", "Ball")
        _op(d, bpy.ops.object.make_links_data, type="OBDATA")
    elif way == "list":
        bpy.data.objects["Copy"].data = bpy.data.objects["Ball"].data
    else:
        _op(d, bpy.ops.object.make_single_user, object=True, obdata=True)
    yield 0.8
    _click(d, "Copy")
    C.set_mode(d, "SCULPT")
    yield 0.6
    yield from C.real_stroke(d, 1)
    yield 0.5
    return low


def _walk(d, way):
    rt = C.mod("runtime")
    low = yield from _build(d, way)
    n, first, at, seen, bad = C.info(d)["len"], _steps(), C.info(d)["pos"], {}, []
    d.check(f"{way}: two strokes and a change of mesh are steps", at == n and n >= low + 3, (low, at, n))
    seen[n] = _shapes()

    def to(p, what):
        yield from C.drag_slider_to(d, p)
        yield 0.5                       # what a window does by itself: the depsgraph report, the timer
        i, now, steps = C.info(d), _shapes(), _steps()
        if (i["pos"], i["len"]) != (p, n):
            bad.append((what, "to", p, "is at", i["pos"], "of", i["len"], "not of", n))
        elif steps != first:
            bad.append((what, "to", p, "steps", len(first), len(steps)))
        elif seen.setdefault(p, now) != now:
            bad.append((what, "to", p, "shape", now, seen[p]))
    yield from to(n - 1, "back one step")
    yield from to(n - 2, "back over the change of mesh")
    d.shot(f"{way}_back")
    d.check(f"{way}: the slider back over the change of mesh keeps every step", not bad, bad[:2])
    ob = bpy.data.objects["Copy"]
    d.check(f"{way}: the copy has its first mesh again", way == "single" or ob.data is bpy.data.objects["Head"].data, ob.data.name)
    yield from to(n, "forward to the end")
    d.check(f"{way}: forward brings back the mesh and its stroke", not bad and _shapes() == seen[n], bad[:2])
    for k in range(10):
        yield from to(n - 2 - k % 2, f"round {k}")
        yield from to(n, f"round {k}")
    d.check(f"{way}: ten times back and forward, no step made or lost, every shape the same", not bad, bad[:2])
    for mode in ("EDIT", "OBJECT"):
        C.set_mode(d, mode)
        yield 0.6
        for p in (n - 1, n - 2, n):
            yield from to(p, mode)
    d.check(f"{way}: in Edit Mode and Object Mode", not bad, bad[:2])
    C.set_mode(d, "OBJECT")
    yield from to(n - 2, "before the click")
    for name in ("Ball", "Head", "Copy"):
        _click(d, name)
        yield 0.6
        d.check(f"{way}: a click on {name} in the list makes no step", _steps() == first and C.info(d)["len"] == n, len(_steps()))
    yield from to(n, "after the clicks")
    d.check(f"{way}: and forward again after it", not bad, bad[:2])
    d.log("RESULT", way, "steps", n, "last mesh", rt.find_object(rt.obj_uid(ob)).data.name, "bad", len(bad))


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    for way in d.args.get("ways", "link,list,single").split(","):
        C.fresh_sphere(d)
        C.mod("datarec").set_file_tracked(True)
        C.mod("runtime").set_global(bpy.context, True)
        yield 0.6
        yield from _walk(d, way)
        C.set_mode(d, "OBJECT")
