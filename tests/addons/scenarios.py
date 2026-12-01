"""#15: an add-on's common operators, driven headless, by module name. tests/addon_harness.py runs them
(each one step) before its sweep of the add-on's settings. An entry is a function of a scratch folder
giving (label, function) pairs; a function returning "skip" made no change. Add an entry here to drive a
downloaded add-on's tools too; add-ons without one get the sweep alone.

Tools that need a window (Node Wrangler's node editor tools, the VR session) are for the by-hand tier."""
import os

import bpy

C = bpy.context
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
       '<path d="M10 10 L90 10 L50 90 Z" fill="#cc3333"/><circle cx="50" cy="50" r="20" fill="#3366cc"/></svg>')


def select(name):
    if C.object is not None and C.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for o in C.view_layer.objects:
        o.select_set(o.name == name)
    C.view_layer.objects.active = bpy.data.objects[name]


def _export_import(ext, export, imp):
    def ops(tmp):
        path = os.path.join(tmp, "scene." + ext)
        return [(f"export {ext}", lambda: export()(filepath=path)), (f"import {ext}", lambda: imp()(filepath=path))]
    return ops


def _bvh(tmp):
    path = os.path.join(tmp, "anim.bvh")

    def add():
        select("A")
        bpy.ops.object.armature_add(location=(0, 0, 3))
    return [("add an armature", add),
            ("export bvh", lambda: bpy.ops.export_anim.bvh(filepath=path)),
            ("import bvh", lambda: bpy.ops.import_anim.bvh(filepath=path))]


def _svg(tmp):
    path = os.path.join(tmp, "shape.svg")
    with open(path, "w") as f:
        f.write(SVG)
    return [("import svg", lambda: bpy.ops.import_curve.svg(filepath=path))]


def _uv_layout(tmp):
    def export():
        select("A")
        bpy.ops.uv.export_layout(filepath=os.path.join(tmp, "uv.svg"), mode="SVG", size=(256, 256))
    return [("export uv layout", export)]


def _rigify(tmp):
    def basename():
        bpy.data.objects["metarig"].data.rigify_rig_basename = "HS"

    def generate():
        select("metarig")
        bpy.ops.pose.rigify_generate()
    return [("add human metarig", lambda: bpy.ops.object.armature_human_metarig_add()),
            ("rig name", basename), ("generate rig", generate)]


def _pose_library(tmp):
    def add():
        select("A")
        bpy.ops.object.armature_add(location=(0, -3, 0))

    def pose():
        bpy.ops.object.mode_set(mode="POSE")
        bpy.ops.pose.select_all(action="SELECT")
        C.object.pose.bones[0].location = (0, 0.5, 0)

    def apply():
        ob = C.object
        ob.pose.bones[0].location = (0, 0, 0)
        ob.pose.apply_pose_from_action(bpy.data.actions["HS Pose"])
    return [("add an armature", add), ("pose it", pose),
            ("create pose asset", lambda: bpy.ops.poselib.create_pose_asset(pose_name="HS Pose")),
            ("apply the pose", apply)]


def _copy_global_transform(tmp):
    def copy():
        select("A")
        bpy.ops.object.copy_global_transform()

    def paste():
        select("B")
        bpy.ops.object.paste_transform(method="CURRENT")
    return [("copy global transform", copy), ("paste transform", paste)]


def _cycles(tmp):
    def engine():
        C.scene.render.engine = "CYCLES"
    return [("render engine Cycles", engine)]


def _vr(tmp):
    return [("add a VR landmark", lambda: bpy.ops.view3d.vr_landmark_add())]


SCENARIOS = {
    "io_scene_fbx": _export_import("fbx", lambda: bpy.ops.export_scene.fbx, lambda: bpy.ops.import_scene.fbx),
    "io_scene_gltf2": _export_import("glb", lambda: bpy.ops.export_scene.gltf, lambda: bpy.ops.import_scene.gltf),
    "io_anim_bvh": _bvh,
    "io_curve_svg": _svg,
    "io_mesh_uv_layout": _uv_layout,
    "rigify": _rigify,
    "pose_library": _pose_library,
    "copy_global_transform": _copy_global_transform,
    "cycles": _cycles,
    "viewport_vr_preview": _vr,
}
