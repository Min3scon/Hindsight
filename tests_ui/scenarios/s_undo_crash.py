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


def _look(d, say, tag, undone):
    rt, dr = C.mod("runtime"), C.mod("datarec")
    a = bpy.context.view_layer.objects.active
    h = rt.history_of(a) if a is not None else None
    hs = []
    for g in rt.reg().histories.values():
        obs = [rt.find_object(m) for m in g.members]
        hs.append(f"{g.uid[:4]}:{'+'.join(o.name if o else 'GONE' for o in obs) or '-'}:{g.cursor}/{len(g.entries)}:{','.join(e.meta.get('label', '?')[:12] for e in g.entries)}")
    i = C.info(d) or {}
    say(f"LOOK {tag} info={i.get('pos')}/{i.get('len')} native={undone} active={a and a.name} mode={a and a.mode} own={h and h.uid[:4]} "
        f"at={h and h.cursor}/{h and len(h.entries)} scene={sorted(u[:8] for u in dr.tracked_uids() if dr._is_scene_uid(u))} "
        f"jumps={[int(j['undone']) for j in dr._JUMPS]} hists={hs}")


def _watch(say):
    core = C.mod("ops_core")
    for name in ("_step", "_fallback"):
        old = getattr(core, name)

        def new(op, context, *a, _old=old, _name=name):
            r = _old(op, context, *a)
            say(f"LOOK   {op.bl_idname} {_name} -> {r}")
            return r
        setattr(core, name, new)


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
    _watch(say)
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
        before, places = undone[0], []
        _look(d, say, f'r{t} before', undone[0])
        for n in range(int(d.args.get("presses", "10"))):
            d.key("Z", ctrl=True, x=x, y=y)
            yield 0.03 if t % 2 else 0.15
            places.append(hasattr(bpy.context.scene, "hindsight") and C.info(d) or {})
            _look(d, say, f'r{t} key{n}', undone[0])
            if walk:
                say(f"round {t} undo {n}")
                gc.collect()
        yield 1.0
        if t % 3 != 2:                 # at the start of the history the key stops (#500): Edit > Undo is always Blender's own
            keyed = undone[0] - before
            for _ in range(10):
                with d.override():
                    if bpy.ops.ed.undo.poll():
                        bpy.ops.ed.undo()
                yield 0.15
            table = [(i.get("pos", 0), i.get("len", 0)) for i in places]
            d.check(f"round {t}: no Ctrl+Z goes forward", all(b[0] <= a[0] or b[1] > a[1] for a, b in zip(table, table[1:])),
                    (table, "Blender's own undos", keyed))
        _look(d, say, f'r{t} end', undone[0])
        d.check(f"round {t}: the object was added", added == 4, added)
        if t % 3 != 2:
            d.check(f"round {t}: Blender's own undo ran", undone[0] > before, undone[0] - before)
        say(f"round {t} done {added} undo_post {undone[0] - before} {[o.name for o in bpy.data.objects]}")
    d.check("all rounds went through", True)
