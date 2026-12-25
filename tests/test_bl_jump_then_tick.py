"""#655: after a jump past a change of mesh, what a window does by itself (the depsgraph report on the active object,
the timer) makes no step and takes none away: the steps, their contents and every shape stay, ten moves back and forward."""
import hashlib
import itertools
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import numpy as np
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime
from hindsight.core import globaltl

C = bpy.context
sha = lambda b: hashlib.sha1(b).hexdigest()[:10]
ob = lambda n: bpy.data.objects[n]


def settle() -> None:
    """What a window does between two clicks: Blender reports the active mesh, the timer runs until nothing waits"""
    o = C.view_layer.objects.active
    if o is not None and o.mode != "EDIT":
        o.data.update_tag()
        C.view_layer.update()
        if runtime._mode_recorded(o.mode) and runtime.obj_uid(o):
            runtime._DIRTY[runtime.obj_uid(o)] = 0.0
    runtime._tick_once()
    L.tick_like("tick")
    runtime._tick_once()


def steps() -> dict:
    return {e.seq: (h.uid, e.meta.get("label"), sha(bytes(runtime.step_payload(e)() or b"")))
            for h in runtime.reg().histories.values() for e in h.entries}


def crc(o) -> str:
    if o.mode == "EDIT":
        o.update_from_editmode()
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    return sha(co.tobytes())


def shapes() -> dict:
    out = {}
    for n in ("Head", "Ball", "Copy"):
        if (o := bpy.data.objects.get(n)) is not None:
            out[n] = crc(o)
    return out


def stroke(o, seed) -> None:
    H.enter(o, "SCULPT")
    settle()
    H.fake_stroke(o, seed)
    settle()


def build(way: str, linked: bool, everything: bool) -> None:
    H.fresh()
    head, ball = H.make_mesh(300, "Head"), H.make_mesh(900, "Ball", (3, 0, 0))
    if everything:
        L.track_all()
    copy = head.copy()
    if not linked:
        copy.data = head.data.copy()
    copy.name = "Copy"
    C.scene.collection.objects.link(copy)
    if everything:
        datarec.set_tracked(copy, True)
    settle()
    stroke(copy, 1)
    H.enter(copy, "OBJECT")
    settle()
    for o in (head, ball, copy):
        o.select_set(o is copy or way == "link" and o is ball)
    C.view_layer.objects.active = ball if way == "link" else copy
    if way == "link":
        bpy.ops.object.make_links_data(type="OBDATA")
    elif way == "list":
        copy.data = ball.data
    else:
        bpy.ops.object.make_single_user(type="SELECTED_OBJECTS", object=True, obdata=True)
    settle()
    stroke(copy, 2)


def move(p: int, own: bool, drag: bool, at: int) -> None:
    go = runtime.goto if own else runtime.global_goto
    if not drag:
        go(C, p)
        return
    runtime.begin_drag()
    for q in (*range(at, p, 1 if p > at else -1), p):
        go(C, q, final=False)
    go(C, p, final=True)
    runtime._DRAGGED = None


def walk(way, linked, everything, own, drag, mode) -> list:
    build(way, linked, everything)
    C.scene.hindsight.use_global = not own
    H.enter(ob("Copy"), mode)
    settle()
    if own:
        h = runtime.history_of(ob("Copy"))
        pos, n = (lambda: runtime.history_of(ob("Copy")).cursor), len(h.entries)
        low = 1 if everything else 0        # before its first step the copy isn't there
    else:
        vis = runtime._visible_uids()
        pos = lambda: runtime._gpos(vis, runtime._groups(vis))
        n = globaltl.global_length(runtime.reg(), vis)
        low = max(n - 3, 0)
    first, seen, bad = steps(), {pos(): shapes()}, []
    path = [*range(n - 1, low - 1, -1), *range(low + 1, n + 1), low, n, n - 2, n, n - 1, n]
    for i, p in enumerate(path):
        if p < low:
            continue
        a = pos()
        move(p, own, drag, a)
        now = shapes()
        if pos() != p and (not everything or way != "single"):
            # its own steps are of a mesh the copy no longer uses and no step holds that change, or (link, list) another
            # object uses the mesh it came to: the jump stops and says so (test_bl_mesh_own); a click then changes
            # nothing, a drag stays at the last place it could show
            if not drag and (pos() != a or now != seen[a]):
                bad.append((i, a, p, "stopped, but moved"))
            p = pos()
        elif pos() != p:        # a mesh of its own and everything recorded: a refused jump is no right one
            bad.append((i, a, p, "refused, at", pos()))
            p = pos()
        settle()
        if steps() != first:
            return [(i, a, p, "steps", len(first), len(steps()), [v[1] for s, v in steps().items() if s not in first])]
        if shapes() != now or seen.setdefault(p, now) != now:
            bad.append((i, a, p, "shape"))
    return bad


WAYS = list(itertools.product(("link", "list", "single"), (True, False), (True, False), (True, False), (True, False),
                              ("SCULPT", "OBJECT", "EDIT")))
# #641: in Sculpt Mode the jump leaves two objects on one mesh, and the look after it takes that for a change
WAYS.remove(("single", True, True, False, True, "SCULPT"))


def test_a_jump_past_a_change_of_mesh_makes_and_takes_no_step():
    bad = {}
    for w in WAYS:
        try:
            r = walk(*w)
        except Exception as e:
            r = [repr(e)[:160]]
        if r:
            bad[w] = r
    print("RESULT", len(WAYS) - len(bad), "of", len(WAYS))
    for w, r in list(bad.items())[:int(os.environ.get("HS_SHOW", "12"))]:
        print("RESULT", w, r[:2])
    assert not bad, f"{len(bad)} of {len(WAYS)} (way, linked copy, everything, own history, drag, mode)"


if __name__ == "__main__":
    H.run(test_a_jump_past_a_change_of_mesh_makes_and_takes_no_step)
    H.finish()
