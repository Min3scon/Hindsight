"""A small helper for the hand test: one operator that runs all session and lets every event through.
F3, "Session Helper: watch" starts it, F3, "Session Helper: stop" ends it. SH_AUTO=1: it starts with Blender and after every opened file."""
import os

import bpy
from bpy.app.handlers import persistent

bl_info = {"name": "Session Helper", "author": "Hindsight tests", "version": (1, 0, 0), "blender": (4, 2, 0), "category": "System"}
STOP = [False]


class HELPER_OT_watch(bpy.types.Operator):
    bl_idname, bl_label = "helper.watch", "Session Helper: watch"

    def invoke(self, context, event):
        STOP[0] = False
        context.window_manager.modal_handler_add(self)
        print("session helper runs")
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        return {"CANCELLED", "PASS_THROUGH"} if STOP[0] else {"PASS_THROUGH"}


class HELPER_OT_stop(bpy.types.Operator):
    bl_idname, bl_label = "helper.stop", "Session Helper: stop"

    def execute(self, context):
        STOP[0] = True
        return {"FINISHED"}


def menu(self, context):
    self.layout.operator_context = "INVOKE_DEFAULT"
    self.layout.operator("helper.watch")
    self.layout.operator("helper.stop")


@persistent
def start(*_a):
    w = bpy.context.window_manager.windows[0]
    if not any(o.bl_idname == "HELPER_OT_watch" for o in w.modal_operators):
        with bpy.context.temp_override(window=w):
            bpy.ops.helper.watch("INVOKE_DEFAULT")


def register():
    bpy.utils.register_class(HELPER_OT_watch)
    bpy.utils.register_class(HELPER_OT_stop)
    bpy.types.TOPBAR_MT_window.append(menu)         # F3 finds what a menu holds
    if os.environ.get("SH_AUTO"):
        bpy.app.timers.register(start, first_interval=0.1)      # register itself has no window yet
        bpy.app.handlers.load_post.append(start)


def unregister():
    STOP[0] = True
    if start in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(start)
    bpy.types.TOPBAR_MT_window.remove(menu)
    bpy.utils.unregister_class(HELPER_OT_stop)
    bpy.utils.unregister_class(HELPER_OT_watch)
