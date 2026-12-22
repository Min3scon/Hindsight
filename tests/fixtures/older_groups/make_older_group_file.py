"""Make a file of tests/fixtures/older_groups: node groups with panels, recorded and saved by an older build.

    blender -b --factory-startup --python make_older_group_file.py -- CODE OUT.blend

CODE is a checkout of the older build whose engine Blender can import. Made in 4.2 so that every version opens it:
main.blend by the default branch, land.blend by v2/land-rust (f513fdd), both from before a panel's row said which panel
it is in. "O" uses the group "Panels" (a panel with a socket in it, and a panel inside that one), "P" uses "Plain" (no
panels), "Loose" has a panel and only a fake user. Two moves of "O" and one of "P" are recorded.
"""
import os
import sys

CODE, OUT = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, CODE)
import bpy
import tests.harness as H
from tests import t1_gate_lib as L
from hindsight.bl import datarec
from hindsight.core.types import SETTINGS


def group(name, panels):
    g = bpy.data.node_groups.new(name, "GeometryNodeTree")
    for way in ("INPUT", "OUTPUT"):
        g.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
    if panels:
        outer = g.interface.new_panel("Outer")
        g.interface.new_socket("Size", in_out="INPUT", socket_type="NodeSocketFloat", parent=outer)
        g.interface.move_to_parent(g.interface.new_panel("Inner"), outer, 1)
    a, b = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
    g.links.new(a.outputs[0], b.inputs[0])
    return g


H.fresh()
SETTINGS.save_mode = "EMBED"
for name, g in (("O", group("Panels", True)), ("P", group("Plain", False))):
    H.make_mesh(12, name=name).modifiers.new("GN", "NODES").node_group = g
group("Loose", True).use_fake_user = True
L.track_all()
L.tick_like("baseline")
for name in ("O", "P", "O"):
    bpy.data.objects[name].location.x += 1.0
    bpy.context.view_layer.update()
    datarec.finish_operation("Move")
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(OUT), compress=True)
