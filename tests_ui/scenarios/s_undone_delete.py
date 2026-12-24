"""#532, #527, #573: two strokes on the head, the ball deleted by mistake (X, or Delete in the Outliner), Ctrl+Z, the
ball moved with G. The slider stands on the move, and the move is there again after a trip over the whole list."""
import bpy

import common as C


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.open_plain_sphere(d, "Head", segments=64, rings=32)
    yield 1.0
    R = C.mod("runtime")
    with d.override():
        bpy.context.scene.hindsight.use_global = True
        bpy.ops.mesh.primitive_uv_sphere_add("EXEC_DEFAULT", True, radius=0.4, location=(0.0, 0.0, 1.8))
    bpy.context.object.name = "Ball"
    yield 1.0

    def select(name):
        with d.override():
            for o in bpy.context.view_layer.objects:
                o.select_set(o.name == name)
            bpy.context.view_layer.objects.active = bpy.data.objects[name]
            bpy.ops.ed.undo_push(message="Select")

    def mode(m):
        with d.override():
            bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode=m)

    def named():
        return sorted((e.seq, e.meta.get("label")) for h in R._REG.histories.values() for e in h.entries)

    select("Head")
    mode("SCULPT")
    yield 0.6
    yield from C.warm_up(d)
    yield from d.click(d.view3d()[2], 8, 8)     # a fresh window can swallow the first press: this one, not a stroke's
    yield 0.6
    before = named()
    for k in range(2):
        yield from C.real_stroke(d, k)
    yield 0.6
    d.check("two strokes, two steps", len(named()) == len(before) + 2, (before, named()))
    mode("OBJECT")
    yield 0.6

    def over(area_type):
        area = max((a for a in d.window.screen.areas if a.type == area_type), key=lambda a: a.width * a.height)
        reg = next(r for r in area.regions if r.type == "WINDOW")
        d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)

    def steps():
        return {u: [e.seq for e in h.entries] for u, h in R._REG.histories.items() if h.entries}

    for where, by in (("VIEW_3D", 2), ("OUTLINER", 1)):
        select("Ball")
        yield 0.6
        n, x = C.info(d)["len"], bpy.data.objects["Ball"].location[0]
        over(where)
        yield 0.3
        d.key("X")
        yield 0.6
        if "Ball" in bpy.context.scene.objects:      # the question "Delete selected objects?"
            d.key("RET")
            yield 0.6
        d.check(f"{where}: the ball is deleted", "Ball" not in bpy.context.scene.objects)
        over("VIEW_3D")
        yield 0.2
        d.key("Z", ctrl=True)
        yield 1.0
        d.check(f"{where}: Ctrl+Z brings the ball back", "Ball" in bpy.context.scene.objects)
        for k in ("G", "X"):
            d.key(k)
            yield 0.25
        C.type_text(d, str(by))
        yield 0.25
        d.key("RET")
        yield 1.0
        x += by
        i, was = C.info(d), steps()
        d.check(f"{where}: the ball is moved", abs(bpy.data.objects["Ball"].location[0] - x) < 1e-4,
                list(bpy.data.objects["Ball"].location))
        d.check(f"{where}: the Delete and the move are in the list", i["len"] == n + 2, (n, i))
        d.check(f"{where}: the slider stands on the move", i["pos"] == i["len"], i)
        d.shot(f"moved_{where}")
        for p in (n + 1, n, 0, C.info(d)["len"]):
            yield from C.drag_slider_to(d, p)
            yield 0.6
            d.check(f"{where}: slider at {p}: no step came or went", steps() == was, steps())
        ball = bpy.context.scene.objects.get("Ball")
        d.check(f"{where}: the last position has the ball where it was moved to",
                ball is not None and abs(ball.location[0] - x) < 1e-4, ball and list(ball.location))
    d.shot("end")
