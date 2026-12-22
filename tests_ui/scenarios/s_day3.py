"""Day 3: a hard-surface modeller. Linked duplicates, booleans, arrays, bevels, join, separate, import."""
import os
import bpy
from person import Person


def run(d):
    p = Person(d, "day3", 3)
    yield from p.start()
    yield from p.field("name Body", lambda o: setattr(bpy.data.objects["Cube"], "name", "Body"))
    yield from p.pick("Body")
    for k in ("S X 2 RET", "S Y 1.2 RET", "S Z 0.5 RET"):
        yield from p.keys(k)
    yield from p.op("object.transform_apply", scale=True)
    yield from p.keys("TAB")
    for i in range(4):
        yield from p.op("mesh.select_all", action="DESELECT")
        yield from p.op("mesh.select_random", ratio=0.4, seed=i)
        yield from p.op("mesh.select_mode", type="FACE")
        yield from p.op("mesh.select_all", action="SELECT")
        yield from p.op("mesh.inset", thickness=0.05, use_individual=True)
        yield from p.op("mesh.extrude_region_shrink_fatten", TRANSFORM_OT_shrink_fatten={"value": -0.04})
        yield from p.undo(1 + i % 2)
    yield from p.op("mesh.subdivide", number_cuts=2)
    yield from p.keys("TAB")
    yield from p.walk("body")
    for i in range(4):                                   # bolts, linked: an edit of one is an edit of all
        if i == 0:
            yield from p.op("mesh.primitive_cylinder_add", vertices=12, radius=0.2, depth=0.5, location=(1.5, 1, 0.5))
            yield from p.field("name Bolt", lambda o: setattr(o, "name", "Bolt"))
        else:
            yield from p.op("object.duplicate_move_linked", TRANSFORM_OT_translate={"value": (-0.8, 0, 0)})
    yield from p.keys("TAB")
    yield from p.op("mesh.select_all", action="SELECT")
    yield from p.op("mesh.bevel", offset=0.03, segments=2)
    yield from p.keys("S 0.9 RET")
    yield from p.keys("TAB")
    yield from p.look_back(5)
    yield from p.pick("Bolt")
    yield from p.keys("TAB")
    yield from p.keys("S 1.2 RET")
    yield from p.keys("TAB")
    yield from p.op("object.make_single_user", object=True, obdata=True)
    yield from p.keys("TAB")
    yield from p.keys("S Z 2 RET")
    yield from p.keys("TAB")
    yield from p.walk("bolts")
    yield from p.save(None)
    for i, op in enumerate(("DIFFERENCE", "UNION", "INTERSECT", "DIFFERENCE")):   # booleans, applied and taken back
        yield from p.op("mesh.primitive_cube_add", "add a cutter", size=0.8, location=(1.6 - i, -1, 0.3))
        yield from p.field(f"name Cutter{i}", lambda o, i=i: setattr(o, "name", f"Cutter{i}"))
        yield from p.pick("Body")
        yield from p.op("object.modifier_add", type="BOOLEAN")
        yield from p.field("boolean " + op, lambda o, i=i, op=op: (
            setattr(o.modifiers[-1], "operation", op),
            setattr(o.modifiers[-1], "object", bpy.data.objects[f"Cutter{i}"])))
        yield from p.op("object.modifier_apply", modifier="Boolean")
        if i in (1, 2):
            yield from p.undo(2)
        yield from p.look_back(2)
        yield from p.pick(f"Cutter{i}")
        yield from p.op("object.hide_view_set" if i % 2 else "object.delete")
    yield from p.walk("booleans")
    yield from p.pick("Bolt")
    yield from p.op("object.modifier_add", type="ARRAY")
    for c in (3, 9, 5):
        yield from p.field(f"array {c}", lambda o, c=c: setattr(o.modifiers["Array"], "count", c))
    yield from p.op("object.modifier_add", type="BEVEL")
    for w in (0.01, 0.05):
        yield from p.field(f"bevel {w}", lambda o, w=w: setattr(o.modifiers["Bevel"], "width", w))
    yield from p.op("object.modifier_move_to_index", modifier="Bevel", index=0)
    yield from p.op("object.modifier_apply", modifier="Bevel")
    yield from p.op("object.modifier_apply", modifier="Array")
    yield from p.keys("TAB")
    yield from p.op("mesh.select_all", action="SELECT")
    yield from p.op("mesh.separate", type="LOOSE")
    yield from p.keys("TAB")
    yield from p.undo(3)
    yield from p.redo(3)
    yield from p.look_back(5)
    yield from p.walk("arrays")
    bolts = [o.name for o in bpy.context.scene.objects if o.name.startswith("Bolt")][:4]
    yield from p.pick(*bolts, "Body")
    yield from p.op("object.join")
    f = os.path.join(d.out, "part.obj")
    yield from p.op("wm.obj_export", filepath=f)
    yield from p.op("wm.obj_import", filepath=f)
    yield from p.keys("G Y 4 RET")
    yield from p.op("object.shade_smooth")
    for i in range(12):
        yield from p.keys(("G X 0.3 RET", "R Z 15 RET", "S 1.1 RET")[i % 3])
    yield from p.undo(5)
    yield from p.keys("X RET", "delete the import")
    yield from p.look_back(6)
    yield from p.walk("whole_day", 40)
    yield from p.save()
    yield from p.open()
    yield from p.walk("reopened")
    yield from p.end()
