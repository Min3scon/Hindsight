"""Day 4: a rigger and animator. Armature, weights, shape keys, constraints, drivers, keyframes."""
import bpy
from person import Person


def bone(i):
    return bpy.data.objects["Rig"].pose.bones[i]


def run(d):
    p = Person(d, "day4", 4)
    yield from p.start()
    yield from p.op("object.select_all", action="SELECT")
    yield from p.op("object.delete", "delete everything")
    yield from p.op("mesh.primitive_cylinder_add", vertices=24, radius=0.4, depth=4, location=(0, 0, 2))
    yield from p.field("name Arm", lambda o: setattr(o, "name", "Arm"))
    with d.override():
        bpy.ops.view3d.view_selected()
    yield from p.keys("TAB")
    yield from p.op("mesh.select_all", action="SELECT")
    yield from p.op("mesh.subdivide", number_cuts=6)
    yield from p.keys("TAB")
    yield from p.op("object.armature_add", location=(0, 0, 0))
    yield from p.field("name Rig", lambda o: setattr(o, "name", "Rig"))
    yield from p.keys("TAB")
    yield from p.keys("G Z 0.3 RET")
    for i in range(3):
        yield from p.op("armature.extrude_move", TRANSFORM_OT_translate={"value": (0, 0, 1)})
    yield from p.undo(1)
    yield from p.op("armature.extrude_move", TRANSFORM_OT_translate={"value": (0, 0, 1)})
    yield from p.keys("TAB")
    yield from p.walk("bones")
    yield from p.pick("Arm", "Rig")
    yield from p.op("object.parent_set", "parent with automatic weights", type="ARMATURE_AUTO")
    yield from p.pick("Rig")
    yield from p.mode("POSE")
    for i in range(4):                                   # try the bend, take it back, paint, try again
        yield from p.field(f"pick bone {i}", lambda o, i=i: setattr(o.data.bones, "active", o.data.bones[i]))
        yield from p.op("pose.select_all", action="SELECT")
        yield from p.keys(f"R X {15 * (i + 1)} RET")
        yield from p.keys("G Y 0.1 RET")
        yield from p.undo(1 + i % 2)
    yield from p.look_back(4)
    yield from p.op("pose.transforms_clear")
    yield from p.mode("OBJECT")
    yield from p.save(None)
    yield from p.pick("Arm")
    yield from p.mode("WEIGHT_PAINT")
    yield from p.stroke(8)
    yield from p.undo(2)
    yield from p.stroke(4)
    yield from p.op("object.vertex_group_normalize_all", lock_active=False)
    yield from p.op("object.vertex_group_smooth")
    yield from p.look_back(4)
    yield from p.mode("OBJECT")
    yield from p.walk("weights")
    yield from p.op("object.shape_key_add", from_mix=False)
    for i in range(3):                                   # shapes: add, sculpt, slide the value
        yield from p.op("object.shape_key_add", from_mix=False)
        yield from p.mode("SCULPT")
        yield from p.stroke(4)
        yield from p.mode("OBJECT")
        for v in (1.0, 0.3):
            yield from p.field(f"key value {v}", lambda o, v=v: setattr(o.active_shape_key, "value", v))
        if i == 1:
            yield from p.op("object.shape_key_move", type="UP")
            yield from p.op("object.shape_key_remove")
            yield from p.undo(1)
        yield from p.look_back(2)
    yield from p.walk("shape_keys")
    yield from p.save()

    def driver(o):
        c = o.data.shape_keys.key_blocks[1].driver_add("value").driver
        v = c.variables.new()
        v.type = "TRANSFORMS"
        v.targets[0].id, v.targets[0].bone_target = bpy.data.objects["Rig"], bpy.data.objects["Rig"].data.bones[1].name
        v.targets[0].transform_type = "ROT_X"
        c.expression = "var * 0.5"
    yield from p.field("driver on a shape", driver)
    yield from p.field("driver text", lambda o: setattr(
        o.data.shape_keys.animation_data.drivers[0].driver, "expression", "var * 2"))
    yield from p.op("object.empty_add", location=(2, 0, 3))
    yield from p.field("name Target", lambda o: setattr(o, "name", "Target"))
    yield from p.pick("Rig")
    yield from p.mode("POSE")

    def ik(o):
        c = bone(3).constraints.new("IK")
        c.target, c.chain_count = bpy.data.objects["Target"], 2
    yield from p.field("IK", ik)
    for v in (3, 0, 2):
        yield from p.field(f"chain {v}", lambda o, v=v: setattr(bone(3).constraints[0], "chain_count", v))
    yield from p.mode("OBJECT")
    yield from p.walk("ik_and_driver")
    for obj, mode in (("Target", "OBJECT"), ("Rig", "POSE")):   # animate: frame, pose, key, over and over
        yield from p.pick(obj)
        yield from p.mode(mode)
        if mode == "POSE":
            yield from p.op("pose.select_all", action="SELECT")
        for i in range(7):
            yield from p.field(f"frame {1 + i * 10}", lambda o, i=i: bpy.context.scene.frame_set(1 + i * 10))
            yield from p.keys(f"R X {-20 + 8 * i} RET" if mode == "POSE" else f"G X {-0.3 + 0.1 * i:.1f} RET")
            if mode == "POSE":
                yield from p.op("pose.select_all", action="SELECT")
                yield from p.field("key the pose", lambda o: [b.keyframe_insert("rotation_quaternion")
                                                              for b in o.pose.bones])
            else:
                yield from p.field("key the place", lambda o: o.keyframe_insert("location"))
        yield from p.undo(4)
        yield from p.look_back(4)
        yield from p.mode("OBJECT")
    yield from p.walk("animation")
    for i in range(10):                                  # scrubs the timeline and changes keys
        yield from p.field(f"frame {7 * i}", lambda o, i=i: bpy.context.scene.frame_set(7 * i))
        yield from p.field("nudge the rig", lambda o, i=i: setattr(o, "location", (0, 0.05 * i, 0)))
    yield from p.look_back(6)
    yield from p.walk("whole_day", 40)
    yield from p.save()
    yield from p.open()
    yield from p.walk("reopened")
    yield from p.end()
