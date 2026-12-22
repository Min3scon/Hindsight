"""Scene-level Hindsight settings (saved in the .blend)."""
import contextlib
import bpy

from . import reg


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


def _upd_movie_rig(self, context, place=False):
    """Movie Mode or one of its camera and lighting settings changed."""
    with contextlib.suppress(ImportError):
        from . import movie
        if self.movie_mode:
            movie.start()
        else:
            movie.give_range_back(self.id_data)
    with contextlib.suppress(ImportError):
        from . import camrig
        camrig.on_settings_changed(context, place)
    _upd_redraw(self, context)


def _upd_movie_view(self, context):
    """Another angle or height: the camera and lights go there, also when the user had moved them."""
    _upd_movie_rig(self, context, place=True)


class HINDSIGHT_PG_coll_item(bpy.types.PropertyGroup):
    collection: bpy.props.PointerProperty(type=bpy.types.Collection, name="Collection")


class HINDSIGHT_PG_scene(bpy.types.PropertyGroup):
    use_global: bpy.props.BoolProperty(
        name="Global history", default=False, update=_upd_global,
        description="Put every object's steps on one timeline instead of one history per object")
    preserve_modes: bpy.props.BoolProperty(
        name="Follow object and mode", default=True, update=_upd_preserve,
        description="When global history moves to another object's step, select that object and enter its mode")
    movie_mode: bpy.props.BoolProperty(
        name="Movie Mode", default=False, update=_upd_movie_rig,
        description="Switch off to stop playing the time lapse on the timeline. The camera and lights Hindsight "
                    "added are hidden, not deleted, and your own camera is the scene's camera again. "
                    "Your own camera and lights are never changed")
    movie_step: bpy.props.IntProperty(
        name="Step", default=0, min=0, update=_upd_movie_step, options={'ANIMATABLE'},
        description="The global history step Movie Mode shows, keyed by Create time lapse")
    frames_per_step: bpy.props.IntProperty(
        name="Frames per step", default=2, min=1, max=1000,
        description="How many frames each step lasts in the time lapse")
    movie_steps_per_frame: bpy.props.IntProperty(
        name="Steps per frame", default=1, min=1, max=10000,
        description="How many steps each frame of the time lapse moves on, so above 1 the movie is "
                    "shorter and renders sooner")
    movie_camera: bpy.props.BoolProperty(
        name="Camera", default=True, update=_upd_movie_rig,
        description="Film the time lapse with a camera of Hindsight's own that has the whole model in view at "
                    "every step. Your own camera stays as it is and is used again when this or Movie Mode "
                    "is switched off")
    movie_lighting: bpy.props.BoolProperty(
        name="Lights", default=True, update=_upd_movie_rig,
        description="Light the time lapse with three lights of Hindsight's own, placed around the model. Your own "
                    "lights stay as they are and stay on. Switch this off to use only yours")
    movie_view_angle: bpy.props.FloatProperty(
        name="Angle", subtype='ANGLE', default=0.5235987755982988, min=-3.141592653589793,
        max=3.141592653589793, update=_upd_movie_view, options={'HIDDEN'},
        description="Where the camera stands, turned around the model from its front. Use this view sets it")
    movie_view_height: bpy.props.FloatProperty(
        name="Height", subtype='ANGLE', default=0.2617993877991494, min=-1.5533430342749532,
        max=1.5533430342749532, update=_upd_movie_view, options={'HIDDEN'},
        description="How far above or below the model the camera stands. Use this view sets it")
    movie_user_camera: bpy.props.PointerProperty(
        type=bpy.types.Object, name="Camera before Movie Mode", options={'HIDDEN'},
        description="The scene camera Hindsight's camera stood in for. It is put back when Movie Mode is switched off")
    movie_user_frame_end: bpy.props.IntProperty(
        name="End frame before Movie Mode", default=-1, options={'HIDDEN'},
        description="The scene's end frame before Create time lapse moved it. It is put back when Movie Mode is "
                    "switched off")
    movie_prev_camera: bpy.props.StringProperty(
        name="Camera before Movie Mode (name)", default="", options={'HIDDEN'},
        description="Name of the camera to put back, in files saved by earlier builds. "
                    "Read only when the camera above is empty")
    filter_mode: bpy.props.EnumProperty(
        name="Collection Filtering",
        items=[("NONE", "Off", "Record every object"),
               ("BLACKLIST", "Blacklist", "Exclude objects in the listed collections"),
               ("WHITELIST", "Whitelist", "Record only objects in the listed collections")],
        default="NONE", update=_upd_redraw)
    filter_collections: bpy.props.CollectionProperty(type=HINDSIGHT_PG_coll_item)
    filter_index: bpy.props.IntProperty(default=0)


classes = (HINDSIGHT_PG_coll_item, HINDSIGHT_PG_scene)


def register():
    reg.register_classes(classes)
    bpy.types.Scene.hindsight = bpy.props.PointerProperty(type=HINDSIGHT_PG_scene)


def unregister():
    with contextlib.suppress(AttributeError):
        del bpy.types.Scene.hindsight
    reg.unregister_classes(classes)
