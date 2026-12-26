"""does Blender play a tree's curve again because a driver on the tree ran, or an object using it was shown?"""
import bpy, os, sys
C, D = bpy.context, bpy.data
bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.mesh.primitive_cube_add(); o = C.object
e = D.objects.new("E", None); C.collection.objects.link(e)
m = D.materials.new("M"); m.use_nodes = True; o.data.materials.append(m); t = m.node_tree
v = t.nodes.new("ShaderNodeValue"); w = t.nodes.new("ShaderNodeValue"); w.name = "W"; s = v.outputs[0]
s.default_value = 0.0; s.keyframe_insert("default_value", frame=1)
d = w.outputs[0].driver_add("default_value").driver; x = d.variables.new(); x.targets[0].id = e; x.targets[0].data_path = "location.x"; d.expression = "var"
C.scene.frame_set(1); C.view_layer.update()
def say(n, f):
    s.default_value = 0.7; C.view_layer.update(); a = s.default_value; f(); C.view_layer.update(); print("PROBE", bpy.app.version_string, n, "typed", round(a, 3), "then", round(s.default_value, 3), "driven", round(w.outputs[0].default_value, 3))
say("nothing", lambda: None)
say("driver source moved", lambda: setattr(e.location, "x", 5))
say("object moved", lambda: setattr(o.location, "x", 5))
say("hide", lambda: setattr(o, "hide_viewport", True))
say("show", lambda: setattr(o, "hide_viewport", False))
say("tree tagged", lambda: t.update_tag())
say("other object hidden", lambda: setattr(e, "hide_viewport", True))
sys.stdout.flush(); os._exit(0)
