import bpy
from hindsight.bl import datarec


def make(blend, tick):
    C, D = bpy.context, bpy.data
    bpy.ops.mesh.primitive_cube_add()
    o = C.object
    o.name, o.data.name = "O", "Its mesh"
    o.modifiers.new("Bevel", "BEVEL")
    m = D.materials.new("Paint")
    m.use_nodes = True
    o.data.materials.append(m)
    g = D.node_groups.new("Its group", "ShaderNodeTree")
    g.interface.new_socket("Amount", in_out="INPUT", socket_type="NodeSocketFloat")
    g.interface.new_socket("Out", in_out="OUTPUT", socket_type="NodeSocketFloat")
    a, z, x = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput"), g.nodes.new("ShaderNodeMath")
    g.links.new(a.outputs[0], x.inputs[0])
    g.links.new(x.outputs[0], z.inputs[0])
    n = m.node_tree.nodes.new("ShaderNodeGroup")
    n.node_tree = g
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    m.node_tree.links.new(n.outputs[0], p.inputs["Metallic"])
    flat = D.materials.new("Flat")          # without nodes: 5.0 has no such material any more
    o.data.materials.append(flat)
    lamp = D.objects.new("Lamp", D.lights.new("Its light", "AREA"))
    C.scene.collection.objects.link(lamp)
    sun = D.objects.new("Sun", D.lights.new("Its sun", "SUN"))
    sun.data.use_nodes = True
    C.scene.collection.objects.link(sun)
    cam = C.scene.camera = D.objects.new("Cam", D.cameras.new("Its camera"))
    C.scene.collection.objects.link(cam)
    w = C.scene.world = D.worlds.new("Sky")
    w.use_nodes = True
    C.view_layer.update()
    for i in (o, lamp, sun, cam, C.scene):
        datarec.set_tracked(i, True)
    datarec.finish_operation("baseline")

    def step(change):
        change()
        C.view_layer.update()
        datarec.finish_operation("Step")
    step(lambda: setattr(o.location, "x", 1.0))
    step(lambda: setattr(o.modifiers["Bevel"], "width", 0.3))
    step(lambda: setattr(m, "diffuse_color", (1, 0, 0, 1)))
    step(lambda: setattr(flat, "diffuse_color", (0, 0, 1, 1)))
    step(lambda: setattr(p.inputs["Roughness"], "default_value", 0.25))
    step(lambda: setattr(x.inputs[1], "default_value", 0.75))
    step(lambda: setattr(lamp.data, "energy", 50.0))
    step(lambda: setattr(sun.data, "energy", 3.0))
    step(lambda: setattr(w, "color", (0.5, 0.1, 0.1)))
    step(lambda: setattr(w.node_tree.nodes["Background"].inputs[1], "default_value", 2.0))
    step(lambda: setattr(cam.data, "lens", 35.0))
    step(lambda: setattr(o.data, "remesh_voxel_size", 0.05))
    step(lambda: o.modifiers.new("Solidify", "SOLIDIFY"))
    step(lambda: setattr(C.scene.render, "resolution_x", 640))
    if __import__("os").environ.get("DRV"):      # a source, two drivers on it, the source goes
        def drive(idb, path, text):
            f = idb.driver_add(path); v = f.driver.variables.new()
            v.name, v.type = "far", "TRANSFORMS"
            v.targets[0].id, v.targets[0].transform_type = sun, "LOC_X"
            f.driver.expression = text
        step(lambda: setattr(sun.location, "x", 5.0))
        step(lambda: drive(p.inputs["Roughness"], "default_value", "far * 0.125"))
        step(lambda: drive(lamp.data, "energy", "far * 2"))
        step(lambda: D.objects.remove(sun))
    bpy.ops.wm.save_as_mainfile(filepath=blend, compress=True)
