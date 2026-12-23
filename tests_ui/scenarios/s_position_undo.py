"""#467 by hand: two strokes, a move and a rotation; the slider dragged back slowly, held still on the way; Blender's own
undo and redo; then on to the end. After each of them the object is as it was at the step the slider shows, and no step
and no shape is lost or new. Then the recipe that turned five steps into two: see fast_keys."""
import os

import bpy

import common as C

NAME = "Blob_10k"


def look():
    ob = bpy.data.objects[NAME]         # Blender's undo makes the object again
    return C.mesh_hash(ob), tuple(round(v, 4) for v in (*ob.location, *ob.rotation_euler))


def slow_drag(d, stops):
    """Generator: one drag of the slider to each of stops in turn, held still at each until the timers have run"""
    win, area, reg, ui, space = d.view3d()
    sc, i, lay = C.mod("scrubber"), C.info(d), C.slider_layout(d)
    y = (lay["bar"][1] + lay["bar"][3]) / 2
    xs = [sc.x_from_pos(p, lay, i["len"]) for p in (i["pos"], *stops)]
    x, wy = d.region_to_win(reg, xs[0], y)
    d.ev("MOUSEMOVE", x=x, y=wy)
    yield 0.1
    d.ev("LEFTMOUSE", "PRESS", x=x, y=wy)
    yield 0.1
    for a, b in zip(xs, xs[1:]):
        for t in range(1, 9):
            x, wy = d.region_to_win(reg, a + (b - a) * t / 8, y)
            d.ev("MOUSEMOVE", x=x, y=wy)
            yield 0.06
        yield 1.5
    d.ev("LEFTMOUSE", "RELEASE", x=x, y=wy)
    yield 1.0


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, NAME, segments=144, rings=72)
    path = os.path.join(d.out, "scene.blend")
    with d.override():          # a saved file: the undo stack starts clean
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    yield 1.0
    with d.override():
        ob = bpy.data.objects[NAME]
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.view3d.view_selected()
        bpy.ops.object.mode_set('EXEC_DEFAULT', True, mode="SCULPT")
    yield 0.5
    truth = {0: look()}

    def note(what):
        i = C.info(d)
        d.check(f"{what} is one step", i["pos"] == i["len"] == len(truth), i)
        truth[i["pos"]] = look()

    def together(what):
        i, now = C.info(d), look()
        fits = [p for p, t in truth.items() if t == now]
        d.check(f"{what}: scene and slider together", i["pos"] in fits, {"slider": i["pos"], "scene": fits})
        d.check(f"{what}: a recorded shape", now[0] in {t[0] for t in truth.values()}, i)
        d.check(f"{what}: every step is there", i["len"] == len(truth) - 1, i)

    for k in range(2):
        yield from C.real_stroke(d, k)
        note(f"stroke {k + 1}")
    win, area, reg, ui, space = d.view3d()
    mid = dict(x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
    d.ev("MOUSEMOVE", **mid)
    with d.override():
        bpy.ops.object.mode_set('EXEC_DEFAULT', True, mode="OBJECT")
    yield 0.8
    for key, axis, n, what in (("G", "X", "3", "the move"), ("R", "Z", "40", "the rotation")):
        d.key(key, **mid)
        yield 0.3
        C.type_text(d, axis.lower() + n)
        yield 0.3
        d.key("RET")
        yield 1.0
        note(what)

    yield from slow_drag(d, (3, 2, 1))
    together("the slow drag")
    d.ev("MOUSEMOVE", **mid)
    yield 0.3
    for shift, what in ((False, "Ctrl+Z"), (True, "Ctrl+Shift+Z"), (False, "Ctrl+Z again"), (False, "a second Ctrl+Z")):
        d.key("Z", ctrl=True, shift=shift)
        yield 1.0
        together(what)
    yield from C.drag_slider_to(d, len(truth) - 1)
    yield 0.8
    together("on to the end")
    d.check("the end is the last step made", look() == truth[len(truth) - 1], C.info(d))
    for p in (0, 2, 1, 4):
        yield from C.drag_slider_to(d, p)
        yield 0.5
        d.check(f"the slider at {p}", C.info(d)["pos"] == p and look() == truth[p], C.info(d))
    d.shot("position_undo")
    yield from fast_keys(d)


def fast_keys(d):
    """A move, a scale and an extrude in Edit Mode, a Subdivision modifier, a rotation; the slider to step 1; seven fast
    Ctrl+Z, twelve fast Ctrl+Shift+Z: the same five steps are there, and each still has its shape."""
    C.fresh_sphere(d, NAME, segments=12, rings=6)
    path = os.path.join(d.out, "fast_keys.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    yield 1.0
    with d.override():
        ob = bpy.data.objects[NAME]
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.view3d.view_selected()
        bpy.ops.hindsight.record_everything(on=True)        # nothing is sculpted here, which would start it
    win, area, reg, ui, space = d.view3d()
    mid = dict(x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
    d.ev("MOUSEMOVE", **mid)
    yield 0.5

    def steps():
        return [e.seq for e in C.mod("runtime").history_of(bpy.data.objects[NAME]).entries]

    def typed(key, text):
        d.key(key, **mid)
        yield 0.3
        C.type_text(d, text)
        yield 0.3
        d.key("RET")
        yield 1.0

    truth = {0: look()}
    yield from typed("G", "x3")
    truth[1] = look()
    d.key("TAB")
    yield 0.5
    yield from typed("S", "1.5")
    yield from typed("E", "1")
    d.key("TAB")
    yield 1.0
    truth[3] = look()
    d.key("TWO", ctrl=True)          # a Subdivision modifier
    yield 1.0
    truth[4] = look()
    yield from typed("R", "z40")
    truth[5] = look()
    made = steps()
    d.check("fast keys: five steps", len(made) == 5 and len(set(truth.values())) == 4, (made, C.info(d)))

    yield from C.drag_slider_to(d, 1)
    yield 0.8
    d.check("fast keys: the slider at step 1", C.info(d)["pos"] == 1 and look() == truth[1], C.info(d))
    d.ev("MOUSEMOVE", **mid)
    yield 0.3
    for n, shift, what in ((7, False, "seven Ctrl+Z"), (12, True, "twelve Ctrl+Shift+Z")):
        for _ in range(n):
            d.key("Z", ctrl=True, shift=shift)
            yield 0.1
        yield 1.5
        i = C.info(d)
        d.check(f"fast keys, {what}: the same five steps", steps() == made, (steps(), made))
        d.check(f"fast keys, {what}: scene and slider together", look() == truth.get(i["pos"], look()), i)
    for p in (5, 0, 4, 1, 3, 5):
        yield from C.drag_slider_to(d, p)
        yield 0.5
        d.check(f"fast keys: the slider at {p}", C.info(d)["pos"] == p and look() == truth[p], C.info(d))
    d.check("fast keys: still the same five steps", steps() == made, (steps(), made))
    d.shot("position_undo_fast_keys")
