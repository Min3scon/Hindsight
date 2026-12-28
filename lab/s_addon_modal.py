"""Another add-on's modal operator beside a person's work, in a real window. Lines go to win.txt in the tree."""
import os
import statistics
import time

import bpy

import common as C

LIVE = {"stop": False, "moves": 0, "drag": False}


class Show(bpy.types.Operator):
    """Runs all session and lets every event through."""
    bl_idname, bl_label = "sk.show_keys", "Show Keys"
    timed: bpy.props.BoolProperty()

    def invoke(self, context, event):
        self.timer = context.window_manager.event_timer_add(0.1, window=context.window) if self.timed else None
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if LIVE["stop"]:
            if self.timer:
                context.window_manager.event_timer_remove(self.timer)
            return {"CANCELLED"}
        return {"PASS_THROUGH"}


class _Drag:
    def invoke(self, context, event):
        self.x, self.at = event.mouse_x, context.object.location.x
        LIVE.update(moves=0, drag=True)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "MOUSEMOVE":
            context.object.location.x = self.at + (event.mouse_x - self.x) / 100
            LIVE["moves"] += 1
        elif event.type == "LEFTMOUSE" and event.value == "PRESS":
            LIVE["drag"] = False
            return {"FINISHED"}
        return {"RUNNING_MODAL"}


class DragUndo(_Drag, bpy.types.Operator):
    bl_idname, bl_label, bl_options = "sk.drag_undo", "Foreign Drag", {"REGISTER", "UNDO"}


class DragPlain(_Drag, bpy.types.Operator):
    bl_idname, bl_label = "sk.drag_plain", "Foreign Drag Plain"


def steps():
    return {(h.uid, e.seq): h.step(i).label for h in C.mod("runtime").reg().histories.values() for i, e in enumerate(h.entries)}


def run(d):
    out = open(os.path.join(d.spec["repo"], "win.txt"), "w", encoding="utf-8")

    def say(*a):
        print(*a, file=out, flush=True)
    yield 1.0
    C.dismiss_splash(d)
    yield 0.5
    yield from C.warm_up(d)
    C.mod("prefs").FORCE["record_scope"] = "EVERYTHING"
    for c in (Show, DragUndo, DragPlain):
        bpy.utils.register_class(c)
    datarec = C.mod("datarec")
    say("PRODUCT", datarec.__file__, bpy.app.version_string, "cure" if "guest" in datarec._CLOCK else "base")

    def running():
        return [o.bl_idname for w in bpy.context.window_manager.windows for o in w.modal_operators]

    def middle():
        reg = d.view3d()[2]
        return d.region_to_win(reg, reg.width // 2, reg.height // 2)

    def op(f, **kw):
        with d.override():
            f("EXEC_DEFAULT", True, **kw)

    def pushed(name):           # what the interface does after a value typed into a field
        with d.override():
            bpy.ops.ed.undo_push(message=name)

    def grab():
        x, y = middle()
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.05
        d.key("G", x=x, y=y)
        for i in range(1, 6):
            yield 0.05
            d.ev("MOUSEMOVE", x=x + 12 * i, y=y)
        yield 0.05
        d.ev("LEFTMOUSE", "PRESS", x=x + 60, y=y)
        d.ev("LEFTMOUSE", "RELEASE", x=x + 60, y=y)

    def value():
        bpy.context.object.location.y += 0.5
        pushed("Location")

    def colour():
        m = bpy.context.object.active_material
        m.diffuse_color = (m.diffuse_color[0] / 2, 0.5, 0.1, 1)

    def delete():
        x, y = middle()
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.05
        d.key("DEL", x=x, y=y)

    def undo():
        x, y = middle()
        d.key("Z", ctrl=True, x=x, y=y)

    def rename():
        x, y = middle()
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.05
        d.key("F2", x=x, y=y)
        yield 0.4
        C.type_text(d, "newname")
        yield 0.1
        d.key("RET")

    def frame_end():
        bpy.context.scene.frame_end += 7
        pushed("End Frame")
    acts = (("G and a click", grab), ("value typed", value), ("material colour", colour),
            ("add cube", lambda: op(bpy.ops.mesh.primitive_cube_add)), ("delete", delete), ("Ctrl+Z", undo),
            ("modifier", lambda: op(bpy.ops.object.modifier_add, type="SUBSURF")), ("rename", rename),
            ("frame end", frame_end), ("collection", lambda: op(bpy.ops.object.collection_add)))

    def play(f):
        r = f()
        if hasattr(r, "__next__"):
            yield from r

    def helper(kind):
        LIVE["stop"] = False
        if kind != "none":
            with d.override():
                bpy.ops.sk.show_keys("INVOKE_DEFAULT", timed=kind == "timer")

    def stop():
        LIVE["stop"] = True
        x, y = middle()
        for i in range(3):
            d.ev("MOUSEMOVE", x=x + i, y=y)
            yield 0.1

    def fresh():
        C.fresh_sphere(d, segments=16, rings=8)
        ob = bpy.context.object
        ob.data.materials.append(bpy.data.materials.new("Paint"))
        bpy.context.scene.hindsight.use_global = True
        yield 0.3
        op(bpy.ops.transform.translate, value=(0.1, 0, 0))
        yield 1.5
    for kind in ("none", "plain", "timer"):
        yield from fresh()
        helper(kind)
        yield 1.0
        start, n = steps(), 0
        for name, f in acts:
            was = steps()
            yield from play(f)
            yield 1.0
            now = steps()
            made, cut = sorted(now[k] for k in now if k not in was), sorted(was[k] for k in was if k not in now)
            n += bool(made or cut)
            say("ACT", kind, "|", name, "| made", made, "cut", cut, "| running", running(), "object", bpy.context.object and bpy.context.object.name)
        ms = []
        for _ in range(400):
            t = time.perf_counter(); datarec.tick(); ms.append((time.perf_counter() - t) * 1000)
        was = steps()
        yield from stop()
        yield 1.5
        now = steps()
        say("SUM", kind, "acts with a step in time", n, "of 10; steps", len(was) - len(start), "; after the helper's end", sorted(now[k] for k in now if k not in was),
            "; idle tick ms", round(statistics.median(ms), 4))
    for kind in ("none", "timer"):
        for tool in ("drag_undo", "drag_plain"):
            for pause in (0, 3):
                yield from fresh()
                helper(kind)
                yield 1.0
                x, y = middle()
                d.ev("MOUSEMOVE", x=x, y=y)
                yield 0.1
                was = steps()
                with d.override():
                    getattr(bpy.ops.sk, tool)("INVOKE_DEFAULT")
                seen, t0, i, paused = [], time.time(), 0, False
                while time.time() - t0 < 10 + pause:
                    i += 1
                    d.ev("MOUSEMOVE", x=x + i % 90, y=y)
                    yield 0.6 if i % 40 == 0 else 0.05         # a hand rests for a moment
                    if len(steps()) - len(was) != (seen[-1][1] if seen else 0):
                        seen.append((round(time.time() - t0, 1), len(steps()) - len(was)))
                    if pause and not paused and time.time() - t0 > 5:
                        paused = True
                        yield pause
                mid = steps()
                end = bpy.context.object.location.x
                d.ev("LEFTMOUSE", "PRESS", x=x + i % 90, y=y)
                d.ev("LEFTMOUSE", "RELEASE", x=x + i % 90, y=y)
                yield 1.5
                now = steps()
                op(bpy.ops.transform.translate, value=(0, 1, 0))       # the work goes on
                yield 1.0
                then = steps()
                say("DRAG", kind, tool, "pause", pause, "| moves", LIVE["moves"], "ended", not LIVE["drag"], "| in the drag", len(mid) - len(was), seen[:6],
                    "| in all", sorted(now[k] for k in now if k not in was), "| next move", sorted(then[k] for k in then if k not in now), "x", round(end, 2))
                yield from stop()
    say("WIN END")
    d.check("played", True)
