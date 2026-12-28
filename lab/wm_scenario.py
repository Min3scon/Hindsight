"""Another add-on's modal operator beside a person's work, in a real window: every act is a step in time, the add-on's
own drag is one step (none when cancelled), a stroke and Movie Mode work as without it. Lines go to lines.txt."""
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
    short: bpy.props.BoolProperty()
    tracks: bpy.props.BoolProperty()

    def invoke(self, context, event):
        self.t0, self.said = time.time(), 0
        self.timer = context.window_manager.event_timer_add(0.1, window=context.window) if self.timed else None
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        ran = time.time() - self.t0
        if self.tracks and ran > 2 * self.said + 2:
            self.said += 1
            context.scene.sk_seconds += 2
        if LIVE["stop"] or self.short and ran > 1:
            if self.timer:
                context.window_manager.event_timer_remove(self.timer)
            return {"CANCELLED", "PASS_THROUGH"}       # else it eats the key it ends on
        return {"PASS_THROUGH"}


def again():
    """A helper that ends and starts again every second."""
    if LIVE["stop"]:
        return None
    w = bpy.context.window_manager.windows[0]
    if not w.modal_operators:
        with bpy.context.temp_override(window=w):
            bpy.ops.sk.show_keys("INVOKE_DEFAULT", timed=True, short=True)
    return 0.1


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
        elif event.type == "ESC":
            context.object.location.x, LIVE["drag"] = self.at, False
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}


class DragUndo(_Drag, bpy.types.Operator):
    bl_idname, bl_label, bl_options = "sk.drag_undo", "Foreign Drag", {"REGISTER", "UNDO"}


class DragPlain(_Drag, bpy.types.Operator):
    bl_idname, bl_label = "sk.drag_plain", "Foreign Drag Plain"


class DragCalls(_Drag, bpy.types.Operator):
    """Calls Blender's own operator at every mouse move."""
    bl_idname, bl_label = "sk.drag_calls", "Foreign Drag Calls"

    def modal(self, context, event):
        if event.type != "MOUSEMOVE":
            return super().modal(context, event)
        x = self.at + (event.mouse_x - self.x) / 100
        bpy.ops.transform.translate("EXEC_DEFAULT", value=(x - context.object.location.x, 0, 0))
        LIVE["moves"] += 1
        return {"RUNNING_MODAL"}


class DragMacro(bpy.types.Macro):
    bl_idname, bl_label, bl_options = "sk.drag_macro", "Foreign Drag Macro", {"REGISTER", "UNDO"}


def what(ks):
    """Which history and which values."""
    return [(h.uid[:6], repr(h.step(i).records)[:160]) for h in C.mod("runtime").reg().histories.values() for i, e in enumerate(h.entries) if (h.uid, e.seq) in ks]


def steps():
    return {(h.uid, e.seq): h.step(i).label for h in C.mod("runtime").reg().histories.values() for i, e in enumerate(h.entries)}


def run(d):
    out = open(os.path.join(d.out, "lines.txt"), "w", encoding="utf-8")

    def say(*a):
        print(*a, file=out, flush=True)
    yield 1.0
    C.dismiss_splash(d)
    yield 0.5
    yield from C.warm_up(d)
    C.mod("prefs").FORCE["record_scope"] = "EVERYTHING"
    for c in (Show, DragUndo, DragPlain, DragCalls, DragMacro):
        bpy.utils.register_class(c)
    DragMacro.define("TRANSFORM_OT_translate")
    bpy.types.Scene.sk_seconds = bpy.props.IntProperty()
    datarec, camrig = C.mod("datarec"), C.mod("camrig")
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
        if kind == "again":
            bpy.app.timers.register(again)
        elif kind == "window":
            with d.override():
                bpy.ops.wm.window_new()
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[-1]):
                bpy.ops.sk.show_keys("INVOKE_DEFAULT", timed=True)
        elif kind not in ("none", "there", "file"):
            for _ in range(2 if kind == "two" else 1):
                with d.override():
                    bpy.ops.sk.show_keys("INVOKE_DEFAULT", timed=kind != "plain", tracks=kind == "tracks")

    def stop():
        LIVE["stop"] = True
        x, y = middle()
        for i in range(3):
            d.ev("MOUSEMOVE", x=x + i, y=y)
            yield 0.1
        yield 0.3
        if len(bpy.context.window_manager.windows) > 1:
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[-1]):
                bpy.ops.wm.window_close()

    def fresh():
        C.fresh_sphere(d, segments=16, rings=8)
        ob = bpy.context.object
        ob.data.materials.append(bpy.data.materials.new("Paint"))
        bpy.context.scene.hindsight.use_global = True
        yield 0.3
        op(bpy.ops.transform.translate, value=(0.1, 0, 0))
        yield 1.5
    alone = None
    for kind in os.environ.get("HS_MODAL_KINDS", "none plain timer two window again tracks").split():
        if kind == "file":          # another add-on's load_post handler starts its helper again
            path = os.path.join(d.out, "again.blend")
            with d.override():
                bpy.ops.wm.save_as_mainfile(filepath=path)
                bpy.ops.wm.open_mainfile(filepath=path)
            yield 1.5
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
        alone = n if kind == "none" else alone
        d.check(f"{kind}: as many acts have their step in time as without a helper", n == alone >= 9, (n, alone))
        was = steps()
        yield 7.0
        now = steps()
        say("QUIET", kind, "steps nobody made in 7 s", sorted(now[k] for k in now if k not in was))
        sh = bpy.context.scene.hindsight
        sh.movie_mode = True
        yield 1.5
        for ob in [o for o in bpy.data.objects if o.type == "CAMERA"]:
            bpy.data.objects.remove(ob)
        yield 2.0
        there = any(o.type == "CAMERA" for o in bpy.data.objects)
        say("MOVIE", kind, "camera put back", there, "needs", camrig.needs_attention(bpy.context.scene))
        d.check(f"{kind}: Movie Mode puts its camera back", there)
        sh.movie_mode = False
        yield 1.0
        C.fresh_sphere(d, segments=48, rings=24)
        C.frame_view(d)
        C.set_mode(d, "SCULPT")
        yield 1.0
        was = steps()
        for k in range(3):
            yield from C.real_stroke(d, k)
        yield 1.0
        now = steps()
        made = sorted(now[k] for k in now if k not in was)
        say("BRUSH", kind, "3 strokes made", made)
        d.check(f"{kind}: three strokes are three steps", len(made) == 3, made)
        C.set_mode(d, "OBJECT")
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
        for tool in os.environ.get("HS_MODAL_TOOLS", "drag_undo drag_plain drag_macro drag_calls").split():
            for pause, esc in ((0, False), (3, False), (0, True), (3, True)):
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
                while time.time() - t0 < 6 + pause:
                    i += 1
                    d.ev("MOUSEMOVE", x=x + i % 90, y=y)
                    yield 0.6 if i % 40 == 0 else 0.05         # a hand rests for a moment
                    if len(steps()) - len(was) != (seen[-1][1] if seen else 0):
                        seen.append((round(time.time() - t0, 1), len(steps()) - len(was)))
                    if pause and not paused and time.time() - t0 > 3:
                        paused = True
                        yield pause
                mid = steps()
                end = bpy.context.object.location.x
                if esc:
                    d.key("ESC", x=x + i % 90, y=y)
                else:
                    d.ev("LEFTMOUSE", "PRESS", x=x + i % 90, y=y)
                    d.ev("LEFTMOUSE", "RELEASE", x=x + i % 90, y=y)
                yield 1.5
                now = steps()
                op(bpy.ops.transform.translate, value=(0, 1, 0))       # the work goes on
                yield 1.0
                then = steps()
                say("DRAG", kind, tool, "pause", pause, "cancelled" if esc else "done", "| moves", LIVE["moves"], "ended", not LIVE["drag"], "| in the drag", len(mid) - len(was), seen[:6],
                    "| in all", sorted(now[k] for k in now if k not in was), "| next move", sorted(then[k] for k in then if k not in now), "x", round(end, 2), "what", what([k for k in now if k not in was]))
                if not pause:       # held still for over a second it may get one more step
                    d.check(f"{kind} {tool} {'cancelled' if esc else 'done'}: no step in the drag, {0 if esc else 1} in all",
                            len(mid) == len(was) and len([k for k in now if k not in was]) == (0 if esc else 1), sorted(now.values()))
                d.check(f"{kind} {tool}: the next move is its own step", len([k for k in then if k not in now]) == 1)
                yield from stop()
    say("WIN END")
