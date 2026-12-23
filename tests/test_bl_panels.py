import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tests.runner as R
"""Preferences sync, collection filtering logic/operators, sidebar panel registration and drawing."""

from types import SimpleNamespace

import bpy

from hindsight.core import types as T
from hindsight.bl import filtering, header, prefs, ui_menu, ui_panel

_tests = []


def test(fn):
    _tests.append(fn)
    return fn


def ensure_scene_props():
    """Use bl/props.py's scene.hindsight if registered, else a minimal stand-in (INTERFACES §6)."""
    if "hindsight" in bpy.types.Scene.bl_rna.properties:
        return
    from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, IntProperty,
                           PointerProperty)

    class HINDSIGHT_PG_coll_item_test(bpy.types.PropertyGroup):
        collection: PointerProperty(type=bpy.types.Collection)

    class HINDSIGHT_PG_scene_test(bpy.types.PropertyGroup):
        use_global: BoolProperty()
        preserve_modes: BoolProperty(default=True)
        movie_mode: BoolProperty()
        movie_step: IntProperty(name="Step")
        frames_per_step: IntProperty(default=2, min=1)
        filter_mode: EnumProperty(items=[('NONE', "Off", ""), ('BLACKLIST', "Blacklist", ""),
                                         ('WHITELIST', "Whitelist", "")], default='NONE')
        filter_collections: CollectionProperty(type=HINDSIGHT_PG_coll_item_test)
        filter_index: IntProperty()

    bpy.utils.register_class(HINDSIGHT_PG_coll_item_test)
    bpy.utils.register_class(HINDSIGHT_PG_scene_test)
    bpy.types.Scene.hindsight = PointerProperty(type=HINDSIGHT_PG_scene_test)


class FakeLayout:
    """Accepts any UILayout call, records labels/operators/props, returns another FakeLayout."""

    def __init__(self, log=None):
        self.__dict__["log"] = log if log is not None else []

    def __setattr__(self, k, v):
        self.__dict__[k] = v

    def __getattr__(self, name):
        def fn(*args, **kw):
            self.log.append((name, args, kw))
            return FakeLayout(self.log)
        return fn

    def texts(self, kind="label"):
        return [kw.get("text", "") for n, a, kw in self.log if n == kind]


def draw_panel(cls, context, header=False):
    lay = FakeLayout()
    fake_self = SimpleNamespace(layout=lay)
    (cls.draw_header if header else cls.draw)(fake_self, context)
    return lay


def link_new(name, coll):
    me = bpy.data.meshes.new(name)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


def setup_scene():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
    scene = bpy.context.scene
    A = bpy.data.collections.new("A")
    B = bpy.data.collections.new("B")
    C = bpy.data.collections.new("C")
    scene.collection.children.link(A)
    scene.collection.children.link(B)
    A.children.link(C)
    objs = {
        "a": link_new("ObjA", A),
        "b": link_new("ObjB", B),
        "c": link_new("ObjC", C),
        "root": link_new("ObjRoot", scene.collection),
    }
    sh = scene.hindsight
    sh.filter_collections.clear()
    sh.filter_index = 0
    sh.filter_mode = 'NONE'
    return scene, A, B, C, objs


def set_list(scene, colls):
    sh = scene.hindsight
    sh.filter_collections.clear()
    for c in colls:
        sh.filter_collections.add().collection = c


def excl(objs, scene):
    return {k: filtering.is_excluded(o, scene) for k, o in objs.items()}


@test
def test_sync_settings():
    p = SimpleNamespace(save_mode='EMBED', crash_recovery='INTERRUPTED', truncation_threshold=3,
                        max_steps=500, memory_limit_mb=1024, raw_steps=8, compression='ZSTD',
                        scrub_height=9)
    saved = T.Settings(**vars(T.SETTINGS))
    try:
        prefs.sync_settings(p)
        s = T.SETTINGS
        # #51: Save history is gone; a V1 value left on the preferences is not copied in
        assert not hasattr(s, "save_mode") and s.crash_recovery == "INTERRUPTED"
        assert s.truncation_threshold == 3 and not hasattr(s, "max_steps")   # decision 3 (#283): no step cap
        assert s.memory_limit_mb == 1024 and s.raw_steps == 8
        assert s.compression == "zstd"
        prefs.sync_settings(SimpleNamespace(compression='AUTO'))   # partial objects are fine
        assert T.SETTINGS.compression == "auto" and T.SETTINGS.memory_limit_mb == 1024
        prefs.sync_settings(None)
    finally:
        for k, v in vars(saved).items():
            setattr(T.SETTINGS, k, v)


@test
def test_prefs_class_definition():
    cls = prefs.HINDSIGHT_AP_prefs
    ann = cls.__annotations__
    for name in ("crash_recovery", "truncation_threshold",
                 "memory_limit_mb", "raw_steps", "compression", "scrub_height", "scrub_margin",
                 "scrub_color", "scrub_bg_color", "scrub_show_counter", "scrub_width_pct"):
        assert name in ann, name
        assert ann[name].keywords.get("update") is not None, name
    # #51: Save history is gone (the history is always inside the .blend), nothing else came or went
    assert list(ann) == PREFS_NAMES, list(ann)
    assert "save_mode" not in {f.name for f in T.Settings.__dataclass_fields__.values()}
    kw = ann["crash_recovery"].keywords
    # #128 (#103 point 5, provisional): Unsaved steps, as a recovered autosave counts on the journal
    assert kw["default"] == 'INTERRUPTED'
    assert T.Settings.__dataclass_fields__["crash_recovery"].default == "INTERRUPTED"
    assert [i[0] for i in kw["items"]] == ["LAST_SAVED", "INTERRUPTED"]
    assert "max_steps" not in ann, "decision 3 (#283): the step cap preference is gone"
    assert ann["memory_limit_mb"].keywords["name"] == "Memory limit (MB)"
    assert ann["raw_steps"].keywords["name"] == "Uncompressed steps"
    assert "welcomed" in ann
    assert tuple(ann["scrub_color"].keywords["default"]) == (1.0, 0.6, 0.24, 1.0)
    assert ann["scrub_color"].keywords["subtype"] == 'COLOR_GAMMA'
    # update callback mirrors into SETTINGS
    saved = T.SETTINGS.raw_steps
    try:
        ann["raw_steps"].keywords["update"](SimpleNamespace(raw_steps=5), bpy.context)
        assert T.SETTINGS.raw_steps == 5
    finally:
        T.SETTINGS.raw_steps = saved
    # not registered as an add-on here -> None, never raises
    assert prefs.get_prefs() is None


# The preferences as V1 had them, less Save history (#51), in their order
PREFS_NAMES = ["crash_recovery", "truncation_threshold", "memory_limit_mb", "raw_steps",
               "compression", "scrub_height", "scrub_margin", "scrub_width_pct", "scrub_color", "scrub_bg_color",
               "scrub_show_counter", "record_scope", "record_kinds", "record_texture_painting", "record_multires",
               "record_dyntopo", "edit_steps_max", "welcomed"]
PREFS_DRAWN = ["Saving", "crash_recovery",
               "History", "record_scope", "record_texture_painting", "record_multires", "record_dyntopo",
               "edit_steps_max", "truncation_threshold",
               "Memory", "memory_limit_mb", "raw_steps", "compression",
               "On-screen slider", "scrub_height", "scrub_margin", "scrub_width_pct", "scrub_color", "scrub_bg_color",
               "scrub_show_counter", "hindsight.self_check", "hindsight.copy_diagnostics"]


def drawn_prefs(p):
    """Section titles, preferences and buttons of the preferences page, in order (after the beta note)."""
    lay = FakeLayout()
    prefs.HINDSIGHT_AP_prefs.draw(SimpleNamespace(layout=lay) if p is None else _Drawable(p, lay), bpy.context)
    out = []
    for n, a, kw in lay.log:
        if n == "label" and kw.get("icon") != 'INFO':
            out.append(kw.get("text"))
        elif n == "prop":
            out.append(a[1])
        elif n == "operator" and a[0] != "wm.url_open":
            out.append(a[0])
    return out


class _Drawable:
    """A registered preferences instance with a fake layout (its own `layout` is read-only)."""

    def __init__(self, p, layout):
        self.p, self.layout = p, layout

    def __getattr__(self, name):
        return getattr(self.p, name)


@test
def test_prefs_page_without_save_history():
    # #51: the Saving section keeps only On open; nothing else moves
    assert drawn_prefs(None) == PREFS_DRAWN, drawn_prefs(None)


V1_SAVE_MODES = (('SIDECAR', "Next to the .blend", ""), ('EMBED', "Inside the .blend", ""), ('BOTH', "Both", ""))


@test
def test_v1_save_history_prefs_load_quietly():
    """#51: preferences V1 stored with each Save history value load in V2 without an error or a message, and
    keep the other values they stored."""
    import contextlib
    import io
    from bpy.props import EnumProperty
    mod = "hindsight_v1_prefs_test"
    v2_ann = dict(prefs.HINDSIGHT_AP_prefs.__annotations__)
    v2_ann.pop("save_mode", None)
    v1 = type("HINDSIGHT_AP_prefs", (bpy.types.AddonPreferences,), {"bl_idname": mod, "__annotations__": {
        **v2_ann, "save_mode": EnumProperty(name="Save history", items=V1_SAVE_MODES, default='SIDECAR')}})
    saved, base = T.Settings(**vars(T.SETTINGS)), prefs._base_package
    for mode in ("SIDECAR", "EMBED", "BOTH"):
        addon = bpy.context.preferences.addons.new()
        addon.module = mod
        try:
            bpy.utils.register_class(v1)                     # V1 stores its preferences
            p = bpy.context.preferences.addons[mod].preferences
            p.save_mode, p.crash_recovery, p.truncation_threshold = mode, "INTERRUPTED", 321
            bpy.utils.unregister_class(v1)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                prefs.register(mod)                          # V2 is enabled over them
                p = prefs.get_prefs()
                assert p is not None, mode
                drawn = drawn_prefs(p)
                prefs.unregister()
            assert out.getvalue() == "", (mode, out.getvalue())
            assert drawn == PREFS_DRAWN, (mode, drawn)
            assert not hasattr(T.SETTINGS, "save_mode"), mode
            assert T.SETTINGS.crash_recovery == "INTERRUPTED" and T.SETTINGS.truncation_threshold == 321, mode
            bpy.utils.register_class(v1)                     # the V1 value was there all along, untouched
            assert bpy.context.preferences.addons[mod].preferences.save_mode == mode, mode
            bpy.utils.unregister_class(v1)
        finally:
            with contextlib.suppress(Exception):
                bpy.utils.unregister_class(v1)
            with contextlib.suppress(Exception):
                prefs.unregister()
            bpy.context.preferences.addons.remove(addon)
            prefs._base_package = base
            for k, v in vars(saved).items():
                setattr(T.SETTINGS, k, v)


@test
def test_prefs_register_unregister():
    prefs.register("hindsight_test_pkg")
    assert prefs.HINDSIGHT_AP_prefs.bl_idname == "hindsight_test_pkg"
    assert prefs.get_prefs() is None          # no add-on entry for that name
    prefs.unregister()


@test
def test_filter_none():
    scene, A, B, C, objs = setup_scene()
    set_list(scene, [A])
    scene.hindsight.filter_mode = 'NONE'
    assert not any(excl(objs, scene).values())


@test
def test_filter_blacklist():
    scene, A, B, C, objs = setup_scene()
    sh = scene.hindsight
    sh.filter_mode = 'BLACKLIST'
    set_list(scene, [])
    assert not any(excl(objs, scene).values())            # empty blacklist excludes nothing
    set_list(scene, [A])
    assert excl(objs, scene) == {"a": True, "b": False, "c": True, "root": False}   # C nested in A
    set_list(scene, [C])
    assert excl(objs, scene) == {"a": False, "b": False, "c": True, "root": False}
    set_list(scene, [A, B])
    assert excl(objs, scene) == {"a": True, "b": True, "c": True, "root": False}
    # object in several collections: excluded if any of them is listed
    B.objects.link(objs["root"])
    assert excl(objs, scene)["root"] is True
    # empty list rows are ignored
    sh.filter_collections.add()
    set_list(scene, [])
    sh.filter_collections.add()
    assert not any(excl(objs, scene).values())


@test
def test_filter_whitelist():
    scene, A, B, C, objs = setup_scene()
    sh = scene.hindsight
    sh.filter_mode = 'WHITELIST'
    set_list(scene, [])
    assert all(excl(objs, scene).values())                # empty whitelist excludes everything
    set_list(scene, [A])
    assert excl(objs, scene) == {"a": False, "b": True, "c": False, "root": True}
    set_list(scene, [C])
    assert excl(objs, scene) == {"a": True, "b": True, "c": False, "root": True}
    set_list(scene, [B, C])
    assert excl(objs, scene) == {"a": True, "b": False, "c": False, "root": True}
    # default scene argument
    bpy.context.window_manager  # noqa: just touching context
    assert filtering.is_excluded(objs["b"]) is False
    assert filtering.is_excluded(None, scene) is False


@test
def test_filter_operators():
    scene, A, B, C, objs = setup_scene()
    sh = scene.hindsight
    assert bpy.ops.hindsight.filter_remove.poll() is False
    assert bpy.ops.hindsight.filter_add(collection_name="A") == {'FINISHED'}
    assert len(sh.filter_collections) == 1 and sh.filter_collections[0].collection == A
    # duplicate is not added
    assert bpy.ops.hindsight.filter_add(collection_name="A") == {'CANCELLED'}
    assert len(sh.filter_collections) == 1
    # unknown name
    assert bpy.ops.hindsight.filter_add(collection_name="Nope") == {'CANCELLED'}
    # default = active collection
    vl = bpy.context.view_layer
    vl.active_layer_collection = vl.layer_collection.children["B"]
    assert bpy.ops.hindsight.filter_add() == {'FINISHED'}
    assert sh.filter_collections[1].collection == B and sh.filter_index == 1
    vl.active_layer_collection = vl.layer_collection.children["A"].children["C"]
    assert bpy.ops.hindsight.filter_add() == {'FINISHED'}
    assert [i.collection.name for i in sh.filter_collections] == ["A", "B", "C"]
    # remove the selected item
    sh.filter_index = 1
    assert bpy.ops.hindsight.filter_remove() == {'FINISHED'}
    assert [i.collection.name for i in sh.filter_collections] == ["A", "C"]
    assert sh.filter_index == 1
    assert bpy.ops.hindsight.filter_remove() == {'FINISHED'}
    assert [i.collection.name for i in sh.filter_collections] == ["A"] and sh.filter_index == 0
    assert bpy.ops.hindsight.filter_remove() == {'FINISHED'}
    assert len(sh.filter_collections) == 0
    assert bpy.ops.hindsight.filter_remove.poll() is False


@test
def test_panels_registered():
    for name in ("VIEW3D_PT_hindsight", "VIEW3D_PT_hindsight_movie", "VIEW3D_PT_hindsight_scrubber",
                 "VIEW3D_PT_hindsight_memory", "VIEW3D_PT_hindsight_filter", "VIEW3D_PT_hindsight_history",
                 "VIEW3D_PT_hindsight_help", "VIEW3D_PT_hindsight_warnings", "HINDSIGHT_UL_collections",
                 "VIEW3D_PT_hindsight_advanced", "VIEW3D_PT_hindsight_steps"):
        assert hasattr(bpy.types, name), name
    main = ui_panel.VIEW3D_PT_hindsight
    assert main.bl_category == "Undo History" and main.bl_label == "Undo History"
    assert main.bl_space_type == 'VIEW_3D' and main.bl_region_type == 'UI'
    assert not hasattr(main, "poll"), "the main panel must show in every mode, with or without history"
    labels = [c.bl_label for c in ui_panel.classes[1:]]
    assert labels == ["Warnings", "Steps", "History options", "Movie Mode", "Collection Filtering", "Memory",
                      "On-screen slider", "Advanced", "Help"], labels
    assert all(c.bl_parent_id == "VIEW3D_PT_hindsight" for c in ui_panel.classes[1:])
    orders = [c.bl_order for c in ui_panel.classes]
    assert orders == sorted(orders), orders


class FakeRuntime:
    elsewhere = None

    def __init__(self, hist=None, raise_all=False, warnings=(), recording=True, uid="u1", info=None):
        self.hist, self.raise_all, self.warn = hist, raise_all, list(warnings)
        self.recording, self.uid = recording, uid
        if info is None and hist is not None:
            info = {"pos": hist.cursor, "len": len(hist.entries), "cap": 10000, "global": False,
                    "locked": False, "morph_target": None}
        self.info = info

    def _chk(self):
        if self.raise_all:
            raise RuntimeError("boom")

    def history_of(self, obj):
        self._chk()
        return self.hist

    def scrub_info(self, context, cached=False):
        self._chk()
        return self.info

    def is_excluded(self, obj):
        self._chk()
        return False

    def is_recording(self, obj):
        self._chk()
        return self.recording

    def obj_uid(self, obj):
        self._chk()
        return self.uid

    def strokes_elsewhere(self, obj):
        self._chk()
        return self.elsewhere

    def memory_stats(self):
        self._chk()
        return {"total_bytes": 3 * 2**20 + 2**19, "ram_bytes": 2**20, "steps": 12, "objects": 2,
                "active_bytes": 2**20, "active_steps": 5}

    def warnings_for(self, context, obj):
        self._chk()
        return self.warn


def _joined(lay):
    return " ".join(lay.texts())


@test
def test_panel_draw_with_fake_layout():
    scene, A, B, C, objs = setup_scene()
    objs["a"].data.vertices.add(3)
    ctx = SimpleNamespace(scene=scene, active_object=objs["a"], view_layer=bpy.context.view_layer,
                          preferences=bpy.context.preferences, window_manager=bpy.context.window_manager,
                          region=None, area=None)
    orig = ui_panel._rt
    try:
        hist = SimpleNamespace(entries=[1] * 7, cursor=4)
        ui_panel._rt = lambda: FakeRuntime(hist, warnings=[("ERROR", "Bad thing"), ("WARNING", "Meh")])
        lay = draw_panel(ui_panel.VIEW3D_PT_hindsight, ctx)
        assert "Step 4 of 7, this object" in lay.texts(), lay.texts()
        ops = [a[0] for n, a, kw in lay.log if n == "operator"]
        assert "hindsight.step_back" in ops and "hindsight.step_forward" in ops, ops
        assert "hindsight.open_history_menu" in ops, ops
        # warnings sub-panel
        assert ui_panel.VIEW3D_PT_hindsight_warnings.poll(ctx) is True
        lay = draw_panel(ui_panel.VIEW3D_PT_hindsight_warnings, ctx)
        icons = [(kw.get("text"), kw.get("icon")) for n, a, kw in lay.log if n == "label"]
        assert icons == [("Bad thing", 'ERROR'), ("Meh", 'INFO')], icons
        # memory readout
        t = draw_panel(ui_panel.VIEW3D_PT_hindsight_memory, ctx).texts()
        assert "This object: 1.0 MB, 5 steps" in t and "All objects: 3.5 MB, 12 steps" in t, t
        # every sub-panel draws without raising
        for cls in ui_panel.classes[1:]:
            draw_panel(cls, ctx)
        draw_panel(ui_panel.VIEW3D_PT_hindsight_movie, ctx, header=True)
        scene.hindsight.use_global = False
        assert "Turn on global history first." in _joined(draw_panel(ui_panel.VIEW3D_PT_hindsight_movie, ctx))
        scene.hindsight.use_global = True
        assert "Global history first" not in _joined(draw_panel(ui_panel.VIEW3D_PT_hindsight_movie, ctx))
        scene.hindsight.filter_mode = 'WHITELIST'
        t = _joined(draw_panel(ui_panel.VIEW3D_PT_hindsight_filter, ctx))
        assert "Only objects in these collections are recorded." in t, t
        # runtime raising everywhere: a short note, nothing raised
        ui_panel._rt = lambda: FakeRuntime(hist, raise_all=True)
        t = _joined(draw_panel(ui_panel.VIEW3D_PT_hindsight, ctx))
        assert "History unavailable" in t and "Step 4" not in t, t
        assert ui_panel.VIEW3D_PT_hindsight_warnings.poll(ctx) is False
        draw_panel(ui_panel.VIEW3D_PT_hindsight_memory, ctx)
        # no runtime at all
        ui_panel._rt = lambda: None
        draw_panel(ui_panel.VIEW3D_PT_hindsight, ctx)
        # no history yet: the status line for new users
        ui_panel._rt = lambda: FakeRuntime(None, uid=None)
        t = _joined(draw_panel(ui_panel.VIEW3D_PT_hindsight, ctx))
        assert "Hindsight is on. Make a stroke in Sculpt Mode to start recording." in t, t
        # recording turned off: the enable button
        ui_panel._rt = lambda: FakeRuntime(None, recording=False)
        lay = draw_panel(ui_panel.VIEW3D_PT_hindsight, ctx)
        assert "hindsight.turn_on" in [a[0] for n, a, kw in lay.log if n == "operator"]
        assert "Enable for this object" in lay.texts("operator")
        # no active object / not a mesh
        ctx.active_object = None
        assert "Select a mesh object to see its history." in _joined(draw_panel(ui_panel.VIEW3D_PT_hindsight, ctx))
    finally:
        ui_panel._rt = orig
        scene.hindsight.filter_mode = 'NONE'
        scene.hindsight.use_global = False


@test
def test_record_texts_follow_the_everything_default():
    """#62: what the user reads matches Record's default, Everything (#60). No preference, tooltip or
    public page calls Sculpting only the default or Everything an extra to switch on."""
    items = prefs.HINDSIGHT_AP_prefs.__annotations__["record_scope"].keywords["items"]
    # the stored choice is the item's position: the order must never change (#61)
    assert [i[0] for i in items] == ["SCULPT", "EVERYTHING"], items
    everything = dict((i[0], i[2]) for i in items)["EVERYTHING"]
    assert "switch it off" in everything and "Undo History tab" in everything, everything
    from hindsight.bl import ops_core
    root = os.path.join(os.path.dirname(__file__), "..")
    texts = {"Record choices": " ".join(i[2] for i in items),
             "Record Everything on This Object": ops_core.HINDSIGHT_OT_record_everything.bl_description,
             "Record Everything in This File": ops_core.HINDSIGHT_OT_record_file.bl_description}
    for name in ("README.md", "GLOSSARY.md", "COVERAGE.md"):
        with open(os.path.join(root, name), encoding="utf-8") as f:
            texts[name] = f.read()
    old = ("strokes, as before", "Also record", "opt-in", "off until you switch it on", "default is Sculpting only",
           "Sculpting only (the default)", "Needs Record set to Everything")
    found = [(name, o) for name, t in texts.items() for o in old if o in t]
    assert not found, found


@test
def test_record_everything_switches_and_other_objects():
    """V1-V3 (Tier 1 visual review): with Record set to Everything the two switches are in the part
    the sidebar and the popover share (not inside the collapsed History options), an empty that is
    recorded shows its slider instead of "Select a mesh", and the popover button label fits."""
    scene = bpy.context.scene
    ctx = SimpleNamespace(scene=scene, active_object=None, view_layer=bpy.context.view_layer,
                          preferences=bpy.context.preferences, window_manager=bpy.context.window_manager,
                          region=None, area=None)
    empty = bpy.data.objects.new("Pivot test", None)
    mesh = bpy.data.objects.new("Mesh test", bpy.data.meshes.new("Mesh test"))
    hist = SimpleNamespace(entries=[1] * 3, cursor=2)
    orig_rt, orig_tracked, orig_scope = ui_panel._rt, ui_panel._tracked, prefs.FORCE.get("record_scope")

    def ops(lay):
        return [a[0] for n, a, kw in lay.log if n == "operator"]
    try:
        tracked = set()
        ui_panel._tracked = lambda ob: ob in tracked
        prefs.FORCE["record_scope"] = "EVERYTHING"
        # a recorded mesh: the switches are drawn by draw_main (sidebar and popover alike)
        ctx.active_object = mesh
        ui_panel._rt = lambda: FakeRuntime(hist)
        for units in (None, 13):
            lay = FakeLayout()
            ui_panel.draw_main(lay, ctx, units)
            assert "hindsight.record_everything" in ops(lay) and "hindsight.record_scene" in ops(lay), ops(lay)
        lay = FakeLayout()
        ui_panel.draw_history_options(lay, ctx)
        assert "hindsight.record_everything" not in ops(lay), "the switches belong to the always-open part"
        assert "Morph brush" in lay.texts("operator") + lay.texts(), "the popover cut off a longer label"
        # a mesh with no history yet and Record everything on: a line that says so, and the switches
        ui_panel._rt = lambda: FakeRuntime(None, uid=None)
        tracked.add(mesh)
        lay = FakeLayout()
        ui_panel.draw_main(lay, ctx)
        assert ui_panel.NO_HISTORY_EVERYTHING in _joined(lay) and "hindsight.record_everything" in ops(lay)
        # an empty, not switched on: how to record it, and the switch
        ctx.active_object = empty
        lay = FakeLayout()
        ui_panel.draw_main(lay, ctx)
        t = _joined(lay)
        assert "Select a mesh" not in t and ui_panel.NO_HISTORY_OTHER in t, t
        assert "hindsight.record_everything" in ops(lay), ops(lay)
        # an empty with a history: its slider and step line
        tracked.add(empty)
        ui_panel._rt = lambda: FakeRuntime(hist)
        lay = FakeLayout()
        ui_panel.draw_main(lay, ctx)
        assert "Step 2 of 3, this object" in lay.texts(), lay.texts()
        assert "hindsight.step_back" in ops(lay), ops(lay)
        # Record set to sculpting only: an empty isn't recorded, the old line stays
        prefs.FORCE["record_scope"] = "SCULPT"
        lay = FakeLayout()
        ui_panel.draw_main(lay, ctx)
        assert "Hindsight records mesh objects. Select a mesh." in _joined(lay)
        assert "hindsight.record_everything" not in ops(lay)
    finally:
        ui_panel._rt, ui_panel._tracked, prefs.FORCE["record_scope"] = orig_rt, orig_tracked, orig_scope
        bpy.data.objects.remove(empty)
        me = mesh.data
        bpy.data.objects.remove(mesh)
        bpy.data.meshes.remove(me)


@test
def test_strokes_in_another_objects_history_long_name():
    """#513: the line that names the object with the strokes on a shared mesh is wrapped, never cut off, in the
    sidebar tab, the popover and the menu, with and without steps of the object's own."""
    scene = bpy.context.scene
    ob = bpy.data.objects.new("Copy test", bpy.data.meshes.new("Copy test"))
    ctx = SimpleNamespace(scene=scene, active_object=ob, view_layer=bpy.context.view_layer,
                          preferences=bpy.context.preferences, window_manager=bpy.context.window_manager,
                          region=None, area=None)
    name = "Head_" + "x" * 58
    text = f"Strokes on this shared mesh are in the history of {name}."
    places = (ui_panel.VIEW3D_PT_hindsight, header.VIEW3D_PT_hindsight_popover, ui_menu.HINDSIGHT_MT_history)
    orig = ui_panel._rt
    try:
        for hist in (None, SimpleNamespace(entries=[1] * 3, cursor=2)):
            rt = FakeRuntime(hist)
            ui_panel._rt = lambda: rt
            for place in places:
                rt.elsewhere = name
                lines = draw_panel(place, ctx).texts()
                assert text.replace(" ", "") in "".join(lines).replace(" ", ""), (place, lines)
                assert max(map(len, lines)) <= 60, (place, lines)
                rt.elsewhere = None
                assert "shared mesh" not in _joined(draw_panel(place, ctx)), place
    finally:
        ui_panel._rt = orig
        me = ob.data
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)


def main():
    ensure_scene_props()
    from hindsight.bl import ops_core, selfcheck, ui_menu
    extra = (ops_core, ui_menu, selfcheck)
    for m in extra:
        m.register()
    filtering.register()
    ui_panel.register()
    try:
        for fn in _tests:
            R.run(fn)
    finally:
        ui_panel.unregister()
        filtering.unregister()
        for m in reversed(extra):
            m.unregister()


main()
R.finish()
