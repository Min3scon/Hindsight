"""The first Hindsight setting changed in a scene that stores none (#324, #325): real clicks, a real drag, Ctrl+Z.

Blender gives no button positions, so a panel in its own tab draws the same settings the real panels draw
(ui_panel._scene_props), one tall row each.
"""
import os

import bpy

import common as C


class HSTEST_PT_first(bpy.types.Panel):
    bl_space_type, bl_region_type, bl_category = "VIEW_3D", "UI", "HS first"
    bl_label, bl_options = "First", {"HIDE_HEADER"}

    def draw(self, context):
        sh = C.mod("ui_panel")._scene_props(context)
        col = self.layout.column()
        col.scale_y = 3.0
        col.prop(sh, "use_global")
        col.prop(sh, "frames_per_step")


def _undo(d, redo=False):
    reg = d.view3d()[2]
    d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
    d.key("Z", ctrl=True, shift=redo)
    yield 0.8


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    props = C.mod("props")
    path = os.path.join(d.out, "first.blend")
    u = bpy.context.preferences.system.ui_scale
    check_y, number_y = 40 * u, 105 * u

    def now():
        sc = bpy.context.scene
        sh = props.settings(sc)
        return sh.use_global, sh.frames_per_step, sum(o.type == "EMPTY" for o in sc.objects)

    def save():
        with d.override():
            bpy.ops.wm.save_as_mainfile(filepath=path, compress=False)
        with open(path, "rb") as fh:
            return fh.read()

    def click_checkbox():
        ui = d.view3d()[3]
        yield from d.click(ui, ui.width * 0.4, ui.height - check_y)

    yield from C.show_sidebar_tab(d)
    yield 1.0
    raw = save()
    d.check("the sidebar was open: no setting in the file",
            not props.stored(bpy.context.scene) and b"frames_per_step" not in raw and b"hindsight_unset" not in raw)

    bpy.utils.register_class(HSTEST_PT_first)
    try:
        yield from C.show_sidebar_tab(d, "HS first")
        yield 0.5
        d.shot("tab")
        with d.override():
            bpy.ops.object.empty_add("EXEC_DEFAULT", True)
        yield 0.5
        yield from click_checkbox()
        d.check("the first click reached the scene", now() == (True, 2, 1), now())
        yield 2.0
        d.check("the panels draw the scene's own group", not props._IN_HAND[0])
        yield from _undo(d)
        d.check("Ctrl+Z undid only the setting", now() == (False, 2, 1), now())
        yield from _undo(d, redo=True)
        d.check("Ctrl+Shift+Z brought it back", now() == (True, 2, 1), now())
        yield from click_checkbox()
        yield 0.5
        d.check("a second click reached the scene", now() == (False, 2, 1), now())
        yield from _undo(d)
        d.check("Ctrl+Z undid the second click", now() == (True, 2, 1), now())
        yield from _undo(d)
        d.check("then the first", now() == (False, 2, 1), now())
        yield from _undo(d)
        d.check("then the object", now() == (False, 2, 0), now())

        with d.override():
            bpy.ops.wm.open_mainfile(filepath=path)
        yield 1.5
        yield from C.show_sidebar_tab(d, "HS first")
        yield 0.5
        ui = d.view3d()[3]
        x, y = d.region_to_win(ui, ui.width * 0.4, ui.height - number_y)
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.1
        d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
        seen = []
        for k in range(1, 31):
            d.ev("MOUSEMOVE", x=x + 4 * k, y=y)
            yield 0.05
            seen.append(now()[1])
        d.check("the first drag of a number: the value follows", seen[-1] > 2 and seen == sorted(seen), seen)
        yield 1.6
        rest = now()[1]
        d.check("it stays while the hand rests", rest == seen[-1], (seen[-1], rest))
        for k in range(31, 61):
            d.ev("MOUSEMOVE", x=x + 4 * k, y=y)
            yield 0.05
        last = now()[1]
        d.note("dragged on after the rest: the value then, and at the end", (rest, last))
        d.ev("LEFTMOUSE", "RELEASE", x=x + 240, y=y)
        yield 2.0
        d.check("it stays after the release", now()[1] == last >= rest, (rest, last, now()))
        yield from click_checkbox()
        yield 1.0
        d.shot("after_drag")
        raw = save()
        d.check("the stand-in is not in the file", b"hindsight_unset" not in raw and b"frames_per_step" in raw)
        with d.override():
            bpy.ops.wm.open_mainfile(filepath=path)
        yield 1.5
        d.check("reopened: the settings are there", now()[:2] == (True, last), (now(), last))

        yield from C.show_sidebar_tab(d, "HS first")
        yield 0.5
        held = bpy.context.scene.hindsight
        with d.override():
            bpy.ops.hindsight.remove_data("EXEC_DEFAULT")
        yield 1.5
        d.check("Remove Hindsight data leaves the settings a script holds, at their defaults",
                props.stored(bpy.context.scene) and (held.use_global, held.frames_per_step) == (False, 2))
        del held
        yield 1.5
        d.check("they go once it lets go", not props.stored(bpy.context.scene))
        yield from click_checkbox()
        yield 0.5
        d.check("a click after the removal reached the scene", now()[:2] == (True, 2), now())
    finally:
        bpy.utils.unregister_class(HSTEST_PT_first)
