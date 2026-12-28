"""#1021: values typed and dragged in the real sidebar for hidden objects chosen in the real Outliner, three objects at
once with Alt+Enter, then Ctrl+Z, Ctrl+Shift+Z, more changes, the slider to 0 and back and one change more: every change
is one step, and the slider shows at every place what was there."""
import bpy

import common as C


def run(d):
    rt, dr = C.mod("runtime"), C.mod("datarec")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    obs = {}
    with d.override():
        for k, name in enumerate(("EyeOff", "ScreenOff", "Seen", "Other")):
            bpy.ops.mesh.primitive_cube_add(size=1, location=(1.1 * (k + 1), 0, 0))
            ob = obs[name] = bpy.context.active_object
            ob.name = name
            dr.set_tracked(ob, True)
        bpy.context.scene.hindsight.use_global = True
    yield 1.0
    obs["EyeOff"].hide_set(True)
    yield 0.5
    obs["ScreenOff"].hide_viewport = True
    yield 1.5
    yield from C.show_sidebar_tab(d, "Item")
    win, area, reg, ui, space = d.view3d()
    tree = next(a for a in d.window.screen.areas if a.type == "OUTLINER")
    rows = next(r for r in tree.regions if r.type == "WINDOW")
    away = (reg.x + 200, reg.y + 300)
    field = []

    def where():
        return {n: round(bpy.data.objects[n].location.x, 3) for n in obs}      # (Ctrl+Z makes the objects anew)

    def pick(name):
        """Click down the Outliner's rows until this one is the active object."""
        for y in range(rows.height - 10, 5, -10):
            yield from d.click(rows, 110, y)
            if bpy.context.view_layer.objects.active == bpy.data.objects[name]:
                yield 0.3
                return
        d.check("the Outliner chose " + name, False, bpy.context.view_layer.objects.active)

    def find_field(value):
        """The Location X field: the one whose Ctrl+C gives this value."""
        x = ui.x + int(ui.width * 0.4)
        for y in range(ui.y + ui.height - 20, ui.y + 20, -8):
            bpy.context.window_manager.clipboard = "none"
            d.ev("MOUSEMOVE", x=x - 2, y=y)
            yield 0.05
            d.ev("MOUSEMOVE", x=x, y=y)
            yield 0.1
            d.key("C", ctrl=True)
            yield 0.1
            if bpy.context.window_manager.clipboard.startswith(value):
                field[:] = x, y - 4
                return
        d.check("the Location X field was found", False)

    def typed(text, alt=False):
        d.ev("MOUSEMOVE", x=field[0] - 3, y=field[1])
        yield 0.1
        d.ev("MOUSEMOVE", x=field[0], y=field[1])
        yield 0.2
        d.key("RET")
        yield 0.2
        C.type_text(d, text)
        yield 0.2
        d.key("RET", alt=alt)
        yield 0.2
        d.ev("MOUSEMOVE", x=away[0], y=away[1])
        yield 1.5

    seen = [where()]

    def act(what, changed):
        """One change: one place more, and these objects have another X."""
        i, now = C.info(d), where()
        moved = {n for n in now if now[n] != seen[-1][n]}
        d.check(what + ": Blender changed what was meant", moved == changed, (seen[-1], now))
        d.check(what + ": one step", (i["pos"], i["len"]) == (first + len(seen), first + len(seen)), (first, len(seen), i["pos"], i["len"]))
        seen.append(now)

    yield from pick("EyeOff")
    yield 1.0
    first = C.info(d)["len"]       # (the script's own hiding is a step at the first click)
    yield from find_field("1.1")
    d.shot("chosen")
    yield from typed("7.25")
    act("typed, eye off", {"EyeOff"})
    d.note("the steps so far", {k: C.steps_detail(d, bpy.data.objects[k]) for k in obs} | {"scene": C.steps_detail(d, bpy.context.scene)})

    for n in ("Seen", "Other"):
        obs[n].select_set(True)
    yield 0.5
    yield from typed("8.5", alt=True)
    d.note("alt+enter with a hidden active object", (where(), sorted(o.name for o in bpy.context.selected_objects)))
    act("Alt+Enter, the hidden one active and two more", {"EyeOff", "Seen", "Other"})

    yield from pick("ScreenOff")
    yield from d.drag(reg, [(field[0] - reg.x + 6 * k, field[1] - reg.y) for k in range(12)], step_wait=0.06)
    d.ev("MOUSEMOVE", x=away[0], y=away[1])
    yield 1.5
    act("dragged, off in the viewports", {"ScreenOff"})

    for shift, at in ((False, -2), (True, -1)):
        d.key("Z", ctrl=True, shift=shift)
        yield 1.2
        i = C.info(d)
        d.check("redo" if shift else "Ctrl+Z", where() == seen[at] and i["pos"] == first + len(seen) + at and i["len"] == first + len(seen) - 1,
                (where(), seen, first, i["pos"], i["len"]))
    yield from typed("9.75")
    act("typed after a redo, off in the viewports", {"ScreenOff"})
    yield from pick("EyeOff")
    yield from typed("10.5")
    act("typed after a redo, eye off", {"EyeOff"})

    n, before = C.info(d)["len"], {k: C.steps_detail(d, bpy.data.objects[k]) for k in obs}
    yield from C.drag_slider_to(d, 0)
    yield 1.0
    d.check("the slider stands at 0", C.info(d)["pos"] == 0, C.info(d)["pos"])
    yield from C.drag_slider_to(d, n)
    yield 1.0
    d.check("back at the end every value is there", C.info(d)["pos"] == n and where() == seen[-1], (C.info(d)["pos"], n, where(), seen[-1]))
    for k in range(len(seen)):
        with d.override():
            rt.goto(bpy.context, first + k)
        yield 0.6
        d.check(f"place {k} shows what was there", where() == seen[k], (where(), seen[k]))
    d.check("the slider changed no step", {k: C.steps_detail(d, bpy.data.objects[k]) for k in obs} == before)
    yield from typed("11.25")
    act("typed after the slider, eye off", {"EyeOff"})
    d.shot("end")
