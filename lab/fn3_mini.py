import sys
import time
import bpy

many = "many" in sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)
domains = []
for i in range(14 if many else 1):
    me = bpy.data.meshes.new("Cube")
    me.from_pydata([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6)])
    ob = bpy.data.objects.new("Domain", me)
    bpy.context.scene.collection.objects.link(ob)
    m = ob.modifiers.new("Fluid", "FLUID")
    m.fluid_type = "DOMAIN"
    domains.append(m.domain_settings)
    bpy.context.view_layer.update()
t, n = time.time(), 0
while time.time() - t < 30 and n < (200 if many else 2800):
    for d in domains:
        d.resolution_max = 33 if d.resolution_max == 32 else 32
    bpy.context.view_layer.update()
    n += 1
    print("round", n, flush=True)
print("RESULT end after", n, "updates of", len(domains), "domains", flush=True)
