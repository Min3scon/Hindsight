"""One Ctrl+Z after jumps makes no step: a stroke, then the start and the end, by the list (Go to Step, which puts Sculpt
Mode back after its entry on Blender's undo) and by a real drag of the slider; then with a move and a second stroke."""
import bpy

import common as C

NAME = "Blob_10k"


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, NAME, segments=144, rings=72)
    with d.override():
        bpy.context.scene.hindsight.use_global = True
        bpy.ops.ed.undo_push(message="Original")
    yield 0.8
    win, area, reg, ui, space = d.view3d()
    mid = dict(x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)

    def look():
        ob = bpy.data.objects.get(NAME)         # the start can be before the ball was made
        return ob and (C.mesh_hash(ob), round(ob.location.x, 4))

    def mode(m):
        with d.override():
            ob = bpy.context.view_layer.objects.active = bpy.data.objects[NAME]    # one that came back isn't active
            ob.select_set(True)
        with d.override():
            bpy.ops.object.mode_set('EXEC_DEFAULT', True, mode=m)

    def by_list(p):
        with d.override():
            bpy.ops.hindsight.goto('INVOKE_DEFAULT', True, position=p)
        yield 0.8

    truth = {0: None}
    truth[C.info(d)["pos"]] = look()

    def one_more():
        truth[C.info(d)["pos"]] = look()

    def stroke(k):
        mode("SCULPT")
        yield 0.5
        yield from C.real_stroke(d, k)
        yield 0.8
        one_more()
        mode("OBJECT")
        yield 0.8

    def round_trip(what):
        end = C.info(d)["len"]
        for how, go in (("list", by_list), ("slider", lambda p: C.drag_slider_to(d, p))):
            for p in (end - 1, end, 0, end):
                yield from go(p)
                yield 0.6
            d.ev("MOUSEMOVE", **mid)
            yield 0.3
            d.key("Z", ctrl=True)
            yield 1.2
            bpy.context.window_manager.print_undo_steps()
            i = C.info(d)
            d.check(f"{what}, {how}, Ctrl+Z: no step made", i["len"] == end, (i, end))
            d.check(f"{what}, {how}, Ctrl+Z: scene and slider together", look() == truth.get(i["pos"]), (i, look()))
            yield from go(end)

    yield from stroke(0)
    yield from round_trip("one stroke")
    mode("OBJECT")
    yield 0.5
    d.ev("MOUSEMOVE", **mid)
    d.key("G", **mid)
    yield 0.3
    C.type_text(d, "x3")
    yield 0.3
    d.key("RET")
    yield 1.0
    one_more()
    yield from stroke(1)
    yield from round_trip("stroke, move, stroke")
    d.shot("jump_undo")
