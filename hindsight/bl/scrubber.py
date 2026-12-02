"""On-screen slider: a history slider along the bottom of every 3D Viewport.

Drawing is done by a POST_PIXEL draw handler; input goes through a 2D gizmo (gizmos get
events before the Sculpt keymap, which binds LEFTMOUSE to brush strokes). A fallback modal
operator ``hindsight.scrub`` implements the same drag for use from Python.

The slider sits above bottom-docked overlapping regions (the brush asset shelf in Sculpt Mode on
Blender 4.3+) and between the toolbar and the sidebar, so it is never drawn under them. In Sculpt
and Vertex Paint Mode it shows from the start, as an empty track, before any step exists.
The draw handler is guarded: if it ever raises, it is removed and the sidebar says so.

The layout helpers (``layout``, ``pos_from_x``, ``x_from_pos``, ``hit_test``, ``geometry``)
are pure and testable headless. Nothing touches ``gpu`` until the draw callback runs.
"""

import contextlib
import time
from functools import partial
from types import SimpleNamespace

import bpy

from ..core.native import ENGINE as _ENGINE
from . import guard, reg
from .ctx import active_object as _ctx_active
from .prefs import SCRUB_DEFAULTS

MENU_NAME = "HINDSIGHT_MT_history"
THROTTLE = 1.0 / 60.0      # min seconds between live (final=False) gotos during a drag
MORPH_COLOR = (0.35, 0.85, 1.0, 1.0)
LOCKED_COLOR = (0.55, 0.55, 0.55, 0.7)

_clock = time.perf_counter  # patched by tests


DEFAULTS = SimpleNamespace(**SCRUB_DEFAULTS)


# ---------------------------------------------------------------------------------------------
# Lazy access to sibling modules (written concurrently; tests may replace these functions)

_MODS = {}                 # sibling modules, imported once (an import statement in a draw path costs more
                           # than the lookup it guards)


def _runtime():
    rt = _MODS.get("runtime")
    if rt is None:
        from . import runtime as rt
        _MODS["runtime"] = rt
    return rt


def _prefs(context=None):
    try:
        gp = _MODS.get("get_prefs")
        if gp is None:
            from .prefs import get_prefs as gp
            _MODS["get_prefs"] = gp
        p = gp(context)
    except Exception:
        p = None
    return p if p is not None else DEFAULTS


def _pref(p, name):
    v = getattr(p, name, None) if p is not None else None
    return getattr(DEFAULTS, name) if v is None else v


def _ui_scale(context):
    try:
        s = float(context.preferences.system.ui_scale)
    except Exception:
        s = 1.0
    return s if s > 0.0 else 1.0


_reported = set()


def _report(where, exc):
    """Input errors (gizmo, modal) are logged once; they never switch the slider off."""
    key = (where, type(exc).__name__, str(exc))
    if key in _reported or len(_reported) > 32:
        return
    _reported.add(key)
    from . import log
    log.error_once(("slider", where, str(exc)), f"on-screen slider ({where}): {type(exc).__name__}: {exc}", exc)


# ---------------------------------------------------------------------------------------------
# Pure layout

MIN_DIGITS = 3             # counter room is kept for at least "999 / 999", so the bar rarely shifts


def counter_digits(length) -> int:
    """Digits to keep room for in the counter ("pos / length" at its widest)."""
    return max(MIN_DIGITS, len(str(max(0, int(length or 0)))))


# The slider's layout and shapes are the engine's (24.12b, #140; native/src/scrubber.rs, which holds the hit pad, counter
# font size and wide panel sizes); the Python is tests/reference/scrubber_shapes.py.
#   layout(region_w, region_h, ui_scale, prefs_like, insets=(0.0, 0.0, 0.0), digits=MIN_DIGITS) -> {name: value}, the
#       pixel layout in region space (origin bottom-left). insets = (left, right, bottom) pixels covered by overlapping
#       regions (toolbar, sidebar, asset shelf). The whole slider (dot, bar and counter) is centred on the viewport and
#       sits above the bottom inset. A wide panel on a side (the sidebar, a toolbar that shows names) moves the centre
#       to the middle of the space it leaves; the narrow icon toolbar doesn't, so the slider doesn't hang to one side.
#       It never goes under a panel.
#   pos_from_x(x, lay, length) -> history position, clamped to 0..length, rounded to the nearest step.
#   x_from_pos(pos, lay, length) -> region x of a history position.
#   hit_test(x, y, lay) -> "dot", "bar" or None for a region-space point.
#   geometry(lay, pos, length, morph_target=None, hover=None) -> {name: [(x, y), ...]} triangle lists, drawn in
#       DRAW_ORDER; *_aa are one-pixel soft edges (Blender's flat shader has no AA). Its parts in groups, each with
#       only what it depends on besides the layout (see _plan): _geo_track(lay), _geo_core(lay, hover),
#       _geo_fill(lay, xp), _geo_handle(lay, xp, hover), _geo_tick(lay, xm); _morph_x(lay, morph_target, length) is
#       the x of the morph target tick, or None when there is no tick.
layout = partial(_ENGINE.scrub_layout, DEFAULTS)
pos_from_x = _ENGINE.scrub_pos_from_x
x_from_pos = _ENGINE.scrub_x_from_pos
hit_test = _ENGINE.scrub_hit_test
geometry = _ENGINE.scrub_geometry
_geo_track = _ENGINE.scrub_geo_track
_geo_core = _ENGINE.scrub_geo_core
_geo_fill = _ENGINE.scrub_geo_fill
_geo_handle = _ENGINE.scrub_geo_handle
_geo_tick = _ENGINE.scrub_geo_tick
_morph_x = _ENGINE.scrub_morph_x


def _layout_key(lay):
    return (lay["bar"], lay["dot"], lay["scale"])


# ---------------------------------------------------------------------------------------------
# Drag logic shared by the gizmo and the fallback operator

class _Drag:
    def __init__(self, lay, info):
        self.lay = lay
        self.length = int(info.get("len") or 0)
        self.start_pos = int(info.get("pos") or 0)
        self.applied = self.start_pos     # last position sent to runtime.goto
        self.target = self.start_pos      # latest position under the mouse
        self.last_t = -1.0e9
        self.timer = None

    def begin(self, context, x):
        self._add_timer(context)
        self.target = pos_from_x(x, self.lay, self.length)
        self._apply(context, force=True)

    def move(self, context, x):
        self.target = pos_from_x(x, self.lay, self.length)
        self._apply(context)

    def flush(self, context):
        self._apply(context)

    def _apply(self, context, force=False):
        if self.target == self.applied:
            return
        now = _clock()
        if not force and now - self.last_t < THROTTLE:
            return
        rt = _runtime()
        rt.goto(context, self.target, final=False)
        self.applied = self.target
        self.last_t = now
        rt.tag_redraw_all()

    def end(self, context, cancel=False):
        self._remove_timer(context)
        pos = self.start_pos if cancel else self.target
        rt = _runtime()
        rt.goto(context, pos, final=True)
        self.applied = pos
        rt.tag_redraw_all()
        return pos

    def _add_timer(self, context):
        try:
            win = getattr(context, "window", None)
            if win is not None:
                self.timer = context.window_manager.event_timer_add(THROTTLE, window=win)
        except Exception:
            self.timer = None

    def _remove_timer(self, context):
        if self.timer is None:
            return
        with contextlib.suppress(Exception):
            context.window_manager.event_timer_remove(self.timer)
        self.timer = None


_OVERLAP_BOTTOM = {"ASSET_SHELF", "ASSET_SHELF_HEADER"}
_OVERLAP_SIDE = {"TOOLS", "UI", "TOOL_PROPS"}


def region_insets(area, region):
    """(left, right, bottom) pixels of `region` covered by other regions of the same area.

    With Region Overlap on (Blender's default) the toolbar, the sidebar and the asset shelf are
    drawn on top of the viewport region. Hidden regions report a width or height of 1.
    """
    left = right = bottom = 0.0
    if area is None or region is None:
        return left, right, bottom
    try:
        for r in area.regions:
            if r == region or r.width <= 1 or r.height <= 1:
                continue
            align = getattr(r, "alignment", "")
            if r.type in _OVERLAP_BOTTOM and align == "BOTTOM":
                bottom = max(bottom, float(r.y + r.height - region.y))
            elif r.type in _OVERLAP_SIDE and align == "LEFT":
                left = max(left, float(r.x + r.width - region.x))
            elif r.type in _OVERLAP_SIDE and align == "RIGHT":
                right = max(right, float(region.x + region.width - r.x))
    except Exception:
        return 0.0, 0.0, 0.0
    if left + right > region.width * 0.8:   # tiny viewport: ignore side panels rather than vanish
        left = right = 0.0
    if bottom > region.height * 0.7:
        bottom = 0.0
    return left, right, bottom


# Region pointer -> counter digits of the region's last draw, so hit tests match what is on
# screen. Regions come and go and their pointers are reused, so it is kept small (oldest dropped
# first) and emptied when a file is loaded (S4-1).
_DIGITS = {}
DIGITS_MAX = 16


def _note_digits(ptr, digits):
    _DIGITS.pop(ptr, None)                  # (re)inserted last: the least recently drawn goes first
    while len(_DIGITS) >= DIGITS_MAX:
        del _DIGITS[next(iter(_DIGITS))]
    _DIGITS[ptr] = digits


_LAYOUTS = {}              # layout() results by everything they depend on
# _layout_cached(region_w, region_h, ui_scale, prefs_like, insets, digits): layout(), kept in _LAYOUTS while the region
# size, UI scale, panels, preferences and digits stay the same. The result is shared: callers only read it.
_layout_cached = partial(_ENGINE.scrub_layout_cached, DEFAULTS, _LAYOUTS)


def _layout_for(context, region=None):
    region = region if region is not None else context.region
    area = getattr(context, "area", None)
    return _layout_cached(region.width, region.height, _ui_scale(context), _prefs(context),
                          region_insets(area, region), _DIGITS.get(region.as_pointer(), MIN_DIGITS))


def slider_info(context):
    """What the slider shows: runtime.scrub_info, or an empty track in Sculpt / Vertex Paint Mode
    on an object that will record its first stroke. None = draw nothing."""
    rt = _runtime()
    info = rt.scrub_info(context, True)      # asked several times per redraw: the kept answer
    if info and info.get("len"):
        return info
    if rt.use_global(context):
        return None
    obj = _ctx_active(context)
    if obj is None or getattr(obj, "type", None) != "MESH" or obj.mode not in rt.RECORD_MODES:
        return None
    if not rt.can_record(obj):
        return None
    return {"pos": 0, "len": 0, "cap": rt.SETTINGS.max_steps, "global": False, "locked": False,
            "morph_target": None, "empty": True}


def _open_menu(context):
    try:
        bpy.ops.wm.call_menu(name=MENU_NAME)
    except Exception as exc:
        _report("menu", exc)


# ---------------------------------------------------------------------------------------------
# Drawing

_draw_handle = None
_shader = None
_hover = (0, None)   # (region pointer, "dot" | "bar" | None)

# Draw order: (part, colour role). The colour roles are filled in by _colors.
DRAW_ORDER = (("bg_aa", "bg_soft"), ("bg", "bg"), ("fill_aa", "color_soft"), ("fill", "color"),
              ("tick", "morph"), ("handle_shadow", "shadow"), ("handle_aa", "handle_soft"),
              ("handle", "handle"), ("dot_bg", "dot_bg"), ("dot_aa", "dot_soft"), ("dot", "dot"),
              ("dot_core", "dot"))
_GROUP_OF = {"bg": "track", "bg_aa": "track", "dot_bg": "track", "dot": "track", "dot_aa": "track",
             "dot_core": "core", "fill": "fill", "fill_aa": "fill", "handle_shadow": "handle",
             "handle": "handle", "handle_aa": "handle", "tick": "tick"}
CACHE_MAX = 16       # entries per cache below; a full cache is emptied (a drag fills it quickly)
_GROUPS = {"track": {}, "core": {}, "fill": {}, "handle": {}, "tick": {}}   # group -> key -> {part: batch}
_PLANS = {}          # everything a draw depends on -> [(batch, colour)] in draw order


def _hover_for(region, ptr=None):
    try:
        ptr = region.as_pointer() if ptr is None else ptr
    except Exception:
        return None
    return _hover[1] if _hover[0] == ptr else None


def _set_hover(region, part):
    global _hover
    with contextlib.suppress(Exception):
        _hover = (region.as_pointer(), part)


def _lighten(c, k=0.5):
    return (c[0] + (1.0 - c[0]) * k, c[1] + (1.0 - c[1]) * k, c[2] + (1.0 - c[2]) * k, 1.0)


def _soft(c, k=0.4):
    return (c[0], c[1], c[2], c[3] * k)


def _colors(color, bg, hover):
    handle_col = _lighten(color, 0.6 if hover == "bar" else 0.35)
    dot_col = _lighten(color, 0.4) if hover == "dot" else color
    return {"bg_soft": _soft(bg), "bg": bg, "color_soft": _soft(color), "color": color,
            "morph": MORPH_COLOR, "shadow": (0.0, 0.0, 0.0, 0.28), "handle_soft": _soft(handle_col),
            "handle": handle_col, "dot_bg": (0.06, 0.06, 0.06, 0.72), "dot_soft": _soft(dot_col),
            "dot": dot_col}


def _group_batches(name, key, make):
    cache = _GROUPS[name]
    b = cache.get(key)
    if b is None:
        from gpu_extras.batch import batch_for_shader
        b = {part: batch_for_shader(_shader, 'TRIS', {"pos": pts}) for part, pts in make().items() if pts}
        if len(cache) >= CACHE_MAX:
            cache.clear()
        cache[key] = b
    return b


def _plan(lay, xp, xm, hover, color, bg):
    """(shader, [(batch, colour)]) for one draw, built from the part groups and kept until
    something it depends on changes (layout, handle and tick place, hover, colours)."""
    global _shader
    lk = _layout_key(lay)
    key = (lk, xp, xm, hover, color, bg)
    steps = _PLANS.get(key)
    if steps is not None and _shader is not None:
        return _shader, steps
    if _shader is None:
        import gpu
        _shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        for cache in _GROUPS.values():
            cache.clear()
        _PLANS.clear()
    groups = {
        "track": _group_batches("track", lk, lambda: _geo_track(lay)),
        "core": _group_batches("core", (lk, hover == "dot"), lambda: _geo_core(lay, hover)),
        "fill": _group_batches("fill", (lk, xp), lambda: _geo_fill(lay, xp)),
        "handle": _group_batches("handle", (lk, xp, hover == "bar"), lambda: _geo_handle(lay, xp, hover)),
        "tick": _group_batches("tick", (lk, xm), lambda: _geo_tick(lay, xm)) if xm is not None else {},
    }
    cols = _colors(color, bg, hover)
    steps = []
    for part, role in DRAW_ORDER:
        b = groups[_GROUP_OF[part]].get(part)
        if b is not None:
            steps.append((b, cols[role]))
    steps = tuple(steps)
    if len(_PLANS) >= CACHE_MAX:
        _PLANS.clear()
    _PLANS[key] = steps
    return _shader, steps


def _forget_cache():
    """Drop every kept layout, batch and digit count (file load, unregister)."""
    global _hover
    _DIGITS.clear()
    _LAYOUTS.clear()
    _PLANS.clear()
    for cache in _GROUPS.values():
        cache.clear()
    _hover = (0, None)


HINT = "Make a stroke to start recording"
TEXT_COL = (1.0, 1.0, 1.0, 0.9)
TEXT_COL_LOCKED = (0.6, 0.6, 0.6, 0.8)


def _draw(context):
    region = context.region
    if region is None or region.type != 'WINDOW':
        return
    info = slider_info(context)
    guard.mark_ok("slider")
    if not info:
        return
    prefs = _prefs(context)
    length = int(info.get("len") or 0)
    ptr = region.as_pointer()
    digits = counter_digits(length)
    _note_digits(ptr, digits)
    lay = _layout_cached(region.width, region.height, _ui_scale(context), prefs,
                         region_insets(context.area, region), digits)
    pos = int(info.get("pos") or 0)
    locked = bool(info.get("locked"))
    hover = None if locked else _hover_for(region, ptr)

    color = tuple(_pref(prefs, "scrub_color"))[:4]
    bg = tuple(_pref(prefs, "scrub_bg_color"))[:4]
    if locked:
        color = LOCKED_COLOR

    import gpu
    shader, steps = _plan(lay, x_from_pos(pos, lay, length), _morph_x(lay, info.get("morph_target"), length),
                          hover, color, bg)
    gpu.state.blend_set('ALPHA')
    shader.bind()
    uniform = shader.uniform_float
    for b, col in steps:
        uniform("color", col)
        b.draw(shader)
    gpu.state.blend_set('NONE')

    show_counter = bool(_pref(prefs, "scrub_show_counter"))
    is_global = bool(info.get("global"))
    empty = bool(info.get("empty"))
    if not (show_counter or is_global or empty):
        return
    import blf
    font = 0
    blf.size(font, lay["font_size"])
    shadow = getattr(blf, "SHADOW", None)
    if shadow is not None:
        try:
            blf.enable(font, shadow)
            blf.shadow(font, 3, 0.0, 0.0, 0.0, 0.7)
            blf.shadow_offset(font, 1, -1)
        except Exception:
            shadow = None
    if empty:
        tw, _ = blf.dimensions(font, HINT)
        hx, hy = lay["hint"]
        blf.color(font, 1.0, 1.0, 1.0, 0.6)
        blf.position(font, hx - tw / 2.0, hy, 0)
        blf.draw(font, HINT)
    elif show_counter:
        x, y = lay["counter"]
        blf.color(font, *(TEXT_COL_LOCKED if locked else TEXT_COL))
        blf.position(font, x, y, 0)
        blf.draw(font, "%d / %d" % (pos, length))
    if is_global:
        x, y = lay["global"]
        blf.color(font, *color)
        blf.position(font, x, y, 0)
        blf.draw(font, "G")
    if shadow is not None:
        blf.disable(font, shadow)


def draw_callback():
    try:
        _draw(bpy.context)
    except Exception as exc:
        with contextlib.suppress(Exception):
            import gpu
            gpu.state.blend_set('NONE')
        guard.fail("slider", exc, "draw")


def _remove_draw_handler():
    """Called once if drawing fails: only the slider goes away, nothing else."""
    global _draw_handle
    if _draw_handle is not None:
        with contextlib.suppress(Exception):
            bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None


guard.on_fail("slider", _remove_draw_handler)


def draw_handler_installed():
    return _draw_handle is not None


# ---------------------------------------------------------------------------------------------
# Input: 2D gizmo (takes priority over the Sculpt keymap)

def _scrub_poll(context):
    if not guard.ok("slider"):
        return False
    try:
        return slider_info(context) is not None
    except Exception:
        return False


class HINDSIGHT_GT_scrubber(bpy.types.Gizmo):
    bl_idname = "HINDSIGHT_GT_scrubber"
    __slots__ = ("_drag", "_mode")

    def setup(self):
        self._drag = None
        self._mode = None

    def draw(self, context):
        pass  # the draw handler draws the scrubber

    def draw_select(self, context, select_id):
        pass

    def test_select(self, context, location):
        region = context.region
        try:
            hit = hit_test(location[0], location[1], _layout_for(context, region))
        except Exception as exc:
            _report("test_select", exc)
            hit = None
        _set_hover(region, hit)
        return 0 if hit else -1

    def invoke(self, context, event):
        self._mode = None
        self._drag = None
        try:
            lay = _layout_for(context)
            x, y = event.mouse_region_x, event.mouse_region_y
            hit = hit_test(x, y, lay)
            if hit == "dot":
                # Open the menu on release (exit): returning FINISHED here would pass the
                # press through to the sculpt brush.
                self._mode = "dot"
                return {'RUNNING_MODAL'}
            if hit == "bar":
                info = _runtime().scrub_info(context)
                if info and not info.get("locked") and info.get("len"):
                    drag = _Drag(lay, info)
                    self._drag = drag
                    self._mode = "bar"
                    drag.begin(context, x)
                return {'RUNNING_MODAL'}  # locked: swallow the click, ignore the drag
        except Exception as exc:
            _report("invoke", exc)
            if self._mode == "bar":
                return {'RUNNING_MODAL'}
        return {'CANCELLED'}

    def modal(self, context, event, tweak):
        drag = getattr(self, "_drag", None)
        if getattr(self, "_mode", None) == "bar" and drag is not None:
            try:
                drag.move(context, event.mouse_region_x)
            except Exception as exc:
                _report("modal", exc)
        return {'RUNNING_MODAL'}

    def exit(self, context, cancel):
        mode = getattr(self, "_mode", None)
        drag = getattr(self, "_drag", None)
        self._mode = None
        self._drag = None
        try:
            if mode == "bar" and drag is not None:
                drag.end(context, cancel)
            elif mode == "dot" and not cancel:
                _open_menu(context)
        except Exception as exc:
            _report("exit", exc)


class HINDSIGHT_GGT_scrubber(bpy.types.GizmoGroup):
    bl_idname = "HINDSIGHT_GGT_scrubber"
    bl_label = "Hindsight slider"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SHOW_MODAL_ALL'}

    @classmethod
    def poll(cls, context):
        return _scrub_poll(context)

    def setup(self, context):
        self.scrubber = self.gizmos.new(HINDSIGHT_GT_scrubber.bl_idname)


# ---------------------------------------------------------------------------------------------
# Fallback modal operator (same drag, driven by event.mouse_region_x)

class HINDSIGHT_OT_scrub(bpy.types.Operator):
    bl_idname = "hindsight.scrub"
    bl_label = "Scrub the history"
    bl_description = "Drag along the on-screen slider to move through the history"

    @classmethod
    def poll(cls, context):
        return _scrub_poll(context)

    def invoke(self, context, event):
        region = context.region
        if region is None:
            return {'CANCELLED'}
        info = _runtime().scrub_info(context)
        if not info or info.get("locked"):
            return {'CANCELLED'}
        self._drag = _Drag(_layout_for(context, region), info)
        self._drag.begin(context, event.mouse_region_x)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        drag = self._drag
        if (event.type == 'ESC' and event.value == 'PRESS') or \
                (event.type == 'RIGHTMOUSE' and event.value == 'PRESS'):
            drag.end(context, cancel=True)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            drag.target = pos_from_x(event.mouse_region_x, drag.lay, drag.length)
            drag.end(context, cancel=False)
            return {'FINISHED'}
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER'}:
            drag.move(context, event.mouse_region_x)
        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------------------------------------

classes = (HINDSIGHT_GT_scrubber, HINDSIGHT_GGT_scrubber, HINDSIGHT_OT_scrub)


@bpy.app.handlers.persistent
def _on_load_post(*_a):
    """A loaded file has new regions (whose pointers may equal old ones): forget what was kept."""
    _forget_cache()


def register():
    reg.register_classes([c for c in classes if "bl_rna" not in c.__dict__])
    ensure_draw_handler()
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def ensure_draw_handler():
    global _draw_handle
    if _draw_handle is None and guard.ok("slider"):
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_callback, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _draw_handle, _shader
    if _draw_handle is not None:
        with contextlib.suppress(Exception):
            bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
    reg.unregister_classes([c for c in classes if "bl_rna" in c.__dict__])
    with contextlib.suppress(ValueError):
        bpy.app.handlers.load_post.remove(_on_load_post)
    _forget_cache()
    _shader = None
