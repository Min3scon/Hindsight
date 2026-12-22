"""Careless sculptor: slider hidden, typing while a stroke settles, closed unsaved, add-on off and on, time lapse, scale."""
import bpy

import common as C
import hands as H


def slider_box(d, tag):
    """The slider lies inside its region at every size."""
    reg, lay = d.view3d()[2], C.slider_layout(d)
    if not lay:
        d.check(f"{tag}: the slider has a place", False, (reg.width, reg.height))
        return
    x0, y0, x1, y1 = lay["bar"]
    d.check(f"{tag}: the slider is inside the view", 0 <= x0 < x1 <= reg.width and 0 <= y0 < y1 <= reg.height,
            (lay["bar"], reg.width, reg.height))


def hide_and_show(d):
    sp, n = d.view3d()[4], C.info(d)["len"]
    for k in range(6):
        sp.show_gizmo = not sp.show_gizmo
        yield 0.05
    sp.show_gizmo = False
    yield 0.4
    d.shot("slider_hidden")
    yield from C.real_stroke(d, 2)
    d.check("a stroke is recorded while the slider is hidden", C.info(d)["len"] == n + 1, (n, C.info(d)))
    sp.show_gizmo = True
    yield 0.4
    yield from H.walk(d, "slider back")


def typing(d):
    n = C.info(d)["len"]
    yield from H.quick_stroke(d, 1)
    yield from H.press(d, "F2", wait=0.1)
    C.type_text(d, "head-2")
    yield 0.3
    d.shot("typing")
    yield from H.press(d, "RET", wait=0.6)
    d.note("name typed", bpy.context.object.name)
    d.check("the stroke before typing a name is recorded", C.info(d)["len"] == n + 1, (n, C.info(d)))
    yield from H.walk(d, "typing")


def close_unsaved(d):
    path, n, end = H.PATH(d, "hands5.blend"), C.info(d)["len"], H.h()
    name = bpy.context.object.name
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield from C.real_stroke(d, 0)
    yield from C.real_stroke(d, 3)
    with d.override():
        bpy.ops.wm.read_homefile(app_template="")
    yield 1.5
    d.shot("new_file")
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path)
    yield 2.0
    bpy.context.view_layer.objects.active = bpy.data.objects[name]
    if bpy.context.object.mode != "SCULPT":
        C.set_mode(d, "SCULPT")
    yield 0.5
    i = C.info(d)
    d.check("closed without saving: the saved history is there, the rest is not",
            i and i["len"] == n and H.h() == end, (n, i))
    yield from H.walk(d, "closed unsaved")


def addon_off_on(d):
    n = C.info(d)["len"]
    yield from H.quick_stroke(d, 2)              # off straight after a stroke, in Sculpt Mode
    with d.override():
        bpy.ops.preferences.addon_disable(module=C.PKG)
    yield 0.5
    d.shot("addon_off")
    with d.override():
        bpy.ops.preferences.addon_enable(module=C.PKG)
    yield 1.0
    d.check("add-on off and on in Sculpt Mode keeps the history", (C.info(d) or {}).get("len", 0) >= n,
            (n, C.info(d)))
    yield from C.real_stroke(d, 4)
    yield from H.walk(d, "add-on off and on")


def time_lapse(d):
    sh = bpy.context.scene.hindsight
    sh.use_global = True
    yield 0.4
    with d.override():
        bpy.ops.hindsight.create_time_lapse()
    yield 1.0
    with d.override():
        bpy.ops.screen.animation_play()
    yield 0.5
    n = C.info(d)["len"]
    for p in (0, n, n // 2, n, 1):
        yield from C.drag_slider_to(d, p)
    d.shot("slider_while_playing")
    d.note("playing", (bpy.context.screen.is_animation_playing, bpy.context.scene.frame_current))
    with d.override():
        bpy.ops.screen.animation_cancel(restore_frame=False)
    d.note("before global off", (str(bpy.context.object), str(C.info(d))))
    sh.use_global = False
    yield 0.5
    yield from H.walk(d, "time lapse")


def looks(d):
    prefs, sp = bpy.context.preferences, d.view3d()[4]
    yield from C.show_sidebar_tab(d)

    import glob
    import os
    light = glob.glob(os.path.join(bpy.utils.resource_path("LOCAL"), "scripts", "presets", "interface_theme",
                                   "*ight*.xml"))
    d.note("light themes", [os.path.basename(p) for p in light])
    for theme in (None, light[0] if light else None):
        if theme:
            with d.override():
                bpy.ops.script.execute_preset(filepath=theme, menu_idname="USERPREF_MT_interface_theme_presets")
        for scale in (0.7, 1.0, 2.0):
            prefs.view.ui_scale = scale
            yield 0.8
            tag = "%s_%s" % ("light" if theme else "dark", scale)
            slider_box(d, tag)
            d.shot("ui_" + tag)
    prefs.view.ui_scale = 1.0
    sp.show_region_ui = False
    yield 0.4


def run(d):
    yield from H.start(d)
    for name, fn in (("hide and show", hide_and_show), ("typing", typing), ("closed unsaved", close_unsaved),
                     ("add-on off and on", addon_off_on), ("looks", looks), ("time lapse", time_lapse)):
        yield from H.part(d, name, fn(d))
