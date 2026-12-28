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
    assert places() == 4, places()        # new, stroke, "Back to step 1", the delete
    seen = []
    for g in (4, 3, 2, 1, 2, 3, 4, 3, 2, 1):
        runtime.global_goto(bpy.context, g, True); look()
        seen.append(_ys())
    assert seen == [None, first, second, first, second, first, None, first, second, first], [s and (s == first, s == second) for s in seen]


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


def test_a_linked_copy_shows_the_same_at_every_visit():
    """X is deleted with the slider back, its linked copy Y stays and gets a stroke: nothing is noted or played on for
    X's mesh, and X's later stroke stays at its place only: each place shows Y as it was made there, at every visit."""
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()

    def stroke(name, first, y):
        for v in list(bpy.data.objects[name].data.vertices)[first:first + 5]:
            v.co.y = y
        bpy.data.objects[name].data.update(); bpy.data.objects[name].update_tag()
        L.tick_like("stroke"); look()

    def shown():
        return [o and [round(v.co.y, 3) for v in o.data.vertices] for o in map(bpy.data.objects.get, "XY")]

    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5)
    bpy.context.object.name = "X"
    L.tick_like("new"); look(); stroke("X", 0, 4)
    bpy.ops.object.duplicate(linked=True)
    bpy.context.object.name = "Y"
    L.tick_like("copy"); look(); stroke("X", 5, 6)
    made = {4: shown()}
    n = len(runtime._groups(frozenset(runtime._visible_uids())))
    runtime.global_goto(bpy.context, n - 1, True); look()
    made[5] = shown()       # "Back to step 3", which the delete makes
    bpy.ops.object.select_all(action="DESELECT")
    bpy.data.objects["X"].select_set(True)
    bpy.ops.object.delete(); L.tick_like("delete"); look()
    made[6] = shown(); stroke("Y", 10, 8); made[7] = shown()
    n, seen = len(runtime._groups(frozenset(runtime._visible_uids()))), {}
    for g in (*range(n, -1, -1), *range(n + 1), *range(n, -1, -1)):
        runtime.global_goto(bpy.context, g, True); look()
        seen.setdefault(g, []).append(shown())
    assert n == 7 and seen[n][0][0] is None and seen[n][0][1], (n, seen[n][0])
    assert all(v == v[:1] * len(v) for v in seen.values()), [g for g, v in seen.items() if v != v[:1] * len(v)]
    assert {g: seen[g][0] for g in made} == made, [g for g in made if seen[g][0] != made[g]]
    notes = [o.get("at") for h in runtime.reg().histories.values() for i in range(len(h.entries)) for r in h.step(i).records
             for k, (o, _) in r.changes.items() if k.startswith("body:") and isinstance(o, dict)]
    assert notes == [None], notes


def _lists_at_every_visit(act):
    """X with two UV layers, the second one active; act(mesh) is a step; deleted with the slider before it"""
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=5)
    ob = bpy.context.object
    ob.name = "X"
    ob.data.uv_layers.new(name="second")
    ob.data.uv_layers.active_index = 1
    ob.data.uv_layers[1].active_render = True
    L.tick_like("new"); look()
    act(ob.data)
    ob.data.update(); ob.update_tag()
    L.tick_like("act"); look()

    def shown():
        ob = bpy.data.objects.get("X")
        return ob and ((len(ob.data.materials), ob.data.get("p")), ob.data.uv_layers.active_index, [u.active_render for u in ob.data.uv_layers],
                       [round(v.co.y, 3) for v in ob.data.vertices])

    def go(g):
        runtime.global_goto(bpy.context, g, True); look()
        return shown()

    n = len(runtime._groups(frozenset(runtime._visible_uids())))
    after, before = shown(), go(n - 1)
    assert before != after and before[1] == 1, (before[:3], after[:3])
    bpy.ops.object.delete(); L.tick_like("delete"); look()
    seen = [go(g) for g in (n + 2, n + 1, n, n - 1, n, n + 1, n + 2, n - 1, n + 1, n)]      # n + 1: "Back to step n - 1"
    assert seen == [None, before, after, before, after, before, None, before, before, after], [s and (s[:3], s == before, s == after) for s in seen]


def test_its_materials_are_those_of_each_step():
    _lists_at_every_visit(lambda me: me.materials.append(bpy.data.materials.new("M")))


def test_its_active_layer_and_property_are_those_of_each_step():
    def act(me):
        me.uv_layers.active_index = 0
        me["p"] = 5
    _lists_at_every_visit(act)


def test_its_active_layers_stay_with_another_shape():
    def act(me):
        for v in list(me.vertices)[:9]:
            v.co.y = 4
    _lists_at_every_visit(act)


def _used_elsewhere_too(use):
    """Something else than a recorded object uses the mesh. Two strokes, one back, delete: before it, then four passes
    of (its shape, the other object's) at every place."""
    L.fresh_scene()
    bpy.context.scene.hindsight.use_global = True
    L.track_all(); look()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=6, ring_count=4); look()
    ob = bpy.context.object
    use(ob.data); L.tick_like("use"); look()
    name = ob.name
    for z in (1, 2):
        for v in list(ob.data.vertices)[:5]:
            v.co.z += z
        ob.data.update(); ob.update_tag(); bpy.context.view_layer.update(); L.tick_like("stroke"); look()

    def zs(n):
        o = bpy.data.objects.get(n)
        return o and (o.users_scene or n == "U") and [round(v.co.z, 3) for v in o.data.vertices]

    def go(g):
        runtime.global_goto(bpy.context, g, True); look()
        return zs(name), zs("U")

    n = len(runtime._groups(frozenset(runtime._visible_uids())))
    before = [go(g) for g in (n - 2, n - 1, n)]
    go(n - 1)
    bpy.ops.object.delete(); L.tick_like("delete"); look()
    return before, [[go(g) for g in (n - 2, n - 1, n, n + 1)] for _ in range(4)]


def test_a_mesh_that_is_kept_comes_back_right():
    def pointer(me):
        bpy.context.scene["keep"] = me
    for use in (lambda me: setattr(me, "use_fake_user", True), pointer):
        before, passes = _used_elsewhere_too(use)
        assert [p[:3] for p in passes] == [before] * 4, [[r[0] and max(r[0]) for r in p] for p in passes]
        assert sum(m.use_fake_user or m == bpy.context.scene.get("keep") for m in bpy.data.meshes) == 1


def test_an_object_that_is_not_recorded_shows_the_same_at_every_visit():
    def no_scene(me):
        bpy.data.objects.new("U", me).use_fake_user = True

    def other_scene(me):
        bpy.data.scenes.new("S2").collection.objects.link(bpy.data.objects.new("U", me))

    def switched_off(me):
        o = bpy.data.objects.new("U", me)
        bpy.context.scene.collection.objects.link(o)
        datarec.set_tracked(o, False); runtime.reg().disabled.add(runtime.obj_uid(o, create=True))
    for use in (no_scene, other_scene, switched_off):
        _before, passes = _used_elsewhere_too(use)
        assert passes == [passes[0]] * 4, (use.__name__, [[r[0] and max(r[0]) for r in p] for p in passes])


if __name__ == "__main__":
    H.run(test_a_mesh_that_is_kept_comes_back_right)
    H.run(test_an_object_that_is_not_recorded_shows_the_same_at_every_visit)
    H.run(test_its_materials_are_those_of_each_step)
    H.run(test_its_active_layer_and_property_are_those_of_each_step)
    H.run(test_its_active_layers_stay_with_another_shape)
    H.run(test_deleted_while_the_slider_stands_back)
    H.run(test_only_a_true_pair_is_noted)
    H.run(test_redo_of_a_slider_move_that_took_it_away)
    H.run(test_undo_past_a_slider_move_while_it_was_away)
    H.run(test_a_linked_copy_shows_the_same_at_every_visit)
    H.finish()
