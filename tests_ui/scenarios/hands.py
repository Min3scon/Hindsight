"""Shared by s_hands1-3: a sculptor in a hurry, and the promises that must hold whatever they do.

Every history position must show the same mesh however it is reached, and the console stays free of tracebacks.
"""
import os

import bpy

import common as C

PATH = lambda d, name: os.path.join(os.path.dirname(d.shots_dir), name)


def h():
    return C.mesh_hash(bpy.context.view_layer.objects.active)


def quick_stroke(d, k, wait=0.0):
    """A stroke without waiting for the recorder, as a hurried hand does it."""
    reg = d.view3d()[2]
    yield from d.drag(reg, C.stroke_pts(reg, k), step_wait=0.01)
    yield wait


def press(d, key, n=1, wait=0.05, **mods):
    reg = d.view3d()[2]
    d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
    for _ in range(n):
        d.key(key, **mods)
        yield wait


def goto(d, pos):
    with d.override():
        bpy.ops.hindsight.goto(position=pos)


def walk(d, tag):
    """End to start to end by exact jumps, then random slider drags: one mesh per position. Leaves it at the end."""
    yield 1.0
    i = C.info(d)
    if not i or not i["len"]:
        d.check(f"{tag}: there is a history to walk", False, i)
        return
    n, start, seen, bad = i["len"], i["pos"], {i["pos"]: h()}, []
    for p in [*range(n, -1, -1), *range(n + 1), n // 2, 0, n, start]:
        goto(d, p)
        yield 0.12
        at, now = C.info(d)["pos"], h()
        if at != p:
            bad.append(f"asked {p}, at {at}")
        elif seen.setdefault(p, now) != now:
            bad.append(f"position {p} shows another mesh")
    d.check(f"{tag}: every position shows one mesh ({n} steps, from {start})", not bad, bad[:8])
    d.check(f"{tag}: neighbouring positions differ somewhere", len(set(seen.values())) > 1, len(set(seen.values())))
    for p in (0, n, n // 3, n, 1, n):
        yield from C.drag_slider_to(d, p)
        at, now = C.info(d)["pos"], h()
        if at in seen and seen[at] != now:
            bad.append(f"slider at {at} shows another mesh")
    d.check(f"{tag}: the slider shows the same meshes", not bad, bad[:8])
    goto(d, n)
    yield 0.3


def clean(d, tag, mark):
    text = d.console_since(mark)
    hits = [ln for ln in text.splitlines() if "Traceback" in ln or "Error" in ln or "EXCEPTION" in ln]
    d.check(f"{tag}: no error in the console", not hits, (hits[:4], text[-900:] if hits else ""))


def start(d, strokes=6):
    """A framed sphere in Sculpt Mode with a few recorded strokes."""
    yield 1.0
    C.dismiss_splash(d)
    C.fresh_sphere(d)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 1.0
    for k in range(strokes):
        yield from C.real_stroke(d, k)


def part(d, name, gen):
    """One careless act: a fault in it is a failed check, and the session goes on with the next."""
    import traceback
    mark = d.console_mark()
    d.log("PART", name)
    try:
        yield from gen
    except Exception:
        d.check(f"{name}: played to the end", False, traceback.format_exc()[-900:])
    for key in ("LEFTMOUSE", "RIGHTMOUSE"):
        d.ev(key, "RELEASE")
    yield 0.3
    clean(d, name, mark)
    d.shot(name.replace(" ", "_"))
