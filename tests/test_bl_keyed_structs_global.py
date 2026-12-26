"""A keyed or driven setting of a struct (force field, cloth, depth of field, ...) is no step when only the frame changes."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, idmap, runtime

D = bpy.data
S = lambda: bpy.context.scene


def mod(kind):
    return lambda o: o.modifiers.new("M", kind)


def of(kind, *path):
    def make(o):
        st = mod(kind)(o)
        if kind == "FLUID":
            st.fluid_type = "DOMAIN" if path[0] == "domain_settings" else "FLOW"
            bpy.context.view_layer.update()
        for p in path:
            st = getattr(st, p)
        return st
    return make


def ops(op, attr):
    def make(o):
        op()
        return getattr(o, attr)
    return make


def body(o):
    if S().rigidbody_world is None:
        bpy.ops.rigidbody.world_add()
    bpy.ops.rigidbody.object_add()
    return o.rigid_body


def camera(o):
    S().camera = c = D.objects.new("Cam", D.cameras.new("Cam"))
    S().collection.objects.link(c)
    return c.data.dof


def lineart(o):
    o.data.materials.append(D.materials.new("Mt"))
    return o.data.materials[0].lineart


STRUCTS = [("field", ops(lambda: bpy.ops.object.forcefield_toggle(), "field"), "strength", 1.0, 9.0),
           ("drag", ops(lambda: bpy.ops.object.forcefield_toggle(), "field"), "linear_drag", 1.0, 9.0),
           ("harmonic", ops(lambda: bpy.ops.object.forcefield_toggle(), "field"), "quadratic_drag", 1.0, 9.0),
           ("rest length", ops(lambda: bpy.ops.object.forcefield_toggle(), "field"), "rest_length", 1.0, 9.0),
           ("flow", ops(lambda: bpy.ops.object.forcefield_toggle(), "field"), "flow", 1.0, 9.0),
           ("pinned cloth", of("CLOTH", "settings"), "pin_stiffness", 1.0, 9.0),
           ("collision", of("COLLISION", "settings"), "damping", 0.1, 0.9), ("rigid body", body, "friction", 0.2, 0.9),
           ("cloth", of("CLOTH", "settings"), "mass", 0.3, 3.0), ("cloth collision", of("CLOTH", "collision_settings"), "distance_min", 0.015, 0.1),
           ("effector weights", of("CLOTH", "settings", "effector_weights"), "gravity", 1.0, 0.2), ("soft body", of("SOFT_BODY", "settings"), "friction", 0.5, 5.0),
           ("fluid domain", of("FLUID", "domain_settings"), "alpha", 1.0, 3.0), ("fluid flow", of("FLUID", "flow_settings"), "temperature", 1.0, 4.0),
           ("dof", camera, "aperture_fstop", 2.8, 8.0), ("line art", lineart, "mat_occlusion", 1, 6),
           ("view", lambda o: S().view_settings, "exposure", 0.1, 0.9)]


def keyed(st, prop, a, b):
    for frame, v in ((1, a), (20, b)):
        setattr(st, prop, v)
        assert st.keyframe_insert(prop, frame=frame)


def driven(st, prop, a, b):
    d = st.driver_add(prop).driver
    d.expression = f"{a} + frame * {(b - a) / 20}"


def test_frames_are_no_steps():
    wrong = []
    for how in (keyed, driven):
        for name, make, prop, a, b in STRUCTS:
            L.fresh_scene()
            o = D.objects["B"]
            bpy.context.view_layer.objects.active = o
            o.select_set(True)
            st = make(o)
            how(st, prop, a, b)
            S().frame_set(1)
            L.track_all()
            for _ in range(2):
                L.tick_like("set up"); runtime._tick_once(); datarec.tick()
            count = lambda: sum(len(h.entries) for h in runtime.reg().histories.values())
            n, seen = count(), set()
            for frame in (5, 12, 20):
                S().frame_set(frame)
                seen.add(round(getattr(st, prop), 4))
                bpy.context.view_layer.update(); L.tick_like("Change"); runtime._tick_once(); datarec.tick()
            if count() != n or len(seen) < 3:
                wrong.append((how.__name__, name, count() - n, len(seen)))
    assert not wrong, wrong


def test_a_jump_to_what_is_gone_cuts_nothing():
    """A setting that points to something deleted since (the bake cage, the rigid body world's collection): the slider
    can't put it back, and what is there instead is no step, or it cuts the ones ahead."""
    def tick():
        for _ in range(3):
            bpy.context.view_layer.update(); L.tick_like("x"); runtime._tick_once(); datarec.tick()

    def scene_history():
        return next(h for h in runtime.reg().histories.values() if idmap.uid_of(S()) in h.members)

    def scene_steps():
        return [e.step.seq for e in scene_history().entries]

    def body(name):
        bpy.context.view_layer.objects.active = D.objects[name]
        bpy.ops.rigidbody.object_add()

    def cage(name): S().render.bake.cage_object = D.objects[name]
    def margin(): S().render.bake.margin = 5
    def substeps(): S().rigidbody_world.substeps_per_frame = 20
    wrong = []
    for use_global, does, stays in (
            (False, (lambda: cage("P"), margin, lambda: D.objects.remove(D.objects["P"])), 2),
            (True, (lambda: body("P"), substeps, bpy.ops.rigidbody.world_remove, bpy.ops.rigidbody.world_add, lambda: body("Q")), 2)):
        L.fresh_scene()
        for name in "PQ":
            bpy.ops.mesh.primitive_cube_add()
            bpy.context.object.name = name
        L.track_all(); S().hindsight.use_global = use_global; tick()
        for do in does:
            do(); tick()
        steps = scene_steps()[:stays]
        h = scene_history()
        top = len(runtime._groups(runtime._visible_uids())) if use_global else len(h.entries)
        for at in range(top - 1, -1, -1):
            runtime.global_goto(bpy.context, at, True) if use_global else runtime._goto_history(h, at, True)
            tick()
        if len(steps) != stays or scene_steps()[:stays] != steps:
            wrong.append((use_global, steps, scene_steps()))
    assert not wrong, wrong


if __name__ == "__main__":
    H.run(test_frames_are_no_steps)
    H.run(test_a_jump_to_what_is_gone_cuts_nothing)
    H.finish()
