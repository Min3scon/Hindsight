"""Careless sculptor: both hands at once, Escape everywhere, resized and split windows, two modes, a second window."""
import subprocess

import bpy

import common as C
import hands as H


def slider_grab(d, frac=0.5):
    """Press on the slider handle and hold; returns (region, y, x of a position)."""
    reg = d.view3d()[2]
    lay, i, sc = C.slider_layout(d), C.info(d), C.mod("scrubber")
    y = (lay["bar"][1] + lay["bar"][3]) / 2
    at = lambda p: d.region_to_win(reg, sc.x_from_pos(p, lay, i["len"]), y)
    d.ev("MOUSEMOVE", x=at(i["pos"])[0], y=at(i["pos"])[1])
    yield 0.05
    d.ev("LEFTMOUSE", "PRESS", x=at(i["pos"])[0], y=at(i["pos"])[1])
    yield 0.05
    d._at = at


def move(d, p):
    x, y = d._at(p)
    d.ev("MOUSEMOVE", x=x, y=y)


def both_hands(d):
    n = C.info(d)["len"]
    yield from slider_grab(d)
    for k in range(12):
        move(d, k % (n + 1))
        d.key("Z", ctrl=True, shift=bool(k % 3 == 0))
        yield 0.03
    d.ev("LEFTMOUSE", "RELEASE")
    yield 0.5
    reg = d.view3d()[2]                          # Ctrl+Z in the middle of a stroke
    pts = C.stroke_pts(reg, 1)
    x, y = d.region_to_win(reg, *pts[0])
    d.ev("MOUSEMOVE", x=x, y=y)
    d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
    for j, p in enumerate(pts):
        x, y = d.region_to_win(reg, *p)
        d.ev("MOUSEMOVE", x=x, y=y)
        if j % 6 == 5:
            d.key("Z", ctrl=True)
        yield 0.01
    d.ev("LEFTMOUSE", "RELEASE")
    yield 0.6
    yield from H.walk(d, "both hands")


def escape(d):
    n = C.info(d)["len"]
    H.goto(d, n)
    yield 0.3
    end = H.h()
    yield from slider_grab(d)
    for p in (n // 2, 1, 2):
        move(d, p)
        yield 0.05
    d.key("ESC")
    yield 0.5
    i = C.info(d)
    d.check("Escape in a slider drag: back where it began", i["pos"] == n and H.h() == end, (n, i))
    d.ev("LEFTMOUSE", "RELEASE")
    yield 0.2
    H.goto(d, n)
    reg = d.view3d()[2]
    pts = C.stroke_pts(reg, 3)
    x, y = d.region_to_win(reg, *pts[0])
    d.ev("MOUSEMOVE", x=x, y=y)
    d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
    for p in pts[:14]:
        x, y = d.region_to_win(reg, *p)
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.01
    d.key("ESC")
    yield 0.1
    d.ev("LEFTMOUSE", "RELEASE")
    yield 0.6
    yield from H.press(d, "ESC", 4)
    d.note("after Escape in a stroke", str(C.info(d)))
    yield from H.walk(d, "Escape")


def resize(d, w, h):
    subprocess.run("xdotool search --onlyvisible --class blender windowsize %d %d" % (w, h), shell=True, timeout=20)


def window_edges(d):
    n = C.info(d)["len"]
    yield from slider_grab(d)
    for k, (w, h) in enumerate(((1200, 700), (700, 500), (1500, 850), (420, 400), (1600, 900))):
        move(d, k % (n + 1))
        resize(d, w, h)
        yield 0.25
        move(d, (k + 2) % (n + 1))
        yield 0.05
        d.shot("size_%dx%d" % (w, h))
    d.ev("LEFTMOUSE", "RELEASE")
    yield 0.4
    d.note("window", (d.window.width, d.window.height))
    yield from slider_grab(d)
    for f in (0.5, 0.3, 0.7):
        move(d, 1)
        with d.override():
            bpy.ops.screen.area_split(direction="VERTICAL", factor=f)
        yield 0.15
        move(d, n)
        yield 0.1
    d.ev("LEFTMOUSE", "RELEASE")
    yield 0.4
    d.shot("many_splits")
    yield from H.walk(d, "resized and split")


def two_modes(d):
    C.fresh_sphere(d, "Second")
    ob = bpy.data.objects["Second"]
    ob.location.x = 3
    C.frame_view(d)
    yield 0.4
    C.set_mode(d, "SCULPT")
    yield 0.5
    for k in range(3):
        yield from C.real_stroke(d, k)
    with bpy.context.temp_override(window=d.window):
        bpy.ops.wm.window_new()
    yield 1.0
    wins = list(bpy.context.window_manager.windows)
    d.check("a second window opens", len(wins) == 2, len(wins))
    for a in d.window.screen.areas:
        if a.type == "VIEW_3D":
            a.spaces.active.shading.type = "WIREFRAME"
            break
    yield 0.5
    d.shot("second_window")
    yield from H.walk(d, "second window")
    if len(wins) == 2:
        with bpy.context.temp_override(window=wins[1]):
            bpy.ops.wm.window_close()
    yield 0.8
    yield from C.real_stroke(d, 4)
    yield from H.walk(d, "second window closed")


def run(d):
    yield from H.start(d)
    for name, fn in (("both hands", both_hands), ("escape", escape), ("window edges", window_edges),
                     ("two windows", two_modes)):
        yield from H.part(d, name, fn(d))
