"""#1144: real strokes of a running visit to Sculpt Mode, Ctrl+Z, redo and the slider: no stroke is lost.

A Multires visit is one step, taken when it ends, and so is a Dyntopo visit (kind=dyn, Record Dyntopo off).
Ctrl+Z in a visit takes back one stroke, and only without one left goes one place back; the slider makes
the visit its step first. The shapes are measured (rays onto the mesh in Object Mode) and compared with the
shape the same strokes give in visits of their own, not only the number of steps.
args: case=NAME[+NAME], kind=mr|dyn, glob=1 (the scene's own list instead of the object's).
"""
import bpy
import numpy as np
from mathutils import Vector

import common as C

CASES = ("iv", "iv_redo", "i", "row", "ii", "ii_redo", "iii", "three", "three_redo", "esc", "esc2", "menu", "redo_wait", "undo_in", "jump_in", "rec_off")
N = 4000
_k = np.arange(N) + 0.5
_z, _a = 1 - 2 * _k / N, np.pi * (1 + 5 ** 0.5) * _k
DIRS = np.stack([np.sqrt(1 - _z * _z) * np.cos(_a), np.sqrt(1 - _z * _z) * np.sin(_a), _z], 1)


def shape(d):
    """How far out the surface is in N directions."""
    with d.override():
        ob = bpy.data.objects["Blob"]
        ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        hits = (ev.ray_cast(Vector(v * 5), Vector(-v)) for v in DIRS)
        return np.array([h[1].length if h[0] else 0.0 for h in hits])


def run(d):
    kind, glob = d.args.get("kind", "mr"), d.args.get("glob") == "1"
    cases = d.args.get("case", "+".join(CASES)).split("+")
    prefs = C.mod("prefs").get_prefs()
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    prefs.record_multires, prefs.record_dyntopo = True, False

    def mode(m):
        if bpy.data.objects["Blob"].mode != m:
            C.set_mode(d, m)
            if m == "SCULPT" and kind == "dyn" and d.dyn:
                with d.override():
                    if not bpy.context.object.use_dynamic_topology_sculpting:
                        bpy.ops.sculpt.dynamic_topology_toggle()
                    ts = bpy.context.scene.tool_settings.sculpt
                    ts.detail_type_method, ts.detail_size = "RELATIVE", 8.0
        yield 1.0

    def strokes(*ks):
        yield from mode("SCULPT")
        for k in ks:
            yield from C.real_stroke(d, k)
            yield 0.4

    def key(shift=False):
        d.key("Z", ctrl=True, shift=shift)
        yield 1.0

    def goto(p):
        yield from C.drag_slider_to(d, p)
        yield 0.8

    def say(what):
        i = C.info(d) or {"pos": None, "len": None}
        with d.override():
            ops = [o.bl_idname.replace("_OT_", ".") for o in bpy.context.window_manager.operators][-5:]
        print("MU", kind, what, "| place", i["pos"], "of", i["len"], bpy.data.objects["Blob"].mode, "| ops", ops, flush=True)
        return i["pos"], i["len"]

    def fresh():
        """A new sphere with three visits of one stroke each. Returns the shapes S0..S3."""
        d.dyn = False
        if glob and C.info(d):               # the scene's list goes on over the cases: from its end, where the last sphere is
            with d.override():
                bpy.ops.hindsight.goto(position=C.info(d)["len"])
            yield 0.8
        ob = C.fresh_sphere(d, segments=32, rings=16)
        C.frame_view(d)
        with d.override():
            if kind == "mr":
                ob.modifiers.new("Multires", "MULTIRES")
                for _ in range(2):
                    bpy.ops.object.multires_subdivide(modifier="Multires", mode="CATMULL_CLARK")
            bpy.context.scene.hindsight.use_global = glob
            bpy.ops.ed.undo_push(message="made")
        yield 0.6
        got.append([shape(d)])
        for k in range(3):
            yield from strokes(k)
            yield from mode("OBJECT")
            got[-1].append(shape(d))
        d.dyn = True

    # the shapes to compare with: the same strokes, each in a visit of its own, no slider or key while one waits
    got, ref = [], {}
    yield from fresh()
    for p in (3, 1):
        now = C.info(d)["len"] - 3 + p if p == 3 else C.info(d)["len"] - 6 + p
        if p == 1:
            yield from goto(now)
            yield from mode("OBJECT")
        for ks in ((4,), (4, 5), (4, 5, 6)):
            yield from strokes(ks[-1])
            yield from mode("OBJECT")
            ref[p, ks] = shape(d)
    base = got[0]
    for p in (0, 1, 2, 3):
        ref[p, ()] = base[p]
    size = float(np.abs(ref[3, (4,)] - ref[3, ()]).max())
    say("the shapes to compare with, a stroke is %.3f high" % size)
    d.check("the strokes to compare with are there", size > 0.01 and all(
        np.abs(ref[a] - ref[b]).max() > 0.5 * size for a in ref for b in ref if a != b and a[0] == b[0]), size)

    def is_at(name, want, places=None):
        """After leaving: the shape `want` = (step, strokes on top) and (place, steps), counted from before the three visits."""
        yield from mode("OBJECT")
        pos, n = say(name + " left")
        now = shape(d)
        off = {k: float(np.abs(now - r).max()) / size for k, r in ref.items()}
        best = min(off, key=off.get)
        d.check(f"{name}: the shape is step {want[0]} with strokes {want[1]}", off[want] < 0.25 and best == want,
                (best, round(off[best], 3), "wanted", want, round(off[want], 3)))
        if places is not None:
            d.check(f"{name}: place and number of steps", (pos - first, n - first) == places, (pos - first, n - first, "wanted", places))

    for case in cases:
        if case == "rec_off" and not glob:       # needs a step of another object in the same list
            continue
        yield from fresh()
        say(case + " starts")
        first = C.info(d)["len"] - 3
        if case in ("iv", "iv_redo", "menu"):
            yield from strokes(4, 5)
            if case == "menu":                       # Edit > Undo: Blender's own
                with d.override():
                    bpy.ops.ed.undo()
                yield 1.0
            else:
                yield from key()
            say(case + " Ctrl+Z")
            if case == "iv_redo":
                yield from key(shift=True)
            yield from is_at(case, (3, (4, 5) if case == "iv_redo" else (4,)), (4, 4))
        elif case in ("i", "row"):
            yield from strokes(4)
            if case == "i":
                yield from goto(first + 2)
            else:
                with d.override():
                    bpy.ops.hindsight.goto(position=first + 3)
                yield 0.8
            say(case + " slider back")
            yield from goto(C.info(d)["len"])
            yield from is_at(case, (3, (4,)), (4, 4))
            yield from goto(first + 3)
            yield from is_at(case + " one back", (3, ()), (3, 4))
        elif case in ("ii", "ii_redo", "iii"):
            yield from goto(first + 1)
            yield from strokes(*((4,) if case == "iii" else (4, 5)))
            say(case + " stroked")
            yield from key()
            say(case + " Ctrl+Z")
            if case == "ii_redo":
                yield from key(shift=True)
            if case == "iii":
                yield from is_at(case, (1, ()), (1, 3))
                yield from goto(first + 3)
                yield from is_at(case + " to the end", (3, ()), (3, 3))
            else:
                yield from is_at(case, (1, (4, 5) if case == "ii_redo" else (4,)), (2, 2))
        elif case in ("redo_wait", "undo_in", "jump_in"):
            if case == "undo_in":                    # Blender's undo goes back into the visit just left
                yield from key()
            elif case == "jump_in":
                yield from mode("SCULPT")
            yield from goto(first + 1)
            yield from strokes(*((4,) if case == "undo_in" else (4, 5)))
            if case == "redo_wait":                  # nothing to redo after a new stroke: the key does nothing
                yield from key(shift=True)
            if case != "undo_in":
                yield from key()
            say(case + " done")
            yield from is_at(case, (1, (4,)), (2, 2))
        elif case == "rec_off":                      # Record off: the slider's move takes the strokes as one step, as on a plain mesh
            with d.override():
                bpy.ops.object.light_add(type="POINT", location=(5, 5, 5))
                bpy.context.object.data.energy = 50
                bpy.ops.ed.undo_push(message="light")
            yield 1.5
            end = C.info(d)["len"]
            with d.override():
                bpy.context.view_layer.objects.active = bpy.data.objects["Blob"]
                C.mod("runtime").turn_off(bpy.context, bpy.data.objects["Blob"])
            yield 0.5
            yield from strokes(4)
            for p in (end - 1, end + 1):
                with d.override():
                    bpy.ops.hindsight.goto(position=p)
                yield 0.8
                pos, n = say(case + " slider")
                d.check(f"{case}: the slider moves to {p - first}", end > first + 3 and (pos, n) == (p, end + 1), (pos - first, n - first))
            yield from is_at(case, (3, (4,)), (end + 1 - first, end + 1 - first))
        elif case in ("three", "three_redo"):
            yield from strokes(4, 5, 6)
            for _ in range(3):
                yield from key()
            say(case + " three Ctrl+Z")
            if case == "three_redo":
                for _ in range(3):
                    yield from key(shift=True)
                yield from is_at(case, (3, (4, 5, 6)), (4, 4))
            else:
                yield from key()
                yield from is_at(case + " and one more", (2, ()), (2, 3))
                yield from goto(first + 3)
                yield from is_at(case + " to the end", (3, ()), (3, 3))
        elif case in ("esc", "esc2"):
            yield from strokes(*((4,) if case == "esc2" else ()))
            win, area, reg, ui, space = d.view3d()
            pts = C.stroke_pts(reg, 5)
            for j, p in enumerate(pts[:14]):
                x, y = d.region_to_win(reg, *p)
                d.ev("MOUSEMOVE", x=x, y=y)
                yield 0.02
                if j == 0:
                    d.ev("LEFTMOUSE", "PRESS", x=x, y=y)
                    yield 0.02
            d.ev("ESC", "PRESS", x=x, y=y)
            d.ev("ESC", "RELEASE", x=x, y=y)
            yield 0.1
            d.ev("LEFTMOUSE", "RELEASE", x=x, y=y)
            yield 0.8
            say(case + " Escape")
            d.shot(kind + "_" + case)
            yield from key()
            say(case + " Ctrl+Z")
            if case == "esc2" and bpy.app.version < (5, 1):     # 4.2 and 5.0 keep an undo entry for the escaped stroke, also without the add-on
                yield from is_at(case, (3, (4,)), (4, 4))
            else:
                yield from is_at(case, (3, ()) if case == "esc2" else (2, ()), (3 if case == "esc2" else 2, 3))
