"""#594, #1030: strokes made with the mouse in a real window are named after themselves, not after the action before them,
in every mode; a filter, a mask, a trim, a remesh and Expand keep their own names."""
import bpy

import common as C


def _names(ob):
    h = C.mod("runtime").history_of(ob)
    return [e.meta["label"] for e in h.entries] if h else []


def _op(d, op, *run, **kw):
    with d.override():
        return op(*(run or ("EXEC_DEFAULT",)), True, **kw)       # True: Blender lists it, as when a person runs it


def _tool(d, name):
    _op(d, bpy.ops.wm.tool_set_by_id, name=name)


def _brush(d, name):
    if bpy.app.version >= (4, 3):
        _op(d, bpy.ops.brush.asset_activate, asset_library_type="ESSENTIALS",
            relative_asset_identifier=f"brushes/essentials_brushes-mesh_sculpt.blend/Brush/{name}")
    else:
        _tool(d, f"builtin_brush.{name}")


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    ob = C.fresh_sphere(d, segments=48, rings=24)
    C.frame_view(d)
    ob.data.color_attributes.active_color = ob.data.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
    ob.vertex_groups.new(name="Group").add(list(range(len(ob.data.vertices))), 0.0, "REPLACE")
    _op(d, bpy.ops.transform.rotate, value=0.3)
    yield 0.6

    def strokes(what, want, n=1):
        old = len(_names(ob))
        for k in range(n):
            yield from C.real_stroke(d, k)
        yield 0.3
        d.note(what, [o.bl_label for o in bpy.context.window_manager.operators][-3:])
        d.check(f"{what}: {n} strokes named {want}", _names(ob)[old:] == [want] * n, _names(ob)[old - 1:])

    def enter(mode):
        _op(d, bpy.ops.object.mode_set, mode=mode)
        yield 0.6

    def sculpt():
        yield from enter("SCULPT")
        yield from strokes("after entering Sculpt Mode", "Sculpt", 2)

    def brushes():
        for name in ("Grab", "Smooth" if bpy.app.version >= (4, 3) else "Inflate", "Grab"):
            _brush(d, name)
            yield 0.3
            yield from strokes(f"brush {name}", "Sculpt")
        _brush(d, "Draw")

    def undone():
        d.key("Z", ctrl=True)
        yield 0.8
        yield from C.real_stroke(d, 1)
        yield 0.3
        d.check("after Ctrl+Z: named Sculpt", _names(ob)[-1] == "Sculpt", _names(ob))

    def slider():
        pos = C.info(d)["pos"]
        yield from C.drag_slider_to(d, pos - 1)
        yield 0.4
        yield from C.drag_slider_to(d, pos)
        yield 0.6
        yield from strokes("after a slider move", "Sculpt")

    def own(what, op, act, then=None):
        old = len(_names(ob))
        yield from act()
        yield 0.8
        want = op.get_rna_type().name
        d.check(f"{what} keeps its name {want}", _names(ob)[old:] == [want], _names(ob)[old - 1:])
        if then:
            yield from then()
        _brush(d, "Draw")
        yield 0.3
        yield from strokes(f"after {what}", "Sculpt")

    def started(op, **kw):
        reg = d.view3d()[2]
        x, y = reg.x + reg.width // 2, reg.y + reg.height // 2
        d.ev("MOUSEMOVE", x=x, y=y)
        yield 0.2
        _op(d, op, "INVOKE_DEFAULT", **kw)
        return x, y

    def mesh_filter():
        x, y = yield from started(bpy.ops.sculpt.mesh_filter, type="RANDOM", strength=1.0)
        for k in range(1, 9):
            yield 0.03
            d.ev("MOUSEMOVE", x=x + 20 * k, y=y)
        d.ev("LEFTMOUSE", "RELEASE", x=x + 160, y=y)

    def trim():
        yield from started(bpy.ops.sculpt.trim_box_gesture)
        yield 0.1
        reg = d.view3d()[2]
        yield from d.drag(reg, [(reg.width * (0.5 + 0.02 * i), reg.height * (0.6 + 0.02 * i)) for i in range(14)], step_wait=0.03)

    def cavity():
        _op(d, bpy.ops.sculpt.mask_from_cavity)
        yield 0.2

    def expand():
        x, y = yield from started(bpy.ops.sculpt.expand)
        for k in range(8):
            d.ev("MOUSEMOVE", x=x + 12 * k, y=y)
            yield 0.05
        d.ev("LEFTMOUSE", "PRESS", x=x + 90, y=y)
        yield 0.05
        d.ev("LEFTMOUSE", "RELEASE", x=x + 90, y=y)

    def unmask():
        _op(d, bpy.ops.paint.mask_flood_fill, mode="VALUE", value=0.0)
        yield 0.6

    def remesh():
        _op(d, bpy.ops.object.voxel_remesh)
        yield 0.8
        d.check("the remesh keeps its name", _names(ob)[-1] == "Voxel Remesh", _names(ob)[-3:])
        yield from strokes("after a remesh", "Sculpt", 2)
        old = len(_names(ob))
        _op(d, bpy.ops.object.voxel_remesh)
        yield 0.3
        yield from C.real_stroke(d, 0)
        yield 0.3
        d.check("0.3 s after a remesh: a step and a name of its own", _names(ob)[old:] == ["Voxel Remesh", "Sculpt"], _names(ob)[old:])

    def paint():
        for mode, want in (("WEIGHT_PAINT", "Weight Paint"), ("VERTEX_PAINT", "Vertex Paint")):
            yield from enter(mode)
            yield from strokes(f"after entering {mode}", want, 2)

    def texture():
        img = bpy.data.images.new("Canvas", 128, 128, alpha=False)
        img.pixels.foreach_set([0.5, 0.5, 0.5, 1.0] * (128 * 128))       # any brush colour changes grey
        img.update()
        C.mod("prefs").get_prefs().record_texture_painting = True
        with d.override():
            bpy.ops.object.mode_set(mode="OBJECT")
        if not ob.data.uv_layers:
            ob.data.uv_layers.new()          # the remesh threw the first one away
        yield from enter("TEXTURE_PAINT")
        ip = bpy.context.scene.tool_settings.image_paint
        ip.mode, ip.canvas = "IMAGE", img
        yield 0.6
        old = len(_names(ob))
        yield from C.real_stroke(d, 2)
        yield 0.6
        d.check("texture paint: one step named Texture Paint", _names(ob)[old:] == ["Texture Paint"], _names(ob)[old - 1:])

    def dyntopo():
        yield from enter("SCULPT")
        old = len(_names(ob))
        _op(d, bpy.ops.sculpt.dynamic_topology_toggle)
        yield 0.6
        yield from C.real_stroke(d, 0)
        yield from C.real_stroke(d, 1)
        d.note("Dyntopo on, two strokes", _names(ob)[old:])
        _op(d, bpy.ops.sculpt.dynamic_topology_toggle)
        yield 0.8
        d.note("Dyntopo off again", _names(ob)[old:])
        yield from strokes("after Dyntopo", "Sculpt")

    def multires():
        yield from enter("OBJECT")
        ob.modifiers.new("Multires", "MULTIRES")
        _op(d, bpy.ops.object.multires_subdivide, modifier="Multires")
        yield from enter("SCULPT")
        old = len(_names(ob))
        yield from C.real_stroke(d, 0)
        yield from C.real_stroke(d, 1)
        yield from enter("OBJECT")              # a Multires visit is one step, made when Sculpt Mode ends
        d.check("Multires: the visit is named Multires Sculpt", _names(ob)[old:] == ["Multires Sculpt"], _names(ob)[old - 1:])

    def pencil():
        yield from enter("OBJECT")
        new = bpy.app.version >= (4, 3)
        _op(d, *((bpy.ops.object.grease_pencil_add,) if new else (bpy.ops.object.gpencil_add,)), type="EMPTY")
        gp = bpy.context.view_layer.objects.active
        yield 0.6
        yield from enter("PAINT_GREASE_PENCIL" if new else "PAINT_GPENCIL")
        yield from C.real_stroke(d, 0)
        yield from C.real_stroke(d, 1)
        yield 0.5
        d.check("Grease Pencil: 2 strokes named Grease Pencil Draw", _names(gp) == ["Grease Pencil Draw"] * 2, _names(gp))

    s = bpy.ops.sculpt
    for part in (sculpt(), brushes(), undone(), slider(),
                 own("Mesh Filter", s.mesh_filter, mesh_filter),
                 own("Mask from Cavity", s.mask_from_cavity, cavity),
                 own("Box Trim", s.trim_box_gesture, trim),
                 remesh(), paint(), texture(), dyntopo(),
                 own("Expand", s.expand, expand, unmask), multires(), pencil()):
        try:
            yield from part
        except Exception as e:
            d.check(f"{part.__name__} ran", False, repr(e)[:300])
    d.note("all names", _names(ob))
