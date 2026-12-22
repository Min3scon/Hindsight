"""D119: with Record everything, posing an armature is recorded: each pose bone's location, rotation
(and rotation mode), scale, its constraints and custom properties, and the armature's settings (Pose or
Rest Position). Values an animation sets are left out."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import runtime

C = bpy.context


def _r(v):
    return tuple(round(x, 4) for x in v)


def make_rig():
    arm = bpy.data.armatures.new("Rig")
    ob = bpy.data.objects.new("Rig", arm)
    C.scene.collection.objects.link(ob)
    C.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    a = arm.edit_bones.new("Root")
    a.head, a.tail = (0, 0, 0), (0, 0, 1)
    b = arm.edit_bones.new("Tip")
    b.head, b.tail = (0, 0, 1), (0, 0, 2)
    b.parent = a
    bpy.ops.object.mode_set(mode="POSE")
    return ob


def pose_state(ob):
    out = []
    for pb in ob.pose.bones:
        out.append((pb.name, _r(pb.location), pb.rotation_mode, _r(pb.rotation_quaternion), _r(pb.rotation_euler),
                    _r(pb.scale), tuple((c.type, c.name, round(getattr(c, "influence", 1.0), 4)) for c in pb.constraints),
                    pb.get("twist")))
    return (tuple(out), ob.data.pose_position)


def test_pose_comes_back():
    L.fresh_scene()
    ob = make_rig()
    L.track_all()
    L.tick_like("baseline")
    states = [pose_state(ob)]
    root, tip = ob.pose.bones["Root"], ob.pose.bones["Tip"]

    def con():
        c = tip.constraints.new("COPY_ROTATION")
        c.target = bpy.data.objects["A"]
        c.influence = 0.5
    for label, fn in (("move", lambda: setattr(root, "location", (0.5, 0, 0))),
                      ("rotate", lambda: setattr(tip, "rotation_quaternion", (0.7071, 0.7071, 0, 0))),
                      ("mode", lambda: setattr(tip, "rotation_mode", "XYZ")),
                      ("euler", lambda: setattr(tip, "rotation_euler", (0.3, 0.2, 0.1))),
                      ("scale", lambda: setattr(root, "scale", (1.5, 1.5, 1.5))),
                      ("constraint", con),
                      ("influence", lambda: setattr(tip.constraints[0], "influence", 0.25)),
                      ("prop", lambda: tip.__setitem__("twist", 0.75)),
                      ("rest", lambda: setattr(ob.data, "pose_position", "REST"))):
        fn()
        L.tick_like(label)
        states.append(pose_state(ob))
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(ob)
    assert len(h.entries) == len(states) - 1, (len(h.entries), len(states))
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert pose_state(ob) in states, (pos, pose_state(ob))
    runtime._goto_history(h, 0, True)
    assert pose_state(ob) == states[0], (pose_state(ob), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert pose_state(ob) == states[-1], (pose_state(ob), states[-1])


def test_animated_bone_left_out():
    L.fresh_scene()
    ob = make_rig()
    root = ob.pose.bones["Root"]
    root.location = (0, 0, 0)
    root.keyframe_insert("location", frame=1)
    root.location = (2, 0, 0)
    root.keyframe_insert("location", frame=20)
    C.scene.frame_set(5)
    L.track_all()
    L.tick_like("baseline")
    h = runtime.history_of(ob)
    n = len(h.entries) if h else 0
    for f in (10, 15):
        C.scene.frame_set(f)
        L.tick_like("frame")
    h = runtime.history_of(ob)
    assert (len(h.entries) if h else 0) == n
    at15 = _r(root.location)
    ob.pose.bones["Tip"].scale = (2, 2, 2)
    L.tick_like("scale tip")
    h = runtime.history_of(ob)
    runtime._goto_history(h, h.cursor - 1, True)
    assert _r(ob.pose.bones["Tip"].scale) == (1, 1, 1)
    assert _r(root.location) == at15, (_r(root.location), at15)


def bone_state(ob):
    # by name: a bone made again is listed after the others (Blender's order of making them)
    return tuple(sorted((b.name, b.parent.name if b.parent else None, _r(b.head_local), _r(b.tail_local),
                  _r([x for r in b.matrix_local for x in r]), b.use_connect, b.use_deform,
                  tuple(sorted(c.name for c in b.collections))) for b in ob.data.bones))


def edit(ob, fn):
    C.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    fn(ob.data.edit_bones)
    bpy.ops.object.mode_set(mode="OBJECT")


def test_bones_come_back():
    """D129: Edit Mode changes to bones (adding, moving, rolling, parenting, removing) are recorded
    when Edit Mode ends, and going back puts the bones back, in Object or Pose Mode."""
    L.fresh_scene()
    ob = make_rig()
    bpy.ops.object.mode_set(mode="OBJECT")
    L.track_all()
    L.tick_like("baseline")
    states = [bone_state(ob)]

    def add(eb):
        b = eb.new("Extra")
        b.head, b.tail = (1, 0, 0), (1, 0, 1)
        b.parent = eb["Root"]

    def move(eb):
        eb["Tip"].tail = (0.5, 0, 2.5)

    def roll(eb):
        eb["Extra"].roll = 0.7

    def remove(eb):
        eb.remove(eb["Tip"])
    for label, fn in (("add bone", lambda: edit(ob, add)), ("move tail", lambda: edit(ob, move)),
                      ("roll", lambda: edit(ob, roll)),
                      ("deform", lambda: setattr(ob.data.bones["Extra"], "use_deform", False)),
                      ("collection", lambda: ob.data.collections.new("Face").assign(ob.data.bones["Extra"])),
                      ("remove", lambda: edit(ob, remove))):
        fn()
        L.tick_like(label)
        states.append(bone_state(ob))
    assert all(x != y for x, y in zip(states, states[1:])), states
    h = runtime.history_of(ob)
    assert len(h.entries) == len(states) - 1, (len(h.entries), [e.meta.get("label") for e in h.entries])
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert bone_state(ob) in states, (pos, bone_state(ob), states[pos] if pos < len(states) else None)
        assert ob.mode == "OBJECT"
    runtime._goto_history(h, 0, True)
    assert bone_state(ob) == states[0], (bone_state(ob), states[0])
    runtime._goto_history(h, len(h.entries), True)
    assert bone_state(ob) == states[-1], (bone_state(ob), states[-1])
    C.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="POSE")
    runtime._goto_history(h, 1, True)
    assert bone_state(ob) == states[1] and ob.mode == "POSE", (ob.mode, bone_state(ob))


def _comes_back(animated):
    """#15 (found by tests/addon_harness.py with Import BVH, Rigify and Pose Library): an armature object
    added in a step comes back without a pose when the timeline goes past that step again (Blender makes
    an object's pose on its first evaluation), so its recorded pose was not written and Blender then made
    the default one: rotation mode Quaternion, rest transforms. One with an animation (what Import BVH
    makes) comes back from its body (what the step that deleted it keeps), which had no pose, nor the pose
    bones' other settings (Rigify's locks and widgets)."""
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    start = L.max_seq()
    bpy.ops.object.armature_add(location=(0, 0, 3))
    pb = C.object.pose.bones[0]
    pb.rotation_mode, pb.location = "XYZ", (0, 0.5, 0)
    pb.lock_location, pb.lock_rotation_w, pb.custom_shape_scale_xyz = (True, False, True), True, (2, 2, 2)
    if animated:                        # and a driver on a constraint of the pose (Rigify's switches)
        pb.keyframe_insert("location", frame=1)
        pb.constraints.new("COPY_ROTATION").name = "Switch"
        pb.constraints["Switch"].driver_add("influence").driver.expression = "0.25"
    L.tick_like("add a posed armature")
    if not animated:                    # (a later pose step wrote the pose over the body's object)
        pb = C.object.pose.bones[0]
        pb.rotation_euler = (0.3, 0, 0)
        L.tick_like("pose it")
    settings = lambda ob: ([(tuple(p.lock_location), p.lock_rotation_w, _r(p.custom_shape_scale_xyz)) for p in ob.pose.bones],
                           sorted(d.data_path for d in ob.animation_data.drivers) if ob.animation_data else [])
    want = pose_state(C.object), settings(C.object)
    C.scene.hindsight.use_global = True
    try:
        L.goto_after(start)
        assert "Armature" not in C.scene.objects
        L.goto_after(L.max_seq())
        ob = C.scene.objects["Armature"]
        C.view_layer.update()
        assert (pose_state(ob), settings(ob)) == want, ((pose_state(ob), settings(ob)), want)
    finally:
        C.scene.hindsight.use_global = False


def test_pose_of_an_armature_that_comes_back():
    _comes_back(animated=False)


def test_pose_of_an_animated_armature_that_comes_back():
    _comes_back(animated=True)


def _targets(c):
    return [(t.target.name if t.target else None, t.subtarget, round(t.weight, 4)) for t in c.targets]


def test_armature_constraint_targets():
    """#15 (Rigify's parent switches, found by tests/addon_harness.py): the Armature constraint keeps its bones
    in a list (targets), which wasn't recorded: adding one or changing its weight was no step."""
    L.fresh_scene()
    rig = make_rig()
    bpy.ops.object.mode_set(mode="OBJECT")
    ob = bpy.data.objects["A"]
    ob.constraints.new("ARMATURE")
    L.track_all()
    L.tick_like("baseline")
    c = ob.constraints[0]
    states = [_targets(c)]

    def add():
        t = c.targets.new()
        t.target, t.subtarget, t.weight = rig, "Root", 0.5
    for label, fn in (("add a target", add), ("weight", lambda: setattr(c.targets[0], "weight", 0.75)),
                      ("bone", lambda: setattr(c.targets[0], "subtarget", "Tip"))):
        fn()
        L.tick_like(label)
        states.append(_targets(c))
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == len(states) - 1, (h and len(h.entries), states)
    for pos in list(range(len(h.entries), -1, -1)) + list(range(len(h.entries) + 1)):
        runtime._goto_history(h, pos, True)
        assert _targets(ob.constraints[0]) == states[pos], (pos, _targets(ob.constraints[0]), states[pos])


def test_rig_settings_of_an_armature_that_comes_back():
    """#15 (Rigify, found by tests/addon_harness.py): an armature that comes back from its body lost a pose
    bone's custom shape transform (another pose bone), the Armature constraint's targets (with a driver on a
    weight, which then failed) and, on Blender 5, a pose bone's own hide (Rigify hides its helper bones)."""
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    start = L.max_seq()
    ob = make_rig()
    bpy.ops.object.mode_set(mode="OBJECT")
    root, tip = ob.pose.bones["Root"], ob.pose.bones["Tip"]
    root.custom_shape_transform = tip
    c = tip.constraints.new("ARMATURE")
    for w in (0.5, 1.0):
        t = c.targets.new()
        t.target, t.subtarget, t.weight = ob, "Root", w
    c.targets[1].driver_add("weight").driver.expression = "0.25"
    if "hide" in tip.bl_rna.properties:         # Blender 5: a pose bone's own (4.2 has only the bone's, a UI state)
        tip.hide = True

    def state(ob):
        tip = ob.pose.bones["Tip"]
        return (getattr(ob.pose.bones["Root"].custom_shape_transform, "name", None),
                [x[:2] + (x[2] if i == 0 else None,) for i, x in enumerate(_targets(tip.constraints[0]))]
                if len(tip.constraints) else None,
                sorted(d.data_path for d in ob.animation_data.drivers) if ob.animation_data else [],
                getattr(tip, "hide", None))
    L.tick_like("add a rig")
    want = state(ob)
    assert want[0] == "Tip" and len(want[1]) == 2 and want[2], want
    C.scene.hindsight.use_global = True
    try:
        L.goto_after(start)
        assert "Rig" not in C.scene.objects
        L.goto_after(L.max_seq())
        ob = C.scene.objects["Rig"]
        C.view_layer.update()
        assert state(ob) == want, (state(ob), want)
    finally:
        C.scene.hindsight.use_global = False


def _back_and_forward(start, name):
    """Go back past the step that made the object `name`, then forward again; the object that came back."""
    C.scene.hindsight.use_global = True
    try:
        L.goto_after(start)
        assert name not in C.scene.objects
        L.goto_after(L.max_seq())
    finally:
        C.scene.hindsight.use_global = False
    ob = C.scene.objects[name]
    C.view_layer.update()
    return ob


def test_driver_modifiers_of_an_armature_that_comes_back():
    """#15 (Rigify's IK and FK switches, found by tests/addon_harness.py): a driver's F-curve modifiers (Rigify
    inverts a switch with a Generator, 1 - x) were not recorded, so an armature that came back drove its
    constraints' influence, and on Blender 5 its helper bones' hide, the wrong way round."""
    L.fresh_scene()
    L.track_all()
    L.tick_like("baseline")
    start = L.max_seq()
    ob = make_rig()
    bpy.ops.object.mode_set(mode="OBJECT")
    tip = ob.pose.bones["Tip"]
    paths = [(tip.constraints.new("COPY_ROTATION"), "influence")]
    if "hide" in tip.bl_rna.properties:         # Blender 5: a pose bone's own hide (Rigify drives it)
        paths.append((tip, "hide"))
    for owner, prop in paths:
        fc = owner.driver_add(prop)
        fc.driver.type, fc.driver.expression = "SCRIPTED", "0.0"
        while len(fc.modifiers):                # (Blender 4 adds a Generator 0 + x)
            fc.modifiers.remove(fc.modifiers[0])
        m = fc.modifiers.new("GENERATOR")
        m.coefficients = (1.0, -1.0)

    def state(ob):
        tip = ob.pose.bones["Tip"]
        return ([(fc.data_path, [(m.type, m.mode, _r(m.coefficients)) for m in fc.modifiers])
                 for fc in ob.animation_data.drivers],
                round(tip.constraints[0].influence, 4), getattr(tip, "hide", None))
    L.tick_like("add a rig with switches")
    C.view_layer.update()
    want = state(ob)
    assert want[1] == 1.0 and want[2] in (None, True), want
    ob = _back_and_forward(start, "Rig")
    assert state(ob) == want, (state(ob), want)


def test_addon_bone_settings_of_an_armature_that_comes_back():
    """#15 (Rigify's rigify_type and rigify_parameters, found by tests/addon_harness.py): Blender 5 keeps an
    add-on's pose bone settings apart from the custom properties, and the body kept them only through the
    add-on's properties: an armature that came back while the add-on was off lost them, and a group of
    settings (rigify_parameters) was lost even with the add-on on. Blender 4 keeps them as custom properties."""

    class HSBoneParams(bpy.types.PropertyGroup):
        size: bpy.props.FloatProperty(default=1.0)

    def register():
        bpy.utils.register_class(HSBoneParams)
        bpy.types.PoseBone.hs_type = bpy.props.StringProperty()
        bpy.types.PoseBone.hs_params = bpy.props.PointerProperty(type=HSBoneParams)

    def unregister():
        del bpy.types.PoseBone.hs_type, bpy.types.PoseBone.hs_params
        bpy.utils.unregister_class(HSBoneParams)

    def state(ob):
        tip = ob.pose.bones["Tip"]
        return tip.hs_type, round(tip.hs_params.size, 4)

    register()
    try:
        L.fresh_scene()
        L.track_all()
        L.tick_like("baseline")
        start = L.max_seq()
        ob = make_rig()
        bpy.ops.object.mode_set(mode="OBJECT")
        ob.pose.bones["Tip"].hs_type, ob.pose.bones["Tip"].hs_params.size = "limbs.arm", 2.5
        L.tick_like("add a rig")
        want = state(ob)
        assert want == ("limbs.arm", 2.5), want
        ob = _back_and_forward(start, "Rig")               # the add-on on
        assert state(ob) == want, ("on", state(ob), want)
        unregister()                                       # and off
        try:
            _back_and_forward(start, "Rig")
        finally:
            register()
        assert state(C.scene.objects["Rig"]) == want, ("off", state(C.scene.objects["Rig"]), want)
    finally:
        unregister()


def test_addon_bone_setting_is_a_step():
    """#15 (Rigify's Rig Type, in the hand scenario): Blender 5 keeps a pose bone's add-on settings apart from
    its custom properties, and a step read only the custom properties, so setting one (a rig type, as Rigify's
    Bone panel does) was no step; going back and forward must put it back. Blender 4 keeps them together."""
    bpy.types.PoseBone.hs_kind = bpy.props.StringProperty()
    try:
        L.fresh_scene()
        ob = make_rig()
        bpy.ops.object.mode_set(mode="OBJECT")
        L.track_all()
        L.tick_like("baseline")
        tip = ob.pose.bones["Tip"]
        for v in ("limbs.arm", "limbs.leg"):
            tip.hs_kind = v
            L.tick_like("rig type")
        h = runtime.history_of(ob)
        assert h is not None and len(h.entries) == 2, h and len(h.entries)
        for pos, want in ((1, "limbs.arm"), (0, ""), (2, "limbs.leg")):
            runtime._goto_history(h, pos, True)
            assert tip.hs_kind == want, (pos, tip.hs_kind, want)
    finally:
        del bpy.types.PoseBone.hs_kind


def test_body_reads_the_pose_once_a_step():
    """R095: a step that changes an armature reads its body twice (the scene's kept bodies, then the object's
    own changes); its pose (on a generated Rigify rig most of the body) is read for the first only, from the
    pose the step's capture keeps when there is one."""
    L.fresh_scene()
    ob = make_rig()
    bpy.ops.object.mode_set(mode="OBJECT")
    L.track_all()
    L.tick_like("baseline")
    from hindsight.bl.adapters import bones
    real_pose, real_settings, calls = bones.pose_values, bones._pose_settings, []
    bones.pose_values = lambda o: calls.append("pose") or real_pose(o)
    bones._pose_settings = lambda *a: calls.append("settings") or real_settings(*a)
    try:
        ob.pose.bones["Root"].location = (0.5, 0, 0)
        L.tick_like("move")
    finally:
        bones.pose_values, bones._pose_settings = real_pose, real_settings
    h = runtime.history_of(ob)
    assert h is not None and len(h.entries) == 1, h and len(h.entries)
    assert calls.count("settings") == 1 and calls.count("pose") <= 1, calls


if __name__ == "__main__":
    H.run(test_addon_bone_setting_is_a_step)
    H.run(test_body_reads_the_pose_once_a_step)
    H.run(test_armature_constraint_targets)
    H.run(test_rig_settings_of_an_armature_that_comes_back)
    H.run(test_driver_modifiers_of_an_armature_that_comes_back)
    H.run(test_addon_bone_settings_of_an_armature_that_comes_back)
    H.run(test_pose_comes_back)
    H.run(test_animated_bone_left_out)
    H.run(test_bones_come_back)
    H.run(test_pose_of_an_armature_that_comes_back)
    H.run(test_pose_of_an_animated_armature_that_comes_back)
    H.finish()
