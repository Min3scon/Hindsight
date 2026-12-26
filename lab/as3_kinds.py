"""as3_kinds.py: Blender alone: does the placeholder of another kind of missing linked data kill it too when it is assigned? KIND in the environment."""
import os, sys, tempfile, faulthandler
faulthandler.enable()
import bpy
D, O, C = bpy.data, bpy.ops, bpy.context
k = os.environ["KIND"]
d = tempfile.mkdtemp(); F, L = os.path.join(d, "a.blend"), os.path.join(d, "lib.blend")
col = {"mat": "materials", "mesh": "meshes", "action": "actions", "object": "objects", "matgroup": "node_groups", "world": "worlds"}[k]
new = {"mat": lambda: D.materials.new("G"), "mesh": lambda: D.meshes.new("G"), "action": lambda: D.actions.new("G"), "object": lambda: D.objects.new("G", None),
       "matgroup": lambda: D.node_groups.new("G", "ShaderNodeTree"), "world": lambda: D.worlds.new("G")}[k]()
new.use_fake_user = True
O.wm.save_as_mainfile(filepath=L)
O.wm.read_factory_settings(use_empty=True)
O.mesh.primitive_cube_add()
with D.libraries.load(L, link=True) as (s, t):
    setattr(t, col, ["G"])
C.scene["keep"] = {"0": getattr(t, col)[0]}
O.wm.save_as_mainfile(filepath=F); os.rename(L, L + "x"); O.wm.open_mainfile(filepath=F)
g = getattr(D, col)["G"]; ob = C.scene.objects[0]
print("RESULT", k, bpy.app.version_string, "missing", g.is_missing, flush=True)
if k == "mat": ob.data.materials.append(g)
if k == "mesh": ob.data = g
if k == "action": ob.animation_data_create().action = g
if k == "object": ob.parent = g
if k == "world": C.scene.world = g
if k == "matgroup":
    m = D.materials.new("M"); m.use_nodes = True; n = m.node_tree.nodes.new("ShaderNodeGroup"); n.node_tree = g; ob.data.materials.append(m)
C.view_layer.update(); print("RESULT", k, "assigned and updated: fine", flush=True)
O.wm.save_as_mainfile(filepath=F); sys.stdout.flush(); os._exit(0)
