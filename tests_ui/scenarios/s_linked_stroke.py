"""#597 by hand: Global history on, Alt+D and move the linked copy away, move it up, one brush stroke on it in Sculpt
Mode, back to Object Mode, the slider to every position. One stroke is one step; every position is the mesh as it was.
Then a stroke on the original, saved, opened: both sliders."""
import os
import tempfile

import bpy
import numpy as np

import common as C


def coords():
    me = bpy.data.objects["Head"].data
    a = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", a)
    return a


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    C.fresh_sphere(d, name="Head")
    with d.override():
        bpy.ops.view3d.view_axis(type="FRONT")
        bpy.context.scene.hindsight.use_global = True
    yield 1.0
    yield from C.warm_up(d)
    base = C.info(d)["len"] if C.info(d) else 0         # what making the scene recorded
    states = {base: coords()}

    def step(what, n):
        i = C.info(d) or {"pos": 0, "len": 0}
        states[i["pos"]] = coords()
        d.check(f"{what}: {n} steps", i["pos"] == i["len"] == base + n, f"{i['pos'] - base} of {i['len'] - base}")

    def press(k):                                       # a typed number needs its character, or the move ignores it
        d.ev(k, "PRESS", **({"unicode": {"ONE": "1", "THREE": "3"}[k]} if k in ("ONE", "THREE") else {}))
        d.ev(k, "RELEASE")

    d.key("D", alt=True)
    yield 0.4
    for k in ("X", "THREE", "RET"):
        press(k)
        yield 0.2
    yield 0.6
    copy = bpy.context.view_layer.objects.active
    d.check("Alt+D made a linked copy at X 3", copy.name != "Head" and copy.data.users == 2
            and abs(copy.location.x - 3) < 1e-4, (copy.name, tuple(copy.location)))
    step("the linked copy", 1)
    press("ESC")                                        # the message after Alt+D takes the next key (#598)
    yield 0.4
    for k in ("G", "Z", "ONE", "RET"):
        press(k)
        yield 0.2
    yield 0.6
    step("the move", 2)
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    step("Sculpt Mode", 2)
    before = coords()
    yield from C.real_stroke(d)
    yield 0.6
    d.check("the stroke changed the mesh", not np.array_equal(before, coords()))
    step("one stroke", 3)
    C.set_mode(d, "OBJECT")
    yield 1.0
    step("back in Object Mode", 3)
    d.shot("linked_stroke_last")
    last = max(states)
    for pos in [*range(last, base - 1, -1), *range(base + 1, last + 1), base, last]:
        yield from C.drag_slider_to(d, pos)
        yield 0.4
        i, now = C.info(d), coords()
        d.check(f"slider at {pos - base}: every vertex as it was", i["pos"] == pos and np.array_equal(now, states[pos]),
                f"at {i['pos'] - base}, farthest coordinate {np.abs(now).max():g}")
        if pos == base:
            d.shot("linked_stroke_start")

    # the original sculpted too, saved, opened: each object's own slider shows only shapes the mesh had
    name, shapes = copy.name, list(states.values())
    bpy.context.scene.hindsight.use_global = False

    def pick(n):
        with d.override():
            for o in bpy.context.view_layer.objects:
                o.select_set(o.name == n)
            bpy.context.view_layer.objects.active = bpy.data.objects[n]

    pick("Head")
    C.frame_view(d)
    C.set_mode(d, "SCULPT")
    yield 0.6
    yield from C.real_stroke(d)
    yield 0.6
    C.set_mode(d, "OBJECT")
    yield 1.0
    d.check("the original's stroke changed the mesh", not any(np.array_equal(coords(), x) for x in shapes))
    shapes.append(coords())
    path = os.path.join(tempfile.mkdtemp(), "linked.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
    yield 0.6
    with d.override():
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    yield 1.5
    d.check("opened: the last shape", np.array_equal(coords(), shapes[-1]))
    for n in (name, "Head"):
        pick(n)
        yield 0.6
        end = C.info(d)["len"]
        for pos in [*range(end, -1, -1), *range(1, end + 1)]:
            yield from C.drag_slider_to(d, pos)
            yield 0.4
            i, now = C.info(d), coords()
            d.check(f"opened, {n}'s slider at {pos}: a shape the mesh had", i["pos"] == pos
                    and any(np.array_equal(now, x) for x in shapes), f"at {i['pos']}, farthest coordinate {np.abs(now).max():g}")
    d.shot("linked_stroke_opened")
