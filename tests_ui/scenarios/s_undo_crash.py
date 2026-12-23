"""Ctrl+Z pressed ten times quickly right after two strokes on an object just added, past the start of the history (#578).
Runs without the add-on too (hs_ui.py run ... --no-install): is the crash ours or Blender's?"""
import faulthandler
import gc
import os
import tempfile

import bpy

import common as C


def _reader(*_a):
    """What the recorder reads after Blender's undo, without the add-on."""
    ob = bpy.context.view_layer.objects.active
    if ob is not None:
        ob.users_collection
        ob.name, ob.mode, ob.type


def _mod(tail):
    import sys
    return next(m for n, m in list(sys.modules.items()) if n.endswith(tail))


class CRASHTEST_OT_back(bpy.types.Operator):
    """Blender's undo called from inside an operator, as the add-on does."""
    bl_idname = "crashtest.back"
    bl_label = "Back"

    def execute(self, context):
        try:
            return bpy.ops.ed.undo()
        except RuntimeError:
            return {'CANCELLED'}


def _cut(a, say):
    """Throwaway (#578): parts switched off while running."""
    if a.get("steps"):
        bpy.context.preferences.edit.undo_steps = int(a["steps"])
    if a.get("wrap"):
        bpy.utils.register_class(CRASHTEST_OT_back)
        km = bpy.context.window_manager.keyconfigs.addon.keymaps.new(name="Screen", space_type='EMPTY')
        km.keymap_items.new("crashtest.back", 'Z', 'PRESS', ctrl=True, head=True)
    if a.get("nohandler"):
        _mod("bl.runtime")._after_native_undo = lambda *_a: None
    if a.get("nodeps"):
        for hl in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.depsgraph_update_pre):
            hl[:] = [h for h in hl if "hindsight" not in getattr(h, "__module__", "")]
    if a.get("notimer"):
        bpy.app.timers.unregister(_mod("bl.runtime").tick)
    if a.get("nodraw"):
        s = _mod("bl.scrubber")
        bpy.types.SpaceView3D.draw_handler_remove(s._draw_handle, 'WINDOW')
        s._draw_handle = None
    if a.get("nowrite"):
        _mod("bl.runtime")._write_state = lambda *_a, **_k: None
    if a.get("nopush"):
        _mod("bl.datarec").push_undo = lambda *_a, **_k: False
    if a.get("always"):            # 8df56b97 with one rule changed: a jump is pushed whatever mode its objects are in
        r1 = _mod("bl.runtime")
        gh = r1._goto_history

        def always(h, pos, final, acc=None, *x):
            out = gh(h, pos, final, acc, *x)
            if acc is not None:
                acc["object_mode"] = True
            return out
        r1._goto_history = always
    if a.get("oldrule"):           # #500 with that one rule put back: no push once an object of the jump isn't in Object Mode
        r2 = _mod("bl.runtime")
        gh2, pj, seen = r2._goto_history, r2._push_jump, []

        def note(h, *x, **k):
            out = gh2(h, *x, **k)
            ob = r2.find_object(h.members[0]) if h.members else None
            if ob is not None and ob.mode != "OBJECT":
                seen.append(ob.name)
            return out

        def push_jump(*x, **k):
            if seen:
                say(f"  old rule: not pushed, {seen}")
                seen.clear()
                return
            return pj(*x, **k)
        r2._goto_history, r2._push_jump = note, push_jump
    if a.get("pass"):
        def fb(op, context, native, edge_text):
            say("pass through")
            return {'PASS_THROUGH'}
        _mod("bl.ops_core")._fallback = fb
    if not a.get("plain") and not a.get("wrap"):
        r, dr, oc = _mod("bl.runtime"), _mod("bl.datarec"), _mod("bl.ops_core")
        goto, push, fall = r.goto, dr.push_undo, oc._fallback

        def g(context, pos, *x, **k):
            say(f"  goto {pos} wrote {len(r._WROTE)}")
            return goto(context, pos, *x, **k)

        def p(*x, **k):
            out = push(*x, **k)
            say(f"  pushed {out}")
            return out

        def f(op, context, native, edge_text):
            say("  fallback")
            return fall(op, context, native, edge_text)
        r.goto, dr.push_undo, oc._fallback = g, p, f


def run(d):
    f = open(os.path.join(d.out, "stack.txt"), "w")
    faulthandler.enable(f, all_threads=True)
    said = os.open(os.path.join(d.out, "rounds.txt"), os.O_WRONLY | os.O_CREAT | os.O_APPEND)

    def say(text):
        os.write(said, (text + "\n").encode())     # at once: a crash loses what print still holds

    undone = [0]

    @bpy.app.handlers.persistent
    def count(*_a):
        undone[0] += 1                             # Blender's own undo ran: a round without it proves nothing
        say(f"undo_post {undone[0]}")

    bpy.app.handlers.undo_post.append(count)
    if d.args.get("reader"):
        bpy.app.handlers.undo_post.append(_reader)
    walk = d.args.get("walk")
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    tmp = tempfile.mkdtemp(prefix="hs_undo_")
    yield from C.warm_up(d)
    _cut(d.args, say)
    rounds = int(d.args.get("rounds", "5"))
    for t in range(rounds):
        C.fresh_sphere(d, segments=48, rings=24)
        yield 0.6
        if hasattr(bpy.context.scene, "hindsight"):
            bpy.context.scene.hindsight.use_global = t % 3 != 2     # off: Ctrl+Z stops at the start of the history
        C.frame_view(d)
        yield 0.5
        with d.override():
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(tmp, f"r{t}.blend"))
        yield 0.5
        say(f"round {t} saved")
        reg = d.view3d()[2]
        x, y = d.region_to_win(reg, reg.width / 2, reg.height / 2)
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.05
        d.key("A", shift=True, x=x, y=y)
        yield 0.3
        C.type_text(d, "uv sphere")
        yield 0.5
        d.key("RET")
        yield 0.1
        added = len(bpy.data.objects)
        C.set_mode(d, "SCULPT")
        yield 0.05
        for k in (1, 2):
            yield from d.drag(reg, C.stroke_pts(reg, k, n=9), step_wait=0.012)
            yield 0.02
        before = undone[0]
        for n in range(int(d.args.get("presses", "10"))):
            d.key("Z", ctrl=True, x=x, y=y)
            yield 0.03 if t % 2 else 0.15
            ob = bpy.context.view_layer.objects.active
            say(f" press {n}: u{undone[0]} {ob and ob.name} {ob and ob.mode} {ob and len(ob.data.vertices) if ob and ob.type == 'MESH' else ''} {len(bpy.data.objects)}")
            if walk:
                say(f"round {t} undo {n}")
                gc.collect()
        yield 1.0
        d.check(f"round {t}: the object was added", added == 4, added)
        if t % 3 != 2:
            d.check(f"round {t}: Ctrl+Z reached Blender's own undo", undone[0] > before, undone[0] - before)
        say(f"round {t} done {added} undo_post {undone[0] - before} {[o.name for o in bpy.data.objects]}")
    d.check("all rounds went through", True)
