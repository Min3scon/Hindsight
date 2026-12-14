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


def _edit(name, fn):
    """Run fn on a mesh in Edit Mode and come back to Object Mode (the step is the leaving)."""
    select(name)
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        fn()
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def _select_verts(name, picks):
    import bmesh
    ob = bpy.data.objects[name]
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    for v in bm.verts:
        v.select_set(False)
    for i in picks(bm):
        bm.verts[i].select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(ob.data)


def _noisy_ring():
    """A ring of 12 vertices pushed off its plane, for the LoopTools tools and F2."""
    bpy.ops.mesh.primitive_circle_add(vertices=12, radius=1.0, location=(4, 0, 0))
    ob = C.object
    ob.name = "HS Ring"
    for i, v in enumerate(ob.data.vertices):
        v.co.z = 0.2 * ((i * 7) % 5 - 2)
        v.co.x *= 1.0 + 0.15 * (i % 3)


def _boltfactory(tmp):
    return [("add a bolt", lambda: bpy.ops.mesh.bolt_add())]


def _cell_fracture(tmp):
    def fracture():
        select("A")
        bpy.ops.object.add_fracture_cell_objects(source={"VERT_OWN"}, source_limit=8, source_noise=0.0,
                                                 use_smooth_faces=False, use_debug_redraw=False)
    return [("fracture a mesh into cells", fracture)]


def _copy_attributes_menu(tmp):
    def modifier():
        select("A")
        bpy.ops.object.modifier_add(type="SUBSURF")

    def copy():
        for o in C.view_layer.objects:
            o.select_set(o.name in ("A", "B"))
        C.view_layer.objects.active = bpy.data.objects["A"]
        bpy.ops.object.copy_selected_modifiers(selection=[True] + [False] * 31)
    return [("add a modifier to A", modifier), ("copy selected modifiers to B", copy)]


def _view3d():
    """A context with the 3D View of the background window, for operators that read context.space_data."""
    w = bpy.context.window_manager.windows[0]
    ar = next(a for a in w.screen.areas if a.type == "VIEW_3D")
    return bpy.context.temp_override(window=w, area=ar, region=next(r for r in ar.regions if r.type == "WINDOW"))


def _extra_curve_objectes(tmp):
    return [("add a spiral curve", lambda: bpy.ops.curve.spirals()),
            ("add a braid", lambda: bpy.ops.curve.add_braid()),
            ("add curveaceous galore", lambda: bpy.ops.curve.curveaceous_galore())]


def _extra_mesh_objects(tmp):
    return [("add a diamond", lambda: bpy.ops.mesh.primitive_diamond_add()),
            ("add a star", lambda: bpy.ops.mesh.primitive_star_add()),
            ("add a gear", lambda: bpy.ops.mesh.primitive_gear())]


def _f2(tmp):
    """F2's operator only runs from a key press (its invoke reads the event; headless it passes through), so the
    scenario calls the function its invoke calls for one selected edge, with the event's mouse position given."""
    def make_face():
        import importlib
        import types
        import bmesh
        f2 = importlib.import_module(EXT + "f2")

        def go():
            bpy.ops.mesh.select_mode(type="VERT")
            _select_verts("HS Ring", lambda bm: [0, 1])
            ob = bpy.data.objects["HS Ring"]
            bm = bmesh.from_edit_mesh(ob.data)
            edge = next(e for e in bm.edges if e.select)
            with _view3d():
                f2.quad_from_edge(bm, edge, bpy.context, types.SimpleNamespace(mouse_region_x=300, mouse_region_y=200))
            bmesh.update_edit_mesh(ob.data)
        _edit("HS Ring", go)
    return [("add a ring", _noisy_ring), ("F2: a face from one edge", make_face)]


def _looptools(tmp):
    def tool(fn):
        def run():
            def go():
                bpy.ops.mesh.select_mode(type="VERT")
                bpy.ops.mesh.select_all(action="SELECT")
                fn()
            _edit("HS Ring", go)
        return run
    return [("add a noisy ring", _noisy_ring),
            ("LoopTools flatten", tool(lambda: bpy.ops.mesh.looptools_flatten(plane="best_fit"))),
            ("LoopTools circle", tool(lambda: bpy.ops.mesh.looptools_circle())),
            ("LoopTools space", tool(lambda: bpy.ops.mesh.looptools_space()))]


def _bool_tool(tmp):
    def difference():
        for o in C.view_layer.objects:
            o.select_set(o.name in ("A", "B"))
        C.view_layer.objects.active = bpy.data.objects["A"]
        bpy.ops.object.boolean_auto_difference()
    return [("boolean difference of B from A", difference)]


def _mmd_tools(tmp):
    return [("create an MMD model", lambda: bpy.ops.mmd_tools.create_mmd_model_root_object(name_j="HS", name_e="HS", scale=1.0))]


def _vrm(tmp):
    return [("add a VRM humanoid armature", lambda: bpy.ops.icyp.make_basic_armature())]


def _sapling_tree_gen(tmp):
    return [("add a tree", lambda: bpy.ops.curve.tree_add())]


def _mio3_uv(tmp):
    return [("checker map", lambda: bpy.ops.mio3uv.checker_map())]


def _mpfb(tmp):
    return [("create a human", lambda: bpy.ops.mpfb.create_human())]


EXT = "bl_ext.user_default."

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
    "bl_ext.user_default.bool_tool": _bool_tool,
    "bl_ext.user_default.boltfactory": _boltfactory,
    "bl_ext.user_default.mio3_uv": _mio3_uv,
    "bl_ext.user_default.mmd_tools": _mmd_tools,
    "bl_ext.user_default.mpfb": _mpfb,
    "bl_ext.user_default.sapling_tree_gen": _sapling_tree_gen,
    "bl_ext.user_default.vrm": _vrm,
    "bl_ext.user_default.cell_fracture": _cell_fracture,
    "bl_ext.user_default.copy_attributes_menu": _copy_attributes_menu,
    "bl_ext.user_default.extra_curve_objectes": _extra_curve_objectes,
    "bl_ext.user_default.extra_mesh_objects": _extra_mesh_objects,
    "bl_ext.user_default.f2": _f2,
    "bl_ext.user_default.looptools": _looptools,
}
