"""Sidebar tab "Undo History" (VIEW3D_PT_hindsight) and its sub-panels.

Built only from standard widgets, so it shows even if the on-screen slider can't draw. It appears
in every mode and with no history yet. The runtime is imported lazily and every call is guarded:
a failing runtime draws a short note instead of breaking the panel.

The drawing helpers (draw_main, draw_history_options, draw_help) are shared with the header
popover in header.py.
"""
import contextlib
import sys
import textwrap

import bpy

from . import reg

from . import guard, slider_prop
from .notice import ISSUES_URL
from .prefs import draw_scrubber_props, get_prefs
from .ctx import active_object as _ctx_active

_FAIL = object()

NO_HISTORY = "Hindsight is on. Make a stroke in Sculpt Mode to start recording."
NO_HISTORY_EDIT = "Hindsight is on. Edits are recorded once this object has a history."
NO_HISTORY_EVERYTHING = "Hindsight is on. Changes to this object are recorded from here on."
NO_HISTORY_OTHER = "To record this object, switch on Record > Everything on this object."
OBJECTS_OFF = ("Object recording is off: only sculpting is recorded. To record objects, set Record to "
               "Everything in the add-on preferences.")
SWITCHES_TITLE = "Record:"
SWITCH_OBJECT = "Everything on this object"
SWITCH_SCENE = "Objects added and deleted"
SWITCH_FILE = "Everything in this file"
CATEGORY = "Undo History"


_MODS = {}   # sibling modules, imported once (an import statement on every redraw costs more than the
             # lookup it guards)


def _mod(name):
    m = _MODS.get(name)
    if m is None:
        import importlib
        m = _MODS[name] = importlib.import_module("." + name, __package__)
    return m


def _rt():
    try:
        return _mod("runtime")
    except Exception:
        return None


def _call(name, *args):
    """runtime.<name>(*args), or _FAIL if the runtime is missing or the call raises."""
    rt = _rt()
    if rt is None:
        return _FAIL
    try:
        return getattr(rt, name)(*args)
    except Exception:
        return _FAIL


def _scene_props(context):
    scene = getattr(context, "scene", None)
    return getattr(scene, "hindsight", None) if scene is not None else None


def _mb(nbytes) -> str:
    try:
        return f"{float(nbytes) / 2**20:.1f} MB"
    except Exception:
        return "0.0 MB"


def _op_exists(idname: str) -> bool:
    try:
        mod, name = idname.split(".", 1)
        if hasattr(bpy.types, f"{mod.upper()}_OT_{name}"):
            return True
        getattr(getattr(bpy.ops, mod), name).get_rna_type()
        return True
    except Exception:
        return False


def _operator(layout, idname, text, icon='NONE', **props):
    if _op_exists(idname):
        op = layout.operator(idname, text=text, icon=icon)
        for k, v in props.items():
            try:
                setattr(op, k, v)
            except Exception:
                pass
        return op
    sub = layout.row()
    sub.enabled = False
    sub.label(text=text, icon=icon)
    return None


def wrap(layout, context, text, icon='NONE', units=None):
    """Labels don't wrap in Blender: split text to fit the panel width."""
    try:
        scale = float(context.preferences.system.ui_scale) or 1.0
    except Exception:
        scale = 1.0
    width = None
    if units is not None:
        width = units * 20 * scale
    else:
        region = getattr(context, "region", None)
        width = getattr(region, "width", None)
    if not isinstance(width, (int, float)) or width <= 0:
        width = 260 * scale
    chars = max(18, int((width - (44 if icon != 'NONE' else 24) * scale) / (6.3 * scale)))
    col = layout.column(align=True)
    for i, line in enumerate(_wrapped(str(text), chars)):
        col.label(text=line, icon=icon if i == 0 else ('BLANK1' if icon != 'NONE' else 'NONE'))
    return col


_WRAPPED = {}


def _wrapped(text, chars):
    """textwrap.wrap(text, chars) or [""], kept: the same few texts are wrapped on every redraw."""
    key = (text, chars)
    lines = _WRAPPED.get(key)
    if lines is None:
        lines = tuple(textwrap.wrap(text, chars, break_on_hyphens=False) or [""])
        if len(_WRAPPED) >= 64:
            _WRAPPED.clear()
        _WRAPPED[key] = lines
    return lines


def _warnings(context):
    obj = _ctx_active(context)
    res = _call("warnings_for", context, obj)
    if res is _FAIL or not res:
        return []
    out = []
    try:
        for sev, text in res:
            out.append((str(sev), str(text)))
    except Exception:
        return []
    return out


def _startup_errors():
    try:
        top = sys.modules.get(__package__.rsplit(".", 1)[0])
        if top is None:
            import importlib
            top = importlib.import_module(__package__.rsplit(".", 1)[0])
        return [n for n, _, _ in getattr(top, "_errors", [])]
    except Exception:
        return []


def _draw_problems(layout, context, units=None):
    """A short box when part of the add-on is switched off or failed to start."""
    failed = guard.failed()
    off = [lbl for name, lbl, _, _ in failed if not guard.ok(name) and name not in guard.SOFT]
    on = guard.waiting() or [lbl for name, lbl, _, _ in failed if name in guard.KEEP_ON]
    soft = [lbl for name, lbl, _, _ in failed if name in guard.SOFT and name != "registration"]
    start = _startup_errors()
    if not (off or on or soft or start):
        return
    box = layout.box()
    if start:
        wrap(box, context, "Some parts did not start: " + ", ".join(start) + ".", 'ERROR', units)
    if off:
        wrap(box, context, "Switched off after an error: " + ", ".join(off) + ".", 'ERROR', units)
    if on:
        wrap(box, context, "An error in: " + ", ".join(on) + ". Recording goes on and tries it again. What you change there "
             "until it works can be missing from the timeline: you can't go back to a value that wasn't recorded." + (
                 " Its slider doesn't move yet. If it never works: leave it out with Collection Filtering, or delete it "
                 "and make it anew." if guard.failing() else ""), 'ERROR', units)
    if soft:
        wrap(box, context, "Last error: " + ", ".join(soft) + ". Your history is safe in memory.", 'INFO', units)
    col = box.column(align=True)
    _operator(col, "hindsight.self_check", "Run self-check", 'CHECKMARK')
    _operator(col, "hindsight.copy_diagnostics", "Copy diagnostics", 'COPYDOWN')


ENGINE_TEXT = "Hindsight can't record: its engine didn't load. Nothing is recorded until it does."
_ENGINE = [None]          # None: not checked yet; "": loaded; text: why it didn't load


def engine_error() -> str:
    """Why the Rust engine didn't load, or "" (checked once: it can't load later in this session)."""
    if _ENGINE[0] is None:
        try:
            from ..core import native  # noqa: F401
            _ENGINE[0] = ""
        except Exception as e:
            _ENGINE[0] = str(e) or type(e).__name__
    return _ENGINE[0]


def _draw_engine_missing(layout, context, err, units=None) -> None:
    box = layout.box()
    wrap(box, context, ENGINE_TEXT, 'ERROR', units)
    wrap(box, context, err, 'BLANK1', units)
    _operator(box, "hindsight.copy_diagnostics", "Copy diagnostics", 'COPYDOWN')


def draw_main(layout, context, units=None):
    """Status, slider, step counter, back and forward. Shared by the sidebar and the popover."""
    err = engine_error()
    if err:
        _draw_engine_missing(layout, context, err, units)
        return
    _draw_problems(layout, context, units)
    obj = _ctx_active(context)
    everything = _everything_on()
    if obj is None:
        wrap(layout, context, "Select a mesh object to see its history.", 'INFO', units)
        return
    rigmark = _mod("rigmark")
    if rigmark.is_rig(obj):                 # checked before Collection Filtering and the object type
        RIG_TEXT = _mod("datarec").RIG_TEXT
        wrap(layout, context, RIG_TEXT, 'INFO', units)
        return
    if getattr(obj, "type", None) != 'MESH' and not everything:
        wrap(layout, context, "Hindsight records mesh objects. Select a mesh.", 'INFO', units)
        return
    if getattr(obj, "type", None) != 'MESH':
        _draw_other_object(layout, context, obj, units)
        return

    excluded = _call("is_excluded", obj)
    if excluded is not _FAIL and excluded:
        wrap(layout, context, "Not recorded: this object is excluded by Collection Filtering.", 'FILTER', units)
        return
    paused = _call("blocking_reason", obj)
    if paused not in (None, _FAIL):
        wrap(layout, context, f"Recording is paused: {paused}. Hindsight doesn't support that yet.",
             'PAUSE', units)
    recording = _call("is_recording", obj)
    has_uid = _call("obj_uid", obj)
    if recording is False and has_uid not in (None, _FAIL):
        wrap(layout, context, "Recording is off for this object.", 'PAUSE', units)
        _operator(layout, "hindsight.turn_on", "Enable for this object", 'REC')

    info = _call("scrub_info", context, True)
    if info is _FAIL:
        wrap(layout, context, "History unavailable. Run self-check.", 'ERROR', units)
        return
    if not info or not info.get("len"):
        if paused in (None, _FAIL) and (recording is not False or has_uid in (None, _FAIL)):
            text = NO_HISTORY_EDIT if getattr(obj, "mode", "") == 'EDIT' else NO_HISTORY
            if everything and _tracked(obj):
                text = NO_HISTORY_EVERYTHING
            wrap(layout, context, text, 'INFO', units)
        _draw_everything(layout, context, obj)
        return
    _draw_slider(layout, context, info, units)
    _draw_everything(layout, context, obj)


def _everything_on() -> bool:
    try:
        datarec = _mod("datarec")
        return datarec.scope_everything()
    except Exception:
        return False


def _tracked(obj) -> bool:
    try:
        datarec = _mod("datarec")
        return bool(datarec.is_tracked(obj))
    except Exception:
        return False


def _draw_other_object(layout, context, obj, units=None):
    """An empty or another non-mesh object with Record set to Everything: its history (if it has
    one) and the switches. Sculpting doesn't apply to it."""
    info = _call("scrub_info", context, True)
    if info in (None, _FAIL) or not info.get("len"):
        text = NO_HISTORY_EVERYTHING if _tracked(obj) else NO_HISTORY_OTHER
        wrap(layout, context, text, 'INFO', units)
    else:
        _draw_slider(layout, context, info, units)
    _draw_everything(layout, context, obj)


def _draw_slider(layout, context, info, units=None):
    pos, n = int(info.get("pos", 0)), int(info.get("len", 0))
    locked = bool(info.get("locked"))
    wm = context.window_manager
    row = layout.row(align=True)
    row.enabled = not locked
    back = row.row(align=True)
    back.enabled = pos > 0
    _operator(back, "hindsight.step_back", "", 'TRIA_LEFT', native_fallback=False)
    if hasattr(wm, slider_prop.shown()):
        row.prop(wm, slider_prop.shown(), text="", slider=True)
    else:
        row.label(text=f"{pos} / {n}")
    fwd = row.row(align=True)
    fwd.enabled = pos < n
    _operator(fwd, "hindsight.step_forward", "", 'TRIA_RIGHT', native_fallback=False)

    where = "global history" if info.get("global") else "this object"
    line = f"Step {pos} of {n}, {where}"
    mt = info.get("morph_target")
    col = layout.column(align=True)
    col.label(text=line)
    if mt is not None:
        col.label(text=f"Morph target: step {mt}", icon='PINNED')
    if locked:
        wrap(layout, context, "Locked while Movie Mode is on.", 'LOCKED', units)
    for end in (0, n):
        why = _call("refusal", context, end)
        if why and why is not _FAIL:
            wrap(layout, context, why, 'LOCKED', units)


def draw_history_options(layout, context):
    """The History Menu items as buttons."""
    sh = _scene_props(context)
    col = layout.column(align=True)
    if sh is not None:
        col.prop(sh, "use_global", text="Global history (all objects)")
        sub = col.row()
        sub.active = bool(sh.use_global)
        sub.prop(sh, "preserve_modes", text="Follow object and mode")
    col = layout.column(align=True)
    row = col.row(align=True)
    _operator(row, "hindsight.set_morph_target", "Set morph target", 'PINNED')
    _operator(row, "hindsight.morph_brush", "Morph brush", 'BRUSH_DATA')
    row = col.row(align=True)
    _operator(row, "hindsight.delete_past", "Delete earlier steps", 'TRASH')
    _operator(row, "hindsight.reset_history", "Clear history", 'FILE_REFRESH')
    row = col.row(align=True)
    obj = _ctx_active(context)
    recording = _call("is_recording", obj) if obj is not None else _FAIL
    if recording is False:
        _operator(row, "hindsight.turn_on", "Record this object", 'REC')
    else:
        _operator(row, "hindsight.turn_off", "Pause recording", 'PAUSE')
    _operator(row, "hindsight.reset_and_turn_off", "Clear and stop", 'CANCEL')
    _operator(layout, "hindsight.reset_all", "Clear all histories", 'TRASH')


def _draw_everything(layout, context, obj):
    """The switches for recording more than sculpting (preference Record: Everything)."""
    try:
        datarec = _mod("datarec")
        if not datarec.scope_everything():
            if obj is not None and getattr(obj, "mode", "") == 'OBJECT':
                wrap(layout, context, OBJECTS_OFF, 'INFO')
            return
        on = _tracked(obj) if obj is not None else False
        scene_on = _tracked(context.scene)
        file_on = scene_on and (obj is None or on) and datarec.file_tracked()
    except Exception:
        return
    col = layout.column(align=True)
    col.label(text=SWITCHES_TITLE)            # short button texts: they fit the narrowest sidebar
    op = col.operator("hindsight.record_file", text=SWITCH_FILE,
                      icon='CHECKBOX_HLT' if file_on else 'CHECKBOX_DEHLT', depress=file_on)
    op.on = not file_on
    if obj is not None:
        op = col.operator("hindsight.record_everything", text=SWITCH_OBJECT,
                          icon='CHECKBOX_HLT' if on else 'CHECKBOX_DEHLT', depress=on)
        op.on = not on
    op = col.operator("hindsight.record_scene", text=SWITCH_SCENE,
                      icon='CHECKBOX_HLT' if scene_on else 'CHECKBOX_DEHLT', depress=scene_on)
    op.on = not scene_on


def draw_help(layout, context):
    from .selfcheck import addon_version, summary
    col = layout.column(align=True)
    _operator(col, "hindsight.self_check", "Run self-check", 'CHECKMARK')
    _operator(col, "hindsight.copy_diagnostics", "Copy diagnostics", 'COPYDOWN')
    op = _operator(col, "wm.url_open", "Report a bug", 'URL')
    if op is not None:
        op.url = ISSUES_URL
    s = summary()
    sub = layout.column(align=True)
    sub.scale_y = 0.85
    if s:
        sub.label(text="Last self-check: " + s)
    sub.label(text=f"Hindsight {addon_version()}. Back up your files.")


def _draw_memory_readout(layout, stats):
    if not isinstance(stats, dict):
        return
    with contextlib.suppress(Exception):
        layout.label(text=f"This object: {_mb(stats.get('active_bytes', 0))}, "
                          f"{int(stats.get('active_steps', 0))} steps")
        layout.label(text=f"All objects: {_mb(stats.get('total_bytes', 0))}, "
                          f"{int(stats.get('steps', 0))} steps")


# ----------------------------------------------------------------------------- panels
class VIEW3D_PT_hindsight(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_label = "Undo History"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        draw_main(layout, context)
        _operator(layout, "hindsight.open_history_menu", "History Menu", 'COLLAPSEMENU')


class _SubPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = "VIEW3D_PT_hindsight"


class VIEW3D_PT_hindsight_warnings(_SubPanel, bpy.types.Panel):
    bl_label = "Warnings"
    bl_order = 1

    # Blender calls poll and, if it passes, draw right after it in the same layout pass: draw takes
    # the list poll just made instead of running every check a second time. Taken once; a draw
    # with no fresh poll result for the same object and region checks again.
    _polled = [None]

    @staticmethod
    def _key(context):
        try:
            obj = _ctx_active(context)
            region = getattr(context, "region", None)
            return (obj.as_pointer() if obj is not None else 0,
                    region.as_pointer() if region is not None else 0)
        except Exception:
            return None

    @classmethod
    def poll(cls, context):
        res = _warnings(context)
        key = cls._key(context)
        cls._polled[0] = (key, res) if key is not None else None
        return bool(res)

    def draw(self, context):
        polled = VIEW3D_PT_hindsight_warnings._polled
        memo, polled[0] = polled[0], None
        res = memo[1] if memo is not None and memo[0] == VIEW3D_PT_hindsight_warnings._key(context) else None
        col = self.layout.column(align=True)
        for sev, text in (res if res is not None else _warnings(context)):
            wrap(col, context, text, 'ERROR' if sev == "ERROR" else 'INFO')
        _draw_bring_back(col, context)


def _draw_bring_back(layout, context) -> None:
    """L12: a button per deleted object a step refers to (not collections: the global history
    brings those back)."""
    try:
        obj = _ctx_active(context)
        if obj is None:
            return
        adapters, datarec = _mod("adapters"), _mod("datarec")
        seen = set()
        for _p, ref in adapters.missing_refs(obj):
            if ref in seen or ref in adapters.COLL_NAMES:
                continue
            seen.add(ref)
            op = layout.operator("hindsight.bring_back", text=f"Bring back {datarec.ref_label(ref)}",
                                 icon='LOOP_BACK')
            op.uid = ref
    except Exception:
        return


def draw_step_list(layout, context, around=12):
    """The steps around the cursor, newest first; click one to jump there."""
    rows = _call("step_list", context, around)
    if rows is _FAIL or not rows:
        return False
    col = layout.column(align=True)
    for pos, label, current in rows:
        row = col.row(align=True)
        row.enabled = _call("refusal", context, pos) in ("", _FAIL)      # the reason is in the tooltip
        op = row.operator("hindsight.goto", text=f"{pos}  {label}", depress=current,
                          icon='RIGHTARROW_THIN' if current else 'BLANK1', emboss=current)
        op.position = pos
    return True


class VIEW3D_PT_hindsight_steps(_SubPanel, bpy.types.Panel):
    bl_label = "Steps"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 2

    def draw(self, context):
        if not draw_step_list(self.layout, context):
            wrap(self.layout, context, "No steps yet.")


class VIEW3D_PT_hindsight_history(_SubPanel, bpy.types.Panel):
    bl_label = "History options"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 3

    def draw(self, context):
        draw_history_options(self.layout, context)


def _movie_length(context):
    """"1,200 steps, 600 frames, 25.0 s": what Create time lapse would make with these settings."""
    try:
        from . import movie
        n = movie.movie_length(context.scene)
    except Exception:
        return None
    if not n or not n.get("steps"):
        return None
    return f"{n['steps']:,} steps, {n['frames']:,} frames, {n['seconds']:.1f} s"


def draw_movie_camera(layout, context, sh):
    """Movie Mode's own camera and lighting: two switches and the two things you can do with them."""
    col = layout.column(align=True)
    col.active = bool(sh.movie_mode)
    col.label(text="Camera and lighting")
    row = col.row(align=True)
    row.prop(sh, "movie_camera", text="Camera", toggle=True)
    row.prop(sh, "movie_lighting", text="Lighting", toggle=True)
    row = col.row(align=True)
    _operator(row, "hindsight.movie_frame", "Frame the model", 'CAMERA_DATA')
    _operator(row, "hindsight.movie_view_from_viewport", "Use this view", 'VIEW3D')
    if sh.movie_mode and sh.movie_lighting:
        try:
            from . import camrig
            own = camrig.scene_has_own_light(context.scene)
        except Exception:
            own = False
        if own:
            wrap(layout, context, "This scene has a light of its own, so Hindsight adds none.", 'INFO')
    if sh.movie_mode and sh.movie_camera:
        try:
            from . import camrig
            names = camrig.bounded(context.scene)
        except Exception:
            names = ()
        if names:       # #114: not an exact measure, so the frame may be looser than tight
            more = f" and {len(names) - 3:,} more" if len(names) > 3 else ""
            wrap(layout, context, f"Framed by a safe bound, not measured exactly: {', '.join(names[:3])}{more}.",
                 'INFO')


class VIEW3D_PT_hindsight_movie(_SubPanel, bpy.types.Panel):
    bl_label = "Movie Mode"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 4

    @classmethod
    def poll(cls, context):
        return _scene_props(context) is not None

    def draw_header(self, context):
        sh = _scene_props(context)
        if sh is not None:      # #113: only Create time lapse switches it on; here it can only go off
            self.layout.enabled = bool(sh.movie_mode)
            self.layout.prop(sh, "movie_mode", text="")

    def draw(self, context):
        layout = self.layout
        sh = _scene_props(context)
        if sh is None:
            return
        if not sh.use_global:
            wrap(layout, context, "Movie Mode plays the global history. Turn on global history first.", 'INFO')
        col = layout.column(align=True)
        col.active = bool(sh.movie_mode)
        # labels inside the fields: split rows cut "Frames per step" at the sidebar's usual width.
        # Step keeps its keyframe dot (Create time lapse keys it)
        row = col.row(align=True)
        row.prop(sh, "movie_step", text="Step")
        row.prop_decorator(sh, "movie_step")
        col.prop(sh, "frames_per_step", text="Frames per step")
        col.prop(sh, "movie_steps_per_frame", text="Steps per frame")
        length = _movie_length(context)
        if length:
            wrap(layout, context, length, 'TIME')
        _operator(layout, "hindsight.create_time_lapse", "Create time lapse", 'RENDER_ANIMATION')
        if sh.movie_mode and getattr(context, "mode", "") in ("SCULPT", "PAINT_VERTEX"):
            # measured at 100k vertices: Blender spends 15 ms per frame in Sculpt Mode, 0.3 ms in Object Mode
            wrap(layout, context, "Playback and rendering are quicker in Object Mode.", 'INFO')
        draw_movie_camera(layout, context, sh)


class VIEW3D_PT_hindsight_filter(_SubPanel, bpy.types.Panel):
    bl_label = "Collection Filtering"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 5

    @classmethod
    def poll(cls, context):
        return _scene_props(context) is not None

    def draw(self, context):
        layout = self.layout
        sh = _scene_props(context)
        if sh is None:
            return
        layout.row().prop(sh, "filter_mode", expand=True)
        mode = sh.filter_mode

        row = layout.row()
        row.active = mode != 'NONE'
        row.template_list("HINDSIGHT_UL_collections", "", sh, "filter_collections",
                          sh, "filter_index", rows=3)
        col = row.column(align=True)
        col.operator("hindsight.filter_add", text="", icon='ADD')
        col.operator("hindsight.filter_remove", text="", icon='REMOVE')

        if mode == 'BLACKLIST':
            wrap(layout, context, "Objects in these collections are not recorded.")
        elif mode == 'WHITELIST':
            wrap(layout, context, "Only objects in these collections are recorded.")
        else:
            wrap(layout, context, "Every mesh object is recorded.")


class VIEW3D_PT_hindsight_memory(_SubPanel, bpy.types.Panel):
    bl_label = "Memory"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 6

    def draw(self, context):
        layout = self.layout
        stats = _call("memory_stats")
        prefs = get_prefs(context)
        if isinstance(stats, dict):
            col = layout.column(align=True)
            _draw_memory_readout(col, stats)
            limit = getattr(prefs, "memory_limit_mb", None) if prefs is not None else None
            if limit:
                col.label(text=f"Limit: {int(limit)} MB, a warning shows when it is passed")
        if prefs is not None:
            col = layout.column()
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(prefs, "memory_limit_mb")
            col.prop(prefs, "raw_steps")
            col.prop(prefs, "compression")


class VIEW3D_PT_hindsight_scrubber(_SubPanel, bpy.types.Panel):
    bl_label = "On-screen slider"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 7

    def draw(self, context):
        layout = self.layout
        if not guard.ok("slider"):
            wrap(layout, context, "The on-screen slider hit an error and is off. The slider above "
                                  "still works. Run self-check to try again.", 'ERROR')
        prefs = get_prefs(context)
        if prefs is None:
            layout.label(text="Preferences unavailable", icon='INFO')
            return
        layout.use_property_split = True
        layout.use_property_decorate = False
        draw_scrubber_props(layout.column(), prefs)


class VIEW3D_PT_hindsight_advanced(_SubPanel, bpy.types.Panel):
    bl_label = "Advanced"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 8

    def draw(self, context):
        layout = self.layout
        try:
            datarec = _mod("datarec")
            everything = datarec.scope_everything()
        except Exception:
            everything = False
        prefs = get_prefs(context)
        if everything and prefs is not None and hasattr(prefs, "record_kinds"):
            wrap(layout, context, "What Record everything records on an object:")
            col = layout.column(align=True)
            col.prop(prefs, "record_kinds")
            layout.separator()
        _operator(layout, "hindsight.remove_data", "Remove Hindsight data from this file", 'TRASH')


class VIEW3D_PT_hindsight_help(_SubPanel, bpy.types.Panel):
    bl_label = "Help"
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 9

    def draw(self, context):
        draw_help(self.layout, context)


classes = (
    VIEW3D_PT_hindsight,
    VIEW3D_PT_hindsight_warnings,
    VIEW3D_PT_hindsight_steps,
    VIEW3D_PT_hindsight_history,
    VIEW3D_PT_hindsight_movie,
    VIEW3D_PT_hindsight_filter,
    VIEW3D_PT_hindsight_memory,
    VIEW3D_PT_hindsight_scrubber,
    VIEW3D_PT_hindsight_advanced,
    VIEW3D_PT_hindsight_help,
)


def register():
    reg.register_classes(classes)


def unregister():
    reg.unregister_classes(classes)
