"""A keyed or driven setting of a struct (force field, cloth, depth of field, ...) is no step when only the frame changes."""
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec, runtime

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


if __name__ == "__main__":
    H.run(test_frames_are_no_steps)
    H.finish()
