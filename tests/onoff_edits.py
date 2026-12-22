"""The edits of test_bl_on_off.py: a seeded list of (kind, seed). An edit picks what it works on from the open
scene with its own seed, so a shorter list is still a valid list. No Hindsight code runs here."""
import os
import random

import bpy
import numpy as np

import tests.harness as H
import tests.t1_ops as T

ops, D, C = bpy.ops, bpy.data, bpy.context
GP3 = bpy.app.version >= (4, 3, 0)


class Skip(Exception):
    """Nothing to do this edit on."""


def pick(r, items):
    items = sorted(items, key=lambda i: i.name)
    if not items:
        raise Skip
    return r.choice(items)


def obs(*types):
    return [o for o in C.view_layer.objects if (not types or o.type in types) and not o.hide_get()
            and o.library is None and o.visible_get()]


def click(ob, more=()):
    T.select(ob.name, *(m.name for m in more), active=ob.name)
    return ob


def mesh(r):
    return click(pick(r, [o for o in obs("MESH") if len(o.data.polygons) > 3]))


def build():
    T.build_scene()
    ops.object.camera_add(location=(0, -9, 3)); C.scene.camera = C.object
    ops.object.light_add(type="AREA")
    ops.object.armature_add()
    ops.curve.primitive_bezier_curve_add()
    ops.object.text_add()
    (ops.object.grease_pencil_add if GP3 else ops.object.gpencil_add)(type="STROKE")
    ob = D.objects.new("Hair", D.hair_curves.new("Hair"))
    ob.data.add_curves([4] * 5)
    C.scene.collection.objects.link(ob)
    D.images.new("Paint", 8, 8)
    D.texts.new("Notes").write("one")
    C.scene.world = D.worlds.new("World")
    ops.ed.undo_push(message="Start")


# ---- the edits
def stroke(r):
    ob = mesh(r)
    mode, channel = r.choice([("SCULPT", "position"), ("SCULPT", "mask"), ("SCULPT", "fset"), ("SCULPT", "hide"),
                              ("VERTEX_PAINT", "color"), ("VERTEX_PAINT", "bytecolor")])
    ops.object.mode_set(mode=mode)
    H.fake_stroke(ob, r.randrange(10**6), n=20, channel=channel)
    ob.data.update_tag()


def weight_paint(r):
    ob = mesh(r)
    g = ob.vertex_groups.get("W") or ob.vertex_groups.new(name="W")
    ops.object.mode_set(mode="WEIGHT_PAINT")
    g.add(r.sample(range(len(ob.data.vertices)), 4), r.random(), "REPLACE")
    ob.data.update_tag()


def texture_paint(r):
    mesh(r)
    ops.object.mode_set(mode="TEXTURE_PAINT")
    im = D.images["Paint"]
    px = np.empty(len(im.pixels), np.float32)
    im.pixels.foreach_get(px)
    px[r.randrange(64) * 4] = r.random()
    im.pixels.foreach_set(px)
    im.update()


def sculpt_hair(r):
    ob = click(pick(r, obs("CURVES")))
    ops.object.mode_set(mode="SCULPT_CURVES")
    ob.data.points[r.randrange(len(ob.data.points))].position.x += r.random()
    ob.data.update_tag()


def pose(r):
    ob = click(pick(r, obs("ARMATURE")))
    ops.object.mode_set(mode="POSE")
    ob.pose.bones[0].location.x += r.random()
    ops.pose.select_all(action="SELECT")
    ops.anim.keyframe_insert_by_name(type="Location") if r.random() < .5 else None


def draw_grease_pencil(r):
    ob = click(pick(r, obs("GREASEPENCIL", "GPENCIL")))
    ops.object.mode_set(mode=r.choice(["EDIT", "SCULPT_GREASE_PENCIL", "PAINT_GREASE_PENCIL"] if GP3 else
                                      ["EDIT_GPENCIL", "SCULPT_GPENCIL", "PAINT_GPENCIL"]))
    layer = ob.data.layers[0]
    if GP3:
        d = layer.frames[0].drawing
        d.add_strokes([3])
        for p in d.strokes[-1].points:
            p.position = (r.random(), 0, r.random())
    else:
        s = layer.frames[0].strokes.new()
        s.points.add(3)
        for p in s.points:
            p.co = (r.random(), 0, r.random())
    ob.data.update_tag()


def edit_mesh(r):
    ob = mesh(r)
    if len(ob.data.vertices) > 1500:
        raise Skip
    ops.object.mode_set(mode="EDIT")
    ops.mesh.select_all(action="DESELECT")
    ops.mesh.select_random(ratio=.3, seed=r.randrange(1000))
    r.choice([lambda: ops.mesh.subdivide(), lambda: ops.mesh.inset(thickness=.05), lambda: ops.mesh.delete(type="FACE"),
              lambda: ops.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": (0, 0, .3)}),
              lambda: ops.transform.translate(value=(.1, 0, 0)), lambda: ops.uv.unwrap(),
              lambda: ops.mesh.mark_seam(), lambda: ops.mesh.faces_shade_smooth()])()
    if r.random() < .5:
        ops.object.mode_set(mode="OBJECT")


def edit_curve(r):
    click(pick(r, obs("CURVE")))
    ops.object.mode_set(mode="EDIT")
    ops.curve.select_all(action="SELECT")
    ops.transform.translate(value=(0, r.random(), 0))


def move(r):
    click(pick(r, obs()))
    r.choice([lambda: ops.transform.translate(value=(r.random(), 0, 0)), lambda: ops.transform.rotate(value=.3),
              lambda: ops.transform.resize(value=(1.1, 1, 1))])()


def modifier(r):
    ob = mesh(r)
    if len(ob.modifiers) > 3:
        return ops.object.modifier_remove(modifier=ob.modifiers[0].name)
    kind = r.choice(["BEVEL", "SUBSURF", "MIRROR", "ARRAY", "SOLIDIFY", "SIMPLE_DEFORM", "MULTIRES"])
    ops.object.modifier_add(type=kind)
    if kind == "MULTIRES" and len(ob.data.vertices) < 200:
        ops.object.multires_subdivide(modifier=ob.modifiers[-1].name)
    if r.random() < .3:
        ops.object.modifier_move_to_index(modifier=ob.modifiers[-1].name, index=0)


def apply_modifier(r):
    ob = click(pick(r, [o for o in obs("MESH") if o.modifiers and o.data.users == 1 and not o.data.shape_keys
                        and len(o.data.vertices) < 600]))
    ops.object.modifier_apply(modifier=ob.modifiers[0].name)


def material(r):
    ob = mesh(r)
    m = D.materials.new("Mat") if r.random() < .5 or not D.materials else pick(r, D.materials)
    m.use_nodes = True
    ops.object.material_slot_add()
    ob.active_material = m
    n = m.node_tree.nodes.new(r.choice(["ShaderNodeTexNoise", "ShaderNodeRGB", "ShaderNodeMath"]))
    n.location.x = r.randrange(300)
    m.node_tree.nodes[0].inputs[0].default_value = m.node_tree.nodes[0].inputs[0].default_value
    m.diffuse_color[0] = r.random()


def node_group(r):
    ob = mesh(r)
    g = D.node_groups.new("Geo", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Size", in_out="INPUT", socket_type="NodeSocketFloat")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    a, t, b = (g.nodes.new(n) for n in ("NodeGroupInput", "GeometryNodeTransform", "NodeGroupOutput"))
    g.links.new(a.outputs[0], t.inputs[0]); g.links.new(t.outputs[0], b.inputs[0])
    ob.modifiers.new("Nodes", "NODES").node_group = g


def rename(r):
    pick(r, r.choice([obs(), [o.data for o in obs("MESH")], D.materials, D.collections, D.node_groups])).name = \
        r.choice(["Rock", "A", "Ünï", "x" * 40]) + str(r.randrange(9))


def parent(r):
    child, par = pick(r, obs()), pick(r, obs())
    if child == par:
        raise Skip
    if child.parent:
        click(child)
        return ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    click(par, [child])
    ops.object.parent_set(type="OBJECT", keep_transform=r.random() < .5)


def delete(r):
    if len(obs()) < 8:
        raise Skip
    click(pick(r, obs()))
    ops.object.delete()


def duplicate(r):
    click(pick(r, obs()))
    ops.object.duplicate_move(OBJECT_OT_duplicate={"linked": r.random() < .3},
                              TRANSFORM_OT_translate={"value": (1, 1, 0)})


def add(r):
    click(pick(r, obs()))
    r.choice([ops.mesh.primitive_cube_add, ops.mesh.primitive_torus_add, ops.mesh.primitive_monkey_add,
              ops.object.empty_add])(location=(r.randrange(5), 0, 0))


def join(r):
    a, b = mesh(r), mesh(r)
    if a == b or len(a.data.vertices) + len(b.data.vertices) > 1500:
        raise Skip
    click(a, [b])
    ops.object.join()


def separate(r):
    mesh(r)
    ops.object.mode_set(mode="EDIT")
    ops.mesh.select_all(action="DESELECT")
    ops.mesh.select_random(ratio=.3, seed=r.randrange(1000))
    ops.mesh.separate(type="SELECTED")
    ops.object.mode_set(mode="OBJECT")


def collection(r):
    ob = click(pick(r, obs()))
    c = D.collections.new("Group") if r.random() < .5 or not D.collections else pick(r, D.collections)
    if c.name not in C.scene.collection.children and not any(c.name in x.children for x in D.collections):
        C.scene.collection.children.link(c)
    if ob.name not in c.objects:
        c.objects.link(ob)
    lc = C.view_layer.layer_collection.children
    if c.name in lc and r.random() < .3:
        lc[c.name].hide_viewport = not lc[c.name].hide_viewport
    c.color_tag = r.choice(["NONE", "COLOR_01", "COLOR_05"])


def scene(r):
    what = r.randrange(5)
    if what == 0 and len(D.scenes) < 3:
        ops.scene.new(type=r.choice(["NEW", "LINK_COPY", "FULL_COPY"]))
    elif what == 1:
        C.window.scene = pick(r, D.scenes)
    elif what == 2 and len(C.scene.view_layers) < 3:
        C.scene.view_layers.new("Layer")
    C.scene.frame_end = r.randrange(100, 300)
    C.scene.render.resolution_x = r.randrange(100, 2000)
    C.scene.frame_set(r.randrange(1, 50))
    C.scene.render.engine = r.choice(["CYCLES", "BLENDER_WORKBENCH"]) if r.random() < .3 else C.scene.render.engine


def shape_key(r):
    ob = click(pick(r, [o for o in obs("MESH") if not o.modifiers]))
    ops.object.shape_key_add(from_mix=False)
    k = ob.data.shape_keys.key_blocks[-1]
    k.data[0].co.x += r.random()
    k.value = r.random()


def animate(r):
    ob = click(pick(r, obs()))
    ob.keyframe_insert("location", frame=r.randrange(50))
    if r.random() < .4:
        d = ob.driver_add("scale", 0).driver
        d.expression = f"{r.randrange(1, 5)} / 2"
        v = d.variables.new()
        v.targets[0].id = C.scene
        v.targets[0].data_path = "frame_current"


def custom_property(r):
    pick(r, r.choice([obs(), D.scenes, D.materials]))["mine"] = r.choice([1, 2.5, "text", [1, 2, 3], {"a": 1}])


def constraint(r):
    click(pick(r, obs()))
    ops.object.constraint_add(type=r.choice(["COPY_LOCATION", "LIMIT_ROTATION", "TRACK_TO"]))


def hide(r):
    if len(obs()) < 8:
        return ops.object.hide_view_clear()
    pick(r, obs()).hide_set(True)


def settings(r):
    C.scene.world.color[0] = r.random()
    D.texts["Notes"].write(str(r.random()))
    ob = pick(r, obs("CAMERA", "LIGHT", "FONT"))
    if ob.type == "CAMERA":
        ob.data.lens = r.randrange(20, 90)
    elif ob.type == "LIGHT":
        ob.data.energy = r.randrange(900)
    else:
        ob.data.body = str(r.random())


def undo(r):
    for _ in range(r.randrange(1, 4)):
        ops.ed.undo()


def redo(r):
    ops.ed.redo()


PATH = [None]       # the .blend of this session


def save(r):
    ops.wm.save_as_mainfile(filepath=PATH[0])


def reopen(r):
    if not os.path.exists(PATH[0]):
        raise Skip
    save(r)
    ops.wm.open_mainfile(filepath=PATH[0])


KINDS = [stroke, weight_paint, texture_paint, sculpt_hair, pose, draw_grease_pencil, edit_mesh, edit_curve, move,
         modifier, apply_modifier, material, node_group, rename, parent, delete, duplicate, add, join, separate,
         collection, scene, shape_key, animate, custom_property, constraint, hide, settings, undo, redo, save, reopen]
OFTEN = [stroke, stroke, edit_mesh, move, undo, undo, redo]


def make(seed, n):
    """Every kind once, the rest at random, in a random order."""
    r = random.Random(seed)
    names = [k.__name__ for k in KINDS] + [r.choice(KINDS + OFTEN).__name__ for _ in range(n - len(KINDS))]
    r.shuffle(names)
    return [[k, r.randrange(10**6)] for k in names]


def play(edits, after):
    """Run the list. Returns what each edit did: "ok", "nothing to do", or the message of the operator."""
    did = []
    for kind, seed in edits:
        try:
            globals()[kind](random.Random(seed))
            did.append("ok")
        except Skip:
            did.append("nothing to do")
        except (RuntimeError, KeyError, ReferenceError, TypeError, ValueError, AttributeError) as e:
            did.append(f"{type(e).__name__}: {str(e).strip()[:120]}")
        C.view_layer.update()
        if kind not in ("undo", "redo"):
            ops.ed.undo_push(message=kind)
        after(kind)
    return did
