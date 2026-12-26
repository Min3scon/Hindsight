"""10 attacks on PR 953 at 8a9a0020, bpy 5.3. WRITTEN BY A READER, NEVER RUN: a red line can be the script's own fault.
PYTHONPATH = <worktree> and its engine;  python r953_attacks.py [names]
One line each: RESULT <name> held|BROKEN ...   BROKEN is expected (from reading) in prelude_waits, prelude_jump,
recovered_one, multires_twice, sidebar_healed."""
import os
import sys
import traceback
from unittest import mock

import bpy
import tests.harness as H
from hindsight.bl import adapters, datarec, guard, multires, prefs, runtime

T = runtime.time


def boom(*_a, **_k):
    raise RuntimeError("planted")


def both():
    """Blender's whole timer."""
    runtime._tick_once()
    datarec.tick()


def play(seconds, step=0.05):
    end = T.time() + seconds
    while T.time() < end:
        both()
        T.sleep(step)


def settle():
    bpy.context.view_layer.update()
    play(datarec._settle_time() + 0.2)


def scene(*names, mode="OBJECT", everything=True):
    H.fresh()
    runtime._TOLD[:] = "", 0.0, False
    guard.reset()
    obs = [H.make_mesh(400, name=n, location=(3 * i, 0, 0)) for i, n in enumerate(names)]
    for ob in obs:
        H.enter(ob, "SCULPT")
        runtime._tick_once()
    if everything:
        prefs.FORCE["record_scope"] = "EVERYTHING"
        datarec.set_tracked(bpy.context.scene, True)
        for ob in obs:
            H.enter(ob, "OBJECT")
            datarec.set_tracked(ob, True)
        bpy.context.view_layer.update()
        datarec.finish_operation("Change")
    for ob in obs:
        H.enter(ob, mode)
        both()
    return obs


def hist(ob):
    return runtime.reg().history_for(runtime.obj_uid(ob))


def seqs(ob):
    """WHICH steps, never how many."""
    h = hist(ob)
    return [e.seq for e in h.entries] if h else []


def move(ob, x):
    ob.location.x = x
    settle()


def stroke(ob, seed):
    H.enter(ob, "SCULPT")
    H.fake_stroke(ob, seed)
    uid = runtime.obj_uid(ob)
    runtime._DIRTY[uid] = T.time()
    runtime._STROKE_SEEN.add(uid)
    runtime._tick_once()


def jump(ob, pos, final=True):
    bpy.context.view_layer.objects.active = ob
    runtime.goto(bpy.context, pos, final=final)


def bad_rna(name, err=boom):
    real = adapters.ADAPTERS["rna"].capture
    return mock.patch.object(adapters.ADAPTERS["rna"], "capture",
                             lambda o, *a: err() if getattr(o, "name", "") == name else real(o, *a))


def prelude_waits():
    """An error before one() that never ends: tries must thin out (5 s at most between them)."""
    a, = scene("A")
    move(a, 1)
    tries = []

    def planted(*_a):
        tries.append(T.time())
        boom()
    with mock.patch.object(datarec, "_scenes_made", planted):
        a.location.x = 2
        bpy.context.view_layer.update()
        play(8)
    gaps = [round(q - p, 2) for p, q in zip(tries, tries[1:])]
    return bool(gaps) and gaps[-1] > 2.0, f"tries={len(tries)} last_gaps={gaps[-3:]} waiting={guard.waiting()}"


def prelude_jump():
    """The same error, then a jump back, the error ends, an operator ends: no recorded step may be gone."""
    a, = scene("A")
    for x in (1, 2, 3, 4):
        move(a, x)
        datarec._RECENT.clear()     # each its own step
    before, at = seqs(a), hist(a).cursor
    with mock.patch.object(datarec, "_scenes_made", boom):
        a.scale.x = 7               # another value than the steps hold
        bpy.context.view_layer.update()
        play(0.6)
        jump(a, 1)
        moved = hist(a).cursor != at
    settle()
    bpy.context.view_layer.update()
    datarec.finish_operation("Other")
    gone = [s for s in before if s not in seqs(a)]
    return len(before) > 2 and not gone and not moved, f"moved={moved} gone={gone} of {len(before)} scale={a.scale.x}"


def recovered_one():
    """A's recovered steps can't be read: B is still recorded."""
    a, b = scene("A", "B")
    move(a, 1)
    move(b, 5)
    hb, ha, real = seqs(b), hist(a), runtime.after_recovered
    ha.waits = True
    with mock.patch.object(runtime, "after_recovered", lambda h, *r, **k: boom() if h is ha else real(h, *r, **k)):
        a.location.y = 3
        b.location.y = 3
        settle()
        play(1)
        new = [s for s in seqs(b) if s not in hb]
    return bool(new), f"new steps of B={new}"


def multires_twice():
    """The visit's step is there, then reading the mesh again fails once: one step, not two."""
    a, = scene("A", everything=False)
    H.enter(a, "OBJECT")
    both()
    mod = a.modifiers.new("M", "MULTIRES")
    bpy.ops.object.multires_subdivide(modifier=mod.name)
    H.enter(a, "SCULPT")
    both()
    before, uid = seqs(a), runtime.obj_uid(a)
    started = uid in multires._BASE
    raw = multires._mesh_bytes
    real, armed = runtime.ensure_state, [False]
    commit = runtime.commit

    def commit_(ob, *r, **k):
        out = commit(ob, *r, **k)
        armed[0] = k.get("_mr_step") is not None
        return out

    def ensure(*r, **k):
        if armed[0]:
            armed[0] = False
            raise MemoryError("planted")
        return real(*r, **k)
    # the visit's change: another point of the base mesh
    a.data.vertices[0].co.x += 0.5
    a.data.update()
    with mock.patch.object(runtime, "commit", commit_), mock.patch.object(runtime, "ensure_state", ensure):
        H.enter(a, "OBJECT")
        play(1)
    new = [s for s in seqs(a) if s not in before]
    return started and len(new) == 1, f"visit started={started} new steps={new} (none: the change wasn't seen, mend the script) {raw is not None}"


def sidebar_healed():
    """One error, healed at the next tick: what the sidebar says afterwards must be true."""
    a, = scene("A")
    move(a, 1)
    with bad_rna("A"):
        a.location.x = 2
        settle()
    play(1)
    ok = hist(a) is not None and a.location.x == 2
    on = guard.waiting() or [lbl for name, lbl, _, _ in guard.failed() if name in guard.KEEP_ON]
    return ok and not on, f"still says An error in: {on}; waiting={guard.waiting()} failing={guard.failing()}"


def sculpt_memory():
    """Two objects, only A runs out of memory; then a KeyboardInterrupt in one commit. B goes on, A is one step after it."""
    a, b = scene("A", "B", mode="SCULPT", everything=False)
    stroke(a, 1)
    stroke(b, 2)
    sa, sb, real, inner = seqs(a), seqs(b), runtime._observe, runtime._commit

    def full(ob, *r, **k):
        if ob == a:
            raise MemoryError("planted")
        return real(ob, *r, **k)
    with mock.patch.object(runtime, "_observe", full):
        stroke(a, 3)
        play(0.5)
        stroke(b, 4)
        play(0.3)
        nb = [s for s in seqs(b) if s not in sb]
    guard.hurry()
    play(0.5)
    na, kept = [s for s in seqs(a) if s not in sa], set(sa) <= set(seqs(a))
    try:
        with mock.patch.object(runtime, "_commit", mock.Mock(side_effect=KeyboardInterrupt)):
            stroke(b, 5)
    except KeyboardInterrupt:
        pass
    have = seqs(b)
    play(0.5)
    late = [s for s in seqs(b) if s not in have]
    return len(nb) == 1 and len(na) == 1 and kept and inner is runtime._commit, \
        f"new B={nb} new A={na} kept={kept} after KeyboardInterrupt={late}"


def undo_error():
    """An error while Blender's undo is compared: the step ahead stays, no step is made."""
    a, = scene("A", mode="SCULPT", everything=False)
    stroke(a, 1)
    old = [v.co.copy() for v in a.data.vertices]
    stroke(a, 2)
    before, at = seqs(a), hist(a).cursor
    for v, co in zip(a.data.vertices, old):     # what Blender's undo does to the mesh
        v.co = co
    a.data.update()
    runtime._DIRTY.clear()
    runtime.UNDO_DIRECTION[0] = "undo"
    with mock.patch.object(runtime, "_observe", boom):
        runtime.on_undo()
    runtime._DIRTY[runtime.obj_uid(a)] = T.time()       # the update Blender sends after its undo
    play(0.6)
    return seqs(a) == before and hist(a).cursor == at - 1, f"steps {before} -> {seqs(a)} cursor {at} -> {hist(a).cursor}"


def playback():
    """A never works, an animation moves B: no step is made, and A isn't tried at every frame."""
    a, b = scene("A", "B")
    move(a, 1)
    b.location.z = 0
    b.keyframe_insert("location", index=2, frame=1)
    b.location.z = 9
    b.keyframe_insert("location", index=2, frame=60)
    settle()
    datarec.finish_operation("Keys")
    tries = []

    def err():
        tries.append(T.time())
        boom()
    with bad_rna("A", err):
        a.location.x = 2
        settle()
        play(2)
        sa, sb, n = seqs(a), seqs(b), len(tries)
        for f in range(1, 61):
            bpy.context.scene.frame_set(f)
            both()
            T.sleep(0.02)
        more = len(tries) - n
    return seqs(a) == sa and seqs(b) == sb and more <= 3, f"tries in 60 frames={more} A {sa}->{seqs(a)} B {sb}->{seqs(b)}"


def global_stays():
    """Global goes back while A can't be read; then B is changed there: A keeps every step and its values."""
    a, b = scene("A", "B")
    (runtime._scene_props(bpy.context) or runtime.reg()).use_global = True
    for x in (1, 2, 3):
        move(a, x)
        datarec._RECENT.clear()
        move(b, x)
        datarec._RECENT.clear()
    sa, ca = seqs(a), hist(a).cursor
    with bad_rna("A"):
        a.scale.x = 4
        settle()
        jump(b, 1)
        jumped = hist(b).cursor < len(seqs(b))
        stayed = hist(a).cursor == ca
        move(b, 50)
        lost = [s for s in sa if s not in seqs(a)]
    guard.hurry()
    settle()
    after = [s for s in sa if s not in seqs(a)]
    return runtime.use_global(bpy.context) and jumped and stayed and not lost and not after and a.scale.x == 4, \
        f"global={runtime.use_global(bpy.context)} jumped={jumped} stayed={stayed} lost={lost}/{after} scale={a.scale.x}"


def slider_half_done():
    """B's slider is dragged while A fails at every try: one step of B; then a drag of the bar loses nothing."""
    a, b = scene("A", "B")
    move(a, 1)
    move(b, 1)
    datarec._RECENT.clear()
    with bad_rna("A"):
        a.location.x = 2
        settle()
        sb, sa = seqs(b), seqs(a)
        for i in range(30):
            b.location.y = i / 10
            bpy.context.view_layer.update()
            both()
            T.sleep(0.02)
        settle()
        new = [s for s in seqs(b) if s not in sb]
        have = seqs(b)
        for pos in (1, 0, 1, len(have)):
            jump(b, pos, final=pos == len(have))
        play(0.5)
        same = seqs(b) == have and seqs(a) == sa
    return len(new) == 1 and same, f"new steps of B={new} the same after the drag={same}"


ALL = (prelude_waits, prelude_jump, recovered_one, multires_twice, sidebar_healed, sculpt_memory, undo_error, playback,
       global_stays, slider_half_done)

if __name__ == "__main__":
    print("RESULT PRODUCT", guard.__file__, bpy.app.version_string, flush=True)
    for fn in ALL:
        if sys.argv[1:] and fn.__name__ not in sys.argv[1:]:
            continue
        try:
            held, note = fn()
            print("RESULT", fn.__name__, "held" if held else "BROKEN", note, flush=True)
        except BaseException as e:      # noqa: BLE001 (a KeyboardInterrupt is one of the attacks)
            traceback.print_exc()
            print("RESULT", fn.__name__, "SCRIPT-ERROR", type(e).__name__, e, flush=True)
    os._exit(0)
