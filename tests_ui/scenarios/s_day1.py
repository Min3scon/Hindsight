"""Day 1: a beginner follows a donut tutorial, gets lost, and looks for the place where it went wrong."""
import bpy
from person import Person


def sprinkles(ob):
    m = ob.modifiers.new("Sprinkles", "NODES")
    g = bpy.data.node_groups.new("Sprinkles", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    n = {k: g.nodes.new(t) for k, t in (("in", "NodeGroupInput"), ("out", "NodeGroupOutput"),
         ("pts", "GeometryNodeDistributePointsOnFaces"), ("ins", "GeometryNodeInstanceOnPoints"),
         ("cyl", "GeometryNodeMeshCylinder"), ("join", "GeometryNodeJoinGeometry"))}
    n["cyl"].inputs["Radius"].default_value, n["cyl"].inputs["Depth"].default_value = 0.01, 0.06
    for a, x, b, y in (("in", 0, "pts", 0), ("pts", 0, "ins", 0), ("cyl", 0, "ins", 2), ("ins", 0, "join", 0),
                       ("in", 0, "join", 0), ("join", 0, "out", 0)):
        g.links.new(n[a].outputs[x], n[b].inputs[y])
    m.node_group = g


def paint(name, color):
    def go(ob):
        m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        m.diffuse_color = (*color, 1)
        if not ob.data.materials:
            ob.data.materials.append(m)
        ob.material_slots[0].material = m
    return go


def run(d):
    p = Person(d, "day1", 1)
    yield from p.start()
    yield from p.op("object.select_all", action="SELECT")
    yield from p.op("object.delete", "delete everything")
    yield from p.op("mesh.primitive_torus_add", major_segments=48, minor_segments=16, major_radius=1, minor_radius=0.5)
    d.shot("day1_torus")
    with d.override():
        bpy.ops.view3d.view_selected()
    yield from p.field("name Donut", lambda o: setattr(o, "name", "Donut"))
    yield from p.op("object.shade_smooth")
    for k in ("G X 1 RET", "ctrl+Z", "S 1.2 RET", "R Z 30 RET", "G Z 0.4 RET", "G Z 0.2 ESC"):
        yield from p.keys(k, "go: Ctrl+Z" if k == "ctrl+Z" else None)
    yield from p.op("object.modifier_add", type="SUBSURF")
    for lv in (2, 3, 1):
        yield from p.field(f"subdivision {lv}", lambda o, lv=lv: setattr(o.modifiers[0], "levels", lv))
    yield from p.keys("TAB")
    for i in range(6):                                  # lumps: a vertex, moved with O (proportional) as in the video
        yield from p.op("mesh.select_all", action="DESELECT")
        yield from p.op("mesh.select_random", ratio=0.02, seed=i)
        yield from p.keys("G Z 0.08 RET" if i % 2 else "S 1.1 RET")
        if i == 3:
            yield from p.undo(2)
    yield from p.keys("TAB")
    yield from p.walk("donut")
    # the icing
    yield from p.op("object.duplicate_move", "duplicate for the icing")
    yield from p.field("name Icing", lambda o: setattr(o, "name", "Icing"))
    yield from p.keys("TAB")
    yield from p.op("mesh.select_all", action="DESELECT")
    yield from p.op("mesh.select_random", ratio=0.35, seed=3)
    yield from p.op("mesh.delete", type="VERT")
    yield from p.undo(1)
    yield from p.op("mesh.select_all", action="SELECT")
    yield from p.op("mesh.bisect", plane_co=(0, 0, 0.25), plane_no=(0, 0, 1), clear_inner=True)
    yield from p.keys("TAB")
    yield from p.op("object.modifier_add", type="SOLIDIFY")
    for t in (0.1, 0.03, -0.04):
        yield from p.field(f"thickness {t}", lambda o, t=t: setattr(o.modifiers[-1], "thickness", t))
    yield from p.op("object.modifier_apply", modifier="Subdivision")
    yield from p.op("object.modifier_apply", modifier="Solidify")
    yield from p.field("Pink", paint("Pink", (0.9, 0.3, 0.6)))
    yield from p.mode("SCULPT")
    yield from p.stroke(14)
    yield from p.undo(3)
    yield from p.stroke(8)
    yield from p.look_back()
    yield from p.stroke(8, ctrl=True)
    yield from p.mode("OBJECT")
    yield from p.walk("icing")
    # sprinkles, materials, a picture
    yield from p.field("sprinkles with nodes", sprinkles)
    for dens in (10, 60, 25):
        yield from p.field(f"density {dens}", lambda o, v=dens: setattr(
            o.modifiers["Sprinkles"].node_group.nodes["Distribute Points on Faces"].inputs["Density"], "default_value", v))
    yield from p.op("object.particle_system_add")
    for c in (200, 50):
        yield from p.field(f"particles {c}", lambda o, c=c: setattr(o.particle_systems[0].settings, "count", c))
    yield from p.op("object.particle_system_remove")
    for c in ((0.2, 0.1, 0.9), (0.9, 0.8, 0.1), (0.9, 0.2, 0.5)):
        yield from p.field(f"icing colour {c}", paint("Pink", c))
    yield from p.pick("Donut")
    yield from p.field("Dough", paint("Dough", (0.7, 0.45, 0.2)))

    def small():
        r = bpy.context.scene.render
        r.engine, r.resolution_x, r.resolution_y = "CYCLES", 96, 64
        bpy.context.scene.cycles.samples = 1
    yield from p.field("render small", lambda o: small())
    yield from p.op("render.render")
    yield from p.save(None)
    # it goes wrong
    yield from p.pick("Icing")
    yield from p.mode("SCULPT")
    yield from p.stroke(12)
    yield from p.mode("OBJECT")
    yield from p.keys("S Z 3 RET", "scale by mistake")
    yield from p.op("object.modifier_apply", modifier="Sprinkles")
    yield from p.op("object.join", "join by mistake")
    yield from p.keys("X RET", "X by mistake")
    d.shot("day1_lost")
    yield from p.undo(20)
    d.shot("day1_after_20_undos")
    yield from p.redo(6)
    for s in (0.2, 0.5, 0.8, 0.9, 0.7, 0.75, 0.72, 0.74):
        yield from p.slide(share=s)
    d.shot("day1_found_the_place")
    if bpy.data.objects.get("Icing"):
        yield from p.pick("Icing")
    yield from p.mode("SCULPT")
    yield from p.stroke(15)
    yield from p.mode("OBJECT")
    for i in range(8):
        yield from p.keys(f"R Z {10 + i} RET")
    yield from p.undo(3)
    yield from p.walk("whole_day", 40)
    yield from p.save()
    yield from p.open()
    yield from p.walk("reopened")
    yield from p.end()
