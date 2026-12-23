"""#577 in a real window: a cube parented to an armature with automatic weights, moved, then the slider dragged to the
start and the end in Edit Mode and again in Object Mode: both steps stay, and every position shows its own scene."""
import bmesh
import bpy

import common as C


def _scene(ob, arm):
    """What a person sees of ob, read in the mode it is in."""
    groups = [g.name for g in ob.vertex_groups]
    if ob.mode == "EDIT":
        bm = bmesh.from_edit_mesh(ob.data)
        lay = bm.verts.layers.deform.active
        weights = [sorted((g, round(w, 4)) for g, w in v[lay].items()) if lay else [] for v in bm.verts]
    else:
        weights = [sorted((g.group, round(g.weight, 4)) for g in v.groups) for v in ob.data.vertices]
    return (round(ob.location.x, 4), ob.parent == arm, [m.type for m in ob.modifiers], groups, weights)


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    with d.override():
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        bpy.ops.object.armature_add()
        arm = bpy.context.active_object
        bpy.ops.mesh.primitive_cube_add()
        ob = bpy.context.active_object
    C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
    with d.override():
        bpy.ops.hindsight.record_file(on=True)
    bpy.context.scene.hindsight.use_global = True
    yield 0.6
    n0 = (C.info(d) or {}).get("len", 0)
    want = [_scene(ob, arm)]
    with d.override():
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.parent_set("EXEC_DEFAULT", True, type="ARMATURE_AUTO")
    yield 1.0
    want.append(_scene(ob, arm))
    with d.override():
        arm.select_set(False)
        bpy.context.view_layer.objects.active = ob
        bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(2.0, 0.0, 0.0))
    yield 1.0
    want.append(_scene(ob, arm))
    n = n0 + 2
    i = C.info(d)
    d.check("parented with automatic weights, then moved: two steps", i is not None and i["len"] == i["pos"] == n
            and any(want[1][4]) and want[0] != want[1] != want[2], (n0, i, want))
    win, area, reg, ui, space = d.view3d()
    cx, cy = reg.x + reg.width // 2, reg.y + reg.height // 2
    for mode in ("EDIT", "OBJECT"):
        d.key("TAB", x=cx, y=cy)
        yield 1.0
        d.check(f"Tab: {mode}, no step", ob.mode == mode and C.info(d)["len"] == n, (ob.mode, C.info(d)))
        for k in (0, 2, 1, 0, 2):
            yield from C.drag_slider_to(d, n0 + k)
            yield 0.6
            i = C.info(d)
            d.check(f"{mode}, slider to {k}: both steps are there, and the scene of that step",
                    (i["pos"], i["len"], ob.mode) == (n0 + k, n, mode) and _scene(ob, arm) == want[k],
                    (k, i["pos"], i["len"], ob.mode, _scene(ob, arm), want[k]))
