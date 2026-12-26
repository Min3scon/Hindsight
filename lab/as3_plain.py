"""as3_plain.py: Blender alone, no Hindsight: a linked group whose library is gone, put on a modifier. HOW in the environment."""
import os, sys, tempfile, faulthandler
faulthandler.enable()
import bpy
D, O = bpy.data, bpy.ops
how = os.environ.get("HOW", "assign")
d = tempfile.mkdtemp(); F, L = os.path.join(d, "a.blend"), os.path.join(d, "lib.blend")
say = lambda *a: print("RESULT", how, *a, flush=True)
g = D.node_groups.new("G", "GeometryNodeTree"); g.use_fake_user = True
if "io" in how:
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"); g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
O.wm.save_as_mainfile(filepath=L)
O.wm.read_factory_settings(use_empty=True)
O.mesh.primitive_cube_add()
with D.libraries.load(L, link=True) as (s, t):
    t.node_groups = ["G"]
m = bpy.context.object.modifiers.new("N", "NODES")
if "used" in how:
    m.node_group = t.node_groups[0]
bpy.context.scene["keep"] = {"0": t.node_groups[0]}
O.wm.save_as_mainfile(filepath=F)
os.rename(L, L + "x")
O.wm.open_mainfile(filepath=F)
g = D.node_groups[0]; m = bpy.context.scene.objects[0].modifiers[0]
say(bpy.app.version_string, "opened: missing", g.is_missing, "users", g.users, "on the modifier", m.node_group, "idname", repr(g.bl_idname), repr(g.type))
if "used" in how:
    bpy.context.view_layer.update(); say("update with it, as opened: fine")
    m.node_group = None; bpy.context.view_layer.update(); say("taken off: fine")
say("nodes", len(g.nodes));
m.node_group = g; say("assigned")
bpy.context.view_layer.update(); say("updated: fine")
O.wm.save_as_mainfile(filepath=F); say("saved: fine")
sys.stdout.flush(); os._exit(0)
