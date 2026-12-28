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


def contents():
    return {(h.uid, e.seq): repr(e.meta)[:3000] for h in C.mod("runtime").reg().histories.values() for e in h.entries}


def detail(k):
    for h in C.mod("runtime").reg().histories.values():
        for i, e in enumerate(h.entries):
            if (h.uid, e.seq) == k:
                s = h.step(i)
                return h.uid[:8], sorted(str(x)[:200] for x in h.members)[:5], [(a, repr(getattr(s, a))[:260]) for a in dir(s) if a[0] != "_" and not callable(getattr(s, a))]


def run(d):
    play = open(os.path.join(d.spec["repo"], "play.txt")).read().strip()
    out = open(os.path.join(d.spec["repo"], "win.txt"), "w", encoding="utf-8")

    def say(*a):
        print(*a, file=out, flush=True)
    yield 1.0
    C.dismiss_splash(d)
    yield 0.5
    C.mod("prefs").FORCE["record_scope"] = "EVERYTHING"
    bpy.utils.register_class(TWO_OT_scenes)

    def act(name, f, wait=1.5):
        was, held = steps(), contents()
        r = f()
        if hasattr(r, "__next__"):
            yield from r
        yield wait
        now, i = steps(), C.info(d) or {"pos": "-", "len": "- (no slider here)"}
        say("WIN", name, "| made", sorted(now[k] for k in now if k not in was), "cut", sorted(was[k] for k in was if k not in now),
            "at", i["pos"], "of", i["len"], "scenes", sorted(s.name for s in bpy.data.scenes),
            "changed", sorted(was[k] for k, v in contents().items() if k in held and held[k] != v), "shown",
            [(getattr(C.mod("idmap").find(u), "name", u[:8]), [str(k)[:60] for k in list(C.mod("datarec")._data_diff(v[0], C.mod("datarec")._state(u).values))[:4]], v[1] is not None) for u, v in C.mod("datarec")._SHOWN.items()])
        for k in now:
            if k not in was and now[k] in ("Undo in Blender", "Change"):
                say("DETAIL", name, detail(k))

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
        wide()
        yield 0.3
        yield from C.drag_slider_to(d, n if C.info(d)['len'] == n else C.info(d)['len'])

    def native():
        with d.override():
            bpy.ops.ed.undo()
    bpy.context.scene.hindsight.use_global = True
    say("PRODUCT", C.mod("runtime").__file__, bpy.app.version_string)
    val = [100]

    def seen():
        return sorted((s.name, s.frame_end, [(o.name, round(o.location.x, 3)) for o in s.objects if o.type == "MESH"]) for s in bpy.data.scenes)

    def edits(after):
        """two values set by a person's operator, then the slider one back and to the end: both are there"""
        for n in (1, 2):
            val[0] += 1
            yield from act(f"{after} > edit {n}", op(bpy.ops.wm.context_set_int, data_path="scene.frame_end", value=val[0]))
        name, was = d.window.scene.name, seen()
        yield from act(f"{after} > slider", back)
        now = seen()
        say("SEEN", after, "same" if now == was else f"DIFFERENT {was} -> {now}")

    def make(kind):
        if kind == "TWO":
            return op(bpy.ops.wm.two_scenes)
        return op(bpy.ops.scene.new, type="EMPTY" if kind == "DELETE" else kind)
    kind = play
    for x in (1, 2):
        yield from act("move", op(bpy.ops.transform.translate, value=(x, 0, 0)))
    # each round starts from a new scene of its own: an edit after an undo ends what could be redone
    for name, keys in (("ctrl+z", (False,)), ("redo", (False, True)), ("ctrl+z twice", (False, False)), ("slider", ())):
        yield from act(f"{name}: new scene", make(kind))
        if kind == "DELETE":
            yield from act(f"{name}: edit before", op(bpy.ops.wm.context_set_int, data_path="scene.frame_end", value=77))
            yield from act(f"{name}: delete scene", op(bpy.ops.scene.delete))
        for k in keys:
            yield from act(f"{name}: {'redo' if k else 'ctrl+z'}", key(k))
        if not keys:
            yield from act(f"{name}: there and back", back)
        yield from edits(name)
        yield from act(f"{name}: Blender's own undo", native)
        yield from edits(name + ", own undo")
    say("SEEN last", seen())
    say("WIN END")
    d.check("played", True)
