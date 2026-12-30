"""#755: Global history, a stroke far back (the later steps move another object), then Ctrl+Z and Ctrl+Shift+Z with real
keys: Sculpt Mode and the ball stay, the stroke goes and comes back. The same after a normal stroke, and with the object's
own history. The far stroke comes after "Back to step 1", all steps before it stay, and at the end every place shows what it
showed when it was made. Blender's undo stack is printed at every point."""
import contextlib
import io

import bpy

import common as C
from s_round_b_features import mesh_hash


def run(d):
    rt = C.mod("runtime")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    ball = C.fresh_sphere(d)
    C.frame_view(d)
    with d.override():
        bpy.ops.object.empty_add(location=(0, 5, 0))
        other = bpy.context.active_object
        other.name = "Other"
        bpy.context.view_layer.objects.active = ball
        other.select_set(False)
        ball.select_set(True)
        C.mod("datarec").set_tracked(other, True)
    yield 0.5
    bpy.context.scene.hindsight.use_global = True

    shown = {}                  # id of a step -> the ball and the place of the other object right after it

    def note():
        for i in C.places(d)[C.info(d)["pos"] - 1][0]:
            shown.setdefault(i, (mesh_hash(ball), round(other.location.x, 4)))

    def strokes(n):
        for k in range(n):
            yield from C.real_stroke(d, k)
            note()

    def walk(what):
        """Every place, back to the first and forward again. With the ball's own history the other object stands still."""
        rows, wrong = C.places(d), []
        every = range(1, len(rows) + 1)
        for pos in (*reversed(every), *every):
            with d.override():
                rt.goto(bpy.context, pos)
            yield 0.02
            now, was = (mesh_hash(ball), round(other.location.x, 4)), shown.get(rows[pos - 1][0][0])
            if was is None or now[0] != was[0] or (C.info(d)["global"] and now[1] != was[1]):
                wrong.append((pos, rows[pos - 1], now, was))
        d.check(what + ": every place shows what it showed", not wrong, wrong[:4])
        d.check(what + ": the slider made and cut no step", C.places(d) == rows, C.places(d))

    def look(what):
        out = io.StringIO()
        with contextlib.suppress(Exception), contextlib.redirect_stdout(out):
            bpy.context.window_manager.print_undo_steps()
        ob, i = bpy.context.view_layer.objects.active, C.info(d)
        d.log(what, ob.name, ob.mode, i, out.getvalue()[-1500:])
        return ob.name, ob.mode, i["pos"], i["len"], mesh_hash(ball)

    def back_and_forth(what):
        n, there = C.info(d)["len"], look(what + ": the stroke")
        d.check(what + ": the stroke is the last place", there[:4] == (ball.name, "SCULPT", n, n), there)
        for key, shift, pos in (("Z", False, n - 1), ("Z", True, n)):
            d.key(key, ctrl=True, shift=shift)
            yield 0.8
            now = look(what + (": redo" if shift else ": Ctrl+Z"))
            d.check(what + (": redo" if shift else ": Ctrl+Z") + " stays in Sculpt Mode with the ball",
                    now[:4] == (ball.name, "SCULPT", pos, n), now)
            d.check(what + (": redo brings the stroke back" if shift else ": Ctrl+Z takes the stroke away"),
                    (now[4] == there[4]) == shift, now)

    C.set_mode(d, "SCULPT")
    yield 0.6
    d.log("before the first stroke", C.info(d), C.steps_detail(d, other))
    if C.info(d):               # what came with switching the recording of Other on is a place too
        note()
    yield from strokes(13)
    C.set_mode(d, "OBJECT")
    yield 0.4
    other.location.x += 1.0
    yield 1.0
    note()
    C.set_mode(d, "SCULPT")
    yield 0.6
    yield from strokes(1)
    yield from back_and_forth("normal stroke")
    for use_global in (True, False):
        bpy.context.scene.hindsight.use_global = use_global
        what, had = "far stroke, " + ("Global" if use_global else "own history"), C.places(d)
        C.set_mode(d, "OBJECT")
        yield 0.4
        with d.override():
            rt.goto(bpy.context, 1)
        yield 0.4
        with d.override():
            bpy.context.view_layer.objects.active = ball
            ball.select_set(True)
        C.set_mode(d, "SCULPT")
        yield 0.6
        at_1 = mesh_hash(ball), round(other.location.x, 4)
        yield from C.real_stroke(d, 3)
        now = C.places(d)
        d.check(what + ": the stroke is recorded after all the others and Back to step 1", C.went_after(d, had, 1), (had, now))
        shown.update({i: at_1 for i in now[-2][0]})
        note()
        yield from back_and_forth(what)
        d.check(what + ": Ctrl+Z and redo made and cut no step", C.places(d) == now, C.places(d))
        yield from walk(what)
