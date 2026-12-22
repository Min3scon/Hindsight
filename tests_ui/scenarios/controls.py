"""Every control of the add-on, and where the window session s_controls uses it as a person does.

registered() asks Blender what the add-on put in it. A control missing from COVERED and NOT_YET makes
tests/test_bl_controls.py red, so a new button can't slip through untested without saying so here.
Panels aren't listed: s_controls opens and photographs every registered panel by itself.
"""
import bpy

# control -> the place a person finds it ("tab", "options", "steps", "menu", "warnings", "slider", "keys")
COVERED = {
    "hindsight.step_back": "tab",
    "hindsight.step_forward": "tab",
    "hindsight.goto": "steps",
    "hindsight.scrub": "slider",
    "hindsight.open_history_menu": "tab",
    "hindsight.toggle_global": "menu",
    "hindsight.turn_off": "menu",
    "hindsight.turn_on": "menu",
    "hindsight.delete_past": "menu",
    "hindsight.reset_history": "menu",
    "hindsight.toggle_preserve_modes": "menu",
    "hindsight.set_morph_target": "menu",
    "hindsight.reset_and_turn_off": "menu",
    "hindsight.record_file": "options",
    "hindsight.record_everything": "options",
    "hindsight.record_scene": "options",
    "hindsight.bring_back": "warnings",
    "key Sculpt hindsight.step_back": "keys",
    "key Sculpt hindsight.step_forward": "keys",
    "key Vertex Paint hindsight.step_back": "keys",
    "key Vertex Paint hindsight.step_forward": "keys",
    "key Object Mode hindsight.join": "keys",
    "key Object Mode hindsight.duplicate_linked": "keys",
    "key Mesh hindsight.separate": "keys",
}

_NEXT = "next group"
_MOVIE = "Movie Mode is being fixed (#324, #325)"
_INNER = "not a control: the add-on's own bookkeeping, never drawn"
NOT_YET = {
    "hindsight.morph_brush": _NEXT,
    "hindsight.morph_stroke": _NEXT,
    "key 3D View Tool: Sculpt, Morph History hindsight.morph_stroke": _NEXT,
    "hindsight.reset_all": _NEXT,
    "hindsight.confirm_truncate": _NEXT,
    "hindsight.remove_data": _NEXT,
    "hindsight.separate": _NEXT,
    "hindsight.mask_extract": _NEXT,
    "hindsight.duplicate_linked": _NEXT,
    "hindsight.join": _NEXT,
    "hindsight.filter_add": _NEXT,
    "hindsight.filter_remove": _NEXT,
    "hindsight.self_check": _NEXT,
    "hindsight.copy_diagnostics": _NEXT,
    "hindsight.notice": _NEXT,
    "hindsight.create_time_lapse": _MOVIE,
    "hindsight.movie_frame": _MOVIE,
    "hindsight.movie_view_from_viewport": _MOVIE,
    "wm.hindsight_step": "the panel's slider is being fixed (#335, #336)",
    "scene.use_global": _NEXT,
    "scene.preserve_modes": _NEXT,
    "scene.filter_mode": _NEXT,
    "scene.filter_collections": _NEXT,
    "scene.filter_index": _INNER,
    "scene.movie_user_camera": _INNER,
    "scene.movie_prev_camera": _INNER,
    "prefs.welcomed": _INNER,
    **{f"scene.{p}": _MOVIE for p in (
        "movie_mode", "movie_step", "frames_per_step", "movie_steps_per_frame", "movie_camera",
        "movie_lighting", "movie_view_angle", "movie_view_height")},
    **{f"prefs.{p}": _NEXT for p in (
        "crash_recovery", "truncation_threshold", "memory_limit_mb", "raw_steps", "compression",
        "scrub_height", "scrub_margin", "scrub_width_pct", "scrub_color", "scrub_bg_color",
        "scrub_show_counter", "record_scope", "record_kinds", "record_texture_painting",
        "record_multires", "record_dyntopo", "edit_steps_max")},
}


def panels():
    """Names of the add-on's registered sidebar panels, parents first."""
    names = [n for n in dir(bpy.types) if n.startswith("VIEW3D_PT_hindsight") and not n.endswith("_popover")]
    return sorted(names, key=lambda n: bool(getattr(getattr(bpy.types, n), "bl_parent_id", "")))


def registered(prefs_type):
    """Every operator, setting and shortcut the running add-on registered."""
    out = {f"hindsight.{n}" for n in dir(bpy.ops.hindsight) if not n.startswith("_")}
    for where, rna in (("scene", bpy.types.Scene.bl_rna.properties["hindsight"].fixed_type),
                       ("prefs", prefs_type.bl_rna)):
        base = bpy.types.AddonPreferences.bl_rna.properties if where == "prefs" else ()
        skip = {"rna_type", "name", *(p.identifier for p in base)}
        out |= {f"{where}.{p.identifier}" for p in rna.properties if p.identifier not in skip}
    out |= {f"wm.{p.identifier}" for p in bpy.types.WindowManager.bl_rna.properties
            if p.identifier.startswith("hindsight")}
    kc = bpy.context.window_manager.keyconfigs.addon
    out |= {f"key {km.name} {kmi.idname}" for km in (kc.keymaps if kc else ())
            for kmi in km.keymap_items if kmi.idname.startswith("hindsight.")}
    return out


def missing_and_stale(have):
    listed = {*COVERED, *NOT_YET}
    return sorted(have - listed), sorted(listed - have)
