"""Day 2: a character sculptor. Remesh, Dyntopo, masks, mirrored parts, Multires; compares and saves often."""
import bpy
from person import Person


def dyntopo(p, on):
    ob = bpy.context.active_object
    if ob.use_dynamic_topology_sculpting != on:
        yield from p.op("sculpt.dynamic_topology_toggle", "Dyntopo " + ("on" if on else "off"))


def run(d):
    p = Person(d, "day2", 2)
    yield from p.start()
    yield from p.op("object.select_all", action="SELECT")
    yield from p.op("object.delete", "delete everything")
    yield from p.op("mesh.primitive_ico_sphere_add", subdivisions=5, radius=1.2)
    yield from p.field("name Head", lambda o: setattr(o, "name", "Head"))
    with d.override():
        bpy.ops.view3d.view_selected()
    yield from p.mode("SCULPT")
    yield from p.stroke(16)
    yield from p.save(None)
    yield from p.look_back()
    for size in (0.12, 0.08):
        yield from p.field(f"voxel size {size}", lambda o, s=size: setattr(o.data, "remesh_voxel_size", s))
        yield from p.op("object.voxel_remesh")
        yield from p.stroke(8)
        yield from p.look_back()
    yield from p.undo(4)
    yield from p.stroke(5)
    yield from p.walk("blockout")
    for r in range(2):
        yield from dyntopo(p, True)
        yield from p.stroke(8)
        yield from p.undo(3)
        yield from p.stroke(3, ctrl=True)
        yield from p.save()
        yield from dyntopo(p, False)
        yield from p.look_back()
    yield from p.walk("dyntopo")
    for r in range(3):                                   # masks: fill, invert, clear, sculpt between
        yield from p.op("paint.mask_flood_fill", "mask fill", mode="VALUE", value=1.0 if r else 0.5)
        yield from p.stroke(2)
        yield from p.op("paint.mask_flood_fill", "mask invert", mode="INVERT")
        yield from p.stroke(4)
        if r == 1:
            yield from p.undo(3)
        yield from p.op("paint.mask_flood_fill", "mask clear", mode="VALUE", value=0.0)
        yield from p.look_back(2)
    yield from p.walk("masks")
    yield from p.mode("OBJECT")                          # ears: a part, mirrored, applied, joined
    yield from p.op("mesh.primitive_uv_sphere_add", "add an ear", segments=24, ring_count=12, radius=0.35,
                    location=(1.2, 0, 0.3))
    yield from p.field("name Ear", lambda o: setattr(o, "name", "Ear"))
    yield from p.keys("S X 0.4 RET")
    yield from p.op("object.modifier_add", type="MIRROR")
    yield from p.field("mirror object", lambda o: setattr(o.modifiers[0], "mirror_object", bpy.data.objects["Head"]))
    yield from p.mode("SCULPT")
    yield from p.stroke(4)
    yield from p.mode("OBJECT")
    yield from p.op("object.modifier_apply", modifier="Mirror")
    yield from p.op("object.transform_apply", scale=True)
    yield from p.look_back(4)
    yield from p.save()
    yield from p.pick("Ear", "Head")
    yield from p.op("object.join")
    yield from p.undo(1)
    yield from p.pick("Ear", "Head")
    yield from p.op("object.join")
    yield from p.walk("ears")
    yield from p.op("object.modifier_add", type="MULTIRES")
    for lv in range(2):
        yield from p.op("object.multires_subdivide", modifier="Multires", mode="CATMULL_CLARK")
        yield from p.mode("SCULPT")
        yield from p.stroke(7)
        yield from p.look_back()
        yield from p.save()
        yield from p.mode("OBJECT")
    yield from p.field("sculpt level 1", lambda o: setattr(o.modifiers["Multires"], "sculpt_levels", 1))
    yield from p.mode("SCULPT")
    yield from p.stroke(6)
    yield from p.undo(8)
    yield from p.redo(5)
    yield from p.stroke(6)
    yield from p.mode("OBJECT")
    yield from p.walk("multires", 30)
    yield from p.op("object.modifier_apply", modifier="Multires")
    yield from p.mode("SCULPT")
    yield from p.stroke(6)
    yield from p.mode("OBJECT")
    yield from p.walk("whole_day", 40)
    yield from p.save()
    yield from p.open()
    yield from p.walk("reopened")
    yield from p.end()
