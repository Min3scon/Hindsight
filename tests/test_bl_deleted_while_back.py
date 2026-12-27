"""#1060: an object deleted while the slider stands back comes back with the shape each step had."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from tests.test_bl_evening_rest import look
from hindsight.bl import datarec, runtime


def _ys():
    ob = bpy.data.objects.get("X")
    return ob and [round(v.co.y, 3) for v in ob.data.vertices]


def test_deleted_while_the_slider_stands_back():
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5)
    bpy.context.object.name = "X"
    L.tick_like("new"); look()
    first = _ys()
    for v in list(bpy.data.objects["X"].data.vertices)[:9]:
        v.co.y = 4
    bpy.data.objects["X"].data.update(); bpy.data.objects["X"].update_tag()
    L.tick_like("stroke"); look()
    second = _ys()

    def places():
        return len(runtime._groups(frozenset(runtime._visible_uids())))

    n = places()
    assert second != first and n == 2, (n, second == first)
    runtime.global_goto(bpy.context, 1, True); look()
    assert _ys() == first
    bpy.ops.object.delete(); L.tick_like("delete"); look()
    assert places() == 3, places()
    seen = []
    for g in (3, 2, 1, 2, 3, 2, 1):
        runtime.global_goto(bpy.context, g, True); look()
        seen.append(_ys())
    assert seen == [None, second, first, second, None, second, first], [s and (s == first, s == second) for s in seen]


def _noted(other_mesh):
    """The step the delete of X notes beside its mesh; other_mesh: X's mesh isn't the one its history stands at"""
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5)
    ob = bpy.context.object
    ob.name = "X"
    L.tick_like("new"); look()
    for v in list(ob.data.vertices)[:9]:
        v.co.y = 4
    ob.data.update(); ob.update_tag()
    L.tick_like("stroke"); look()
    if other_mesh:          # as Ctrl+Z and Ctrl+Shift+Z with the slider back can leave it: nothing says it changed
        ob.data.vertices[0].co.y = 9
    bpy.ops.object.delete(); L.tick_like("delete"); look()
    bodies = [o for h in runtime.reg().histories.values() for i in range(len(h.entries)) for r in h.step(i).records
              for k, (o, n) in r.changes.items() if k.startswith("body:") and isinstance(o, dict)]
    assert len(bodies) == 1, len(bodies)
    return bodies[0].get("at")


def test_only_a_true_pair_is_noted():
    assert _noted(False), "the delete doesn't note the step of its mesh"
    assert _noted(True) is None, "a step noted beside the mesh of another one"


def _undone(acts):
    """acts with Blender's own undo; then what X shows at each place of the slider, twice over: (shown, recorded)"""
    was = datarec.PUSH_IN_BACKGROUND[0], datarec.push_undo
    datarec.PUSH_IN_BACKGROUND[0] = True
    datarec.push_undo = lambda message="": bool(bpy.ops.ed.undo_push(message=message))
    try:
        L.fresh_scene()
        bpy.context.scene.hindsight.use_global = True
        L.track_all(); bpy.ops.ed.undo_push(message="start"); look()

        def by_hand(what, f):
            f(); bpy.context.view_layer.update(); bpy.ops.ed.undo_push(message=what)
            L.tick_like(what); look()

        def new(name):
            bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5)
            bpy.context.object.name = name

        def stroke():
            for v in list(bpy.data.objects["X"].data.vertices)[:9]:
                v.co.y = 4
            bpy.data.objects["X"].data.update(); bpy.data.objects["X"].update_tag()

        by_hand("new", lambda: new("A")); by_hand("new", lambda: new("X"))
        first = _ys()
        for a in acts:
            if a == "stroke": by_hand(a, stroke); second, uid = _ys(), runtime.obj_uid(bpy.data.objects["X"])
            elif a == "delete": by_hand(a, bpy.ops.object.delete)
            elif a == "undo": bpy.ops.ed.undo(); look()
            elif a == "redo": bpy.ops.ed.redo(); look()
            else: runtime.global_goto(bpy.context, a, True); look()
        n = len(runtime._groups(frozenset(runtime._visible_uids())))
        st, at = runtime._STATES[uid], runtime.reg().history_for(uid).cursor
        held = [round(float(y), 3) for y in st.arrays["position|POINT|FLOAT_VECTOR"].reshape(-1, 3)[:, 1]]
        seen = []
        for g in (*range(n, 0, -1), *range(1, n + 1)):
            runtime.global_goto(bpy.context, g, True); look()
            seen.append(_ys())
        return (held, second if at else first, at), seen, first, second
    finally:
        datarec.PUSH_IN_BACKGROUND[0], datarec.push_undo = was


def test_redo_of_a_slider_move_that_took_it_away():
    (held, want, at), seen, first, second = _undone(["stroke", 1, "undo", "redo"])
    assert at == 0 and held == want, "the slider is back before its stroke, its history isn't"
    assert seen == [second, first, None, None, first, second], [s and (s == first, s == second) for s in seen]


def test_undo_past_a_slider_move_while_it_was_away():
    (held, want, _), seen, first, second = _undone(["delete", 2, "stroke", 4, 1, "undo", "undo"])
    assert held == want, "its history doesn't stand at the mesh held for it"
    assert all(s in (None, first, second) for s in seen), "a shape it never had"


def _linked(who, own):
    """A and its linked copy C, two strokes on A; who is deleted (one by one) with the slider back. Wrong visits of places"""
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()
    obs = bpy.data.objects

    def do(what, f):
        f(); bpy.context.view_layer.update(); L.tick_like(what); look()

    def only(name):
        for o in obs: o.select_set(o.name == name)
        bpy.context.view_layer.objects.active = obs[name]

    def new():
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5); bpy.context.object.name = "A"

    def copy():
        only("A"); bpy.ops.object.duplicate(linked=True); bpy.context.object.name = "C"

    def stroke(at):
        for v in list(obs["A"].data.vertices)[at:at + 9]: v.co.y += 4
        obs["A"].data.update(); obs["A"].update_tag()

    def shows():
        return {n: [round(v.co.y, 3) for v in obs[n].data.vertices] for n in "AC" if n in obs}

    do("new", new); do("stroke", lambda: stroke(0)); do("copy", copy); do("stroke", lambda: stroke(5))
    was = []
    for g in range(5):
        runtime.global_goto(bpy.context, g, True); look(); was.append(shows())
    if own:
        only("A"); runtime.set_global(bpy.context, False); look()
        runtime.goto(bpy.context, runtime.reg().history_for(runtime.obj_uid(obs["A"])).cursor - 1, True); look()
    else:
        runtime.global_goto(bpy.context, 3, True); look()
    for n in who:
        do("delete", lambda: (only(n), bpy.ops.object.delete()))
    if own: runtime.set_global(bpy.context, True); look()
    n = len(runtime._groups(frozenset(runtime._visible_uids())))
    assert n == 4 + len(who), n
    wrong = []
    for g in (*range(n, -1, -1), *range(n + 1), *range(n, -1, -1)):
        runtime.global_goto(bpy.context, g, True); look()
        want = was[g] if g < 5 else {k: v for k, v in was[4].items() if k not in who[:g - 4]}
        if shows() != want: wrong.append(g)
    return wrong


def test_linked_copies():
    bad = {(who, own): w for who in ("A", "C") for own in (False, True) if (w := _linked(who, own))}
    assert not bad, bad


if __name__ == "__main__":
    H.run(test_deleted_while_the_slider_stands_back)
    H.run(test_only_a_true_pair_is_noted)
    H.run(test_redo_of_a_slider_move_that_took_it_away)
    H.run(test_undo_past_a_slider_move_while_it_was_away)
    H.run(test_linked_copies)
    H.finish()
