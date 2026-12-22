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


def _modifier_tools(tmp):
    def mods():
        select("A")
        bpy.ops.object.modifier_add(type="SUBSURF")
        bpy.ops.object.modifier_add(type="BEVEL")
    return [("add two modifiers to A", mods),
            ("hide modifiers in the viewport", lambda: bpy.ops.object.toggle_apply_modifiers_view()),
            ("show them again", lambda: bpy.ops.object.toggle_apply_modifiers_view()),
            ("apply all modifiers", lambda: bpy.ops.object.apply_all_modifiers())]


def _edit_mesh_tools(tmp):
    def tool(name, fn):
        def run():
            def go():
                bpy.ops.mesh.select_mode(type="FACE" if name == "A" else "VERT")
                bpy.ops.mesh.select_all(action="SELECT")
                fn()
            _edit(name, go)
        return run
    return [("add a noisy ring", _noisy_ring),
            ("random vertices", tool("HS Ring", lambda: bpy.ops.mesh.random_vertices())),
            ("split solidify", tool("A", lambda: bpy.ops.mesh.split_solidify())),
            ("face inset fillet", tool("A", lambda: bpy.ops.mesh.face_inset_fillet())),
            ("edge roundifier", tool("HS Ring", lambda: bpy.ops.mesh.edge_roundifier())),
            ("offset edges", tool("HS Ring", lambda: bpy.ops.mesh.offset_edges()))]


def _edgeflow(tmp):
    def grid():
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=8, size=4, location=(0, 8, 0))
        C.object.name = "HS Grid"
        for v in C.object.data.vertices:         # a bent row to even out
            if abs(v.co.y) < 0.01:
                v.co.z = 0.3 * ((int(round(v.co.x * 2)) * 7) % 5 - 2)

    def tool(fn):
        def run():
            def go():
                bpy.ops.mesh.select_mode(type="VERT")
                _select_verts("HS Grid", lambda bm: [v.index for v in bm.verts if abs(v.co.y) < 0.01])
                bpy.ops.mesh.select_mode(type="EDGE")
                for idname in ("set_edge_flow", "set_edge_curve", "set_edge_linear"):
                    getattr(bpy.types, "MESH_OT_" + idname).is_invoked = False   # EdgeFlow reads it before any invoke
                with _view3d():             # EdgeFlow's poll reads context.space_data
                    fn()
            _edit("HS Grid", go)
        return run
    return [("add a grid with a bent row", grid),
            ("set edge flow", tool(lambda: bpy.ops.mesh.set_edge_flow())),
            ("set edge curve", tool(lambda: bpy.ops.mesh.set_edge_curve())),
            ("set edge linear", tool(lambda: bpy.ops.mesh.set_edge_linear()))]


def _align_tools(tmp):
    def align(**kw):
        def run():
            select("A")
            for o in C.view_layer.objects:
                o.select_set(o.type == "MESH")
            return bpy.ops.object.align_tools(**kw)
        return run
    return [("add a cube to align", lambda: bpy.ops.mesh.primitive_cube_add(location=(5, 3, 2))),
            ("align X to the centre", align(loc_x=True, ref1="1", ref2="1")),
            ("align Y and Z to the minimum", align(loc_y=True, loc_z=True, ref1="0", ref2="0"))]


def _tri_lighting(tmp):
    def lights():
        select("A")
        C.scene.camera = bpy.data.objects["HS Cam"]      # it places the lights from the scene camera
        with _view3d():                                  # and reads context.space_data
            return bpy.ops.object.trilighting()
    return [("tri-lighting around A", lights)]


def _add_camera_rigs(tmp):
    return [("build a dolly camera rig", lambda: bpy.ops.object.build_camera_rig(mode="DOLLY"))]


def _camera_shakify(tmp):
    def add():
        select("HS Cam")
        return bpy.ops.object.camera_shake_add()
    return [("add a camera shake", add)]


DXF = "0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0.0\n20\n0.0\n30\n0.0\n11\n4.0\n21\n1.0\n31\n0.0\n0\nCIRCLE\n8\n0\n10\n2.0\n20\n2.0\n30\n0.0\n40\n1.5\n0\nENDSEC\n0\nEOF\n"


def link_orphan_collections(scene):
    """Harness noise, not document state: the DXF importer's per-layer groups are collections linked to no scene, which
    Blender itself drops on save (a plain save and reopen of the same import loses them, with or without Hindsight), so
    live and reopened could never match. Link each such collection under the scene's own, so it is saved. Returns how many."""
    n = 0
    for c in bpy.data.collections:
        if c.users == 0 and c not in list(scene.collection.children_recursive):
            scene.collection.children.link(c)
            n += 1
    return n


def _dxf(tmp):
    path = os.path.join(tmp, "shape.dxf")
    with open(path, "w") as f:
        f.write(DXF)

    def load():
        bpy.ops.import_scene.dxf(directory=tmp, files=[{"name": "shape.dxf"}])
        link_orphan_collections(C.scene)
    return [("import dxf", load)]


def _measureit(tmp):
    def segment():
        def go():
            bpy.ops.mesh.select_mode(type="VERT")
            _select_verts("A", lambda bm: [0, 1])
            with _view3d():
                bpy.ops.measureit.addsegment()
        _edit("A", go)
    return [("MeasureIt: a segment between two vertices", segment)]


def skip_no_ui_scale():
    """Harness noise, not document state: a bpy module that never opened a window reports preferences.system.ui_scale
    as 0.0 (read-only there) and Node Arrange divides node.dimensions by it, so it can't run. Skipped only then."""
    return "skip"


def _node_arrange(tmp):
    def tree():
        m = bpy.data.materials.new("HS Mat")
        m.use_nodes = True
        nt = m.node_tree
        for i in range(3):
            nt.nodes.new("ShaderNodeMath").location = (i * 37, (i % 2) * 91)
        bpy.data.objects["A"].data.materials.append(m)

    def arrange():
        if C.preferences.system.ui_scale == 0.0:
            return skip_no_ui_scale()
        nt = bpy.data.materials["HS Mat"].node_tree
        for n in nt.nodes:
            n.select = True
        w = C.window_manager.windows[0]
        ar = w.screen.areas[0]
        ar.type = "NODE_EDITOR"
        ar.spaces[0].node_tree = nt
        with C.temp_override(window=w, area=ar, region=next(r for r in ar.regions if r.type == "WINDOW")):
            bpy.ops.node.na_arrange_selected()
    return [("a material with three nodes", tree), ("arrange the nodes", arrange)]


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
    "bl_ext.user_default.modifier_tools": _modifier_tools,
    "bl_ext.user_default.edit_mesh_tools": _edit_mesh_tools,
    "bl_ext.user_default.import_autocad_dxf_format_dxf": _dxf,
    "bl_ext.user_default.measureit": _measureit,
    "bl_ext.user_default.node_arrange": _node_arrange,
    "io_scene_3ds": _export_import("3ds", lambda: bpy.ops.export_scene.max3ds, lambda: bpy.ops.import_scene.max3ds),
    "bl_ext.user_default.tri_lighting": _tri_lighting,
    "bl_ext.user_default.EdgeFlow": _edgeflow,
    "bl_ext.user_default.align_tools": _align_tools,
    "bl_ext.user_default.add_camera_rigs": _add_camera_rigs,
    "bl_ext.user_default.camera_shakify": _camera_shakify,
}
