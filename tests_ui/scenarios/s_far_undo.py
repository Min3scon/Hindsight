"""#755: Global history, a stroke far back (the later steps move another object), then Ctrl+Z and Ctrl+Shift+Z with real
keys: Sculpt Mode and the ball stay, the stroke goes and comes back. The same after a normal stroke, and with the object's
own history. Blender's undo stack is printed at every point."""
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

    def strokes(n):
        for k in range(n):
            yield from C.real_stroke(d, k)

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
    yield from strokes(13)
    C.set_mode(d, "OBJECT")
    yield 0.4
    other.location.x += 1.0
    yield 1.0
    C.set_mode(d, "SCULPT")
    yield 0.6
    yield from strokes(1)
    yield from back_and_forth("normal stroke")
    for use_global in (True, False):
        bpy.context.scene.hindsight.use_global = use_global
        n = C.info(d)["len"]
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
        yield from C.real_stroke(d, 3)
        d.check("the far stroke is recorded", C.info(d)["len"] == n + 1, C.info(d))
        yield from back_and_forth("far stroke, " + ("Global" if use_global else "own history"))
