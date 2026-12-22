"""Scene-level Hindsight settings (saved in the .blend)."""
import contextlib
import sys
import types

import bpy

from . import reg


def _group(scene):
    """The scene's settings as Blender stores them, or None. Reading scene.hindsight would add them."""
    get = getattr(scene, "bl_system_properties_get", None)       # Blender 5; Blender 4: custom properties
    sp = get() if get is not None else scene
    return sp.get("hindsight") if sp is not None else None


def stored(scene) -> bool:
    """True when the scene stores Hindsight's settings, also when every one is at its default."""
    return _group(scene) is not None


# Reading scene.hindsight makes Blender store the group, and taking it out again frees memory a button or a
# script may still point at: its writes are lost on every version (#324, #325). So only a change makes it.
_DEFAULTS = types.MappingProxyType({})      # every setting's default value, while registered
_IN_HAND = [False]                          # a setting was just changed on the sidebar's stand-in
_REFS = [0, 0]                              # _refs() while nobody holds any settings


class _Defaults:
    """The settings of a scene that stores none, to read only."""
    __slots__ = ()

    def __getattr__(self, name):
        try:
            return _DEFAULTS[name]
        except KeyError:
            raise AttributeError(name) from None


def settings(scene):
    """A scene's settings to read, never to write: write to scene.hindsight."""
    if scene is None or not _DEFAULTS:
        return getattr(scene, "hindsight", None)
    return scene.hindsight if stored(scene) else _Defaults()


def ui_settings(context):
    """The settings a panel draws. A scene that stores none gets a stand-in on the window manager, which
    Blender never writes to a file; a setting changed there goes to the scene (_on)."""
    scene = getattr(context, "scene", None)
    if scene is None or not _DEFAULTS:
        return getattr(scene, "hindsight", None)
    # an empty group may be on its way out (drop_empty): no button may point at it
    return (bpy.context.window_manager.hindsight_unset if _IN_HAND[0] or _empty(_group(scene))
            else scene.hindsight)


def reset(scene):
    """Every setting back to its default, in place: whoever holds the settings or a filter row can still
    use them. The filter rows stay, without their collection, until drop_empty."""
    for k in _DEFAULTS:
        if k != "filter_collections":
            scene.hindsight.property_unset(k)
    for row in scene.hindsight.filter_collections:
        row.property_unset("collection")


def _empty(group) -> bool:
    """True for no group and for what reset() leaves: nothing, or only filter rows without a collection."""
    return group is None or (set(group.keys()) <= {"filter_collections"}
                             and not any(row.keys() for row in group.get("filter_collections", ())))


def _refs() -> list:
    """Two counts that go up while Python holds settings, or a filter row: each such object holds its class."""
    return [sys.getrefcount(HINDSIGHT_PG_scene), sys.getrefcount(HINDSIGHT_PG_coll_item)]


def drop_empty():
    """Take the empty groups out of the scenes, but not while a script holds a part of one. As a timer it
    runs after the panels were drawn again, and until it could."""
    # shortcut: a script that holds only the list (scene.hindsight.filter_collections) isn't seen, as Blender
    # counts no reference for it; leave the empty group in the file if that ever matters
    held, row_held = (now > start for now, start in zip(_refs(), _REFS))
    for scene in bpy.data.scenes:
        if not row_held and scene.library is None and stored(scene) and _empty(_group(scene)):
            scene.hindsight.property_unset("filter_collections")
            if not held:
                scene.property_unset("hindsight")
    return 1.0 if held or row_held else None


def drop_stand_in():
    """The panels draw the scene's group again. Also before a load and after an undo: the change is gone."""
    _IN_HAND[0] = False
    if bpy.app.timers.is_registered(_let_go):
        bpy.app.timers.unregister(_let_go)
    for k in _DEFAULTS:
        bpy.context.window_manager.hindsight_unset.property_unset(k)


def _let_go():
    """The change on the stand-in is over: it becomes one undo step, and the panels draw the scene's group."""
    drop_stand_in()
    wm = bpy.context.window_manager
    if wm.windows and not bpy.app.background:
        with bpy.context.temp_override(window=wm.windows[0]):
            # Blender adds no undo step for the window manager's properties, and in Sculpt Mode none for any
            if bpy.context.mode != "SCULPT" and bpy.ops.ed.undo_push.poll():
                bpy.ops.ed.undo_push(message="Hindsight Settings")
    _upd_redraw(None, None)


def _on(then=None):
    """The update of a setting: then(), or for the stand-in, the change made on the scene."""
    def update(self, context):
        if isinstance(self.id_data, bpy.types.Scene):
            if then is not None:
                then(self, context)
            return
        _IN_HAND[0] = True
        sh = context.scene.hindsight
        wait = 0.0                      # a checkbox or a menu is one click, a number may be dragged
        for k in _DEFAULTS:
            if self.is_property_set(k) and getattr(self, k) != getattr(sh, k):
                setattr(sh, k, getattr(self, k))
                if self.bl_rna.properties[k].type in {"INT", "FLOAT"}:
                    wait = 1.0
        # shortcut: a slider held still for a second in its first drag lets go, use the button's end if it matters
        if bpy.app.timers.is_registered(_let_go):
            bpy.app.timers.unregister(_let_go)
        bpy.app.timers.register(_let_go, first_interval=wait)
    return update


def _upd_global(self, context):
    from . import runtime
    runtime.reg().use_global = self.use_global
    runtime.tag_redraw_all()


def _upd_preserve(self, context):
    from . import runtime
    runtime.reg().preserve_modes = self.preserve_modes


def _upd_movie_step(self, context):
    with contextlib.suppress(ImportError):
        from . import movie
        movie.on_step_changed(context)


def _upd_redraw(self, context):
    from . import runtime
    runtime.tag_redraw_all()


def _upd_movie_rig(self, context):
    """Movie Mode or one of its camera and lighting settings changed."""
    if self.movie_mode:
        with contextlib.suppress(ImportError):
            from . import movie
            movie.start()
    with contextlib.suppress(ImportError):
        from . import camrig
        camrig.on_settings_changed(context)
    _upd_redraw(self, context)


class HINDSIGHT_PG_coll_item(bpy.types.PropertyGroup):
    collection: bpy.props.PointerProperty(type=bpy.types.Collection, name="Collection")


class HINDSIGHT_PG_scene(bpy.types.PropertyGroup):
    use_global: bpy.props.BoolProperty(
        name="Global history", default=False, update=_on(_upd_global),
        description="Put every object's steps on one timeline instead of one history per object")
    preserve_modes: bpy.props.BoolProperty(
        name="Follow object and mode", default=True, update=_on(_upd_preserve),
        description="When global history moves to another object's step, select that object and enter its mode")
    movie_mode: bpy.props.BoolProperty(
        name="Movie Mode", default=False, update=_on(_upd_movie_rig),
        description="Switch off to stop playing the time lapse on the timeline, which also removes its camera "
                    "and lighting")
    movie_step: bpy.props.IntProperty(
        name="Step", default=0, min=0, update=_on(_upd_movie_step), options={'ANIMATABLE'},
        description="The global history step Movie Mode shows, keyed by Create time lapse")
    frames_per_step: bpy.props.IntProperty(
        name="Frames per step", default=2, min=1, max=1000, update=_on(),
        description="How many frames each step lasts in the time lapse")
    movie_steps_per_frame: bpy.props.IntProperty(
        name="Steps per frame", default=1, min=1, max=10000, update=_on(),
        description="How many steps each frame of the time lapse moves on, so above 1 the movie is "
                    "shorter and renders sooner")
    movie_camera: bpy.props.BoolProperty(
        name="Camera", default=True, update=_on(_upd_movie_rig),
        description="Create time lapse adds a camera that has the whole history in frame, leaving your own "
                    "camera where it is")
    movie_lighting: bpy.props.BoolProperty(
        name="Lighting", default=True, update=_on(_upd_movie_rig),
        description="Create time lapse adds lighting when the scene has no light of its own")
    movie_view_angle: bpy.props.FloatProperty(
        name="Angle", subtype='ANGLE', default=0.5235987755982988, min=-3.141592653589793,
        max=3.141592653589793, update=_on(_upd_movie_rig), options={'HIDDEN'},
        description="Where the camera stands, turned around the model from its front. Use this view sets it")
    movie_view_height: bpy.props.FloatProperty(
        name="Height", subtype='ANGLE', default=0.2617993877991494, min=-1.5533430342749532,
        max=1.5533430342749532, update=_on(_upd_movie_rig), options={'HIDDEN'},
        description="How far above or below the model the camera stands. Use this view sets it")
    movie_user_camera: bpy.props.PointerProperty(
        type=bpy.types.Object, name="Camera before Movie Mode", options={'HIDDEN'},
        description="The scene camera Hindsight's camera stood in for. It is put back when Movie Mode is switched off")
    movie_prev_camera: bpy.props.StringProperty(
        name="Camera before Movie Mode (name)", default="", options={'HIDDEN'},
        description="Name of the camera to put back, in files saved by earlier builds. "
                    "Read only when the camera above is empty")
    filter_mode: bpy.props.EnumProperty(
        name="Collection Filtering",
        items=[("NONE", "Off", "Record every object"),
               ("BLACKLIST", "Blacklist", "Exclude objects in the listed collections"),
               ("WHITELIST", "Whitelist", "Record only objects in the listed collections")],
        default="NONE", update=_on(_upd_redraw))
    filter_collections: bpy.props.CollectionProperty(type=HINDSIGHT_PG_coll_item)
    filter_index: bpy.props.IntProperty(default=0, update=_on())


classes = (HINDSIGHT_PG_coll_item, HINDSIGHT_PG_scene)


def register():
    reg.register_classes(classes)
    bpy.types.Scene.hindsight = bpy.props.PointerProperty(type=HINDSIGHT_PG_scene)
    bpy.types.WindowManager.hindsight_unset = bpy.props.PointerProperty(type=HINDSIGHT_PG_scene)
    global _DEFAULTS
    _DEFAULTS = types.MappingProxyType(
        {p.identifier: () if p.type == "COLLECTION" else getattr(p, "default", None)
         for p in HINDSIGHT_PG_scene.bl_rna.properties if p.identifier not in ("rna_type", "name")})
    _REFS[:] = _refs()


def unregister():
    global _DEFAULTS
    _DEFAULTS = types.MappingProxyType({})
    _IN_HAND[0] = False
    for timer in (_let_go, drop_empty):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    for owner, name in ((bpy.types.Scene, "hindsight"), (bpy.types.WindowManager, "hindsight_unset")):
        with contextlib.suppress(AttributeError):
            delattr(owner, name)
    reg.unregister_classes(classes)
