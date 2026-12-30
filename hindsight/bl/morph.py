"""Morph History brush: paint brushed areas back toward the morph target step."""
from __future__ import annotations

import contextlib
import weakref

import bpy

from . import reg
import numpy as np

from ..core import morph as M
from ..core.history import crossed
from ..core.types import JOIN, TOPO, POSITION_KEY, MASK_KEY, HIDE_VERT_KEY
from . import guard, log, meshio, runtime

TOOL_ID = "hindsight.morph_history"
STROKE_LABEL = "Morph History"
MSG_REMESH = "The mesh was remeshed since the morph target. Set a new one"

_SESSION: dict = {}          # object uid -> stroke data (see begin)
_TARGETS: dict = {}          # R084: object uid -> (weakref to its History, key, its positions at the morph target)
last_message = [None]        # reason the last begin() refused
_tool_registered = [False]


# ----------------------------------------------------------------------------- core API
def unsupported_reason(obj):
    """Text if Morph History cannot work on obj (shape keys / dyntopo / multires), else None."""
    if obj is None or getattr(obj, "type", None) != "MESH":
        return "Morph History needs a mesh object"
    if obj.data.shape_keys is not None:
        return "Morph History doesn't work on objects with shape keys"
    if getattr(obj, "use_dynamic_topology_sculpting", False):
        return "Morph History doesn't work with Dyntopo on"
    if any(m.type == 'MULTIRES' for m in obj.modifiers):
        return "Morph History doesn't work with a Multires modifier"
    return None


def _refuse(msg: str) -> bool:
    last_message[0] = msg
    return False


def _target_positions(h, st, uid):
    """`core.morph.target_positions`, kept from one stroke to the next (R084).

    The mesh at the morph target doesn't change while the steps up to it don't, so the walk back to it (every
    step since the target, Morph History strokes included: about 19 of the 27 ms a stroke start took at 1M
    vertices) is done once. Kept per object for the History object it was made from, the target index, the
    steps at the target and at the start, and the vertex count. As the walk would, a topology step of this
    object or a Join between the cursor and the target gives None. The array is read-only.
    """
    try:
        mt = int(h.morph_target)
        n = len(h.entries)
        if mt < 0 or mt > n:
            return None
        key = (mt, h.entries[mt - 1].seq if mt else None, h.entries[0].seq if n else None,
               int(st.counts.get("POINT", -1)) if st is not None else None, getattr(st, "mesh_id", None),
               # the last place is open: a stroke of another object on the shared mesh still changes its shape
               h.entries[mt].seq if mt < n else runtime.reg().next_seq)
    except (TypeError, ValueError, AttributeError):
        return M.target_positions(h, st, uid)
    kin = runtime.kin_lists(h, mt)
    hit = _TARGETS.get(uid)
    if hit is not None and hit[0]() is h and hit[1] == key:
        cur = int(h.cursor)
        over = crossed(h, range(cur - 1, mt - 1, -1) if mt < cur else range(cur, mt), uid, st, kin)
        if any(x.entries[i].kind in (JOIN, TOPO) for x, i in over):
            return None
        return hit[2]
    target = M.target_positions(h, st, uid, kin) if kin else M.target_positions(h, st, uid)
    _TARGETS.pop(uid, None)
    if target is not None:
        target = np.ascontiguousarray(target, dtype=np.float32)
        target.flags.writeable = False
        _TARGETS[uid] = (weakref.ref(h), key, target)
    return target


def begin(obj) -> bool:
    """Start a stroke: validate, record pending changes, compute the target once.

    Returns False (reason in last_message[0]) if the brush cannot be used.
    """
    last_message[0] = None
    if obj is not None:
        end(obj, commit=False)
    reason = unsupported_reason(obj)
    if reason:
        return _refuse(reason)
    h = runtime.history_of(obj)
    if h is None or h.morph_target is None:
        return _refuse("No morph target yet. Set one in the History Menu first")
    uid = runtime.obj_uid(obj)
    # Anything sculpted but not yet recorded becomes its own step first.
    runtime.commit(obj)
    h = runtime.history_of(obj)
    if h is None or h.morph_target is None:
        return _refuse("No morph target yet. Set one in the History Menu first")
    st = runtime.ensure_state(obj)
    target = _target_positions(h, st, uid)
    me = obj.data
    start = meshio.read_channel(me, POSITION_KEY)
    if target is None or start is None or target.size != start.size:
        return _refuse(MSG_REMESH)
    nv = start.size // 3
    mask = meshio.read_channel(me, MASK_KEY)
    if mask is not None and mask.size != nv:
        mask = None
    hidden = meshio.read_channel(me, HIDE_VERT_KEY)
    if hidden is not None and (hidden.size != nv or not hidden.any()):
        hidden = None
    susp = runtime.suspended()
    susp.__enter__()   # keep the recorder from splitting the stroke into several steps
    target = np.ascontiguousarray(target, dtype=np.float32)          # the engine's types (R083)
    if mask is not None:
        mask = np.ascontiguousarray(mask, dtype=np.float32)
    if hidden is not None:
        hidden = np.ascontiguousarray(hidden, dtype=np.bool_)
    _SESSION[uid] = {"target": target, "start": np.array(start, dtype=np.float32), "acc": np.zeros(nv, np.float64),
                     "mask": mask, "hidden": hidden, "susp": susp, "moved": False}
    return True


def apply_morph_at(obj, center_local, radius_local: float, strength: float) -> int:
    """One dab at center_local (object space). Returns the number of vertices moved.

    Within one stroke each vertex moves toward the target by the strongest
    weight it has received (relative to the stroke start), so one pass at
    strength s moves at most s of the way; more passes get closer.
    """
    s = _SESSION.get(runtime.obj_uid(obj))
    if s is None or radius_local is None or radius_local <= 0 or strength <= 0:
        return 0
    me = obj.data
    cur = meshio.read_channel(me, POSITION_KEY)
    if cur is None or cur.size != s["start"].size:
        return 0
    cur = np.ascontiguousarray(cur, dtype=np.float32)
    cx, cy, cz = (float(v) for v in tuple(center_local)[:3])
    # R083: the box test, the distances, the falloff, the mask, the stroke's strongest weight per vertex and the
    # blend from the stroke's start toward the target, in one pass in the engine (numpy over the whole mesh was
    # 14 ms of a dab at 1M vertices after R081; tests/reference/morph_dab.py is that code, the bit-exact oracle)
    from ..core.native import ENGINE
    moved = ENGINE.morph_dab(cur, s["start"], s["target"], s["acc"], s["mask"], s["hidden"], cx, cy, cz,
                             float(radius_local), float(strength))
    if moved:
        with runtime.suspended():
            meshio.write_channel(me, POSITION_KEY, cur)
            me.update()
            obj.update_tag()
        runtime.mark_written(obj)
        s["moved"] = True
    return moved


def end(obj, commit: bool = True):
    """Finish the stroke: record it as one normal step. Returns the Step or None."""
    uid = runtime.obj_uid(obj)
    s = _SESSION.pop(uid, None) if uid is not None else None
    if s is None:
        return None
    with contextlib.suppress(Exception):
        s["susp"].__exit__(None, None, None)
    if not commit or not s["moved"]:
        return None
    step = runtime.commit(obj, label=STROKE_LABEL, mode=obj.mode)
    if step is not None and not bpy.app.background:
        with contextlib.suppress(Exception):
            bpy.ops.ed.undo_push(message=STROKE_LABEL)
    runtime.tag_redraw_all()
    return step


def active() -> bool:
    return bool(_SESSION)


# ----------------------------------------------------------------------------- viewport helpers
def unified_settings(ts):
    """Sculpt Mode's unified paint settings: per mode since Blender 5.0 (`tool_settings.sculpt`),
    on the tool settings before that."""
    sculpt = getattr(ts, "sculpt", None)
    ups = getattr(sculpt, "unified_paint_settings", None)
    return ups if ups is not None else getattr(ts, "unified_paint_settings", None)


def _brush_settings(context):
    ts = context.tool_settings
    ups = unified_settings(ts)
    brush = getattr(getattr(ts, "sculpt", None), "brush", None)

    def pick(unified_flag, name, default):
        flags = brush if hasattr(brush, unified_flag) else ups    # on the brush since Blender 5.3
        if brush is None or getattr(flags, unified_flag, True):
            return getattr(ups, name, default)
        return getattr(brush, name, default)

    # Blender 5.0 made the brush sizes diameters (unprojected_radius became unprojected_size)
    half = 0.5 if hasattr(ups, "unprojected_size") else 1.0
    size = float(pick("use_unified_size", "size", 50)) * half
    strength = float(pick("use_unified_strength", "strength", 0.5))
    locked = pick("use_unified_size", "use_locked_size", "VIEW")
    unproj = float(pick("use_unified_size", "unprojected_size" if half < 1 else "unprojected_radius", 0.0)) * half
    with contextlib.suppress(Exception):
        size *= context.preferences.system.ui_scale
    return size, strength, (unproj if locked == "SCENE" and unproj > 0 else None)


def _hit(context, obj, coord):
    from bpy_extras import view3d_utils
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None:
        return None
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    mw = obj.matrix_world
    inv = mw.inverted_safe()
    o_l = inv @ origin
    d_l = (inv.to_3x3() @ direction).normalized()
    try:
        ok, loc, _nor, _idx = obj.ray_cast(o_l, d_l, depsgraph=context.evaluated_depsgraph_get())
    except Exception:
        try:
            ok, loc, _nor, _idx = obj.ray_cast(o_l, d_l)
        except Exception:
            return None
    return loc if ok else None


def _radius_local(context, obj, hit_local, radius_px, world_radius):
    from bpy_extras import view3d_utils
    mw = obj.matrix_world
    hit_w = mw @ hit_local
    rv3d = context.region_data
    right = rv3d.view_matrix.inverted().to_3x3().col[0].normalized()
    if world_radius is None:
        p0 = view3d_utils.location_3d_to_region_2d(context.region, rv3d, hit_w)
        p1 = view3d_utils.location_3d_to_region_2d(context.region, rv3d, hit_w + right)
        if p0 is None or p1 is None:
            return 0.0
        px_per_unit = (p1 - p0).length
        if px_per_unit <= 1e-9:
            return 0.0
        world_radius = radius_px / px_per_unit
    inv = mw.inverted_safe()
    return ((inv @ (hit_w + right * world_radius)) - hit_local).length


# ----------------------------------------------------------------------------- operator + tool
class HINDSIGHT_OT_morph_stroke(bpy.types.Operator):
    bl_idname = "hindsight.morph_stroke"
    bl_label = "Morph History"
    bl_description = "Paint the brushed area back toward the morph target"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return context.mode == 'SCULPT' and ob is not None and ob.type == 'MESH'

    def invoke(self, context, event):
        if not guard.ok("morph"):
            self.report({'WARNING'}, "Morph History is off after an error. Run self-check to try again.")
            return {'CANCELLED'}
        if context.area is None or context.area.type != 'VIEW_3D' or context.region_data is None:
            return {'PASS_THROUGH'}
        ob = context.active_object
        if not begin(ob):
            self.report({'WARNING'}, last_message[0] or "Morph History unavailable")
            return {'CANCELLED'}
        self._obj_name = ob.name
        self._last = None
        self._dab(context, ob, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _dab(self, context, ob, event):
        x, y = event.mouse_region_x, event.mouse_region_y
        size, strength, world_r = _brush_settings(context)
        pts = [(x, y)]
        if self._last is not None:
            lx, ly = self._last
            dist = ((x - lx) ** 2 + (y - ly) ** 2) ** 0.5
            spacing = max(1.0, size * 0.15)
            n = int(dist // spacing)
            pts = [(lx + (x - lx) * (i / (n + 1)), ly + (y - ly) * (i / (n + 1)))
                   for i in range(1, n + 1)] + pts
        self._last = (x, y)
        for p in pts:
            hit = _hit(context, ob, p)
            if hit is None:
                continue
            r = _radius_local(context, ob, hit, size, world_r)
            if r > 0:
                apply_morph_at(ob, hit, r, strength)

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except Exception as exc:
            guard.fail("morph", exc, "stroke")
            ob = bpy.data.objects.get(getattr(self, "_obj_name", ""))
            if ob is not None:
                with contextlib.suppress(Exception):
                    end(ob)   # keep what was painted so far as one step
            return {'CANCELLED'}

    def _modal(self, context, event):
        ob = bpy.data.objects.get(getattr(self, "_obj_name", ""))
        if ob is None or ob.mode != 'SCULPT':
            if ob is not None:
                end(ob, commit=False)
            return {'CANCELLED'}
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            if context.region_data is not None:
                self._dab(context, ob, event)
            return {'RUNNING_MODAL'}
        if (event.type == 'LEFTMOUSE' and event.value == 'RELEASE') or event.type in {'ESC', 'RIGHTMOUSE'}:
            end(ob)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        ob = bpy.data.objects.get(getattr(self, "_obj_name", ""))
        if ob is not None:
            end(ob)


class HINDSIGHT_TOOL_morph_history(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'SCULPT'
    bl_idname = TOOL_ID
    bl_label = "Morph History"
    bl_description = ("Paint parts of the mesh back toward the morph target. Set the target "
                      "first (History Menu > Set morph target). Light strokes give a partial blend")
    bl_icon = "ops.sculpt.mesh_filter"
    bl_widget = None
    bl_keymap = (
        ("hindsight.morph_stroke", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
    )

    def draw_settings(context, layout, tool):
        ups = unified_settings(context.tool_settings)
        if ups is None:
            return
        layout.prop(ups, "size", text="Size" if hasattr(ups, "unprojected_size") else "Radius")  # a diameter since 5.0
        layout.prop(ups, "strength", text="Strength")


classes = (HINDSIGHT_OT_morph_stroke,)


def register():
    reg.register_classes(classes)
    _tool_registered[0] = False
    try:
        bpy.utils.register_tool(HINDSIGHT_TOOL_morph_history, after={"builtin.annotate"},
                                separator=True, group=False)
        _tool_registered[0] = True
    except Exception as exc:
        log.error_once("register_tool", f"Morph History tool could not be added to the toolbar: {exc}", exc)


def unregister():
    _TARGETS.clear()
    for uid in list(_SESSION):
        s = _SESSION.pop(uid)
        try:
            s["susp"].__exit__(None, None, None)
        except Exception:
            pass
    if _tool_registered[0]:
        with contextlib.suppress(Exception):
            bpy.utils.unregister_tool(HINDSIGHT_TOOL_morph_history)
        _tool_registered[0] = False
    reg.unregister_classes(classes)
