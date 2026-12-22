"""Blender's own undo after a jump that removed the object being edited, with real key and mouse events.

Blender's Edit Mode undo steps hold their object by name. A jump that takes the object away without a full undo
step after it leaves a step on Blender's stack that names nothing: the next Ctrl+Z read through a null pointer
(ED_undo_object_editmode_restore_helper) and Blender was gone. Each case is its own run (--arg case=NAME), because a
crash ends Blender: then there is no result.json and the runner says FAIL.

  drag     Alt+D, Tab, the slider dragged to the start, Ctrl+Z and Ctrl+Shift+Z in bursts
  both     the same with the original and the duplicate in Edit Mode together
  sculpt   two strokes on the duplicate and a save before the Tabs: the drawing took a mesh of another size
  object   Tab out again before the drag
  single   drag, with the history of one object instead of the global one
  script   no jump: a script removes the object at the same place (what Blender does without Hindsight)
  random   200 random actions (--arg seed=N)
"""
import os
import random

import bpy

import common as C


def _open_saved(d):
    """A saved file, opened: Blender's undo stack starts clean and full (operators run by a script don't push)."""
    C.fresh_sphere(d, segments=24, rings=12)
    path = os.path.join(d.out, "scene.blend")
    with d.override():
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)


def _key(d, key, n=1, wait=0.05, **mods):
    win, area, reg, ui, space = d.view3d()
    for _ in range(n):
        d.key(key, x=reg.x + reg.width // 2, y=reg.y + reg.height // 2, **mods)
        yield wait


def _duplicate(d):
    yield from _key(d, "D", alt=True, wait=0.2)
    yield from _key(d, "RET", wait=0.6)


def _drag(d, pos):
    i = C.info(d)
    if i and i.get("len"):
        yield from C.drag_slider_to(d, max(0, min(pos, i["len"])))


def _seqs():
    return {e.seq for h in C.mod("runtime")._REG.histories.values() for e in h.entries}


def _whole(d, what):
    """Every object is a real one, every mesh is sound, and the history still answers."""
    bad = [o.name for o in bpy.context.scene.objects if o.data is None or
           (o.mode == "OBJECT" and o.type == "MESH" and o.data.validate(verbose=False))]
    d.check(f"the scene is whole {what}", not bad, bad)


def run(d):
    case = d.args.get("case", "drag")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    _open_saved(d)
    yield 1.0
    with d.override():
        ob = next(o for o in bpy.context.scene.objects if o.type == "MESH")
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        if case != "single":
            bpy.ops.hindsight.toggle_global("INVOKE_DEFAULT", True)
    name = ob.name
    yield 0.5
    if case == "random":
        yield from _random(d, int(d.args.get("seed", 1)))
        return
    yield from _key(d, "G", wait=0.1)
    yield from _key(d, "X", wait=0.1)
    yield from _key(d, "ONE", wait=0.1)
    yield from _key(d, "RET", wait=0.6)
    yield from _duplicate(d)
    made = [o.name for o in bpy.context.scene.objects if o.type == "MESH" and o.name != name]
    d.check("Alt+D made a linked duplicate", len(made) == 1, made)
    if case == "both":
        with d.override():
            bpy.data.objects[name].select_set(True)
            bpy.ops.ed.undo_push(message="Select")
        yield 0.2
    if case == "sculpt":
        with d.override():
            bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="SCULPT")
        yield 0.5
        for k in range(2):
            yield from C.real_stroke(d, k)
        with d.override():
            bpy.ops.wm.save_mainfile()
        yield 0.5
    steps = _seqs()
    d.check("the steps so far are recorded", len(steps) >= (3 if case == "sculpt" else 1), len(steps))
    yield from _key(d, "TAB", n=6 if case == "object" else 5, wait=0.12)
    yield 0.6
    d.note("before", {"mode": bpy.context.mode, "info": str(C.info(d))[:300]})
    if case == "script":
        bpy.data.objects.remove(bpy.data.objects[made[0]])
        yield 0.3
    else:
        yield from _drag(d, 0)
        d.check("the drag took the duplicate away", made[0] not in bpy.context.scene.objects, C.info(d))
    print("SAID: undo burst begins", flush=True)
    yield from _key(d, "Z", n=7, ctrl=True)
    yield 0.3
    _whole(d, "after Ctrl+Z")
    d.check("Ctrl+Z dropped no step", steps <= _seqs(), sorted(steps - _seqs()))
    yield from _key(d, "Z", n=12, ctrl=True, shift=True)
    yield 0.5
    _whole(d, "after Ctrl+Shift+Z")
    d.check("Ctrl+Shift+Z dropped no step", steps <= _seqs(), sorted(steps - _seqs()))


def _random(d, seed):
    rnd = random.Random(seed)
    for n in range(200):
        act = rnd.choice(("dup", "tab", "tab", "tab", "drag", "drag", "undo", "undo", "redo", "sculpt", "move", "delete"))
        print(f"SAID: {seed}/{n} {act} {bpy.context.mode}", flush=True)
        if act == "tab":
            yield from _key(d, "TAB", n=rnd.randint(1, 5))
        elif act == "drag":
            yield from _drag(d, rnd.randint(0, (C.info(d) or {}).get("len") or 0))
        elif act in ("undo", "redo"):
            yield from _key(d, "Z", n=rnd.randint(1, 9), ctrl=True, shift=act == "redo")
        elif act == "sculpt":
            yield from _key(d, "TAB", ctrl=True, wait=0.1)          # the mode pie, closed by the next key
            yield from _key(d, "ESC", wait=0.1)
            if bpy.context.mode in ("OBJECT", "SCULPT") and bpy.context.object:
                with d.override():
                    bpy.ops.object.mode_set("EXEC_DEFAULT", True, mode="SCULPT" if bpy.context.mode == "OBJECT"
                                            else "OBJECT")
        elif bpy.context.mode == "OBJECT":
            if act == "dup" and len(bpy.context.scene.objects) < 8:
                yield from _duplicate(d)
            elif act == "move":
                yield from _key(d, "G", wait=0.1)
                yield from _key(d, "ONE", wait=0.1)
                yield from _key(d, "RET", wait=0.3)
            elif act == "delete" and len(bpy.context.scene.objects) > 1:
                yield from _key(d, "DEL", wait=0.3)
        yield 0.05
    yield 0.6
    _whole(d, f"after 200 actions of seed {seed}")
