# SPDX-License-Identifier: GPL-3.0-or-later
"""Hindsight: scrubbable per-object sculpt history for Blender."""
import contextlib
import importlib.metadata
import pathlib
import sys
import traceback

# Registered in this order, unregistered in reverse. A module that fails to register is reported
# loudly (full traceback in the console, one popup, a note in the sidebar) and the rest still load,
# so the Undo History tab is always there to say what went wrong.
_MODULES = (
    "props", "prefs", "runtime", "ops_core", "filtering", "warnings", "ui_menu", "slider_prop",
    "selfcheck", "ui_panel", "header", "scrubber", "persistence", "movie", "camrig", "morph", "joinsep", "dupsep",
    "cleanup",
)
_loaded = []
_errors = []       # [(module name, short error, full traceback)]


def _drop_old_code():
    """Blender clears an add-on's old code at an update only when the add-on is on. Updated while it was off, the old code
    went on, and its first save wrote the open file's history away. It stays only while it holds this file's steps: True."""
    with contextlib.suppress(Exception):        # nothing an old version lacks may stop the start: then its code goes
        old, data = sys.modules[f"{__name__}.bl.persistence"], sys.modules["bpy"].data
        if hasattr(old, "_OFF_IN"):
            here = old._OFF_IN[0] & {s.session_uid for s in data.scenes}
        else:       # beta 2: a saved file is read again, with its journal; another file's objects have other ids
            here = not data.filepath and {old.runtime.any_uid(o) for o in data.objects} & set(old.runtime.reg().histories)
        if here and old.has_data():
            return True
    for name in [n for n in sys.modules if n.startswith(f"{__name__}.")]:
        del sys.modules[name]


_restart = _drop_old_code()       # at the first import there is none


def _report_failures():
    """One popup per session listing the modules that failed to start."""
    import bpy
    if bpy.app.background or not _errors:
        return None
    names = ", ".join(n for n, _, _ in _errors)
    engine = next((e for _n, e, _t in _errors if e.startswith("EngineMissing")), None)

    def draw(menu, context):
        col = menu.layout.column()
        if engine:
            # without its engine nothing can be recorded: say that, not a list of parts
            col.label(text="Hindsight can't record: its engine didn't load.")
            col.label(text=engine.split(": ", 1)[-1][:160])
            col.label(text="Close every Blender window and start it again. If this stays, reinstall the add-on.")
        else:
            col.label(text=f"These parts did not start: {names}.")
            col.label(text="The rest of Hindsight works. Details are in the system console.")
        col.operator("hindsight.copy_diagnostics", text="Copy diagnostics", icon='COPYDOWN')
        col.operator("wm.url_open", text="Report a bug", icon='URL').url = \
            "https://github.com/Min3scon/Hindsight/issues/new/choose"
    with contextlib.suppress(Exception):
        wm = bpy.context.window_manager
        win = wm.windows[0] if wm and wm.windows else None
        if win is None:
            return 1.0  # no window yet (start-up): try again shortly
        with bpy.context.temp_override(window=win, screen=win.screen):
            wm.popup_menu(draw, title="Hindsight could not fully start", icon='ERROR')
    return None


def _mend_engine():
    """Windows can't replace a loaded engine: an update while Blender runs leaves half of it or the old one (without its
    .dist-info), and Blender's cache calls that complete, for good. Without the cache it unpacks the wheel again."""
    with contextlib.suppress(Exception):
        import addon_utils
        import bpy
        if __package__.startswith("bl_ext.") and not [*importlib.metadata.distributions(name="hindsight_native")]:
            pathlib.Path(bpy.utils.user_resource('EXTENSIONS'), ".cache", "compat.dat").unlink(missing_ok=True)
            if "hindsight_native" not in sys.modules:       # else the next start does it
                addon_utils.extensions_refresh()
                importlib.invalidate_caches()
            return "hindsight_native" in sys.modules


def register():
    from .bl import guard, log
    _loaded.clear()
    _errors.clear()
    restart = _mend_engine() or _restart
    for name in _MODULES:
        try:
            mod = importlib.import_module(f".bl.{name}", __package__)
            if name == "prefs":
                mod.register(__package__)
            else:
                mod.register()
        except Exception as exc:
            tb = traceback.format_exc()
            _errors.append((name, f"{type(exc).__name__}: {exc}", tb))
            log.error(f"module '{name}' failed to register: {type(exc).__name__}: {exc}")
            log.error(tb.rstrip())
            guard.fail("registration", exc, name)
            continue
        _loaded.append(mod)
    if restart:
        with contextlib.suppress(Exception):
            from .bl import runtime
            runtime.load_notes.append(("WARNING", "Save your file and restart Blender to finish the update"))
    try:
        from .bl import prefs
        prefs.sync_settings(prefs.get_prefs())
    except Exception as exc:
        log.error_once("sync_settings", f"could not read preferences: {exc}", exc)
    if _errors:
        import bpy
        if not bpy.app.background:
            bpy.app.timers.register(_report_failures, first_interval=0.5)
    else:
        with contextlib.suppress(Exception):
            from .bl import selfcheck
            selfcheck.schedule_welcome()


def unregister():
    from .bl import log
    for mod in reversed(_loaded):
        try:
            mod.unregister()
        except Exception as exc:
            log.error_once(("unregister", mod.__name__), f"unregister error in {mod.__name__}: {exc}", exc)
    _loaded.clear()
    with contextlib.suppress(Exception):
        import bpy
        if bpy.app.timers.is_registered(_report_failures):
            bpy.app.timers.unregister(_report_failures)
