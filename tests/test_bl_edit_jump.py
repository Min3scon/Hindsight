"""#738: a slider move can take any object out of its mode ("Follow object and mode"). What was changed there and isn't
a step yet becomes one before the move: never lost, never a step made or cut by the move itself."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import bmesh
import tests.harness as H
from hindsight.bl import datarec, runtime

C = bpy.context


def timer(n=2):
    for _ in range(n):
        C.view_layer.update()
        runtime._tick_once()
        datarec.tick()


def z(ob):
    if ob.mode == "EDIT":
        ob.update_from_editmode()
    return round(ob.data.vertices[3].co.z, 3)


def move_point(ob):
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.verts[3].co.z += 7.5
    bmesh.update_edit_mesh(ob.data)
    return z(ob)


def scene(use_global=True, follow=True):
    """A and B with two strokes each, B's last; the slider at the end."""
    H.fresh()
    C.scene.hindsight.use_global = use_global
    runtime.set_preserve_modes(C, follow)
    a, b = (H.make_mesh(300, name=n) for n in "AB")
    for i, ob in enumerate((a, a, b, b)):
        H.enter(ob, "SCULPT")
        timer()
        H.fake_stroke(ob, i, n=40)
        assert runtime.commit(ob, label="Sculpt") is not None
    H.enter(b, "OBJECT")
    timer()
    return a, b


def steps(ob):
    return [e.seq for e in runtime.history_of(ob).entries]


def kept(ob, old, want, value=z):
    """One new step after the old ones, and going to the end of the slider shows the change again."""
    assert steps(ob)[:len(old)] == old and len(steps(ob)) == len(old) + 1, f"{ob.name}: {old} -> {steps(ob)}"
    timer(3)
    assert len(steps(ob)) == len(old) + 1, "the move itself makes no step"
    runtime.goto(C, runtime.scrub_info(C)["len"])
    assert value(ob) == want, f"{ob.name}: the change is not at the end: {value(ob)}, expected {want}"


def edit_then(jump, follow=True):
    a, b = scene(follow=follow)
    H.enter(a, "EDIT")
    timer()
    old, want = steps(a), move_point(a)
    jump()
    kept(a, old, want)


def test_the_slider_over_the_other_objects_step():
    edit_then(lambda: runtime.goto(C, 3))


def test_follow_off():
    edit_then(lambda: runtime.goto(C, 3), follow=False)


def test_a_drag():
    def drag():
        for i, p in enumerate((3, 2, 3)):
            runtime.goto(C, p, final=False, compared=i > 0)
        runtime.goto(C, 3, final=True, compared=True)
    edit_then(drag)


def test_one_step_back_is_back_over_the_edit():
    edit_then(lambda: runtime.step(C, -1))
    a, b = scene()
    H.enter(a, "EDIT")
    timer()
    move_point(a)
    runtime.step(C, -1)
    assert runtime.scrub_info(C)["pos"] == 4, "only the edit is undone"


def test_a_click_where_the_slider_is_keeps_the_edit_on_screen():
    a, b = scene()
    H.enter(a, "EDIT")
    timer()
    want = move_point(a)
    runtime.goto(C, 4)
    assert z(a) == want


def test_nothing_changed_makes_no_step():
    """Also with only the selection changed, with Record everything, and with both objects in Edit Mode."""
    moves = (lambda: runtime.goto(C, 1), lambda: runtime.step(C, -1),
             lambda: [runtime.goto(C, p, final=p == 1, compared=p < 3) for p in (3, 2, 1)])
    for use_global in (True, False):
        for everything in (False, True):
            for move in moves:
                a, b = scene(use_global)
                if everything:
                    datarec.set_tracked(a, True)
                    timer(3)
                a.select_set(True), b.select_set(True)
                C.view_layer.objects.active = a
                bpy.ops.object.mode_set(mode="EDIT")
                timer()
                bpy.ops.mesh.select_all(action="DESELECT")
                old = steps(a), steps(b)
                move()
                timer(3)
                if C.object.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                timer(3)
                assert (steps(a), steps(b)) == old, f"{use_global} {everything}: {old} -> {steps(a), steps(b)}"


def test_two_objects_in_edit_mode():
    for use_global, to in ((True, 3), (False, 1)):          # own history: B's slider, A's edit
        a, b = scene(use_global)
        a.select_set(True), b.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        assert a.mode == b.mode == "EDIT"
        timer()
        old = [(o, steps(o), move_point(o)) for o in (a, b)]
        runtime.goto(C, to)
        for o, s, want in old:
            if not use_global:
                C.view_layer.objects.active = o
            kept(o, s, want)


def test_strokes():
    for mode, channel in (("SCULPT", "position"), ("VERTEX_PAINT", "color"), ("WEIGHT_PAINT", "weight")):
        a, b = scene()
        if channel == "color":
            a.data.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
        if channel == "weight":
            a.vertex_groups.new(name="g").add(range(len(a.data.vertices)), 0.5, "REPLACE")
        H.enter(a, mode)
        timer()

        def value(o):
            if channel == "color":
                return round(o.data.color_attributes[0].data[3].color[0], 3)
            return round(o.vertex_groups[0].weight(3), 3) if channel == "weight" else z(o)
        old = steps(a)
        if channel == "color":
            a.data.color_attributes[0].data[3].color = (0.25, 0, 0, 1)
        elif channel == "weight":
            a.vertex_groups[0].add([3], 0.25, "REPLACE")
        else:
            a.data.vertices[3].co.z += 7.5
        a.data.update()
        C.view_layer.update()
        want = value(a)
        n = runtime.scrub_info(C)["len"]
        runtime.goto(C, n - 1)
        kept(a, old, want, value)


def test_a_pose():
    a, b = scene()
    arm = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    C.collection.objects.link(arm)
    H.enter(arm, "EDIT")
    arm.data.edit_bones.new("Bone").tail = (0, 0, 1)
    H.enter(arm, "POSE")
    datarec.set_tracked(arm, True)
    timer(3)
    arm.pose.bones[0].location.x = 1.0
    C.view_layer.update()
    runtime.commit_waiting()
    old = steps(arm)
    arm.pose.bones[0].scale.x = 2.0
    C.view_layer.update()
    runtime.goto(C, 3)
    kept(arm, old, 2.0, lambda o: round(o.pose.bones[0].scale.x, 3))


if __name__ == "__main__":
    for t in [f for n, f in list(globals().items()) if n.startswith("test_")]:
        H.run(t)
    H.finish()
