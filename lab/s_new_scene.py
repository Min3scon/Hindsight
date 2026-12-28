"""A person's new scene in a real window: which steps come and go. Lines go to win.txt in the tree."""
import os

import bpy

import common as C


class TWO_OT_scenes(bpy.types.Operator):
    bl_idname, bl_label, bl_options = "wm.two_scenes", "Two Scenes", {"REGISTER", "UNDO"}

    def execute(self, context):
        bpy.data.scenes.new("T1"); bpy.data.scenes.new("T2")
        return {"FINISHED"}


def steps():
    return {(h.uid, e.seq): h.step(i).label for h in C.mod("runtime").reg().histories.values() for i, e in enumerate(h.entries)}


def run(d):
    out = open(os.path.join(d.spec["repo"], "win.txt"), "w", encoding="utf-8")

    def say(*a):
        print(*a, file=out, flush=True)
    yield 1.0
    C.dismiss_splash(d)
    yield 0.5
    C.mod("prefs").FORCE["record_scope"] = "EVERYTHING"
    bpy.utils.register_class(TWO_OT_scenes)

    def act(name, f, wait=1.5):
        was = steps()
        r = f()
        if hasattr(r, "__next__"):
            yield from r
        yield wait
        now, i = steps(), C.info(d) or {"pos": "-", "len": "- (no slider here)"}
        say("WIN", name, "| made", sorted(now[k] for k in now if k not in was), "cut", sorted(was[k] for k in was if k not in now),
            "at", i["pos"], "of", i["len"], "scenes", sorted(s.name for s in bpy.data.scenes))

    def op(f, **kw):
        def go():
            with d.override():
                f("EXEC_DEFAULT", True, **kw)
        return go

    def key(shift=False):
        def go():
            win, area, reg, ui, space = d.view3d()
            d.ev("MOUSEMOVE", x=reg.x + reg.width // 2, y=reg.y + reg.height // 2)
            d.key("Z", ctrl=True, shift=shift)
        return go

    def wide():     # a new scene has no slider until its switch is on
        if C.info(d) is None:
            d.window.scene.hindsight.use_global = True

    def end():
        wide()
        yield 0.3
        yield from C.drag_slider_to(d, C.info(d)["len"])

    def back():
        wide()
        yield 0.3
        n = C.info(d)["len"]
        yield from C.drag_slider_to(d, max(n - 3, 0))
        yield 0.5
        yield from C.drag_slider_to(d, n)

    def native():
        with d.override():
            bpy.ops.ed.undo()
    bpy.context.scene.hindsight.use_global = True
    say("PRODUCT", C.mod("runtime").__file__, bpy.app.version_string)
    for kind in ("NEW", "EMPTY", "LINK_COPY", "FULL_COPY"):
        for x in (1, 2):
            yield from act(kind + " move", op(bpy.ops.transform.translate, value=(x, 0, 0)))
        yield from act(kind + " new scene", op(bpy.ops.scene.new, type=kind))
        for n in (1, 2):
            yield from act(f"{kind} ctrl+z {n}", key())
        for n in (1, 2):
            yield from act(f"{kind} redo {n}", key(True))
        yield from act(kind + " slider there and back", back)
        for n in (1, 2):
            yield from act(f"{kind} Blender's own undo {n}", native)
        yield from act(kind + " to the end", end)
        yield from act(kind + " delete scene", op(bpy.ops.scene.delete))
        yield from act(kind + " ctrl+z of the delete", key())
        yield from act(kind + " redo of the delete", key(True))
        bpy.context.window.scene = bpy.data.scenes["Scene"]
        yield 0.5
    yield from act("two scenes at once", op(bpy.ops.wm.two_scenes))
    for n in (1, 2):
        yield from act(f"two ctrl+z {n}", key())
    for n in (1, 2):
        yield from act(f"two redo {n}", key(True))
    yield from act("two slider there and back", back)
    say("WIN END")
    d.check("played", True)
