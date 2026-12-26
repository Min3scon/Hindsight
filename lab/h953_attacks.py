"""hack-953: own attacks. python h953_attacks.py [names]; RESULT lines only."""
import os
import sys
import traceback
from unittest import mock

import bpy  # first: it brings bmesh
import bmesh
import numpy as np
import r953_attacks as R
from r953_attacks import H, T, boom, both, datarec, guard, hist, jump, play, runtime, scene, seqs, settle, stroke

from hindsight.bl import log


def co(ob):
    a = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", a)
    return a


def heal():
    T.sleep(datarec._settle_time() + 0.05)
    getattr(guard, "hurry", int)()
    both()
    both()


def labels(ob):
    h = hist(ob)
    return [h.step(i).label for i in range(len(h.entries))] if h else []


def names():
    return list(getattr(guard, "waiting", list)()) + [f[0] for f in guard.failed()]


def edit_sculpt(before, enter_fails, strokes, plant=True):
    ob, = scene("A", everything=False)
    if before:
        stroke(ob, 0)
    H.enter(ob, "OBJECT")
    both()
    old, start = seqs(ob), co(ob)
    H.enter(ob, "EDIT")
    both()
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.x += 5.0
    bmesh.update_edit_mesh(ob.data)
    plants = [mock.patch.object(runtime, "_observe", boom)]
    if enter_fails:
        plants.append(mock.patch.object(runtime, "_enter", boom))
    if not plant:
        plants = []
    for p in plants:
        p.start()
    H.enter(ob, "SCULPT")
    both()
    both()
    edited = co(ob)
    if strokes:
        stroke(ob, 7)
    for p in plants:
        p.stop()
    heal()
    end = co(ob)
    new = [s for s in seqs(ob) if s not in old]
    lab = labels(ob)[len(old):]
    back = fwd = False
    if new:
        jump(ob, len(old))
        back = np.allclose(co(ob), start)
        jump(ob, len(old) + len(new))
        fwd = np.allclose(co(ob), end)
    ok = back and fwd and old == seqs(ob)[:len(old)]
    return ok, f"new={len(new)} {lab} back={back} forward={fwd} edit={edited[0] - start[0]:.1f} told={runtime._TOLD[0][:60]!r} after={names()}"


def es_control(): return edit_sculpt(True, False, True, False)
def es_first_control(): return edit_sculpt(False, False, True, False)
def es_plain(): return edit_sculpt(True, False, False)
def es_enter(): return edit_sculpt(True, True, False)
def es_enter_stroke(): return edit_sculpt(True, True, True)
def es_first_plain(): return edit_sculpt(False, False, False)
def es_first_enter(): return edit_sculpt(False, True, False)
def es_first_enter_stroke(): return edit_sculpt(False, True, True)


def fail_only(name, err=boom):
    real = runtime._observe
    return mock.patch.object(runtime, "_observe", lambda o, *a, **k: err() if getattr(o, "name", "") == name else real(o, *a, **k))


def no_memory():
    raise MemoryError("Unable to allocate 11.4 MiB")


def deleted():
    """A fails, then is deleted in that moment: B goes on, nothing names A any more."""
    a, b = scene("A", "B", mode="SCULPT", everything=False)
    with fail_only("A"):
        stroke(a, 1)
        named = names()
        bpy.data.objects.remove(a)
        both()
        stroke(b, 2)
        both()
    heal()
    return len(seqs(b)) == 1 and not names(), f"B={len(seqs(b))} named before={named} after={names()}"


def deleted_paint():
    a, b = scene("A", "B", mode="SCULPT", everything=False)
    H.enter(a, "SCULPT")
    with fail_only("A"):
        runtime._PAUSED.add(runtime.obj_uid(a))
        H.enter(a, "OBJECT")
        both()
        named = names()
        bpy.data.objects.remove(a)
        both()
    stroke(b, 2)
    heal()
    return not names(), f"B={len(seqs(b))} paused visit named before={named} after={names()}"


def keyboard():
    """Ctrl C in the terminal while a stroke is recorded: once, at the next tick."""
    def ctrl_c():
        raise KeyboardInterrupt
    a, = scene("A", mode="SCULPT", everything=False)
    out = "nothing"
    with fail_only("A", ctrl_c):
        try:
            stroke(a, 1)
        except KeyboardInterrupt:
            out = "went through"
    heal()
    n = len(seqs(a))
    stroke(a, 2)
    return n == 1 and len(seqs(a)) == 2, f"interrupt {out}; steps after it={n}, after one more stroke={len(seqs(a))}"


def million():
    """A mesh of a million points runs out of memory at every read; B beside it."""
    a, b = scene("A", "B", mode="SCULPT", everything=False)
    H.enter(a, "OBJECT")
    a.data = H.make_mesh(1_000_000, name="M").data
    H.enter(a, "SCULPT")
    both()
    with fail_only("A", no_memory):
        for i in range(3):
            stroke(a, i)
            stroke(b, i)
        H.enter(b, "SCULPT")
        t = T.perf_counter()
        n = 0
        while T.perf_counter() - t < 5:
            c = T.perf_counter()
            both()
            n += T.perf_counter() - c
            T.sleep(0.05)
    heal()
    return len(seqs(b)) == 3 and len(seqs(a)) >= 1, f"A={len(seqs(a))} B={len(seqs(b))} timer ms a second={n * 200:.1f} after={names()}"


def evening():
    """A never works; 200 acts on B, a minute each, a jump back and forth every 20. The clock is made."""
    a, b = scene("A", "B")
    emitted, tells, clock = [], [], [T.time()]
    kinds, real_tell, tries = [0], runtime.tell, [0]

    def bad():
        tries[0] += 1
        raise RuntimeError(f"planted {tries[0]}")
    have = seqs(b)
    lost, good = 0, R.adapters.ADAPTERS['rna'].capture
    with mock.patch.object(log, "_emit", lambda k, t: emitted.append((k, len(t) + 30))), \
            mock.patch("time.time", lambda: clock[0]), mock.patch("time.monotonic", lambda: clock[0]), \
            mock.patch.object(runtime, "tell", lambda w: (tells.append(w), real_tell(w))), R.bad_rna("A", bad):
        a.location.y = 3
        bpy.context.view_layer.update()
        for i in range(200):
            b.location.x = 10 + i
            bpy.context.view_layer.update()
            for _ in range(60):
                clock[0] += 1
                both()
            now = seqs(b)
            lost += now[:len(have)] != have or len(now) != len(have) + 1
            have = now
            if i % 20 == 19:
                jump(b, len(have) - 5)
                jump(b, len(have))
                lost += seqs(b) != have
        sa = seqs(a)
        R.adapters.ADAPTERS['rna'].capture = good
        for _ in range(9):
            clock[0] += 1
            both()
        after = names()
    more = [s for s in seqs(a) if s not in sa]
    size = sum(n for _, n in emitted)
    return not lost and len(more) == 1 and not after, (
        f"acts wrong={lost} A after it={len(more)} tries={tries[0]} told={len(tells)} log lines={len(emitted)} bytes={size} "
        f"kinds={sorted((k, sum(1 for e in emitted if e[0] == k)) for k in {e[0] for e in emitted})} after={after}")


def broken_group():
    """A material whose group node has lost its group, for real; then its reading raises too, B is dragged meanwhile."""
    a, b = scene("A", "B")
    m = bpy.data.materials.new("Broken")
    m.use_nodes = True
    g = m.node_tree.nodes.new("ShaderNodeGroup")
    g.node_tree = bpy.data.node_groups.new("G", "ShaderNodeTree")
    a.data.materials.append(m)
    settle()
    bpy.data.node_groups.remove(g.node_tree)
    settle()
    real_err = names()
    datarec.set_tracked(m, True)
    settle()
    have = seqs(b)
    n0 = runtime.reg().next_seq
    nodes = [mock.patch.object(ad, "capture", lambda o, *x, _r=ad.capture: boom() if getattr(o, "name", "") == "Broken" else _r(o, *x))
             for ad in R.adapters.ADAPTERS.values()]
    with nodes[0]:
        for x in nodes[1:]:
            x.start()
        next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Roughness"].default_value = 0.9
        settle()
        R.move(b, 5)
        jump(b, len(have))
        jump(b, len(have) + 1)
        whole = seqs(b)[:len(have)] == have and len(seqs(b)) == len(have) + 1
        named = names()
        for x in nodes[1:]:
            x.stop()
    m0 = runtime.reg().next_seq
    heal()
    play(0.5)
    made = runtime.reg().next_seq - m0
    return whole and made == 1 and not names(), f"errors of the real broken group={real_err} B whole={whole} named={named} steps after it={made} first={n0} after={names()}"


def save_render_load():
    a, b = scene("A", "B", mode="SCULPT", everything=False)
    path = os.path.join(os.environ.get("HS_OUT", "."), "h953.blend")
    stroke(b, 1)
    with fail_only("A"):
        stroke(a, 1)
        H.enter(a, "OBJECT")
        both()
        s = bpy.context.scene
        s.render.engine = "CYCLES"
        s.camera = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        s.collection.objects.link(s.camera)
        s.cycles.samples = 1
        s.render.resolution_x = s.render.resolution_y = 16
        try:
            bpy.ops.render.render()
            done = "rendered"
        except Exception as e:
            done = f"no render: {e}"[:60]
        bpy.ops.wm.save_as_mainfile(filepath=path)
        both()
        sb = seqs(b)
    heal()
    sa = len(seqs(a))
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    both()
    b2, a2 = bpy.data.objects["B"], bpy.data.objects["A"]
    return sa == 1 and seqs(b2) == sb and len(seqs(a2)) == 1, f"{done}; A after it={sa}, in the file={len(seqs(a2))}, B the same={seqs(b2) == sb} after={names()}"


def disk_full():
    """The crash record can't be written while the strokes are recorded."""
    a, = scene("A", mode="SCULPT", everything=False)

    def full(*_a, **_k):
        full.n += 1
        raise OSError(28, "No space left on device")
    full.n = 0
    spots = full
    with mock.patch.object(runtime, "journal_hook", full):
        stroke(a, 1)
        stroke(a, 2)
        both()
    stroke(a, 3)
    return len(seqs(a)) == 3 and len(set(seqs(a))) == 3, f"refused writes={spots.n} steps={len(seqs(a))} told={runtime._TOLD[0][:70]!r} after={names()}"


ALL = (es_control, es_first_control, es_plain, es_enter, es_enter_stroke, es_first_plain, es_first_enter, es_first_enter_stroke, deleted, deleted_paint,
       keyboard, broken_group, save_render_load, disk_full, evening, million)

if __name__ == "__main__":
    print("RESULT PRODUCT", guard.__file__, bpy.app.version_string, flush=True)
    for fn in ALL:
        if sys.argv[1:] and fn.__name__ not in sys.argv[1:]:
            continue
        try:
            held, note = fn()
            print("RESULT", fn.__name__, "held" if held else "BROKEN", note, flush=True)
        except BaseException as e:      # noqa: BLE001
            mock.patch.stopall()
            traceback.print_exc()
            print("RESULT", fn.__name__, "SCRIPT-ERROR", type(e).__name__, str(e)[:150], traceback.extract_tb(e.__traceback__)[-1][:3], flush=True)
    os._exit(0)
