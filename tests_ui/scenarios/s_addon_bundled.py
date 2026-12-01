"""#15 by-hand tier: the add-ons that ship inside Blender, in a real window. Run on the installs on this PC
(5.0.1, 5.1.2, 5.2.3); 4.2 and 5.3 run them as bpy modules (tests/addon_harness.py, tests/test_bl_addon_needed.py).

With "Everything in this file" on, each tool is one step on the global timeline, and dragging the global slider
to each step gives back that step's state:
- Rigify: Add > Armature > Human (Meta-Rig), the rig's name, a bone's Rig Type (Blender 5 keeps it apart);
- Pose Library: Create Pose Asset, the pose asset with its mark (D224; headless it fails on 5.0.1 and 5.1.2: no asset
  library there);
- Node Wrangler: Add Reroutes in the Shader Editor, and a setting it keeps on the scene;
- FBX, glTF: the sphere exported and imported again; BVH: the metarig's animation exported and imported.
Then Rigify and Node Wrangler are switched off: the Warnings panel names both, and the note goes once they are on.
The tools run from the window (a key, as a button or menu runs them); the imports and exports, which open a file
browser there, run as scripts in the window.
"""
import os
import tempfile

import addon_utils
import bpy

import common as C

ADDONS = ("rigify", "pose_library", "node_wrangler", "io_scene_fbx", "io_scene_gltf2", "io_anim_bvh")
BONE = "hand.L"


def _area(d, kind):
    """(x, y) in the window at the middle of the first area of this type's main region."""
    area = next(a for a in d.window.screen.areas if a.type == kind)
    reg = next(r for r in area.regions if r.type == "WINDOW")
    return reg.x + reg.width // 2, reg.y + reg.height // 2


def _state():
    """What each step changes, in one comparable value."""
    sc = bpy.context.scene
    mr = bpy.data.objects.get("metarig")
    pb = mr.pose.bones.get(BONE) if mr is not None else None
    rig = None if mr is None else (getattr(mr.data, "rigify_rig_basename", None), getattr(pb, "rigify_type", None),
                                   round(pb.location.y, 4))
    tree = bpy.data.objects["Blob"].active_material.node_tree
    pose = bpy.data.actions.get("HS Pose")
    return (tuple(sorted(o.name for o in sc.objects)), rig, sum(n.type == "REROUTE" for n in tree.nodes),
            pose is not None and pose.asset_data is not None, getattr(sc, "NWBusyDrawing", None))


def _len(d):
    return C.info(d)["len"]


def _newest_steps(k=2):
    """The file's newest k steps (of any history), as step_detail gives them: what a step the walk made holds."""
    try:
        reg = C.mod("runtime").reg()
        es = sorted(((e.seq, e) for h in reg.histories.values() for e in h.entries), key=lambda x: x[0])[-k:]
        return [(s, C.step_detail(e.step if e.step is not None else e.blob)) for s, e in es]
    except Exception as e:
        return repr(e)


def _settle(d, n, wait=12.0):
    """Generator: until the global timeline has grown past n and stayed the same for a second (or wait runs out)."""
    t, last, still = 0.0, None, 0.0
    while t < wait and still < 1.0:
        yield 0.25
        t += 0.25
        k = _len(d)
        still = still + 0.25 if (k == last and k > n) else 0.0
        last = k


def _select(d, name):
    with d.override():
        if bpy.context.object is not None and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in bpy.context.view_layer.objects:
            o.select_set(o.name == name)
        bpy.context.view_layer.objects.active = bpy.data.objects[name]


def _notes(d):
    with d.override():
        return [t for _s, t in C.mod("runtime").warnings_for(bpy.context, None) if "isn't on" in t or "aren't on" in t]


def run(d):
    yield 1.0
    C.dismiss_splash(d)
    yield 0.3
    for m in ADDONS:
        addon_utils.enable(m, default_set=True)
    tmp = tempfile.mkdtemp(prefix="hs_addon_bundled_")
    ob = C.fresh_sphere(d, segments=24, rings=12)
    mat = bpy.data.materials.new("BlobMat")
    mat.use_nodes = True
    ob.data.materials.append(mat)
    for n in mat.node_tree.nodes:
        n.select = n.type == "BSDF_PRINCIPLED"
    mat.node_tree.nodes.active = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    timeline = next(a for a in d.window.screen.areas if a.type == "DOPESHEET_EDITOR")
    timeline.ui_type = "ShaderNodeTree"         # the bottom area as a Shader Editor, for Node Wrangler
    kc = bpy.context.window_manager.keyconfigs.addon
    km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
    km.keymap_items.new("object.armature_human_metarig_add", "H", "PRESS", ctrl=True, alt=True)
    for key, path, value in (("N", "object.data.rigify_rig_basename", "Hero"),
                             ("T", f'object.pose.bones["{BONE}"].rigify_type', "basic.super_copy"),
                             ("W", "scene.NWBusyDrawing", "lazy")):
        kmi = km.keymap_items.new("wm.context_set_string", key, "PRESS", ctrl=True, alt=True)
        kmi.properties.data_path = path
        kmi.properties.value = value
    kmi = km.keymap_items.new("poselib.create_pose_asset", "P", "PRESS", ctrl=True, alt=True)
    kmi.properties.pose_name = "HS Pose"
    if "asset_library_reference" in kmi.properties.bl_rna.properties:      # Blender 5: never the User Library
        kmi.properties.asset_library_reference = "LOCAL"                    # (a folder outside the sandbox)
    kmn = kc.keymaps.new(name="Node Editor", space_type="NODE_EDITOR")
    kmn.keymap_items.new("node.nw_add_reroutes", "R", "PRESS", ctrl=True, alt=True).properties.option = "LINKED"
    C.mod("prefs").get_prefs().record_scope = "EVERYTHING"
    with d.override():
        bpy.ops.hindsight.record_file(on=True)
    bpy.context.scene.hindsight.use_global = True
    yield 1.0
    v3d = _area(d, "VIEW_3D")
    d.ev("MOUSEMOVE", x=v3d[0], y=v3d[1])
    yield 0.3
    marks = [(_len(d), _state())]                 # (position, state) after each step

    def step(label, act, where=v3d, done=None, one=True):
        """Generator: one tool, which must be one step. done: a tool that asks first (a dialog under the mouse,
        its name field taking the first Return), confirmed with Return until done() says it ran."""
        n = _len(d)
        if callable(act):
            with d.override():
                act()
        else:
            d.ev("MOUSEMOVE", x=where[0], y=where[1])
            yield 0.2
            d.key(act, ctrl=True, alt=True, x=where[0], y=where[1])
            for _k in range(8 if done else 0):
                yield 1.0
                if done():
                    break
                d.key("RET", x=where[0], y=where[1])
        yield from _settle(d, n)
        k = _len(d)
        if one:
            d.check(f"{label}: one step", k == n + 1, (n, k, _state()))
            marks.append((k, _state()))

    # ---------------------------------------------------------------- Rigify
    yield from step("Rigify: add the human metarig", "H")
    d.check("the metarig is there", bpy.data.objects.get("metarig") is not None, _state())
    yield from step("Rigify: the rig's name", "N")
    yield from step("Rigify: a bone's rig type", "T")
    d.shot("rigify")

    # ---------------------------------------------------------------- Pose Library (pose mode on the metarig)
    C.set_mode(d, "POSE")
    with d.override():
        bpy.ops.pose.select_all(action="SELECT")
    yield 1.0
    n = _len(d)
    bpy.data.objects["metarig"].pose.bones[BONE].location.y = 0.25
    yield from _settle(d, n)
    marks.append((_len(d), _state()))
    yield from step("Pose Library: Create Pose Asset (D224)", "P", done=lambda: _state()[3])
    d.check("the pose asset is there", _state()[3], [(a.name, a.asset_data is not None) for a in bpy.data.actions])
    d.shot("pose_library")
    C.set_mode(d, "OBJECT")
    yield 1.0

    # ---------------------------------------------------------------- Node Wrangler
    _select(d, "Blob")
    yield 1.0
    yield from step("Node Wrangler: Add Reroutes", "R", where=_area(d, "NODE_EDITOR"))
    d.check("a reroute on the linked output", _state()[2] == 1, _state())
    yield from step("Node Wrangler: its setting on the scene", "W")
    d.shot("node_wrangler")

    # ---------------------------------------------------------------- FBX, glTF, BVH
    fbx, glb, bvh = (os.path.join(tmp, f) for f in ("blob.fbx", "blob.glb", "rig.bvh"))
    _select(d, "Blob")
    yield 1.0
    with d.override():
        bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True)
        bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", use_selection=True)
    yield 1.0
    d.check("exports make no step", _len(d) == marks[-1][0], (marks[-1][0], _len(d)))
    yield from step("FBX: import", lambda: bpy.ops.import_scene.fbx(filepath=fbx))
    yield from step("glTF: import", lambda: bpy.ops.import_scene.gltf(filepath=glb))
    _select(d, "metarig")
    yield 1.0
    with d.override():
        bpy.ops.export_anim.bvh(filepath=bvh, frame_start=1, frame_end=3)
    yield 0.5
    yield from step("BVH: import", lambda: bpy.ops.import_anim.bvh(filepath=bvh))
    k = _len(d)
    C.set_mode(d, "OBJECT")
    yield 3.0
    d.check("nothing more is a step after the imports", _len(d) == k,
            (k, _len(d), bpy.context.object.name, bpy.context.object.mode, (C.steps_detail(d) or [])[-2:]))
    d.check("every tool made a different state", len({s for _p, s in marks}) == len(marks), marks)
    d.shot("imports")

    # ---------------------------------------------------------------- the global slider gives back each step
    n_walk = _len(d)
    order = list(range(len(marks) - 2, -1, -1)) + list(range(1, len(marks)))
    for i in order:
        pos, want = marks[i]
        yield from C.drag_slider_to(d, pos)
        yield 0.8
        got = _state()
        d.check(f"slider to {pos}: the state of that step", C.info(d)["pos"] == pos and got == want,
                (pos, C.info(d), got, want))
    d.check("the walk itself makes no step (D224)", _len(d) == n_walk, (n_walk, C.info(d), _newest_steps()))
    d.note("actions after the walk", [(a.name, a.asset_data is not None, a.use_fake_user, a.users) for a in bpy.data.actions])
    d.check("the pose asset keeps its mark through the walk (D224)", _state()[3], _state())

    # ---------------------------------------------------------------- switched off: a note names them
    d.check("no note while every add-on is on", not _notes(d), _notes(d))
    for m in ("rigify", "node_wrangler"):
        addon_utils.disable(m, default_set=True)
    yield 0.5
    notes = _notes(d)
    d.check("Rigify and Node Wrangler off: one note names both",
            len(notes) == 1 and "Rigify" in notes[0] and "Node Wrangler" in notes[0], notes)
    yield from C.show_sidebar_tab(d)
    yield 0.5
    d.shot("addons_off_note")
    for m in ("rigify", "node_wrangler"):
        addon_utils.enable(m, default_set=True)
    yield 0.5
    d.check("on again: the note goes", not _notes(d), _notes(d))
