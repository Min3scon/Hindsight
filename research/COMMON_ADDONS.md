# The most common Blender add-ons, to test V2 with (#12)

Gathered 2026-11-22 for #12; #15 works from this list.

## Scope and sources

- **Free (1,000 add-ons)**: the 1,000 most-downloaded add-ons on Blender's extensions platform. Rank and download count come from the
  platform's own listing pages, `https://extensions.blender.org/add-ons/?sort_by=-download_count&page=1` to `page=77` (the tooltip on
  each card gives the exact count). The listing held 1,231 add-ons that day; the cut is rank 1,000 at 993 downloads. The top 1,000 add
  up to 30,382,745 downloads. Id, licence, minimum and maximum Blender version, and the stated permissions come from the platform's
  JSON index, `https://extensions.blender.org/api/v1/extensions/` (1,391 add-ons, 303 themes, 8 asset libraries in it); the two are
  joined on the add-on's page address. Themes and asset libraries are not add-ons and are left out.
- **Paid (24 add-ons)**: no sales ranking is published anywhere. The list is two storefront snapshots, both read 2026-11-22:
  Superhive (formerly Blender Market), `https://superhivemarket.com/categories/addons`, sections "Top Selling Addons this Week" and
  "Top Sellers"; and the "Best-selling paid add-ons" list on `https://learn-blender.org/resources`. Neither gives numbers. 5,000 was
  not worth it (the platform has fewer than 1,400 add-ons, and the tail has under 1,000 downloads each).
- **Blender versions** are the add-on's own `blender_version_min` and `blender_version_max` (`4.2.0+` means no stated maximum).
  V2 tests on 4.2 to 5.3, so an add-on whose minimum is above 4.2 only runs on the later Blenders in #15.

## How "data kept in the .blend" was found

A static scan, not a run. Every archive up to 25 MB was downloaded to a scratch folder (never committed; 972 of 1,000; the other 28
are marked) and its `.py` files searched for: properties registered on `bpy.types.<Type>` (the type is named), `PropertyGroup` and
`PointerProperty` use, node and node-tree classes, `bpy.data.<collection>.new/load` calls (datablocks it makes), writes to disk
(`open(..., 'w')`, `json.dump`, `shutil`, user paths), and depsgraph, undo or save handlers.

Read the column as a pointer for #15, not a verdict:

- `props on WindowManager` (or Screen, Workspace) are session-only, not saved in the .blend; they are listed because they are
  properties but need no history.
- `makes ...` lists datablock collections the code creates; some are temporary.
- `none found` means no such pattern in the add-on's Python (it may still keep ID properties set by key, `obj["x"] = ...`, which
  the scan does not look for); `disk files` marks add-ons that also write files, which V2 cannot put back.
- Compiled add-ons (a `.so` or `.pyd` inside) keep whatever their code keeps; the scan cannot see it.
- `permissions` is what the add-on declares to the platform (files, network, clipboard, camera, microphone).

Tally of the 1,000: 842 keep or make some data a scan can see, 130 show none, 28 not scanned.

## Results of the #15 harness

`tests/addon_harness.py` (first part of #15, 2026-12-01). Per add-on and Blender, in its own process: the add-on is
switched on beside Hindsight with Record everything; its common operators run headless (`tests/addons/scenarios.py`);
then every setting it keeps on a datablock is changed, one step each (up to 40, evenly spread; `--max-props 0` for all).
Checked: every change is a step (**record**); every position of the global timeline gives back exactly the state after
that step (**scrub**); the same after a save and reopen (**reload**); reopened with the add-on switched off, no step,
no error and every position reachable, and a save then a reopen with it on again keeps its data and history (**add-on
missing**); the add-on is still on with its preferences unchanged (**add-on state**); no Hindsight feature switched
itself off; no crash.

**Run so far: only the add-ons that ship inside Blender** (`scripts/addons_core`; the `extensions/system` folders are
empty in all five). Nothing was downloaded: the add-ons on the lists below need the owner's approval first (#15). Blender
5.0.1, 5.1.2 and 5.2.3 are real installs on this PC (5.2.3 is Steam's); 4.2.23 and 5.3.0 have no install here, so they
ran as the test venvs' `bpy` modules (which carry the same bundled add-ons).

| Add-on | 4.2.23 | 5.0.1 | 5.1.2 | 5.2.3 | 5.3.0 |
|---|---|---|---|---|---|
| `bl_pkg` (Extensions) | pass, nothing in the .blend | pass, nothing in the .blend | pass, nothing in the .blend | pass, nothing in the .blend | pass, nothing in the .blend |
| `copy_global_transform` | pass (6 ops, 4 steps) | not bundled | not bundled | not bundled | not bundled |
| `cycles` | pass (41 ops, 40 steps) | pass (41, 40) | pass (41, 40) | pass (41, 40) | pass (41, 40) |
| `hydra_storm` | pass (10, 10) | pass (10, 10) | pass (10, 10) | pass (10, 10) | pass (10, 10) |
| `io_anim_bvh` | pass (3, 2) | pass (3, 2) | pass (3, 2) | pass (3, 2) | pass (3, 2) |
| `io_curve_svg` | pass (1, 1) | pass (1, 1) | pass (1, 1) | pass (1, 1) | pass (1, 1) |
| `io_mesh_uv_layout` | pass (1, 0) | pass (1, 0) | pass (1, 0) | pass (1, 0) | pass (1, 0) |
| `io_scene_fbx` | pass (2, 1) | pass (2, 0; import fails, below) | pass (2, 0; import fails, below) | pass (2, 1) | pass (2, 1) |
| `io_scene_gltf2` | pass (2, 1) | pass (2, 1) | pass (2, 1) | pass (2, 1) | pass (2, 1) |
| `node_wrangler` | pass (4, 4) | pass (4, 4) | pass (4, 4) | pass (4, 4) | pass (4, 4) |
| `pose_library` | pass (4, 3) | pass (4, 3; create fails, below) | pass (4, 3; create fails, below) | pass (4, 4) | pass (4, 3) |
| `rigify` | pass (3, 3) | pass (3, 3) | pass (3, 3) | pass (3, 3) | pass (3, 3) |
| `ui_translate` | pass, nothing in the .blend | pass, nothing in the .blend | pass, nothing in the .blend | pass, nothing in the .blend | pass, nothing in the .blend |
| `viewport_vr_preview` | pass (9, 9) | pass (9, 9) | pass (9, 9) | pass (10, 10) | pass (10, 10) |

(ops, steps): operations run, and steps they made. Exports and the UV layout export change nothing, so they make no
step; the sweep of Cycles covers 40 of its 204 to 209 settings.

### Fixed in Hindsight (tests first, in `tests/test_bl_t1_pose.py`)

- **An armature object that comes back had no pose** (Import BVH, Pose Library, Rigify; every Blender). Going back past
  the step that made it and forward again, its pose bones came back as Blender's default (rotation mode Quaternion,
  rest transforms). Blender makes an object's pose on its first evaluation, so the pose was skipped as missing, and the
  object's body (what brings a deleted object back) kept no pose at all. Now the pose is written after an evaluation,
  the body keeps it with each pose bone's other settings (locks, custom shape scale, IK limits), and it is written
  before the animation, whose drivers may drive the pose bones' constraints (they failed with "property not found").

### Rigify: a rig that comes back (generate, go back past it, forward)

Second pass (2026-12-01, every difference listed, not the first three):

- **Fixed** (tests first, `tests/test_bl_t1_pose.py`): a pose bone's custom shape transform (a pointer to another
  pose bone, which `struct_values` leaves out; 36 bones) is kept by name; the Armature constraint's targets (a
  list, 9 constraints) are recorded on objects and pose bones and written back before the animation, so the drivers
  on `targets[i].weight` work. Adding a target or changing its weight is now a step.
- **Fixed, third pass** (tests first, `tests/test_bl_t1_pose.py`): Rigify now passes on all five, with no
  difference at all after a comeback.
  - A driver's F-curve modifiers were not recorded. Rigify inverts its IK/FK and pole switches with a Generator
    modifier (1 - x) on the driver, so a rig that came back drove them the wrong way round: 8 pose bones' own `hide`
    (Blender 5), and the 24 constraints' `influence` and `mute` and the 225 matrices put down as a harness limit in
    the second pass (the matrices followed those influences; the harness was right). Now recorded with the driver
    and written back (`test_driver_modifiers_of_an_armature_that_comes_back`).
  - On Blender 5 an add-on's pose bone settings live apart from the custom properties, and the body kept them only
    through the add-on's properties: `rigify_type` (25 bones on the metarig and the rig) was lost when the rig came
    back with Rigify off, and `rigify_parameters` (a group) even with it on. The body now keeps each pose bone's
    add-on group (`test_addon_bone_settings_of_an_armature_that_comes_back`); Blender 4 keeps them as custom
    properties and already passed.
- **Not seen again**: B-Bone ease in and out on the deform bones (first pass); no difference on 4.2 or 5.3 now.
### Not Hindsight's (add-on or Blender bugs, headless limits)

- **FBX import, Blender 5.0.1 and 5.1.2** (bundled `io_scene_fbx`): importing a file with a light fails with
  `AttributeError: 'CyclesLightSettings' object has no attribute 'cast_shadow'`; fixed in 5.2. Without Hindsight too.
- **Pose Library, Blender 5.0.1 and 5.1.2**: Create Pose Asset fails headless with "Unexpected library type. Failed to
  create pose asset" (it needs an asset library context); it works headless on 4.2, 5.2 and 5.3.
- **Copy Global Transform, 4.2**: Paste needs the system clipboard, which a headless run doesn't have.
- **Node Wrangler** and the **VR session**: their tools need a node editor or a VR session (the by-hand tier); the
  harness covers the settings they keep in the .blend (Node Wrangler's four scene strings, the VR landmarks).
- **Switching the render engine to Cycles** is a step, as it should be; the harness doesn't read render settings, so
  it lists it as "a step with no change it reads".

### #15 batch 5: ranks 25-30 of the free list (`tests/test_bl_addon_batch5.py`, 4.2.23 to 5.3.0)

| Add-on | Result |
|---|---|
| EdgeFlow | pass: Set Flow, Set Curve and Set Linear on a bent row of a grid, one step each (its poll needs a 3D View and its `execute` reads `is_invoked` before any invoke: the scenario sets that) |
| Align Tools | pass: two align steps on the meshes of the scene |
| Curve Tools | pass (24 settings swept) |
| Magic UV | pass once one read is left out: Scene `muv_align_uv_cursor_cursor_loc` has a getter that reads the UV Editor's cursor and raises with no editor open, so it is not file state (`NOT_STATE`); no operator scenario yet (they need UVs and an Image Editor) |
| Screencast Keys | pass, nothing it keeps on a datablock; its tools are modal and need a window (by-hand tier) |
| 3D Viewport Pie Menus | **add-on bug, not Hindsight's**: after it is switched off and on in one session it does not register again (its `register()` skips when its own `_VPM_AGENT_IMMEDIATE_REGISTER_DONE` flag is set and waits for a timer), so the harness's add-on-missing phase reads its Scene collections as missing. Not in the batch test. |

### #15 batch 6: ranks 31-42 that run headless (`tests/test_bl_addon_batch6.py`, 4.2.23 to 5.3.0)

| Add-on | Result |
|---|---|
| Autodesk 3DS (`io_scene_3ds`) | pass: export and import, one step each |
| Tri-lighting | pass: three lights round the selected object (scene camera set, 3D View context) |
| Sun Position | pass once `sun_pos_properties.coordinates` is left out (a text getter that formats latitude and longitude, or returns the parse error of the last text set: a read, not file state); latitude, longitude and the rest stay compared |
| Bsurfaces | pass (10 settings swept; needs 4.3+) |
| Export DXF | pass, no scenario (an exporter writes a file, nothing in the .blend) |
| **Add Camera Rigs** | **open, probably Hindsight's**: Build Camera Rig (`object.build_camera_rig`) is one step, but going back past it and forward gives the camera `parent_type OBJECT` and no `parent_bone` where `BONE` / `Camera_Offset` was recorded (and `matrix_world` differs). A bone parent that is set by hand and walked passes, so it is likely the path that re-creates the objects. No scenario committed yet. |
| **Camera Shakify** (4.4+) | **open, not looked into**: with a camera shake added, the add-on-missing phase reports "reopening without the add-on made a step". No scenario committed yet. |

Skipped on purpose: `io_scene_max` needs a `.max` file (owner point: please provide one); Bonsai, MPFB-like archives over 25 MB were not run again.

### Not done yet in #15

- The free add-ons on the list below and the paid ones: they need downloading, which needs the owner's approval
  (#15 comment). The harness takes a folder of them as they come (`.zip`, folder or `.py`) and unpacks each into its
  own scratch folder; nothing is installed into Blender's settings.
- The by-hand tier (real windows) for the free add-ons. The bundled ones are done: see below.

### A note names the add-on a history needs; the bundled add-ons in a real window

- When a history has settings, node types or tree types of an add-on that isn't on, the Warnings panel shows one
  message naming it (`hindsight/bl/adapters/addons.py`, learnt while the add-on is on and saved with the history;
  `tests/test_bl_addon_needed.py`: Rigify off when the file is opened, Node Wrangler off in the same session, an
  add-on's own node and tree types).
- `tests_ui/scenarios/s_addon_bundled.py` on the three installs (5.0.1, 5.1.2, 5.2.3): Rigify (human metarig, rig
  name, a bone's Rig Type), Pose Library (Create Pose Asset, which works in a window on 5.0.1 and 5.1.2 with the
  Current File library), Node Wrangler (Add Reroutes in the Shader Editor, its scene setting), FBX, glTF and BVH
  imports: each one step, the global slider gives back every step, and switching Rigify and Node Wrangler off
  shows one note naming both, gone once they're on. Not passing: D224 (a pose asset's mark isn't recorded; on
  5.0.1 the walk deleted the pose asset; on all three the walk makes a step).
- Rigify on Blender 5.3 keeps its file-loading handler after it is switched off ("'Armature' object has no
  attribute 'rigify_action_slots'" when a file is opened): a Rigify bug, not Hindsight's.

## Free add-ons: top 1,000 on extensions.blender.org

| Rank | Name | Id | Source | Downloads | Licence | Blender | Data kept in the .blend (scan) |
| 1 | LoopTools | `looptools` | [looptools](https://extensions.blender.org/add-ons/looptools/) | 2355990 | GPL-2.0-or-later | 4.2.0+ | props on WindowManager |
| 2 | Extra Mesh Objects | `extra_mesh_objects` | [extra-mesh-objects](https://extensions.blender.org/add-ons/extra-mesh-objects/) | 1276455 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects/textures; disk files |
| 3 | Bool Tool | `bool_tool` | [bool-tool](https://extensions.blender.org/add-ons/bool-tool/) | 1261621 | GPL-3.0-or-later | 4.5.0+ | props on Object; makes collections/libraries/meshes/objects |
| 4 | Extra Curve Objects | `extra_curve_objectes` | [extra-curve-objectes](https://extensions.blender.org/add-ons/extra-curve-objectes/) | 886348 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes curves/materials/objects |
| 5 | 3D Print Toolbox | `print3d_toolbox` | [print3d-toolbox](https://extensions.blender.org/add-ons/print3d-toolbox/) | 698103 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes libraries/meshes/node_groups/objects; disk files ; permissions: files |
| 6 | MMD Tools | `mmd_tools` | [mmd-tools](https://extensions.blender.org/add-ons/mmd-tools/) | 637434 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes actions/armatures/cameras/collections/images/materials/meshes/node_groups; disk files; handlers ; permissions: files |
| 7 | A.N.T.Landscape | `antlandscape` | [antlandscape](https://extensions.blender.org/add-ons/antlandscape/) | 520489 | GPL-2.0-or-later | 4.2.0+ | props on Object; makes meshes; disk files |
| 8 | F2 | `f2` | [f2](https://extensions.blender.org/add-ons/f2/) | 437895 | GPL-3.0-or-later | 4.2.0+ | none found |
| 9 | Cell Fracture | `cell_fracture` | [cell-fracture](https://extensions.blender.org/add-ons/cell-fracture/) | 386255 | GPL-3.0-or-later | 4.2.0+ | makes collections/meshes/objects |
| 10 | VRM format | `vrm` | [vrm](https://extensions.blender.org/add-ons/vrm/) | 347536 | MIT, GPL-3.0-or-later | 4.2.0 to <5.4.0 | property groups (attachment not found); node classes; makes node_groups; disk files; handlers ; permissions: files |
| 11 | Archimesh | `archimesh` | [archimesh](https://extensions.blender.org/add-ons/archimesh/) | 337825 | GPL-2.0-or-later | 4.2.0+ | property groups (attachment not found); makes curves/images/materials/meshes/objects/textures; disk files |
| 12 | Ucupaint | `ucupaint` | [ucupaint](https://extensions.blender.org/add-ons/ucupaint/) | 332375 | GPL-3.0-or-later | 4.2.0+ | props on Image/Material/Mesh/Object/Scene/WindowManager; makes actions/brushes/cameras/images/libraries/materials/meshes/node_groups; disk files; handlers ; permissions: files |
| 13 | BoltFactory | `boltfactory` | [boltfactory](https://extensions.blender.org/add-ons/boltfactory/) | 329024 | GPL-3.0-or-later | 4.2.0+ | makes meshes |
| 14 | Mio3 UV | `mio3_uv` | [mio3-uv](https://extensions.blender.org/add-ons/mio3-uv/) | 324227 | GPL-3.0-or-later | 5.0.0+ | props on Image/Object/Scene/WindowManager; makes images/materials/objects; handlers ; permissions: files |
| 15 | MPFB | `mpfb` | [mpfb](https://extensions.blender.org/add-ons/mpfb/) | 323632 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) ; permissions: files/network |
| 16 | Auto Mirror | `auto_mirror` | [auto-mirror](https://extensions.blender.org/add-ons/auto-mirror/) | 322426 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 17 | Sapling Tree Gen | `sapling_tree_gen` | [sapling-tree-gen](https://extensions.blender.org/add-ons/sapling-tree-gen/) | 307851 | GPL-3.0-or-later | 5.2.0+ | makes actions/armatures/curves/hair_curves/materials/meshes/node_groups/objects; disk files; handlers |
| 18 | MeasureIt | `measureit` | [measureit](https://extensions.blender.org/add-ons/measureit/) | 293998 | GPL-3.0-or-later | 5.0.0+ | property groups (attachment not found); makes images; handlers |
| 19 | Copy Attributes Menu | `copy_attributes_menu` | [copy-attributes-menu](https://extensions.blender.org/add-ons/copy-attributes-menu/) | 285858 | GPL-3.0-or-later | 4.2.0+ | none found |
| 20 | Import Autodesk MAX (.max) | `io_scene_max` | [io-scene-max](https://extensions.blender.org/add-ons/io-scene-max/) | 270143 | GPL-3.0-or-later | 4.2.0+ | makes collections/materials/meshes/objects; disk files ; permissions: files |
| 21 | Import AutoCAD DXF Format (.dxf) | `import_autocad_dxf_format_dxf` | [import-autocad-dxf-format-dxf](https://extensions.blender.org/add-ons/import-autocad-dxf-format-dxf/) | 261824 | GPL-2.0-or-later | 4.2.0+ | makes collections/curves/lights/meshes/objects/scenes; disk files ; permissions: files |
| 22 | Edit Mesh Tools | `edit_mesh_tools` | [edit-mesh-tools](https://extensions.blender.org/add-ons/edit-mesh-tools/) | 261763 | GPL-2.0-or-later | 4.2.0+ | props on WindowManager |
| 23 | Node Arrange | `node_arrange` | [node-arrange](https://extensions.blender.org/add-ons/node-arrange/) | 259431 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes |
| 24 | Modifier Tools | `modifier_tools` | [modifier-tools](https://extensions.blender.org/add-ons/modifier-tools/) | 242118 | GPL-3.0-or-later | 4.3.0+ | none found |
| 25 | EdgeFlow | `EdgeFlow` | [edgeflow](https://extensions.blender.org/add-ons/edgeflow/) | 215865 | GPL-3.0-or-later | 4.2.0+ | none found |
| 26 | Screencast Keys | `screencast_keys` | [screencast-keys](https://extensions.blender.org/add-ons/screencast-keys/) | 204117 | GPL-3.0-or-later | 4.2.0+ | session props only (WindowManager/Screen/Workspace); makes images; disk files; handlers |
| 27 | Curve Tools | `curve_tools` | [curve-tools](https://extensions.blender.org/add-ons/curve-tools/) | 195190 | GPL-2.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes curves/meshes/objects; disk files |
| 28 | Magic UV | `magic_uv` | [magic-uv](https://extensions.blender.org/add-ons/magic-uv/) | 192162 | GPL-2.0-or-later | 4.2.0+ | makes images/materials/textures |
| 29 | 3D Viewport Pie Menus | `viewport_pie_menus` | [viewport-pie-menus](https://extensions.blender.org/add-ons/viewport-pie-menus/) | 191677 | GPL-3.0-or-later | 5.0.0 to <6.0.0 | property groups (attachment not found); node classes; disk files ; permissions: files |
| 30 | Align Tools | `align_tools` | [align-tools](https://extensions.blender.org/add-ons/align-tools/) | 185168 | GPL-3.0-or-later | 4.2.0+ | none found |
| 31 | Autodesk 3D Studio (.3ds) | `autodesk_3ds_format` | [autodesk-3ds-format](https://extensions.blender.org/add-ons/autodesk-3ds-format/) | 183562 | GPL-3.0-or-later | 4.2.0+ | makes cameras/collections/lights/materials/meshes/objects/worlds; disk files ; permissions: files |
| 32 | Camera Shakify | `camera_shakify` | [camera-shakify](https://extensions.blender.org/add-ons/camera-shakify/) | 183103 | GPL-3.0-or-later | 4.4.0+ | props on Object/WindowManager; makes actions/collections/objects/texts; disk files |
| 33 | PolyQuilt Retopology Tool | `PolyQuilt_Fork` | [polyquilt-fork](https://extensions.blender.org/add-ons/polyquilt-fork/) | 181959 | GPL-3.0-or-later | 4.5.0+ | makes grease_pencils/meshes; disk files; handlers |
| 34 | Tri-lighting | `tri_lighting` | [tri-lighting](https://extensions.blender.org/add-ons/tri-lighting/) | 175945 | GPL-3.0-or-later | 4.2.0+ | makes lights/objects |
| 35 | Bonsai | `bonsai` | [bonsai](https://extensions.blender.org/add-ons/bonsai/) | 173980 | GPL-3.0-or-later | 4.2.0 to <5.1.0 | not scanned (archive over 25 MB) ; permissions: files/network/clipboard |
| 36 | Add Camera Rigs | `add_camera_rigs` | [add-camera-rigs](https://extensions.blender.org/add-ons/add-camera-rigs/) | 171543 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes armatures/cameras/collections/meshes/objects |
| 37 | Export Autocad DXF Format (.dxf) | `export_autocad_dxf_format_dxf` | [export-autocad-dxf-format-dxf](https://extensions.blender.org/add-ons/export-autocad-dxf-format-dxf/) | 163179 | GPL-2.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 38 | Grease Pencil Tools | `grease_pencil_tools` | [grease-pencil-tools](https://extensions.blender.org/add-ons/grease-pencil-tools/) | 157429 | GPL-3.0-or-later | 4.3.0+ | props on WindowManager; makes images/lattices/objects |
| 39 | Sun Position | `sun_position` | [sun-position](https://extensions.blender.org/add-ons/sun-position/) | 155685 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes meshes/objects; handlers |
| 40 | Dynamic Sky | `dynamic_sky` | [dynamic-sky](https://extensions.blender.org/add-ons/dynamic-sky/) | 146230 | GPL-3.0-or-later | 5.0.0+ | props on Scene/World; makes cameras/images/lights/objects/scenes/worlds; disk files; handlers |
| 41 | Unreal PSK/PSA (.psk/.psa) | `io_scene_psk_psa` | [io-scene-psk-psa](https://extensions.blender.org/add-ons/io-scene-psk-psa/) | 145224 | GPL-3.0-or-later | 5.0.0+ | property groups (attachment not found); makes actions/armatures/materials/meshes/objects; disk files ; permissions: files |
| 42 | Bsurfaces GPL Edition | `bsurfaces_gpl_edition` | [bsurfaces-gpl-edition](https://extensions.blender.org/add-ons/bsurfaces-gpl-edition/) | 136056 | GPL-3.0-or-later | 4.3.0+ | props on Scene; makes curves/materials/meshes/objects |
| 43 | Brushstroke Tools | `brushstroke_tools` | [brushstroke-tools](https://extensions.blender.org/add-ons/brushstroke-tools/) | 133761 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 44 | Material Library | `material_library` | [material-library](https://extensions.blender.org/add-ons/material-library/) | 132819 | GPL-2.0-or-later | 4.2.0+ | props on Scene; makes libraries/meshes/objects; disk files; handlers |
| 45 | 3MF Import/Export | `ThreeMF_io` | [threemf-io](https://extensions.blender.org/add-ons/threemf-io/) | 127811 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes brushes/collections/images/materials/meshes/objects/texts; disk files; handlers ; permissions: files |
| 46 | IKEA Browser | `ikea_browser` | [ikea-browser](https://extensions.blender.org/add-ons/ikea-browser/) | 126073 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; disk files ; permissions: files/network |
| 47 | CloudRig | `cloudrig` | [cloudrig](https://extensions.blender.org/add-ons/cloudrig/) | 119877 | GPL-3.0-or-later | 5.0.0 to <6.0.0 | props on Object/Scene; makes actions/armatures/cameras/collections/curves/images/lattices/libraries; disk files; handlers ; permissions: files/clipboard |
| 48 | Booltron | `booltron` | [booltron](https://extensions.blender.org/add-ons/booltron/) | 115470 | GPL-3.0-or-later | 4.5.0+ | props on Scene/WindowManager; makes meshes/node_groups/objects; disk files |
| 49 | Node Presets | `node_presets` | [node-presets](https://extensions.blender.org/add-ons/node-presets/) | 114920 | GPL-2.0-or-later | 4.2.0+ | makes libraries |
| 50 | UniV | `univ` | [univ](https://extensions.blender.org/add-ons/univ/) | 114829 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes materials/node_groups; disk files; handlers ; permissions: files |
| 51 | ND | `nd` | [nd](https://extensions.blender.org/add-ons/nd/) | 114482 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes lights/materials/meshes/objects; disk files; handlers ; permissions: files |
| 52 | Texel Density Checker | `texel_density_checker` | [texel-density-checker](https://extensions.blender.org/add-ons/texel-density-checker/) | 114149 | GPL-3.0-or-later | 4.2.0+ | props on Image/Material/Object/Scene; makes images/materials; disk files; handlers |
| 53 | Bagapie | `Bagapie` | [bagapie](https://extensions.blender.org/add-ons/bagapie/) | 113993 | GPL-3.0-or-later | 5.0.0+ | props on Object/Scene; makes cameras/collections/curves/hair_curves/libraries/materials/meshes/node_groups; disk files ; permissions: files/network |
| 54 | Simple Deform Helper | `simple_deform_helper` | [simple-deform-helper](https://extensions.blender.org/add-ons/simple-deform-helper/) | 113912 | GPL-3.0-or-later | 5.0.0+ | props on Object/Scene; makes collections/curves/lattices/libraries/meshes/node_groups/objects; disk files; handlers ; permissions: files |
| 55 | Scatter Objects | `scatter_objects` | [scatter-objects](https://extensions.blender.org/add-ons/scatter-objects/) | 113525 | GPL-2.0-or-later | 4.2.0+ | props on Scene; makes collections/meshes/objects |
| 56 | IvyGen | `ivygen` | [ivygen](https://extensions.blender.org/add-ons/ivygen/) | 113440 | GPL-2.0-or-later | 4.2.0+ | props on WindowManager; makes curves/meshes/objects |
| 57 | Tissue | `tissue` | [tissue](https://extensions.blender.org/add-ons/tissue/) | 109195 | GPL-3.0-or-later | 4.5.0+ | props on Object; makes curves/images/materials/meshes/objects; disk files |
| 58 | Material Utilities | `material_utilities` | [material-utilities](https://extensions.blender.org/add-ons/material-utilities/) | 100927 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes materials |
| 59 | Node Pie | `NodePie` | [nodepie](https://extensions.blender.org/add-ons/nodepie/) | 99408 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; disk files ; permissions: files |
| 60 | Modifier List | `Modifier_List_Fork` | [modifier-list-fork](https://extensions.blender.org/add-ons/modifier-list-fork/) | 96205 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene/WindowManager; makes collections/lattices/libraries/node_groups/objects; disk files; handlers ; permissions: files |
| 61 | Jiggle Physics | `jiggle_physics` | [jiggle-physics](https://extensions.blender.org/add-ons/jiggle-physics/) | 95164 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes texts |
| 62 | MustardUI | `MustardUI` | [mustardui](https://extensions.blender.org/add-ons/mustardui/) | 92449 | GPL-3.0-or-later | 4.2.0+ | props on Armature/Collection/Object/Scene/WindowManager; node classes; makes actions/armatures/collections/curves/hair_curves/images/libraries/meshes; disk files; handlers ; permissions: files |
| 63 | Mixamo Rig | `mixamo_rig` | [mixamo-rig](https://extensions.blender.org/add-ons/mixamo-rig/) | 88501 | GPL-3.0-or-later | 4.2.0 to <5.5.999 | props on Scene; makes actions/libraries/objects; disk files; handlers |
| 64 | Mesh Repair Tools | `mesh_repair_tools` | [mesh-repair-tools](https://extensions.blender.org/add-ons/mesh-repair-tools/) | 88476 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes grease_pencils/materials/meshes/objects |
| 65 | tinyCAD Mesh tools | `tinycad_mesh_tools` | [tinycad-mesh-tools](https://extensions.blender.org/add-ons/tinycad-mesh-tools/) | 88438 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 66 | Real Snow | `real_snow` | [real-snow](https://extensions.blender.org/add-ons/real-snow/) | 87849 | GPL-2.0-or-later | 4.2.0 to <4.3.0 | props on Scene; makes collections/materials/metaballs/objects |
| 67 | Modern Primitive | `modern_primitive` | [modern-primitive](https://extensions.blender.org/add-ons/modern-primitive/) | 85779 | GPL-3.0-or-later | 4.3.0+ | props on WindowManager; makes libraries/meshes/objects; handlers ; permissions: files |
| 68 | Carver | `carver` | [carver](https://extensions.blender.org/add-ons/carver/) | 83567 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes meshes/objects |
| 69 | AnimAll | `animall` | [animall](https://extensions.blender.org/add-ons/animall/) | 83001 | GPL-3.0-or-later | 5.0.0+ | props on Scene; handlers |
| 70 | Noise Nodes | `noise_nodes` | [noise-nodes](https://extensions.blender.org/add-ons/noise-nodes/) | 81698 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes node_groups; handlers |
| 71 | Simplify Curves+ | `simplify_curves_plus` | [simplify-curves-plus](https://extensions.blender.org/add-ons/simplify-curves-plus/) | 79676 | GPL-3.0-or-later | 4.2.0+ | makes curves/objects |
| 72 | Measure and Scale | `measure_and_scale` | [measure-and-scale](https://extensions.blender.org/add-ons/measure-and-scale/) | 74875 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 73 | Easy Tree | `easy_tree` | [easy-tree](https://extensions.blender.org/add-ons/easy-tree/) | 73368 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes libraries |
| 74 | STL format (legacy) | `stl_format_legacy` | [stl-format-legacy](https://extensions.blender.org/add-ons/stl-format-legacy/) | 73052 | GPL-2.0-or-later | 4.2.0+ | makes meshes/objects; disk files ; permissions: files |
| 75 | Zen UV Checker | `ZenUVChecker` | [zenuvchecker](https://extensions.blender.org/add-ons/zenuvchecker/) | 71550 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/materials/node_groups ; permissions: files |
| 76 | Camera Plane | `lfs_camera_plane` | [lfs-camera-plane](https://extensions.blender.org/add-ons/lfs-camera-plane/) | 70463 | GPL-3.0-or-later | 5.0.0+ | props on Object/WindowManager; makes cameras/collections/images/node_groups/objects; handlers ; permissions: files |
| 77 | Freestyle SVG Exporter | `freestyle_svg_exporter` | [freestyle-svg-exporter](https://extensions.blender.org/add-ons/freestyle-svg-exporter/) | 67454 | GPL-2.0-or-later | 4.2.0+ | props on Scene; disk files |
| 78 | EasyWeight | `easyweight` | [easyweight](https://extensions.blender.org/add-ons/easyweight/) | 63543 | GPL-3.0-or-later | 4.2.0 to <6.0.0 | property groups (attachment not found); disk files; handlers |
| 79 | Universal Multi Importer | `universal_multi_importer` | [universal-multi-importer](https://extensions.blender.org/add-ons/universal-multi-importer/) | 61311 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes collections/images/libraries/meshes/node_groups/objects/texts; disk files ; permissions: files |
| 80 | Export Paper Model | `export_paper_model` | [export-paper-model](https://extensions.blender.org/add-ons/export-paper-model/) | 61092 | GPL-3.0-or-later | 5.0.0+ | props on Mesh/Scene; makes images/materials; disk files ; permissions: files |
| 81 | Web3D X3D/VRML2 format | `web3d_x3d_vrml2_format` | [web3d-x3d-vrml2-format](https://extensions.blender.org/add-ons/web3d-x3d-vrml2-format/) | 60462 | GPL-3.0-or-later | 4.2.0+ | node classes; makes actions/cameras/collections/curves/fonts/images/ipos/lights; disk files ; permissions: files/network |
| 82 | Molecular Nodes | `molecularnodes` | [molecularnodes](https://extensions.blender.org/add-ons/molecularnodes/) | 59831 | GPL-3.0-or-later | 5.2.0+ | not scanned (archive over 25 MB) ; permissions: files/network |
| 83 | Auto Reload | `auto_reload` | [auto-reload](https://extensions.blender.org/add-ons/auto-reload/) | 56133 | GPL-3.0-or-later | 4.2.0+ | session props only (WindowManager/Screen/Workspace); handlers ; permissions: files |
| 84 | Key Ops: Toolkit | `Key_Ops_Toolkit` | [key-ops-toolkit](https://extensions.blender.org/add-ons/key-ops-toolkit/) | 55598 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes collections/lattices/libraries/meshes/node_groups/objects; disk files; handlers ; permissions: files |
| 85 | Easy Clouds | `easy_clouds` | [easy-clouds](https://extensions.blender.org/add-ons/easy-clouds/) | 55585 | GPL-3.0-or-later | 4.2.0+ | makes materials/meshes/node_groups/objects |
| 86 | Import Mixamo - Root Motion | `import_mixamo_root_motion` | [import-mixamo-root-motion](https://extensions.blender.org/add-ons/import-mixamo-root-motion/) | 55555 | GPL-3.0-or-later | 4.2.0 to <5.1.0 | none found ; permissions: files |
| 87 | Node Align(节点对齐) | `node_align` | [node-align](https://extensions.blender.org/add-ons/node-align/) | 54635 | GPL-3.0-or-later | 4.2.0+ | none found |
| 88 | Paint System | `paint_system` | [paint-system](https://extensions.blender.org/add-ons/paint-system/) | 54527 | GPL-3.0-or-later | 4.2.0+ | props on Material/Scene; node classes; makes collections/images/libraries/materials/node_groups/objects/palettes; disk files; handlers ; permissions: files |
| 89 | Quick Studio Light | `Quick_Studio_Light` | [quick-studio-light](https://extensions.blender.org/add-ons/quick-studio-light/) | 53707 | GPL-3.0-or-later | 4.2.0+ | props on Curve/Light/Mesh/WindowManager; makes collections/materials/node_groups/texts; disk files |
| 90 | Export: Adobe After Effects (.jsx) | `io_export_after_effects` | [io-export-after-effects](https://extensions.blender.org/add-ons/io-export-after-effects/) | 53522 | GPL-2.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 91 | Place Helper | `PlaceHelper` | [placehelper](https://extensions.blender.org/add-ons/placehelper/) | 51907 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene/WindowManager; makes collections/meshes/objects; handlers |
| 92 | VDM Brush Baker | `vdm_brush_baker` | [vdm-brush-baker](https://extensions.blender.org/add-ons/vdm-brush-baker/) | 50865 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes brushes/images/materials/textures ; permissions: files |
| 93 | Light Painter | `lightpainter` | [lightpainter](https://extensions.blender.org/add-ons/lightpainter/) | 50581 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes materials/meshes/objects |
| 94 | POPOTI Align Helper | `popoti_align_helper` | [popoti-align-helper](https://extensions.blender.org/add-ons/popoti-align-helper/) | 49672 | GPL-3.0-or-later | 4.2.0+ | none found |
| 95 | Orient and Origin to Selected | `orient_and_origin_to_selected` | [orient-and-origin-to-selected](https://extensions.blender.org/add-ons/orient-and-origin-to-selected/) | 49292 | GPL-3.0-or-later | 4.2.0+ | makes meshes |
| 96 | Grease Pencil to Curves | `gp_to_curves` | [gp-to-curves](https://extensions.blender.org/add-ons/gp-to-curves/) | 48864 | GPL-3.0-or-later | 4.3.0+ | props on Scene; makes curves/objects |
| 97 | Node Group Utilities | `node_group_utilities` | [node-group-utilities](https://extensions.blender.org/add-ons/node-group-utilities/) | 48190 | GPL-2.0-or-later | 4.2.0+ | makes libraries |
| 98 | 3D Navigation | `navigation` | [navigation](https://extensions.blender.org/add-ons/navigation/) | 48133 | GPL-3.0-or-later | 4.2.0+ | none found |
| 99 | Drag and Drop Support | `drag_and_drop_support` | [drag-and-drop-support](https://extensions.blender.org/add-ons/drag-and-drop-support/) | 47372 | GPL-3.0-or-later | 4.2.0+ | none found ; permissions: files |
| 100 | Precision Drawing Tools (PDT) | `precision_drawing_tools_pdt` | [precision-drawing-tools-pdt](https://extensions.blender.org/add-ons/precision-drawing-tools-pdt/) | 47180 | GPL-2.0-or-later | 4.2.0+ | property groups (attachment not found); makes libraries |
| 101 | Thomas Rig Legacy | `thomas_rig_legacy` | [thomas-rig-legacy](https://extensions.blender.org/add-ons/thomas-rig-legacy/) | 46988 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; node classes; makes images/materials; disk files; handlers ; permissions: files/network |
| 102 | QLE (Quick Lighting Environment) | `quick_lighting_environment` | [quick-lighting-environment](https://extensions.blender.org/add-ons/quick-lighting-environment/) | 46847 | GPL-3.0-or-later | 4.2.0+ | makes collections/libraries/lights/objects/worlds |
| 103 | Home Builder 5 | `home_builder_5` | [home-builder-5](https://extensions.blender.org/add-ons/home-builder-5/) | 46630 | GPL-3.0-or-later | 5.1.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 104 | Rigi-All | `rigi_all` | [rigi-all](https://extensions.blender.org/add-ons/rigi-all/) | 46062 | GPL-3.0-or-later | 4.2.0+ | props on Object/PoseBone/WindowManager; makes libraries |
| 105 | Colorista | `Colorista` | [colorista](https://extensions.blender.org/add-ons/colorista/) | 45391 | GPL-3.0-or-later, CC0-1.0 | 5.1.0+ | props on Scene; node classes; makes libraries; disk files; handlers ; permissions: files |
| 106 | Lip Sync | `iocgpoly_lip_sync` | [iocgpoly-lip-sync](https://extensions.blender.org/add-ons/iocgpoly-lip-sync/) | 43731 | GPL-3.0-or-later | 4.4.0+ | not scanned (archive over 25 MB) ; permissions: files/network |
| 107 | Terrain Mixer | `terrainmixer` | [terrainmixer](https://extensions.blender.org/add-ons/terrainmixer/) | 43092 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) ; permissions: files/network |
| 108 | ACT: Game Asset Creation Toolset | `act_game_asset_creation_toolset` | [act-game-asset-creation-toolset](https://extensions.blender.org/add-ons/act-game-asset-creation-toolset/) | 42677 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes materials; disk files; handlers ; permissions: files |
| 109 | Hot Node | `hot_node` | [hot-node](https://extensions.blender.org/add-ons/hot-node/) | 42455 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; node classes; makes images/materials/node_groups/worlds; disk files; handlers ; permissions: files |
| 110 | Simple Renaming | `simple_renaming_panel` | [simple-renaming-panel](https://extensions.blender.org/add-ons/simple-renaming-panel/) | 42079 | GPL-3.0-or-later | 4.2.0+ | none found |
| 111 | Amaranth | `amaranth` | [amaranth](https://extensions.blender.org/add-ons/amaranth/) | 42041 | GPL-3.0-or-later | 5.3.0+ | props on Scene/WindowManager; node classes; makes materials; disk files; handlers |
| 112 | Skinify Rig | `skinify_rig` | [skinify-rig](https://extensions.blender.org/add-ons/skinify-rig/) | 42026 | GPL-2.0-or-later | 4.2.0+ | props on Scene; handlers |
| 113 | Mesh Align Plus | `mesh_mesh_align_plus` | [mesh-mesh-align-plus](https://extensions.blender.org/add-ons/mesh-mesh-align-plus/) | 41984 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 114 | Snap Line Tool | `snap_utilities_line` | [snap-utilities-line](https://extensions.blender.org/add-ons/snap-utilities-line/) | 41752 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 115 | Stored Views | `stored_views` | [stored-views](https://extensions.blender.org/add-ons/stored-views/) | 41725 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 116 | Geodesic Domes | `geodesic_domes` | [geodesic-domes](https://extensions.blender.org/add-ons/geodesic-domes/) | 41535 | GPL-2.0-or-later | 4.2.0+ | makes meshes; disk files |
| 117 | NewTek MDD format | `newtek_mdd_format` | [newtek-mdd-format](https://extensions.blender.org/add-ons/newtek-mdd-format/) | 41295 | GPL-2.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 118 | Quick Groups (Instances) | `quick_groups` | [quick-groups](https://extensions.blender.org/add-ons/quick-groups/) | 40673 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections |
| 119 | HDRI Rotator | `HDRIRotator` | [hdrirotator](https://extensions.blender.org/add-ons/hdrirotator/) | 39876 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 120 | Context Pie | `ContextPie` | [contextpie](https://extensions.blender.org/add-ons/contextpie/) | 38990 | GPL-3.0-or-later | 5.1.0+ | property groups (attachment not found); makes collections/curves/meshes/node_groups/objects; disk files |
| 121 | Discombobulator | `discombobulator` | [discombobulator](https://extensions.blender.org/add-ons/discombobulator/) | 38884 | GPL-2.0-or-later | 4.2.0+ | props on Scene; makes meshes/objects |
| 122 | DragonFF | `dragonff` | [dragonff](https://extensions.blender.org/add-ons/dragonff/) | 38698 | GPL-3.0-or-later | 4.2.0+ | props on Collection/Light/Material/Object/Scene; makes actions/armatures/collections/curves/fonts/images/lights/materials; disk files ; permissions: files |
| 123 | Per-Camera Resolution | `per_camera_resolution` | [per-camera-resolution](https://extensions.blender.org/add-ons/per-camera-resolution/) | 38477 | GPL-3.0-or-later | 4.2.0+ | props on Camera/Scene; handlers |
| 124 | AutoCam Free | `autocam` | [autocam](https://extensions.blender.org/add-ons/autocam/) | 38173 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene/WindowManager; makes actions/collections/curves/meshes/objects; disk files; handlers |
| 125 | STEP Importer | `step_importer` | [step-importer](https://extensions.blender.org/add-ons/step-importer/) | 37731 | GPL-3.0-or-later | 5.1.0+ | not scanned (archive over 25 MB) |
| 126 | Faster FBX Exporter | `Faster_FBX_Exporter` | [faster-fbx-exporter](https://extensions.blender.org/add-ons/faster-fbx-exporter/) | 37073 | GPL-3.0-or-later | 5.2.0+ | makes actions/armatures/cameras/lights/materials/meshes/objects/scenes; disk files ; permissions: files |
| 127 | Retarget | `retarget` | [retarget](https://extensions.blender.org/add-ons/retarget/) | 36657 | GPL-3.0-or-later | 5.0.0+ | props on Action/Armature/Object/Scene/WindowManager; makes actions/armatures/curves/grease_pencils/libraries/objects; disk files; handlers ; permissions: files |
| 128 | Mustard Simplify | `MustardSimplify` | [mustardsimplify](https://extensions.blender.org/add-ons/mustardsimplify/) | 36513 | GPL-3.0-or-later | 4.3.0+ | props on Object/Scene; makes collections/materials/meshes/node_groups/objects; disk files |
| 129 | Half Knife | `Half_Knife` | [half-knife](https://extensions.blender.org/add-ons/half-knife/) | 36269 | GPL-3.0-or-later | 4.5.0+ | makes meshes/objects; handlers |
| 130 | Modular Tree | `modular_tree` | [modular-tree](https://extensions.blender.org/add-ons/modular-tree/) | 36150 | GPL-3.0-or-later | 4.5.0+ | node classes; makes collections/images/meshes/node_groups/objects; disk files ; permissions: files |
| 131 | Node To Python | `node_to_python` | [node-to-python](https://extensions.blender.org/add-ons/node-to-python/) | 36104 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes libraries/lights/linestyles/materials/node_groups/objects/worlds; disk files ; permissions: files |
| 132 | Turnaround Camera | `turnaround_camera` | [turnaround-camera](https://extensions.blender.org/add-ons/turnaround-camera/) | 35826 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 133 | Parallax Node | `parallax_node` | [parallax-node](https://extensions.blender.org/add-ons/parallax-node/) | 35826 | GPL-3.0-or-later | 5.0.0+ | property groups (attachment not found); makes node_groups; handlers |
| 134 | References Overlays | `references_overlays` | [references-overlays](https://extensions.blender.org/add-ons/references-overlays/) | 35678 | GPL-3.0-or-later | 4.2.0+ | props on Scene/Screen; makes images; handlers ; permissions: files/clipboard |
| 135 | Bbrush | `Bbrush` | [bbrush](https://extensions.blender.org/add-ons/bbrush/) | 35589 | GPL-3.0-or-later | 4.4.0+ | makes images; disk files; handlers ; permissions: files |
| 136 | Hdr Rotation | `hdr_rotation` | [hdr-rotation](https://extensions.blender.org/add-ons/hdr-rotation/) | 35347 | GPL-3.0-or-later | 4.2.0+ | node classes |
| 137 | Atomic Blender PDB/XYZ | `atomic_blender_pdb_xyz` | [atomic-blender-pdb-xyz](https://extensions.blender.org/add-ons/atomic-blender-pdb-xyz/) | 34694 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes cameras/collections/lights/materials/meshes/objects; disk files ; permissions: files |
| 138 | Bioxel Nodes | `bioxelnodes` | [bioxelnodes](https://extensions.blender.org/add-ons/bioxelnodes/) | 34643 | GPL-3.0-or-later | 5.0.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 139 | XPS Import/Export | `io_xnalara` | [io-xnalara](https://extensions.blender.org/add-ons/io-xnalara/) | 34547 | GPL-3.0-or-later | 5.0.0+ | makes armatures/collections/curves/images/materials/meshes/node_groups/objects; disk files |
| 140 | Right Mouse Navigation | `right_mouse_navigation` | [right-mouse-navigation](https://extensions.blender.org/add-ons/right-mouse-navigation/) | 34482 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 141 | UV Maps+ | `uv_maps_plus` | [uv-maps-plus](https://extensions.blender.org/add-ons/uv-maps-plus/) | 34434 | GPL-3.0-or-later | 4.2.0+ | none found |
| 142 | Apply modifier with shape keys | `apply_modifiers_with_shape_keys` | [apply-modifiers-with-shape-keys](https://extensions.blender.org/add-ons/apply-modifiers-with-shape-keys/) | 34323 | GPL-3.0-or-later | 4.3.2+ | property groups (attachment not found) |
| 143 | Image Packer | `image_packer` | [image-packer](https://extensions.blender.org/add-ons/image-packer/) | 34272 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images |
| 144 | AmbientCG Material Importer | `ambientcg_material_importer` | [ambientcg-material-importer](https://extensions.blender.org/add-ons/ambientcg-material-importer/) | 34172 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/materials ; permissions: files/network |
| 145 | Commotion | `commotion` | [commotion](https://extensions.blender.org/add-ons/commotion/) | 34055 | GPL-3.0-or-later | 4.4.0+ | props on Scene/WindowManager |
| 146 | ND Primitives | `Non_Destructive_Primitives` | [non-destructive-primitives](https://extensions.blender.org/add-ons/non-destructive-primitives/) | 34041 | GPL-3.0-or-later | 4.2.0 to <5.2.0 | makes libraries/meshes; handlers ; permissions: files |
| 147 | Wiggle Bones | `wiggle_bones` | [wiggle-bones](https://extensions.blender.org/add-ons/wiggle-bones/) | 33925 | GPL-3.0-or-later | 4.5.0+ | props on Object/PoseBone/Scene; handlers |
| 148 | Curve Fitting | `CurveFitting` | [curvefitting](https://extensions.blender.org/add-ons/curvefitting/) | 33429 | GPL-3.0-or-later | 4.2.0+ | none found |
| 149 | You Are Autosave | `you_are_autosave` | [you-are-autosave](https://extensions.blender.org/add-ons/you-are-autosave/) | 33138 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 150 | Light Helper | `LightHepler` | [lighthepler](https://extensions.blender.org/add-ons/lighthepler/) | 33087 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene/WindowManager; node classes; makes collections/materials/meshes/objects; handlers |
| 151 | Collection Manager | `collection_manager` | [collection-manager](https://extensions.blender.org/add-ons/collection-manager/) | 33080 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections; handlers |
| 152 | HiFi Architecture Builder v4.6.7 | `hifi_builder` | [hifi-builder](https://extensions.blender.org/add-ons/hifi-builder/) | 32881 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes actions/armatures/collections/curves/materials/meshes/objects; disk files |
| 153 | Bone Widget | `bone_widget` | [bone-widget](https://extensions.blender.org/add-ons/bone-widget/) | 32632 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes cameras/collections/curves/meshes/node_groups/objects/scenes; disk files ; permissions: files |
| 154 | Wiggle 2: RTX Edition | `wiggle_2` | [wiggle-2](https://extensions.blender.org/add-ons/wiggle-2/) | 32523 | GPL-3.0-or-later | 4.2.0+ | props on Object/PoseBone/Scene/WindowManager; makes actions/meshes/objects; disk files; handlers |
| 155 | Simple Audio Visualizer | `simple_audio_visualizer` | [simple-audio-visualizer](https://extensions.blender.org/add-ons/simple-audio-visualizer/) | 32505 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes actions ; permissions: files |
| 156 | Synchronize Workspaces | `synchronize_workspaces` | [synchronize-workspaces](https://extensions.blender.org/add-ons/synchronize-workspaces/) | 32456 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 157 | DMX | `open_stage_blender_dmx` | [open-stage-blender-dmx](https://extensions.blender.org/add-ons/open-stage-blender-dmx/) | 32256 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes cameras/collections/images/lights/materials/node_groups/objects/texts; disk files; handlers ; permissions: files |
| 158 | Storypencil - Storyboard Tools | `storypencil_storyboard_tools` | [storypencil-storyboard-tools](https://extensions.blender.org/add-ons/storypencil-storyboard-tools/) | 32187 | GPL-3.0-or-later | 4.4.0+ | property groups (attachment not found); handlers |
| 159 | BTracer | `btracer` | [btracer](https://extensions.blender.org/add-ons/btracer/) | 31875 | GPL-2.0-or-later | 4.2.0+ | props on WindowManager; makes collections/curves/materials/objects |
| 160 | Unlooped | `unlooped` | [unlooped](https://extensions.blender.org/add-ons/unlooped/) | 31260 | GPL-3.0-or-later | 4.2.0+ | props on Screen |
| 161 | SMEAR | `SMEAR` | [smear](https://extensions.blender.org/add-ons/smear/) | 30976 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/curves/meshes/objects |
| 162 | Dynamic Brush Menus | `dynamic_brush_menus` | [dynamic-brush-menus](https://extensions.blender.org/add-ons/dynamic-brush-menus/) | 30858 | GPL-2.0-or-later | 4.2.0+ | none found |
| 163 | RigFlex | `RigFlex` | [rigflex](https://extensions.blender.org/add-ons/rigflex/) | 30848 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 164 | Cad_Dimensions | `Cad_measure_extension` | [cad-measure-extension](https://extensions.blender.org/add-ons/cad-measure-extension/) | 30758 | GPL-3.0-or-later | 4.2.0+ | makes libraries/worlds |
| 165 | Maze Generator | `maze_generator` | [maze-generator](https://extensions.blender.org/add-ons/maze-generator/) | 30642 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects |
| 166 | UV_Flatten_Tool | `UV_Flatten_Tool` | [uv-flatten-tool](https://extensions.blender.org/add-ons/uv-flatten-tool/) | 30519 | GPL-3.0-or-later | 4.4.0+ | none found |
| 167 | Material Batch Tools | `matbatchtools` | [matbatchtools](https://extensions.blender.org/add-ons/matbatchtools/) | 30360 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections |
| 168 | SKkeeper | `shapekey_keeper` | [shapekey-keeper](https://extensions.blender.org/add-ons/shapekey-keeper/) | 30016 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 169 | Source Engine Collision Tools | `sourceenginecollisiontools` | [sourceenginecollisiontools](https://extensions.blender.org/add-ons/sourceenginecollisiontools/) | 29865 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/materials; disk files ; permissions: files |
| 170 | Copy Render Settings | `copy_render_settings` | [copy-render-settings](https://extensions.blender.org/add-ons/copy-render-settings/) | 29814 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 171 | Keymesh | `keymesh` | [keymesh](https://extensions.blender.org/add-ons/keymesh/) | 29421 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes collections/curves/hair_curves/meshes/node_groups/pointclouds/volumes; handlers ; permissions: files |
| 172 | Motion Path Pro | `Real_Time_Paths` | [real-time-paths](https://extensions.blender.org/add-ons/real-time-paths/) | 29317 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 173 | Edit Linked Library | `edit_linked_library` | [edit-linked-library](https://extensions.blender.org/add-ons/edit-linked-library/) | 29224 | GPL-2.0-or-later | 4.2.0+ | props on Scene; disk files; handlers |
| 174 | Paint Palettes | `paint_palettes` | [paint-palettes](https://extensions.blender.org/add-ons/paint-palettes/) | 29213 | GPL-2.0-or-later | 4.2.0+ | props on Scene; disk files |
| 175 | Sculpting Extra Meshes + Curve | `sculpting_extra_meshes_curve` | [sculpting-extra-meshes-curve](https://extensions.blender.org/add-ons/sculpting-extra-meshes-curve/) | 28672 | GPL-3.0-or-later | 4.2.0+ | none found |
| 176 | Dimensions and Lines | `dimensions_and_lines` | [dimensions-and-lines](https://extensions.blender.org/add-ons/dimensions-and-lines/) | 28562 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes curves/materials/meshes/objects |
| 177 | Grid Dimensions/网格标注 | `Grid_Dimensions` | [grid-dimensions](https://extensions.blender.org/add-ons/grid-dimensions/) | 28484 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 178 | QuickMenu | `quick_menu` | [quick-menu](https://extensions.blender.org/add-ons/quick-menu/) | 28434 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 179 | PCB 3D Importer | `pcb3d_importer` | [pcb3d-importer](https://extensions.blender.org/add-ons/pcb3d-importer/) | 28387 | GPL-3.0-or-later | 5.1.0 to <5.2.0 | not scanned (archive over 25 MB) ; permissions: files |
| 180 | Icon Viewer | `icon_viewer` | [icon-viewer](https://extensions.blender.org/add-ons/icon-viewer/) | 28343 | GPL-2.0-or-later | 4.2.0+ | none found |
| 181 | 3D Cursor Plus | `cursor_plus` | [cursor-plus](https://extensions.blender.org/add-ons/cursor-plus/) | 28144 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes objects; disk files; handlers ; permissions: files |
| 182 | Pose Shape Keys | `pose_shape_keys` | [pose-shape-keys](https://extensions.blender.org/add-ons/pose-shape-keys/) | 27768 | GPL-3.0-or-later | 5.0.0 to <6.0.0 | props on Mesh; makes objects |
| 183 | Eevee Projectors | `eevee_projectors` | [eevee-projectors](https://extensions.blender.org/add-ons/eevee-projectors/) | 27664 | GPL-3.0-or-later | 4.2.0+ | makes libraries |
| 184 | Substance Textures Importer | `substance_textures_importer` | [substance-textures-importer](https://extensions.blender.org/add-ons/substance-textures-importer/) | 27504 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes images/materials; disk files ; permissions: files |
| 185 | Matalogue | `matalogue` | [matalogue](https://extensions.blender.org/add-ons/matalogue/) | 27420 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes meshes/objects |
| 186 | Export Camera Animation | `export_camera_animation` | [export-camera-animation](https://extensions.blender.org/add-ons/export-camera-animation/) | 27191 | GPL-2.0-or-later | 4.2.0+ | makes cameras/objects; disk files ; permissions: files |
| 187 | Procedural Tiles | `proceduraltiles` | [proceduraltiles](https://extensions.blender.org/add-ons/proceduraltiles/) | 26973 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 188 | Font Selector | `font_selector` | [font-selector](https://extensions.blender.org/add-ons/font-selector/) | 26880 | GPL-3.0-or-later | 5.0.0+ | session props only (WindowManager/Screen/Workspace); makes fonts; disk files; handlers ; permissions: files |
| 189 | Corrective Shape Keys | `corrective_shape_keys` | [corrective-shape-keys](https://extensions.blender.org/add-ons/corrective-shape-keys/) | 26847 | GPL-2.0-or-later | 4.2.0+ | makes objects |
| 190 | CADBase Library | `cadbase_library` | [cadbase-library](https://extensions.blender.org/add-ons/cadbase-library/) | 26549 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes libraries; disk files ; permissions: files/network/clipboard |
| 191 | HAS Paint Layers | `has_paint_layers` | [has-paint-layers](https://extensions.blender.org/add-ons/has-paint-layers/) | 26511 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes images/materials/node_groups/scenes; disk files; handlers ; permissions: files |
| 192 | Assign Shape Keys | `assign_shape_keys` | [assign-shape-keys](https://extensions.blender.org/add-ons/assign-shape-keys/) | 26387 | GPL-2.0-or-later | 4.2.0+ | session props only (WindowManager/Screen/Workspace) |
| 193 | Collada Support | `collada_support` | [collada-support](https://extensions.blender.org/add-ons/collada-support/) | 26315 | GPL-3.0-or-later | 5.0.0+ | node classes; makes cameras/collections/images/lights/materials/meshes/objects; disk files ; permissions: files |
| 194 | Simple Bounce Curve | `simple_bounce_curve` | [simple-bounce-curve](https://extensions.blender.org/add-ons/simple-bounce-curve/) | 26198 | GPL-3.0-or-later | 4.2.0+ | makes curves/objects |
| 195 | Super Duper Batch Exporter | `SuperDuperBatchExporter` | [superduperbatchexporter](https://extensions.blender.org/add-ons/superduperbatchexporter/) | 25936 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes objects; disk files; handlers ; permissions: files |
| 196 | Set Smooth Group | `set_smooth_group` | [set-smooth-group](https://extensions.blender.org/add-ons/set-smooth-group/) | 25770 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 197 | Render Preset | `render_preset` | [render-preset](https://extensions.blender.org/add-ons/render-preset/) | 25705 | GPL-3.0-or-later | 4.2.0+ | session props only (WindowManager/Screen/Workspace); disk files; handlers ; permissions: files |
| 198 | Shading + | `Shadingplus` | [shadingplus](https://extensions.blender.org/add-ons/shadingplus/) | 25690 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) |
| 199 | Lumos | `lumos` | [lumos](https://extensions.blender.org/add-ons/lumos/) | 25453 | GPL-3.0-or-later | 4.2.0+ | props on Light/Object/Scene/WindowManager; makes collections/lights/materials/meshes/objects |
| 200 | Demo Mode | `demo_mode` | [demo-mode](https://extensions.blender.org/add-ons/demo-mode/) | 25412 | GPL-2.0-or-later | 4.2.0+ | makes texts |
| 201 | Bezier Curve Editor | `bezier_curve_editor` | [bezier-curve-editor](https://extensions.blender.org/add-ons/bezier-curve-editor/) | 25341 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; disk files; handlers |
| 202 | My Best Pie Menu Ever | `my_best_pie_menu_ever` | [my-best-pie-menu-ever](https://extensions.blender.org/add-ons/my-best-pie-menu-ever/) | 25313 | GPL-3.0-or-later | 4.3.0+ | props on Scene; makes images/libraries/scenes; disk files; handlers ; permissions: files |
| 203 | Mio3 Copy Weight | `mio3_copy_weight` | [mio3-copy-weight](https://extensions.blender.org/add-ons/mio3-copy-weight/) | 25256 | GPL-3.0-or-later | 5.0.0+ | none found |
| 204 | T3D GN Presets | `t3d_gn_presets` | [t3d-gn-presets](https://extensions.blender.org/add-ons/t3d-gn-presets/) | 25164 | GPL-3.0-or-later | 4.3.0+ | makes libraries ; permissions: files |
| 205 | Curve Generator | `curve_generator` | [curve-generator](https://extensions.blender.org/add-ons/curve-generator/) | 25097 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 206 | Node Annotator | `node_annotator` | [node-annotator](https://extensions.blender.org/add-ons/node-annotator/) | 25069 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes images/texts |
| 207 | Selects all UV islands on one UDIM | `SelectsAllIslandsUDIM` | [selectsallislandsudim](https://extensions.blender.org/add-ons/selectsallislandsudim/) | 24952 | GPL-3.0-or-later | 4.2.0+ | none found |
| 208 | Mio3 Flex | `mio3_flex` | [mio3-flex](https://extensions.blender.org/add-ons/mio3-flex/) | 24911 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 209 | Distribute | `Distribute` | [distribute](https://extensions.blender.org/add-ons/distribute/) | 24826 | GPL-3.0-or-later | 4.2.0+ | none found |
| 210 | Grease Pencil QuickTools_v3 | `QuickTools_v3` | [quicktools-v3](https://extensions.blender.org/add-ons/quicktools-v3/) | 24798 | GPL-3.0-or-later | 4.3.0+ | none found |
| 211 | Lattice Magic | `latticemagic` | [latticemagic](https://extensions.blender.org/add-ons/latticemagic/) | 24698 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/lattices/objects |
| 212 | ViewTools | `viewtools` | [viewtools](https://extensions.blender.org/add-ons/viewtools/) | 24551 | GPL-3.0-or-later | 4.3.0+ | props on WindowManager |
| 213 | Node Group Presets | `node_group_presets` | [node-group-presets](https://extensions.blender.org/add-ons/node-group-presets/) | 24183 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes images/meshes; disk files ; permissions: clipboard |
| 214 | GP Tool Wheel | `grease_pencil_tool_wheel` | [grease-pencil-tool-wheel](https://extensions.blender.org/add-ons/grease-pencil-tool-wheel/) | 24130 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes images; disk files |
| 215 | Drag[en]gine Import/Export | `dragengine_tools` | [dragengine-tools](https://extensions.blender.org/add-ons/dragengine-tools/) | 24078 | GPL-3.0-or-later | 4.2.0+ | props on Action/Armature/Bone/Material/Object/Scene/WindowManager; makes actions/cameras/images/materials/meshes/node_groups/objects/scenes; disk files ; permissions: files |
| 216 | HUE | `more_colors` | [more-colors](https://extensions.blender.org/add-ons/more-colors/) | 24050 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes materials/palettes; handlers |
| 217 | Loopkut | `loopkut` | [loopkut](https://extensions.blender.org/add-ons/loopkut/) | 24037 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); handlers |
| 218 | EasyMesh Batch Exporter | `easymesh_batch_exporter` | [easymesh-batch-exporter](https://extensions.blender.org/add-ons/easymesh-batch-exporter/) | 23980 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/meshes/objects; disk files ; permissions: files |
| 219 | Dynamic Context Menu | `dynamic_context_menu` | [dynamic-context-menu](https://extensions.blender.org/add-ons/dynamic-context-menu/) | 23976 | GPL-2.0-or-later | 4.2.0+ | none found |
| 220 | Flatterer | `flatterer` | [flatterer](https://extensions.blender.org/add-ons/flatterer/) | 23937 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; disk files ; permissions: files |
| 221 | Import Palettes | `import_palettes` | [import-palettes](https://extensions.blender.org/add-ons/import-palettes/) | 23819 | GPL-3.0-or-later | 4.2.0+ | makes palettes ; permissions: files |
| 222 | Bulk Asset Tools | `bulk_asset_tools` | [bulk-asset-tools](https://extensions.blender.org/add-ons/bulk-asset-tools/) | 23599 | GPL-3.0-or-later | 5.0.0+ | disk files ; permissions: files |
| 223 | Sakura Poselib | `sakura_poselib` | [sakura-poselib](https://extensions.blender.org/add-ons/sakura-poselib/) | 23594 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes actions/objects; disk files; handlers ; permissions: files |
| 224 | Improved Node Search | `improved_node_search` | [improved-node-search](https://extensions.blender.org/add-ons/improved-node-search/) | 23582 | GPL-3.0-or-later | 4.2.0+ | node classes; handlers |
| 225 | PieMenu Everywhere | `PieMenu_Everywhere` | [piemenu-everywhere](https://extensions.blender.org/add-ons/piemenu-everywhere/) | 23328 | GPL-3.0-or-later | 4.2.0+ | none found |
| 226 | Import BrushSet | `import_brushset` | [import-brushset](https://extensions.blender.org/add-ons/import-brushset/) | 23317 | GPL-2.0-or-later | 4.2.0 to <4.3.0 | makes images/textures ; permissions: files |
| 227 | PROTO Game Asset Tools | `proto_game_asset_tools` | [proto-game-asset-tools](https://extensions.blender.org/add-ons/proto-game-asset-tools/) | 23317 | GPL-3.0-or-later | 4.2.0 to <5.3.0 | props on Scene; makes actions/scenes; disk files; handlers ; permissions: files/clipboard |
| 228 | Node Quick Maths | `node_quick_maths` | [node-quick-maths](https://extensions.blender.org/add-ons/node-quick-maths/) | 23021 | GPL-3.0-or-later | 4.2.0+ | node classes; makes node_groups |
| 229 | Outliner Model Preview | `outliner_preview` | [outliner-preview](https://extensions.blender.org/add-ons/outliner-preview/) | 22991 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files; handlers |
| 230 | CSV Importer | `csv_importer` | [csv-importer](https://extensions.blender.org/add-ons/csv-importer/) | 22759 | GPL-3.0-or-later | 5.3.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 231 | Auto-tracking | `auto_track` | [auto-track](https://extensions.blender.org/add-ons/auto-track/) | 22598 | GPL-2.0-or-later | 4.2.0+ | none found |
| 232 | Polychase | `polychase` | [polychase](https://extensions.blender.org/add-ons/polychase/) | 22551 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes images; disk files ; permissions: files |
| 233 | GeoNode Shape Keys | `geonode_shapekeys` | [geonode-shapekeys](https://extensions.blender.org/add-ons/geonode-shapekeys/) | 22514 | GPL-3.0-or-later | 5.0.0 to <6.0.0 | property groups (attachment not found); makes collections/libraries/objects ; permissions: files |
| 234 | Bake Shape Keys | `bake_shape_keys` | [bake-shape-keys](https://extensions.blender.org/add-ons/bake-shape-keys/) | 22282 | GPL-3.0-or-later | 4.2.0+ | makes collections |
| 235 | Time Tracker | `time_tracker` | [time-tracker](https://extensions.blender.org/add-ons/time-tracker/) | 22277 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files; handlers ; permissions: files |
| 236 | Enhanced SVG | `enhanced_svg` | [enhanced-svg](https://extensions.blender.org/add-ons/enhanced-svg/) | 22063 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes images/materials/meshes/objects ; permissions: files |
| 237 | Coloraide | `Coloraide` | [coloraide](https://extensions.blender.org/add-ons/coloraide/) | 21988 | GPL-3.0-or-later | 5.0.0+ | props on WindowManager; handlers |
| 238 | 3D Cursors Briefcase | `C3DB` | [c3db](https://extensions.blender.org/add-ons/c3db/) | 21763 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes objects |
| 239 | Scene Information | `scene_information` | [scene-information](https://extensions.blender.org/add-ons/scene-information/) | 21662 | GPL-2.0-or-later | 4.2.0+ | none found |
| 240 | UV Snapper | `UV_Snapper` | [uv-snapper](https://extensions.blender.org/add-ons/uv-snapper/) | 21657 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/materials/meshes/objects |
| 241 | Quick J ( Connect Vertex Path ) | `quickj` | [quickj](https://extensions.blender.org/add-ons/quickj/) | 21640 | GPL-3.0-or-later | 4.2.0+ | none found |
| 242 | Animation Auto Offset | `anim_auto_offset` | [anim-auto-offset](https://extensions.blender.org/add-ons/anim-auto-offset/) | 21574 | GPL-3.0-or-later | 4.4.0+ | props on Scene; handlers |
| 243 | Power Sequencer | `power_sequencer` | [power-sequencer](https://extensions.blender.org/add-ons/power-sequencer/) | 21368 | GPL-3.0-or-later | 4.4.0+ | props on Scene; makes actions; disk files |
| 244 | Import SVG Cuts Directory | `import_files_svg_cuts_directory` | [import-files-svg-cuts-directory](https://extensions.blender.org/add-ons/import-files-svg-cuts-directory/) | 21142 | GPL-3.0-or-later | 4.2.0+ | none found ; permissions: files |
| 245 | Easy Driver | `easy_driver` | [easy-driver](https://extensions.blender.org/add-ons/easy-driver/) | 21105 | GPL-3.0-or-later | 4.2.0 to <5.2.0 | props on Scene; disk files; handlers |
| 246 | X-Ray Selection Tools | `xray_selection_tools` | [xray-selection-tools](https://extensions.blender.org/add-ons/xray-selection-tools/) | 20924 | GPL-3.0-or-later | 5.1.1+ | property groups (attachment not found); makes meshes; handlers |
| 247 | [BAM] AutoMat | `BAM` | [bam](https://extensions.blender.org/add-ons/bam/) | 20869 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes cameras/collections/images/libraries/lights/materials/meshes/objects; disk files; handlers |
| 248 | Node Color Tools Pie | `node_color_tools` | [node-color-tools](https://extensions.blender.org/add-ons/node-color-tools/) | 20865 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 249 | Keyframe Tools | `keyframe_tools_extension` | [keyframe-tools-extension](https://extensions.blender.org/add-ons/keyframe-tools-extension/) | 20822 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 250 | Refine tracking solution | `refine_tracking_solution` | [refine-tracking-solution](https://extensions.blender.org/add-ons/refine-tracking-solution/) | 20792 | GPL-2.0-or-later | 4.2.0+ | props on WindowManager |
| 251 | Section Toolbox | `stb_section_toolbox` | [stb-section-toolbox](https://extensions.blender.org/add-ons/stb-section-toolbox/) | 20771 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/curves/meshes/objects; disk files ; permissions: files |
| 252 | Maze any Mesh | `mesh_maze` | [mesh-maze](https://extensions.blender.org/add-ons/mesh-maze/) | 20614 | GPL-3.0-or-later | 4.2.0+ | none found |
| 253 | Incremental Auto-Save | `incremental_auto_save` | [incremental-auto-save](https://extensions.blender.org/add-ons/incremental-auto-save/) | 20283 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files; handlers ; permissions: files |
| 254 | Copy Object Name to Data | `copy_object_name_to_data` | [copy-object-name-to-data](https://extensions.blender.org/add-ons/copy-object-name-to-data/) | 20220 | GPL-3.0-or-later | 4.2.0+ | none found |
| 255 | OptiPloy: Rig Spawner | `optiploy` | [optiploy](https://extensions.blender.org/add-ons/optiploy/) | 20125 | GPL-3.0-or-later | 4.2.0+ | props on Text/WindowManager; node classes; makes collections/libraries; disk files ; permissions: files |
| 256 | Inset Straight Skeleton | `inset_straight_skeleton` | [inset-straight-skeleton](https://extensions.blender.org/add-ons/inset-straight-skeleton/) | 19883 | GPL-2.0-or-later | 4.2.0+ | none found |
| 257 | Wireframe Color Tools | `Wireframe_Color_Tools` | [wireframe-color-tools](https://extensions.blender.org/add-ons/wireframe-color-tools/) | 19817 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 258 | Node Editor Switcher | `node_editor_switcher` | [node-editor-switcher](https://extensions.blender.org/add-ons/node-editor-switcher/) | 19463 | GPL-3.0-or-later | 4.2.0+ | none found |
| 259 | Face Set Operators | `face_set_operators` | [face-set-operators](https://extensions.blender.org/add-ons/face-set-operators/) | 19371 | GPL-3.0-or-later | 4.2.0+ | makes materials |
| 260 | Blender ID authentication | `blender_id_authentication` | [blender-id-authentication](https://extensions.blender.org/add-ons/blender-id-authentication/) | 19221 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files ; permissions: network |
| 261 | UI Animation Render | `ui_animation_render` | [ui-animation-render](https://extensions.blender.org/add-ons/ui-animation-render/) | 19136 | GPL-2.0-or-later | 4.2.0+ | none found |
| 262 | Auto Active Camera Switcher | `auto_active_camera_switcher` | [auto-active-camera-switcher](https://extensions.blender.org/add-ons/auto-active-camera-switcher/) | 19123 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 263 | GamiFlow | `gamiflow` | [gamiflow](https://extensions.blender.org/add-ons/gamiflow/) | 19112 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes collections/libraries/materials; disk files; handlers ; permissions: files |
| 264 | Vertex Overlap | `vertex_overlap` | [vertex-overlap](https://extensions.blender.org/add-ons/vertex-overlap/) | 18386 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 265 | Surface Psycho | `surfacepsycho` | [surfacepsycho](https://extensions.blender.org/add-ons/surfacepsycho/) | 18360 | GPL-3.0-or-later | 5.2.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 266 | MagicaVoxel VOX format | `blender_magicavoxel` | [blender-magicavoxel](https://extensions.blender.org/add-ons/blender-magicavoxel/) | 18156 | GPL-3.0-or-later, MIT | 4.2.0+ | makes cameras/images/materials/meshes/objects ; permissions: files |
| 267 | the bendybones toolkit | `bbone_Tools` | [bbone-tools](https://extensions.blender.org/add-ons/bbone-tools/) | 18047 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 268 | Mesh Planes Pro | `mesh_planes_pro` | [mesh-planes-pro](https://extensions.blender.org/add-ons/mesh-planes-pro/) | 18032 | GPL-3.0-or-later | 4.2.0+ | props on Material/Object/Scene; node classes; makes images/materials/meshes/node_groups/objects; disk files; handlers ; permissions: files |
| 269 | Nuke Animation Format (.chan) | `nuke_animation_format_chan` | [nuke-animation-format-chan](https://extensions.blender.org/add-ons/nuke-animation-format-chan/) | 18000 | GPL-2.0-or-later | 4.2.0+ | disk files |
| 270 | OpenVAT | `openvat` | [openvat](https://extensions.blender.org/add-ons/openvat/) | 17809 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes cameras/collections/images/libraries/meshes/node_groups/objects; disk files ; permissions: files |
| 271 | Autosave Textures | `textures_autosave` | [textures-autosave](https://extensions.blender.org/add-ons/textures-autosave/) | 17800 | GPL-3.0-or-later | 4.4.0+ | handlers ; permissions: files |
| 272 | szm/首字母 | `node_pinyin` | [node-pinyin](https://extensions.blender.org/add-ons/node-pinyin/) | 17666 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 273 | Wheel-O-Matic | `wheel_o_matic` | [wheel-o-matic](https://extensions.blender.org/add-ons/wheel-o-matic/) | 17487 | GPL-3.0-or-later | 4.2.0+ | props on Object/PoseBone/Scene; makes curves/objects; handlers |
| 274 | Industrial AOV Connector | `Industrial_AOV_Connector` | [industrial-aov-connector](https://extensions.blender.org/add-ons/industrial-aov-connector/) | 17466 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes node_groups; disk files ; permissions: files |
| 275 | FishSim | `FishSim` | [fishsim](https://extensions.blender.org/add-ons/fishsim/) | 17356 | GPL-3.0-or-later | 4.2.0+ | props on Armature/PoseBone/Scene; makes libraries; disk files |
| 276 | Toggle Language | `toggle_language` | [toggle-language](https://extensions.blender.org/add-ons/toggle-language/) | 17132 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 277 | Timeline Buttons | `timeline_buttons` | [timeline-buttons](https://extensions.blender.org/add-ons/timeline-buttons/) | 17024 | GPL-3.0-or-later | 4.2.0+ | none found |
| 278 | IK-FK Snapping Tool | `ik_fk_snapping_tool` | [ik-fk-snapping-tool](https://extensions.blender.org/add-ons/ik-fk-snapping-tool/) | 16944 | GPL-3.0-or-later | 4.2.0+ | none found |
| 279 | Atomic Blender Cluster | `atomic_blender_cluster` | [atomic-blender-cluster](https://extensions.blender.org/add-ons/atomic-blender-cluster/) | 16828 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/materials/meshes/objects |
| 280 | Fast Language Switch | `fls_blcn` | [fls-blcn](https://extensions.blender.org/add-ons/fls-blcn/) | 16808 | GPL-2.0-or-later | 4.2.0+ | disk files |
| 281 | Armature Pie | `armature_pie` | [armature-pie](https://extensions.blender.org/add-ons/armature-pie/) | 16731 | GPL-3.0-or-later | 4.2.0+ | props on Armature/Scene; disk files |
| 282 | Export Pointcache Format(.pc2) | `export_pointcache_formatpc2` | [export-pointcache-formatpc2](https://extensions.blender.org/add-ons/export-pointcache-formatpc2/) | 16697 | GPL-2.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 283 | Game Tools | `blender_game_tools` | [blender-game-tools](https://extensions.blender.org/add-ons/blender-game-tools/) | 16572 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/images/materials/meshes/node_groups/objects/scenes; disk files |
| 284 | ASCII Scene Export (.ase) | `io_scene_ase` | [io-scene-ase](https://extensions.blender.org/add-ons/io-scene-ase/) | 16557 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes meshes/objects; disk files ; permissions: files |
| 285 | K-Tools: Sync \| Lock Viewport | `k_tools_view_sync` | [k-tools-view-sync](https://extensions.blender.org/add-ons/k-tools-view-sync/) | 16534 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; handlers |
| 286 | Group input helper(节点组输入助手) | `group_input_helper` | [group-input-helper](https://extensions.blender.org/add-ons/group-input-helper/) | 16521 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 287 | Mesh2Rig | `Mesh2Rig` | [mesh2rig](https://extensions.blender.org/add-ons/mesh2rig/) | 16509 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes armatures/objects |
| 288 | Node Attribute List(节点属性列表) | `named_attribute_list` | [named-attribute-list](https://extensions.blender.org/add-ons/named-attribute-list/) | 16462 | GPL-3.0-or-later | 4.2.0+ | none found |
| 289 | Maya Pivot | `maya_pivot` | [maya-pivot](https://extensions.blender.org/add-ons/maya-pivot/) | 16433 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 290 | Lattice Helper | `lattice_helper` | [lattice-helper](https://extensions.blender.org/add-ons/lattice-helper/) | 16424 | GPL-3.0-or-later | 4.2.0+ | makes lattices/objects |
| 291 | Object Color Rules | `object_color_rules` | [object-color-rules](https://extensions.blender.org/add-ons/object-color-rules/) | 16375 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 292 | Modifier Stack Manager | `modifer_stack_manager` | [modifer-stack-manager](https://extensions.blender.org/add-ons/modifer-stack-manager/) | 16241 | GPL-3.0-or-later | 4.2.0+ | props on Object |
| 293 | Sequenced Bake | `sequenced_bake` | [sequenced-bake](https://extensions.blender.org/add-ons/sequenced-bake/) | 16190 | GPL-3.0-or-later | 5.0.0+ | props on Scene; node classes; makes images/materials/meshes/node_groups/objects; disk files ; permissions: files |
| 294 | Remove Static FCurves | `remove_static_fcurves` | [remove-static-fcurves](https://extensions.blender.org/add-ons/remove-static-fcurves/) | 16136 | GPL-3.0-or-later | 4.2.0+ | none found |
| 295 | Strange Attractors | `strange_attractors` | [strange-attractors](https://extensions.blender.org/add-ons/strange-attractors/) | 16056 | GPL-2.0-or-later | 4.2.0+ | makes curves/objects |
| 296 | Microscopy Nodes | `microscopynodes` | [microscopynodes](https://extensions.blender.org/add-ons/microscopynodes/) | 15952 | GPL-3.0-or-later | 5.2.0+ | not scanned (archive over 25 MB) ; permissions: files/network |
| 297 | Fractal Family | `fractal_family` | [fractal-family](https://extensions.blender.org/add-ons/fractal-family/) | 15744 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes cameras/curves/objects; handlers |
| 298 | Solid Boot | `solid_boot` | [solid-boot](https://extensions.blender.org/add-ons/solid-boot/) | 15735 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 299 | AutoTrack | `siemen_lens_blender_autotrack` | [siemen-lens-blender-autotrack](https://extensions.blender.org/add-ons/siemen-lens-blender-autotrack/) | 15621 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes cameras/images/materials/node_groups/objects |
| 300 | B Onion Skin | `b_onion_skin` | [b-onion-skin](https://extensions.blender.org/add-ons/b-onion-skin/) | 15489 | GPL-3.0-or-later | 5.2.0+ | props on Object/Scene; handlers |
| 301 | Asset Browser: Capture Thumbnail from Viewport | `capture_thumbnails_from_viewport` | [capture-thumbnails-from-viewport](https://extensions.blender.org/add-ons/capture-thumbnails-from-viewport/) | 15465 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager ; permissions: files |
| 302 | NS Toolkit - Mesh Cleanup Pro | `ns_toolkit_mesh_cleanup_pro` | [ns-toolkit-mesh-cleanup-pro](https://extensions.blender.org/add-ons/ns-toolkit-mesh-cleanup-pro/) | 15322 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 303 | Align 2 Custom | `align2custom` | [align2custom](https://extensions.blender.org/add-ons/align2custom/) | 15290 | GPL-3.0-or-later | 4.2.0+ | none found |
| 304 | Add-on Profiler | `AddonProfiler` | [addonprofiler](https://extensions.blender.org/add-ons/addonprofiler/) | 15266 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager ; permissions: files |
| 305 | Is key Free | `is_key_free` | [is-key-free](https://extensions.blender.org/add-ons/is-key-free/) | 15187 | GPL-2.0-or-later | 4.2.0+ | props on Scene; makes texts; disk files |
| 306 | Image to Mat | `shiva_img2mat` | [shiva-img2mat](https://extensions.blender.org/add-ons/shiva-img2mat/) | 15136 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/materials |
| 307 | Camerafly | `camerafly` | [camerafly](https://extensions.blender.org/add-ons/camerafly/) | 15123 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager |
| 308 | Quick Catalogs ( Asset Browser ) | `QuickCatalogs` | [quickcatalogs](https://extensions.blender.org/add-ons/quickcatalogs/) | 15092 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 309 | Fill Mesh | `fill_mesh` | [fill-mesh](https://extensions.blender.org/add-ons/fill-mesh/) | 15083 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 310 | Modal Lattice Resolution | `Modal_lattice_resolution` | [modal-lattice-resolution](https://extensions.blender.org/add-ons/modal-lattice-resolution/) | 15031 | GPL-3.0-or-later | 4.2.0+ | makes lattices/objects |
| 311 | Import Paint Brushes | `import_paint_brush` | [import-paint-brush](https://extensions.blender.org/add-ons/import-paint-brush/) | 15021 | GPL-3.0-or-later | 4.2.0+ | makes brushes/images/materials/textures; disk files ; permissions: files |
| 312 | ProjectionNode from Camera | `y_projectionnode_form_camera_f1` | [y-projectionnode-form-camera-f1](https://extensions.blender.org/add-ons/y-projectionnode-form-camera-f1/) | 15018 | GPL-2.0-or-later | 4.2.0+ | makes node_groups/objects |
| 313 | Ramp Generator | `ramp_generator` | [ramp-generator](https://extensions.blender.org/add-ons/ramp-generator/) | 15018 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images |
| 314 | SCO EdgeWise | `sco_edgewise` | [sco-edgewise](https://extensions.blender.org/add-ons/sco-edgewise/) | 14975 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 315 | Import Pixel Art | `io_import_pixelart` | [io-import-pixelart](https://extensions.blender.org/add-ons/io-import-pixelart/) | 14949 | GPL-3.0-or-later | 4.2.0+ | makes images ; permissions: files |
| 316 | img2mat_pro | `img2mat_pro` | [img2mat-pro](https://extensions.blender.org/add-ons/img2mat-pro/) | 14919 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/curves/materials/meshes/objects/palettes/texts; disk files |
| 317 | Passpartout Slider | `passpartout_slider` | [passpartout-slider](https://extensions.blender.org/add-ons/passpartout-slider/) | 14903 | GPL-3.0-or-later | 4.2.0+ | none found |
| 318 | Bone Animation Copy Tool | `Bone_Animation_Copy_Tool` | [bone-animation-copy-tool](https://extensions.blender.org/add-ons/bone-animation-copy-tool/) | 14851 | GPL-3.0-or-later | 4.2.0+ | props on Armature/Scene |
| 319 | Duplication Tool | `Duplication_Tool_addon` | [duplication-tool-addon](https://extensions.blender.org/add-ons/duplication-tool-addon/) | 14683 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 320 | FakeBones | `FakeBones` | [fakebones](https://extensions.blender.org/add-ons/fakebones/) | 14613 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/objects |
| 321 | HeadsUp Warnings | `headsup_warnings` | [headsup-warnings](https://extensions.blender.org/add-ons/headsup-warnings/) | 14508 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers ; permissions: files |
| 322 | Render Overscan | `render_overscan` | [render-overscan](https://extensions.blender.org/add-ons/render-overscan/) | 14465 | GPL-3.0-or-later | 5.0.0+ | props on Scene |
| 323 | Cameraide | `cameraide_settings` | [cameraide-settings](https://extensions.blender.org/add-ons/cameraide-settings/) | 14325 | GPL-3.0-or-later | 4.3.0+ | props on Camera; handlers |
| 324 | CAD2Cube — DXF Importer | `cad2cube` | [cad2cube](https://extensions.blender.org/add-ons/cad2cube/) | 14307 | GPL-3.0-or-later | 4.2.0+ | makes collections/curves/materials/meshes/objects ; permissions: files |
| 325 | Keyframe Visibility | `keyframe_visibility` | [keyframe-visibility](https://extensions.blender.org/add-ons/keyframe-visibility/) | 14277 | GPL-3.0-or-later | 4.2.0+ | none found |
| 326 | Data-Block Utilities | `datablock_utils` | [datablock-utils](https://extensions.blender.org/add-ons/datablock-utils/) | 14136 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 327 | Forts Map Importer | `forts_map` | [forts-map](https://extensions.blender.org/add-ons/forts-map/) | 14029 | GPL-3.0-or-later | 4.2.0+ | makes collections/images/materials/meshes/objects; disk files |
| 328 | Math Vis (Console) | `math_vis_console` | [math-vis-console](https://extensions.blender.org/add-ons/math-vis-console/) | 14011 | GPL-2.0-or-later | 4.2.0+ | props on WindowManager |
| 329 | Embroidery Importer | `embroidery_importer` | [embroidery-importer](https://extensions.blender.org/add-ons/embroidery-importer/) | 13971 | GPL-3.0-or-later | 4.2.0+ | makes collections/materials/node_groups ; permissions: files |
| 330 | Randomize_Bones_Pose | `Randomize_Bones_Pose` | [randomize-bones-pose](https://extensions.blender.org/add-ons/randomize-bones-pose/) | 13925 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 331 | Multiuser | `multi_user` | [multi-user](https://extensions.blender.org/add-ons/multi-user/) | 13838 | GPL-3.0-or-later | 4.5.0+ | props on WindowManager; node classes; makes actions/armatures/cameras/collections/curves/fonts/grease_pencils/grease_pencils_v3; disk files; handlers ; permissions: network |
| 332 | Bone and Vertex Group Merge | `org_tayou_bone_vertex_group_merge` | [org-tayou-bone-vertex-group-merge](https://extensions.blender.org/add-ons/org-tayou-bone-vertex-group-merge/) | 13782 | GPL-3.0-or-later | 4.2.0+ | none found |
| 333 | Two-Point Perspective | `two_point_perspective` | [two-point-perspective](https://extensions.blender.org/add-ons/two-point-perspective/) | 13659 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes objects |
| 334 | Add Positive Cube | `add_positive_cube` | [add-positive-cube](https://extensions.blender.org/add-ons/add-positive-cube/) | 13641 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects |
| 335 | Game Asset Optimizer | `asset_optimizer` | [asset-optimizer](https://extensions.blender.org/add-ons/asset-optimizer/) | 13625 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/objects; disk files ; permissions: files |
| 336 | Edit Operator Source | `edit_operator_source` | [edit-operator-source](https://extensions.blender.org/add-ons/edit-operator-source/) | 13584 | GPL-2.0-or-later | 4.2.0+ | props on Scene |
| 337 | MMGpy - Mesh Remeshing | `mmgpy` | [mmgpy](https://extensions.blender.org/add-ons/mmgpy/) | 13584 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes materials/meshes/objects; disk files |
| 338 | GP Tween (c) | `gp_tween` | [gp-tween](https://extensions.blender.org/add-ons/gp-tween/) | 13422 | GPL-3.0-or-later | 4.3.0+ | props on Scene ; permissions: files/clipboard |
| 339 | Simple Gcode Importer | `simple_gcode_importer` | [simple-gcode-importer](https://extensions.blender.org/add-ons/simple-gcode-importer/) | 13242 | GPL-3.0-or-later | 4.2.0+ | makes curves/materials/objects |
| 340 | Node Note/节点随记 | `node_note` | [node-note](https://extensions.blender.org/add-ons/node-note/) | 13108 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) ; permissions: files/clipboard |
| 341 | Path Actions | `SB_path_actions` | [sb-path-actions](https://extensions.blender.org/add-ons/sb-path-actions/) | 13030 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes libraries; disk files ; permissions: files/clipboard |
| 342 | PolyZamboni | `polyzamboni` | [polyzamboni](https://extensions.blender.org/add-ons/polyzamboni/) | 12966 | GPL-3.0-or-later | 5.1.0+ | props on Mesh/WindowManager; makes images; disk files; handlers ; permissions: files |
| 343 | Scene/View/Workspace Switcher | `Scene_ViewLayer_Switcher` | [scene-viewlayer-switcher](https://extensions.blender.org/add-ons/scene-viewlayer-switcher/) | 12952 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager |
| 344 | Custom Templates | `custom_templates` | [custom-templates](https://extensions.blender.org/add-ons/custom-templates/) | 12890 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes libraries; disk files ; permissions: files |
| 345 | Filter_Channels | `CV_Filter_Channels` | [cv-filter-channels](https://extensions.blender.org/add-ons/cv-filter-channels/) | 12887 | GPL-3.0-or-later | 4.2.0+ | none found |
| 346 | Grease Mesh | `grease_mesh` | [grease-mesh](https://extensions.blender.org/add-ons/grease-mesh/) | 12884 | GPL-3.0-or-later | 4.2.0+ | node classes; makes curves/materials/meshes/node_groups/objects |
| 347 | ShapeKey Copy | `copyshapekeys` | [copyshapekeys](https://extensions.blender.org/add-ons/copyshapekeys/) | 12880 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes actions |
| 348 | Import .PSD as Mesh Planes | `import_psd_as_mesh_planes` | [import-psd-as-mesh-planes](https://extensions.blender.org/add-ons/import-psd-as-mesh-planes/) | 12880 | GPL-3.0-or-later | 4.2.0+ | makes collections/images/materials/meshes/node_groups/objects |
| 349 | Visibility Check | `k_tools_visibility_check` | [k-tools-visibility-check](https://extensions.blender.org/add-ons/k-tools-visibility-check/) | 12878 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 350 | Fire Ray | `fireray` | [fireray](https://extensions.blender.org/add-ons/fireray/) | 12872 | GPL-3.0-or-later | 4.2.0+ | makes curves/images/objects |
| 351 | Pattern Collections | `pattern_collections` | [pattern-collections](https://extensions.blender.org/add-ons/pattern-collections/) | 12846 | GPL-3.0-or-later | 4.2.0 to <5.0.0 | props on Collection; disk files ; permissions: files |
| 352 | Auto Sync Object Data Names | `auto_sync_object_data_names` | [auto-sync-object-data-names](https://extensions.blender.org/add-ons/auto-sync-object-data-names/) | 12804 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 353 | Animation Transform Offset | `animation_transform_offset` | [animation-transform-offset](https://extensions.blender.org/add-ons/animation-transform-offset/) | 12780 | GPL-3.0-or-later | 4.3.2+ | none found |
| 354 | New Object From Selected Geometry | `new_object_from_selected_geometry` | [new-object-from-selected-geometry](https://extensions.blender.org/add-ons/new-object-from-selected-geometry/) | 12751 | GPL-3.0-or-later | 4.2.0+ | makes objects |
| 355 | Copy/Paste Nodes | `copy_paste_nodes` | [copy-paste-nodes](https://extensions.blender.org/add-ons/copy-paste-nodes/) | 12747 | GPL-3.0-or-later | 4.5.0+ | makes node_groups; disk files ; permissions: clipboard |
| 356 | Typst Importer | `typst_importer` | [typst-importer](https://extensions.blender.org/add-ons/typst-importer/) | 12669 | GPL-3.0-or-later | 5.3.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 357 | Path Maker | `blender_path_maker` | [blender-path-maker](https://extensions.blender.org/add-ons/blender-path-maker/) | 12656 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 358 | PBSU 3D Studio (.3ds) | `pbsu_addon_3ds` | [pbsu-addon-3ds](https://extensions.blender.org/add-ons/pbsu-addon-3ds/) | 12615 | GPL-3.0-or-later | 4.2.0+ | makes cameras/collections/lights/materials/meshes/objects/worlds; disk files ; permissions: files |
| 359 | Render Multiple Instances | `render_multiple_instances` | [render-multiple-instances](https://extensions.blender.org/add-ons/render-multiple-instances/) | 12549 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 360 | Camera Viewer | `camera_viewer` | [camera-viewer](https://extensions.blender.org/add-ons/camera-viewer/) | 12428 | GPL-3.0-or-later | 4.4.0+ | props on Scene/Screen; handlers |
| 361 | Scene MVR (.mvr) and GDTF (.gdtf) | `io_scene_mvr` | [io-scene-mvr](https://extensions.blender.org/add-ons/io-scene-mvr/) | 12292 | GPL-3.0-or-later | 4.2.0+ | makes cameras/collections/images/materials/objects; disk files ; permissions: files |
| 362 | Unity Rig | `unity_rig` | [unity-rig](https://extensions.blender.org/add-ons/unity-rig/) | 12260 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes armatures/collections/meshes/objects; disk files |
| 363 | Select panel | `select_panel_xdanic` | [select-panel-xdanic](https://extensions.blender.org/add-ons/select-panel-xdanic/) | 12209 | GPL-2.0 | 4.2.0+ | none found |
| 364 | Property Chart | `property_chart` | [property-chart](https://extensions.blender.org/add-ons/property-chart/) | 12176 | GPL-2.0-or-later | 4.2.0+ | none found |
| 365 | Vertex Group Assistant | `vertex_group_assistant` | [vertex-group-assistant](https://extensions.blender.org/add-ons/vertex-group-assistant/) | 12153 | GPL-3.0-or-later | 4.2.0+ | none found |
| 366 | World Apply | `world_apply` | [world-apply](https://extensions.blender.org/add-ons/world-apply/) | 12116 | GPL-3.0-or-later | 4.2.0+ | makes images/worlds; disk files ; permissions: files |
| 367 | Auto Switch Theme | `auto_switch_theme` | [auto-switch-theme](https://extensions.blender.org/add-ons/auto-switch-theme/) | 12110 | GPL-2.0-or-later | 4.2.0+ | handlers ; permissions: files |
| 368 | Add Airfoil | `add_airfoil` | [add-airfoil](https://extensions.blender.org/add-ons/add-airfoil/) | 12017 | GPL-2.0-or-later | 4.2.0+ | makes meshes |
| 369 | Skin Mesh To Bone | `skin_mesh_to_bone` | [skin-mesh-to-bone](https://extensions.blender.org/add-ons/skin-mesh-to-bone/) | 11969 | GPL-3.0-or-later | 4.2.0+ | none found |
| 370 | Custom Output Path | `custom_output_path` | [custom-output-path](https://extensions.blender.org/add-ons/custom-output-path/) | 11930 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes node_groups; handlers |
| 371 | YB Animator Tool | `YB_Animator_Tool` | [yb-animator-tool](https://extensions.blender.org/add-ons/yb-animator-tool/) | 11905 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 372 | Strip Array | `strip_array` | [strip-array](https://extensions.blender.org/add-ons/strip-array/) | 11902 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found) |
| 373 | Rectangle Tools | `SHIRAKUMO_rectangle_tools` | [shirakumo-rectangle-tools](https://extensions.blender.org/add-ons/shirakumo-rectangle-tools/) | 11876 | GPL-3.0-or-later, Zlib | 4.2.0+ | none found |
| 374 | Glare Node Controller | `glare_node_controller` | [glare-node-controller](https://extensions.blender.org/add-ons/glare-node-controller/) | 11871 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 375 | Tiny Backup | `tiny_backup` | [tiny-backup](https://extensions.blender.org/add-ons/tiny-backup/) | 11870 | GPL-2.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 376 | Shutdown after render | `shutdown_after_render` | [shutdown-after-render](https://extensions.blender.org/add-ons/shutdown-after-render/) | 11863 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 377 | ShapeKeySwapper | `shape_key_swapper_extension` | [shape-key-swapper-extension](https://extensions.blender.org/add-ons/shape-key-swapper-extension/) | 11693 | GPL-2.0-or-later | 4.2.0+ | none found |
| 378 | Camera Aspect Ratio Guides | `camera_aspect_ratio_guides` | [camera-aspect-ratio-guides](https://extensions.blender.org/add-ons/camera-aspect-ratio-guides/) | 11682 | GPL-3.0-or-later | 5.0.0 to <5.5.0 | props on Camera/Scene; makes images/node_groups; disk files ; permissions: files |
| 379 | Timelapse | `Timelapse_extension` | [timelapse-extension](https://extensions.blender.org/add-ons/timelapse-extension/) | 11634 | GPL-3.0-or-later | 4.5.1+ | disk files ; permissions: files |
| 380 | Quick Character Selector | `Quick_Character_Selector` | [quick-character-selector](https://extensions.blender.org/add-ons/quick-character-selector/) | 11559 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 381 | Autokey Highlight | `autokey_highlight` | [autokey-highlight](https://extensions.blender.org/add-ons/autokey-highlight/) | 11407 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 382 | Bone Eyedropper | `bone_eyedropper` | [bone-eyedropper](https://extensions.blender.org/add-ons/bone-eyedropper/) | 11401 | GPL-3.0-or-later | 4.2.0+ | makes libraries/meshes/objects ; permissions: files/clipboard |
| 383 | Save with Versioning | `save_with_versioning` | [save-with-versioning](https://extensions.blender.org/add-ons/save-with-versioning/) | 11387 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files; handlers ; permissions: files |
| 384 | Action to Scene Range | `action_to_scene_range` | [action-to-scene-range](https://extensions.blender.org/add-ons/action-to-scene-range/) | 11325 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 385 | Geo Nodes Guide | `geo_nodes_guide` | [geo-nodes-guide](https://extensions.blender.org/add-ons/geo-nodes-guide/) | 11317 | GPL-3.0-or-later | 5.0.0+ | disk files |
| 386 | Surface Diagnostics | `surface_diagnostics` | [surface-diagnostics](https://extensions.blender.org/add-ons/surface-diagnostics/) | 11241 | GPL-3.0-or-later | 4.5.0+ | props on Object/Scene; makes libraries/meshes/objects |
| 387 | Paper Anime Render Helper | `Paperzhu_animehelper_extension` | [paperzhu-animehelper-extension](https://extensions.blender.org/add-ons/paperzhu-animehelper-extension/) | 11229 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes images/materials/node_groups/worlds ; permissions: files |
| 388 | Multiple Camera Render | `multiple_camera_render` | [multiple-camera-render](https://extensions.blender.org/add-ons/multiple-camera-render/) | 11211 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); handlers ; permissions: files |
| 389 | Easeit | `easeit` | [easeit](https://extensions.blender.org/add-ons/easeit/) | 11198 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 390 | Dimensions | `dimensions` | [dimensions](https://extensions.blender.org/add-ons/dimensions/) | 11137 | GPL-3.0-or-later | 5.1.0+ | props on Object/Scene; makes collections/curves/fonts/grease_pencils/images/materials/meshes/objects; disk files; handlers |
| 391 | Make Planar Faces Plus | `MakePlanarFacesPlus` | [makeplanarfacesplus](https://extensions.blender.org/add-ons/makeplanarfacesplus/) | 11108 | GPL-3.0-or-later | 5.1.0+ | none found |
| 392 | Pohlke | `pohlke` | [pohlke](https://extensions.blender.org/add-ons/pohlke/) | 11066 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes texts; handlers |
| 393 | Dynamic Parent | `dynamic_parent` | [dynamic-parent](https://extensions.blender.org/add-ons/dynamic-parent/) | 10983 | GPL-3.0-or-later | 5.0.0+ | none found |
| 394 | Persian type | `persiantype` | [persiantype](https://extensions.blender.org/add-ons/persiantype/) | 10981 | GPL-3.0-or-later | 5.3.0+ | props on Scene; makes curves/fonts/objects |
| 395 | Convert Rotation Mode | `convert_rotation_mode` | [convert-rotation-mode](https://extensions.blender.org/add-ons/convert-rotation-mode/) | 10960 | GPL-3.0-or-later | 4.5.0 to <5.3.0 | props on Scene ; permissions: clipboard |
| 396 | Simple Camera Match | `simple_camera_match` | [simple-camera-match](https://extensions.blender.org/add-ons/simple-camera-match/) | 10953 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 397 | SRTM Terrain Importer | `srtm_terrain_importer` | [srtm-terrain-importer](https://extensions.blender.org/add-ons/srtm-terrain-importer/) | 10947 | GPL-3.0-or-later | 4.2.0+ | makes images/materials ; permissions: files |
| 398 | DEMoCap Tools | `democap_tools` | [democap-tools](https://extensions.blender.org/add-ons/democap-tools/) | 10927 | GPL-3.0-or-later | 4.2.0+ | session props only (WindowManager/Screen/Workspace); disk files; handlers ; permissions: files/network |
| 399 | Bone Aligner | `Bone_Aligner` | [bone-aligner](https://extensions.blender.org/add-ons/bone-aligner/) | 10913 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 400 | Quick Export | `quick_export_extension` | [quick-export-extension](https://extensions.blender.org/add-ons/quick-export-extension/) | 10906 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 401 | Grid Layout | `Grid_Layout` | [grid-layout](https://extensions.blender.org/add-ons/grid-layout/) | 10906 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 402 | Viewport stabilizer | `Viewport_stabilizer` | [viewport-stabilizer](https://extensions.blender.org/add-ons/viewport-stabilizer/) | 10900 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes objects |
| 403 | Motion inspector | `motion_inspector` | [motion-inspector](https://extensions.blender.org/add-ons/motion-inspector/) | 10890 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 404 | MaterialHelper | `MaterialHelper` | [materialhelper](https://extensions.blender.org/add-ons/materialhelper/) | 10862 | GPL-3.0-or-later | 4.5.0+ | props on Scene; node classes; makes images/libraries/materials; disk files; handlers ; permissions: files |
| 405 | Node Peek | `node_peek` | [node-peek](https://extensions.blender.org/add-ons/node-peek/) | 10823 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes cameras/images/libraries/lights/meshes/objects/scenes/worlds; disk files; handlers ; permissions: files |
| 406 | Custom Grid Scales | `Custom_Grid_Scales` | [custom-grid-scales](https://extensions.blender.org/add-ons/custom-grid-scales/) | 10759 | GPL-3.0-or-later | 4.2.1+ | props on Scene |
| 407 | Quick Resolution Setup | `quick_resolution_setup` | [quick-resolution-setup](https://extensions.blender.org/add-ons/quick-resolution-setup/) | 10739 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 408 | Origin_move_like_maya (Press D) | `Origin_move_like_maya` | [origin-move-like-maya](https://extensions.blender.org/add-ons/origin-move-like-maya/) | 10657 | GPL-3.0-or-later | 4.2.0+ | none found |
| 409 | LiveryHelper | `livery_helper` | [livery-helper](https://extensions.blender.org/add-ons/livery-helper/) | 10620 | MIT | 4.2.0+ | props on Scene; makes images/materials/node_groups ; permissions: files |
| 410 | STEPper Reborn | `stepper_reborn` | [stepper-reborn](https://extensions.blender.org/add-ons/stepper-reborn/) | 10559 | GPL-3.0-or-later | 5.1.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 411 | Sprite Sheet Maker | `sprite_sheet_maker` | [sprite-sheet-maker](https://extensions.blender.org/add-ons/sprite-sheet-maker/) | 10532 | GPL-3.0-or-later | 5.1.0+ | property groups (attachment not found); makes cameras/images/libraries/materials/objects; disk files; handlers |
| 412 | OWM Import | `io_scene_owm` | [io-scene-owm](https://extensions.blender.org/add-ons/io-scene-owm/) | 10507 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes actions/armatures/collections/images/libraries/lights/materials/meshes; disk files ; permissions: files |
| 413 | Find Bad Tracks | `find_bad_tracks` | [find-bad-tracks](https://extensions.blender.org/add-ons/find-bad-tracks/) | 10491 | GPL-2.0-or-later | 4.2.0+ | props on MovieClip |
| 414 | Import Export Skin Weights | `import_export_skin_weights` | [import-export-skin-weights](https://extensions.blender.org/add-ons/import-export-skin-weights/) | 10437 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 415 | Asset Library Tools | `asset_library_tools` | [asset-library-tools](https://extensions.blender.org/add-ons/asset-library-tools/) | 10369 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 416 | PAWS: Bakery | `paws_bakery` | [paws-bakery](https://extensions.blender.org/add-ons/paws-bakery/) | 10368 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes collections/images/libraries/scenes |
| 417 | Bake Instance Animation (烘焙几何节点实例动画) | `bake_instance_animation` | [bake-instance-animation](https://extensions.blender.org/add-ons/bake-instance-animation/) | 10358 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/objects |
| 418 | Spreadsheet Import | `spreadsheet_import` | [spreadsheet-import](https://extensions.blender.org/add-ons/spreadsheet-import/) | 10289 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes meshes/objects ; permissions: files |
| 419 | Analysis Toolkit | `Analysis_Toolkit` | [analysis-toolkit](https://extensions.blender.org/add-ons/analysis-toolkit/) | 10237 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/images/materials/node_groups/scenes; disk files; handlers |
| 420 | Open Linked | `open_linked` | [open-linked](https://extensions.blender.org/add-ons/open-linked/) | 10198 | GPL-3.0-or-later | 4.2.0+ | none found ; permissions: files |
| 421 | Control Render Regions | `Control_Render_Regions` | [control-render-regions](https://extensions.blender.org/add-ons/control-render-regions/) | 10141 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files ; permissions: files |
| 422 | CAD Sketcher | `CAD_Sketcher` | [cad-sketcher](https://extensions.blender.org/add-ons/cad-sketcher/) | 10098 | GPL-3.0-or-later | 5.0.0+ | props on Object/Scene/WindowManager; node classes; makes collections/hair_curves/meshes/node_groups/objects; disk files |
| 423 | Topology Doctor | `topology_doctor` | [topology-doctor](https://extensions.blender.org/add-ons/topology-doctor/) | 10088 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: clipboard |
| 424 | Texture Mixer | `texture_mixer` | [texture-mixer](https://extensions.blender.org/add-ons/texture-mixer/) | 10074 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); node classes; makes images/libraries/materials/textures; disk files |
| 425 | Toggle Socket Visibility | `toggle_socket_visibility` | [toggle-socket-visibility](https://extensions.blender.org/add-ons/toggle-socket-visibility/) | 10068 | GPL-3.0-or-later | 4.2.0+ | none found |
| 426 | Auto Wrinkle Map | `auto_wrinkle_map` | [auto-wrinkle-map](https://extensions.blender.org/add-ons/auto-wrinkle-map/) | 10025 | GPL-3.0-or-later | 4.4.0+ | props on Object/Scene; makes node_groups |
| 427 | Merge NLA Strips | `NLATools` | [nlatools](https://extensions.blender.org/add-ons/nlatools/) | 9954 | GPL-3.0-or-later | 4.2.0+ | makes actions |
| 428 | Quick Asset Manager | `Quick_Asset_Saver` | [quick-asset-saver](https://extensions.blender.org/add-ons/quick-asset-saver/) | 9933 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; node classes; makes libraries/node_groups; disk files ; permissions: files |
| 429 | Batch Import Images to Brushes | `batch_import_images_to_brushes` | [batch-import-images-to-brushes](https://extensions.blender.org/add-ons/batch-import-images-to-brushes/) | 9879 | GPL-3.0-or-later | 4.4.0+ | props on Scene; makes brushes/images/textures |
| 430 | Govie Tools | `govietools` | [govietools](https://extensions.blender.org/add-ons/govietools/) | 9819 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes collections/objects; disk files ; permissions: files |
| 431 | Color Randomizer | `color_randomizer` | [color-randomizer](https://extensions.blender.org/add-ons/color-randomizer/) | 9792 | GPL-3.0-or-later | 4.2.0+ | props on Object |
| 432 | WFC 3D Generator | `wfc_3d_generator` | [wfc-3d-generator](https://extensions.blender.org/add-ons/wfc-3d-generator/) | 9781 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/node_groups/objects; disk files; handlers ; permissions: files |
| 433 | Cake_Particles | `Cake_Particles` | [cake-particles](https://extensions.blender.org/add-ons/cake-particles/) | 9777 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/objects; disk files |
| 434 | Circular Stacker | `circular_stacker` | [circular-stacker](https://extensions.blender.org/add-ons/circular-stacker/) | 9771 | GPL-3.0-or-later | 4.2.0+ | none found |
| 435 | Light It Up | `light_it_up` | [light-it-up](https://extensions.blender.org/add-ons/light-it-up/) | 9753 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes cameras/collections/lights/objects; disk files ; permissions: files |
| 436 | Batch Material Helper | `Batch_Material_Helper` | [batch-material-helper](https://extensions.blender.org/add-ons/batch-material-helper/) | 9657 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 437 | Keyframe selected | `keyframe_selected` | [keyframe-selected](https://extensions.blender.org/add-ons/keyframe-selected/) | 9602 | GPL-3.0-or-later | 4.4.0+ | handlers |
| 438 | Blockout | `Blockout` | [blockout](https://extensions.blender.org/add-ons/blockout/) | 9594 | GPL-3.0-or-later | 4.5.0+ | props on Scene; node classes; makes collections/libraries/meshes/objects ; permissions: files |
| 439 | Shape Key Mirror Plus | `shape_key_mirror_plus` | [shape-key-mirror-plus](https://extensions.blender.org/add-ons/shape-key-mirror-plus/) | 9514 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 440 | Storytools - Storyboard Tools | `storytools` | [storytools](https://extensions.blender.org/add-ons/storytools/) | 9484 | GPL-3.0-or-later | 5.1.0+ | props on Object/Scene/WindowManager; makes cameras/collections/curves/fonts/grease_pencils/libraries/materials/objects; disk files; handlers |
| 441 | Node Preview Thumbnails | `node_preview` | [node-preview](https://extensions.blender.org/add-ons/node-preview/) | 9457 | GPL-3.0-or-later | 5.2.0+ | props on Node/Scene; node classes; makes cameras/images/lights/materials/meshes/objects/scenes/worlds; disk files; handlers ; permissions: files |
| 442 | XROMM toolkit | `Xromm_Tools` | [xromm-tools](https://extensions.blender.org/add-ons/xromm-tools/) | 9448 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes images/materials/objects; disk files |
| 443 | Extrude Along Path | `extrude_along_path` | [extrude-along-path](https://extensions.blender.org/add-ons/extrude-along-path/) | 9447 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects |
| 444 | rmKit | `rmKit` | [rmkit](https://extensions.blender.org/add-ons/rmkit/) | 9427 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/materials/meshes/objects; disk files |
| 445 | SmartScene Toolkit | `SmartScene_Toolkit` | [smartscene-toolkit](https://extensions.blender.org/add-ons/smartscene-toolkit/) | 9414 | GPL-3.0-or-later | 4.4.3+ | makes collections |
| 446 | Profiling Buddy | `profiling_buddy` | [profiling-buddy](https://extensions.blender.org/add-ons/profiling-buddy/) | 9400 | GPL-3.0-or-later | 4.2.0+ | none found |
| 447 | Modifier Manager | `modifier_manager` | [modifier-manager](https://extensions.blender.org/add-ons/modifier-manager/) | 9392 | GPL-3.0-or-later | 4.2.0+ | none found |
| 448 | Pivot Tools | `PivotTools` | [pivottools](https://extensions.blender.org/add-ons/pivottools/) | 9333 | GPL-3.0-or-later | 4.5.0+ | props on Scene |
| 449 | Connecter | `Connecter` | [connecter](https://extensions.blender.org/add-ons/connecter/) | 9285 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes libraries; disk files ; permissions: files |
| 450 | Browser Scroll Resize | `browser_scroll_resize` | [browser-scroll-resize](https://extensions.blender.org/add-ons/browser-scroll-resize/) | 9264 | GPL-3.0-or-later | 4.2.0 to <5.3.1 | props on Scene |
| 451 | Connect image alpha | `img_alpha_to_bsdf` | [img-alpha-to-bsdf](https://extensions.blender.org/add-ons/img-alpha-to-bsdf/) | 9263 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 452 | DDSlideshow | `ddslideshow` | [ddslideshow](https://extensions.blender.org/add-ons/ddslideshow/) | 9183 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: files |
| 453 | Motion Sounds | `motion_sounds` | [motion-sounds](https://extensions.blender.org/add-ons/motion-sounds/) | 9177 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 454 | Overscan Render | `overscan` | [overscan](https://extensions.blender.org/add-ons/overscan/) | 9160 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 455 | Partybots converter | `Partybots_converter` | [partybots-converter](https://extensions.blender.org/add-ons/partybots-converter/) | 9134 | GPL-3.0-or-later | 4.2.0+ | none found ; permissions: clipboard |
| 456 | B Unicode | `b_Unicode` | [b-unicode](https://extensions.blender.org/add-ons/b-unicode/) | 9035 | GPL-3.0-or-later | 5.1.0+ | props on Scene |
| 457 | CAD-Helper | `cad_helper` | [cad-helper](https://extensions.blender.org/add-ons/cad-helper/) | 9008 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes cameras/scenes |
| 458 | Graph Generator | `graph_generator` | [graph-generator](https://extensions.blender.org/add-ons/graph-generator/) | 8995 | GPL-3.0-or-later | 4.4.0+ | props on Scene; disk files |
| 459 | Anim Curve Sorter | `AnimCurveSorter` | [animcurvesorter](https://extensions.blender.org/add-ons/animcurvesorter/) | 8992 | GPL-3.0-or-later | 4.4.0+ | none found |
| 460 | Clean Game Asset Exporter | `clean_game_asset_exporter` | [clean-game-asset-exporter](https://extensions.blender.org/add-ons/clean-game-asset-exporter/) | 8983 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 461 | DirectX X Format (.x) | `io_directx_x` | [io-directx-x](https://extensions.blender.org/add-ons/io-directx-x/) | 8979 | GPL-3.0-or-later | 4.2.0+ | makes actions/armatures/collections/images/materials/meshes/objects; disk files ; permissions: files |
| 462 | Script Manager Pro | `script_manager_pro` | [script-manager-pro](https://extensions.blender.org/add-ons/script-manager-pro/) | 8962 | GPL-3.0-or-later | 4.4.0+ | property groups (attachment not found); makes texts; disk files ; permissions: files |
| 463 | LODify | `lodify_optimizer` | [lodify-optimizer](https://extensions.blender.org/add-ons/lodify-optimizer/) | 8896 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/node_groups; disk files ; permissions: files |
| 464 | Better Bend | `better_bend` | [better-bend](https://extensions.blender.org/add-ons/better-bend/) | 8871 | GPL-3.0-or-later | 4.3.0+ | node classes; makes meshes/node_groups/objects; handlers |
| 465 | Delete Line Shortcut | `delete_line_shortcut` | [delete-line-shortcut](https://extensions.blender.org/add-ons/delete-line-shortcut/) | 8870 | GPL-3.0-or-later | 4.2.0+ | none found ; permissions: clipboard |
| 466 | Export Curve as SVG | `export_curve_as_svg` | [export-curve-as-svg](https://extensions.blender.org/add-ons/export-curve-as-svg/) | 8868 | GPL-3.0-or-later | 5.0.0+ | makes collections/curves/hair_curves/node_groups/objects/scenes; disk files ; permissions: files |
| 467 | Additional Batch Rename | `additional_batch_rename` | [additional-batch-rename](https://extensions.blender.org/add-ons/additional-batch-rename/) | 8852 | GPL-3.0-or-later | 4.4.0+ | none found |
| 468 | Second Life-style camera | `miunau_slcamera` | [miunau-slcamera](https://extensions.blender.org/add-ons/miunau-slcamera/) | 8831 | GPL-3.0-or-later | 4.2.0+ | none found |
| 469 | Image Editor Master [图像超级工具] | `image_editor_tools` | [image-editor-tools](https://extensions.blender.org/add-ons/image-editor-tools/) | 8817 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files ; permissions: files/clipboard |
| 470 | LayerComp | `layer_comp` | [layer-comp](https://extensions.blender.org/add-ons/layer-comp/) | 8800 | GPL-3.0-or-later | 5.0.0+ | props on NodeTree/Scene; node classes; makes images/libraries/movieclips/node_groups; disk files ; permissions: files |
| 471 | Beantextures | `beantextures` | [beantextures](https://extensions.blender.org/add-ons/beantextures/) | 8790 | GPL-3.0-or-later | 4.2.0+ | props on Bone/NodeTree/Scene; node classes; makes node_groups ; permissions: files |
| 472 | Maze Generator Pro | `maze_generator_pro` | [maze-generator-pro](https://extensions.blender.org/add-ons/maze-generator-pro/) | 8784 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/curves/lights/materials/meshes/objects; disk files |
| 473 | Sculptools: Palette | `sculptools_palette` | [sculptools-palette](https://extensions.blender.org/add-ons/sculptools-palette/) | 8784 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); makes libraries; disk files; handlers |
| 474 | MQO (Metasequoia) Format File Importer/Exporter | `blender_mqo` | [blender-mqo](https://extensions.blender.org/add-ons/blender-mqo/) | 8778 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes images/materials/meshes/objects; disk files ; permissions: files |
| 475 | Perfectly Normal | `perfectly_normal` | [perfectly-normal](https://extensions.blender.org/add-ons/perfectly-normal/) | 8767 | GPL-3.0-or-later | 4.5.0+ | disk files ; permissions: files |
| 476 | Visibility handler | `visibility_handler` | [visibility-handler](https://extensions.blender.org/add-ons/visibility-handler/) | 8742 | GPL-2.0-or-later | 4.2.0+ | none found |
| 477 | Selected_Bones_To_Vertex_Group | `Selected_Bones_To_Vertex_Group` | [selected-bones-to-vertex-group](https://extensions.blender.org/add-ons/selected-bones-to-vertex-group/) | 8734 | GPL-3.0-or-later | 4.2.0+ | none found |
| 478 | Meshstats | `meshstats` | [meshstats](https://extensions.blender.org/add-ons/meshstats/) | 8709 | GPL-3.0-or-later | 4.2.2+ | props on Object/Scene; handlers |
| 479 | Aligning Horizontally Mini | `aligning_horizontally_mini` | [aligning-horizontally-mini](https://extensions.blender.org/add-ons/aligning-horizontally-mini/) | 8700 | GPL-3.0-or-later | 4.2.0+ | none found |
| 480 | Trajectory Anim | `trajectory_anim` | [trajectory-anim](https://extensions.blender.org/add-ons/trajectory-anim/) | 8696 | GPL-3.0-or-later | 4.3.0+ | props on Scene; makes actions/curves/grease_pencils/grease_pencils_v3/objects |
| 481 | Hardflow | `hardflow` | [hardflow](https://extensions.blender.org/add-ons/hardflow/) | 8686 | GPL-3.0-or-later | 4.2.0+ | props on Image/Scene; makes cameras/collections/curves/images/libraries/lights/materials/meshes; disk files |
| 482 | Blur HDRI | `blur_hdri` | [blur-hdri](https://extensions.blender.org/add-ons/blur-hdri/) | 8673 | GPL-3.0-or-later | 5.3.0+ | makes images ; permissions: files |
| 483 | Utilities Gadget | `Utilities_Gadget` | [utilities-gadget](https://extensions.blender.org/add-ons/utilities-gadget/) | 8634 | GPL-3.0-or-later | 4.2.0+ | none found |
| 484 | 123 Select | `select_123` | [select-123](https://extensions.blender.org/add-ons/select-123/) | 8594 | GPL-3.0-or-later | 4.2.0+ | none found |
| 485 | Mesh Attribute Utils | `mesh_attribute_utils` | [mesh-attribute-utils](https://extensions.blender.org/add-ons/mesh-attribute-utils/) | 8593 | GPL-3.0-or-later | 4.5.3+ | property groups (attachment not found) |
| 486 | Render Profiler | `render_profiler` | [render-profiler](https://extensions.blender.org/add-ons/render-profiler/) | 8578 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; disk files; handlers |
| 487 | rmKitUV | `rmKit_uv` | [rmkit-uv](https://extensions.blender.org/add-ons/rmkit-uv/) | 8563 | GPL-3.0-or-later | 5.0.0+ | props on Scene/WindowManager; disk files ; permissions: files |
| 488 | Audio Notifier | `audio_notifier` | [audio-notifier](https://extensions.blender.org/add-ons/audio-notifier/) | 8547 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 489 | Space colonization tree generator | `space_colonization_tree_generator` | [space-colonization-tree-generator](https://extensions.blender.org/add-ons/space-colonization-tree-generator/) | 8527 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes meshes/objects |
| 490 | Border Buddy | `border_buddy` | [border-buddy](https://extensions.blender.org/add-ons/border-buddy/) | 8500 | GPL-2.0-or-later | 4.2.0+ | props on Scene; handlers |
| 491 | Dimensions in Edit Mode | `editmode_dimensions` | [editmode-dimensions](https://extensions.blender.org/add-ons/editmode-dimensions/) | 8452 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 492 | AC Tools | `ac_tools` | [ac-tools](https://extensions.blender.org/add-ons/ac-tools/) | 8450 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes collections/materials/meshes/objects; disk files ; permissions: files |
| 493 | To Square | `to_square` | [to-square](https://extensions.blender.org/add-ons/to-square/) | 8424 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 494 | Orbiter | `orbiter` | [orbiter](https://extensions.blender.org/add-ons/orbiter/) | 8396 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 495 | Auto Dark Mode | `auto_dark_mode` | [auto-dark-mode](https://extensions.blender.org/add-ons/auto-dark-mode/) | 8389 | GPL-3.0-or-later | 4.2.0+ | session props only (WindowManager/Screen/Workspace) ; permissions: files |
| 496 | HDRI LightBrush | `hdri_lightbrush` | [hdri-lightbrush](https://extensions.blender.org/add-ons/hdri-lightbrush/) | 8327 | GPL-3.0-or-later | 4.2.0 to <5.0.1 | props on Scene; makes brushes/collections/images/materials/meshes/objects/worlds ; permissions: files |
| 497 | E Topology Smooth | `e_topology_smooth` | [e-topology-smooth](https://extensions.blender.org/add-ons/e-topology-smooth/) | 8315 | GPL-3.0-or-later | 5.2.0+ | not scanned (archive over 25 MB) |
| 498 | Nodemap | `nodemap` | [nodemap](https://extensions.blender.org/add-ons/nodemap/) | 8313 | GPL-3.0-or-later | 4.4.0+ | property groups (attachment not found); node classes; makes images |
| 499 | omUlete | `omUlete` | [omulete](https://extensions.blender.org/add-ons/omulete/) | 8309 | GPL-3.0-or-later | 5.0.0+ | props on Scene; disk files ; permissions: files |
| 500 | Lost Selection | `LostSelection` | [lostselection](https://extensions.blender.org/add-ons/lostselection/) | 8280 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 501 | Vertex Color Selector | `VCS` | [vcs](https://extensions.blender.org/add-ons/vcs/) | 8243 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 502 | Printing Helper | `printing_helper` | [printing-helper](https://extensions.blender.org/add-ons/printing-helper/) | 8222 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes meshes/objects |
| 503 | B SubEditor | `b_subeditor` | [b-subeditor](https://extensions.blender.org/add-ons/b-subeditor/) | 8190 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes texts; disk files ; permissions: files |
| 504 | Skin Weights Copypaster | `skin_weights_copypaster` | [skin-weights-copypaster](https://extensions.blender.org/add-ons/skin-weights-copypaster/) | 8181 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 505 | Object Utility Nodes | `ccustomnodes` | [ccustomnodes](https://extensions.blender.org/add-ons/ccustomnodes/) | 8156 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes materials ; permissions: files |
| 506 | Individual Camera Properties | `Individual_Camera_Properties` | [individual-camera-properties](https://extensions.blender.org/add-ons/individual-camera-properties/) | 8153 | GPL-3.0-or-later | 4.2.0+ | props on Camera; makes actions; disk files; handlers ; permissions: files |
| 507 | LinkForge | `linkforge` | [linkforge](https://extensions.blender.org/add-ons/linkforge/) | 8096 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes materials; disk files; handlers ; permissions: files |
| 508 | ClothDrop Reborn | `clothdrop_reborn` | [clothdrop-reborn](https://extensions.blender.org/add-ons/clothdrop-reborn/) | 8061 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes textures |
| 509 | Lead Edge Maze Ash Creator | `lead_edge_maze_ash_creator` | [lead-edge-maze-ash-creator](https://extensions.blender.org/add-ons/lead-edge-maze-ash-creator/) | 8026 | GPL-3.0-or-later | 5.0.1+ | props on Object/Scene; node classes; makes collections/hair_curves/images/materials/meshes/node_groups/objects; disk files |
| 510 | Vertex Animation Toolkit (VAT + VAB) | `VAT` | [vat](https://extensions.blender.org/add-ons/vat/) | 8006 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 511 | Quick Switch | `S3D_QuickSwitch` | [s3d-quickswitch](https://extensions.blender.org/add-ons/s3d-quickswitch/) | 7987 | GPL-3.0-or-later | 4.2.0 to <5.0.0 | property groups (attachment not found); disk files ; permissions: files |
| 512 | Motion Path Creator | `motionpath` | [motionpath](https://extensions.blender.org/add-ons/motionpath/) | 7985 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes curves/materials/meshes/objects |
| 513 | MAD (Microphone Audio Driver) | `MAD` | [mad](https://extensions.blender.org/add-ons/mad/) | 7979 | GPL-3.0-or-later | 5.0.0+ | props on Scene ; permissions: microphone |
| 514 | Enhanced Top Bar | `Enhanced_Top_Bar` | [enhanced-top-bar](https://extensions.blender.org/add-ons/enhanced-top-bar/) | 7971 | GPL-3.0-or-later | 4.2.0+ | none found |
| 515 | Render Animated .GIF | `render_gif_animation` | [render-gif-animation](https://extensions.blender.org/add-ons/render-gif-animation/) | 7965 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) |
| 516 | EditorBar | `editorbar` | [editorbar](https://extensions.blender.org/add-ons/editorbar/) | 7929 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 517 | FST ForgePolish | `fst_forgepolish` | [fst-forgepolish](https://extensions.blender.org/add-ons/fst-forgepolish/) | 7910 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 518 | BombSquad Tools | `bombsquad_tools` | [bombsquad-tools](https://extensions.blender.org/add-ons/bombsquad-tools/) | 7863 | GPL-3.0-or-later | 4.2.0+ | props on Image/Scene; makes collections/materials/meshes/node_groups/objects; disk files ; permissions: files |
| 519 | Tool Hub | `toolhub` | [toolhub](https://extensions.blender.org/add-ons/toolhub/) | 7861 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 520 | Easy-Print | `easy_print` | [easy-print](https://extensions.blender.org/add-ons/easy-print/) | 7813 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/meshes/objects; disk files |
| 521 | Cam Tools | `cam_tools` | [cam-tools](https://extensions.blender.org/add-ons/cam-tools/) | 7801 | GPL-3.0-or-later | 4.2.0+ | props on Camera/Object/Scene; makes collections; handlers |
| 522 | Industrial Light AOV Splitter | `Industrial_Light_AOV_Splitter` | [industrial-light-aov-splitter](https://extensions.blender.org/add-ons/industrial-light-aov-splitter/) | 7767 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 523 | OmniOutset | `omni_outset` | [omni-outset](https://extensions.blender.org/add-ons/omni-outset/) | 7765 | GPL-3.0-or-later | 4.2.0+ | makes meshes |
| 524 | Audio Exporter | `audio_exporter` | [audio-exporter](https://extensions.blender.org/add-ons/audio-exporter/) | 7720 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes scenes; disk files ; permissions: files |
| 525 | Loop Resample | `loop_resample` | [loop-resample](https://extensions.blender.org/add-ons/loop-resample/) | 7715 | GPL-3.0-or-later | 4.2.0+ | makes meshes; disk files |
| 526 | Cross Select | `Cross_Select` | [cross-select](https://extensions.blender.org/add-ons/cross-select/) | 7710 | GPL-3.0-or-later | 4.2.0+ | none found |
| 527 | OpenSKP Import/Export | `openskp_import_export` | [openskp-import-export](https://extensions.blender.org/add-ons/openskp-import-export/) | 7669 | GPL-3.0-or-later | 4.2.0+ | makes collections/images/materials/meshes/objects; disk files ; permissions: files |
| 528 | Manage File Paths | `manage_file_paths` | [manage-file-paths](https://extensions.blender.org/add-ons/manage-file-paths/) | 7640 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: files |
| 529 | Sculpt Mask FaceSets Tools | `sculpt_mask_facesets_tools` | [sculpt-mask-facesets-tools](https://extensions.blender.org/add-ons/sculpt-mask-facesets-tools/) | 7630 | GPL-3.0-or-later | 5.2.0+ | handlers |
| 530 | Import Meshed Alpha | `import_meshed_alpha` | [import-meshed-alpha](https://extensions.blender.org/add-ons/import-meshed-alpha/) | 7625 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes curves/images/libraries/materials/meshes/objects ; permissions: files |
| 531 | NURBS2Mesh | `nurbs2mesh` | [nurbs2mesh](https://extensions.blender.org/add-ons/nurbs2mesh/) | 7609 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes objects; handlers |
| 532 | Geonode To Shapekey | `geonode_to_shapekey` | [geonode-to-shapekey](https://extensions.blender.org/add-ons/geonode-to-shapekey/) | 7574 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes objects |
| 533 | True RoboAnimator | `true_roboanimator` | [true-roboanimator](https://extensions.blender.org/add-ons/true-roboanimator/) | 7564 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes actions/texts; disk files ; permissions: files |
| 534 | Unreal Viewport Navigation - WASD | `unreal_viewport_navigation` | [unreal-viewport-navigation](https://extensions.blender.org/add-ons/unreal-viewport-navigation/) | 7562 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 535 | B Palettes | `b_palettes` | [b-palettes](https://extensions.blender.org/add-ons/b-palettes/) | 7559 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); makes palettes; disk files ; permissions: files |
| 536 | Scene Workspaces | `scene_workspaces` | [scene-workspaces](https://extensions.blender.org/add-ons/scene-workspaces/) | 7557 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 537 | Color Helper | `color_helper` | [color-helper](https://extensions.blender.org/add-ons/color-helper/) | 7536 | GPL-3.0-or-later | 4.5.0+ | props on Scene/WindowManager; node classes; makes images/node_groups/palettes; disk files ; permissions: files/clipboard |
| 538 | MoldForge | `moldforge` | [moldforge](https://extensions.blender.org/add-ons/moldforge/) | 7535 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes collections/curves/materials/meshes/node_groups/objects; disk files ; permissions: files |
| 539 | Export Render as DNG | `export_render_as_dng` | [export-render-as-dng](https://extensions.blender.org/add-ons/export-render-as-dng/) | 7526 | GPL-3.0-or-later | 4.2.0+ | makes images; disk files ; permissions: files |
| 540 | EXea Jiggle | `exea_jiggle` | [exea-jiggle](https://extensions.blender.org/add-ons/exea-jiggle/) | 7500 | GPL-3.0-or-later | 4.2.0+ | props on Armature; makes collections/objects; disk files; handlers |
| 541 | Add Frame Range Presets | `add_frame_range_presets` | [add-frame-range-presets](https://extensions.blender.org/add-ons/add-frame-range-presets/) | 7474 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 542 | Blueprints | `blueprints` | [blueprints](https://extensions.blender.org/add-ons/blueprints/) | 7442 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/images/objects |
| 543 | Turntable Camera | `turntable_camera` | [turntable-camera](https://extensions.blender.org/add-ons/turntable-camera/) | 7439 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes meshes/objects |
| 544 | Hair Bone Generator | `hair_bone_generator` | [hair-bone-generator](https://extensions.blender.org/add-ons/hair-bone-generator/) | 7439 | GPL-3.0-or-later | 4.5.0+ | session props only (WindowManager/Screen/Workspace); makes armatures/objects; disk files |
| 545 | Sync Render Sets | `sync_render_sets` | [sync-render-sets](https://extensions.blender.org/add-ons/sync-render-sets/) | 7420 | GPL-3.0-or-later | 4.2.0+ | none found |
| 546 | CorteCloud Export | `cortecloud_export` | [cortecloud-export](https://extensions.blender.org/add-ons/cortecloud-export/) | 7386 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes materials; disk files ; permissions: files |
| 547 | Save Selection | `SaveSelection` | [saveselection](https://extensions.blender.org/add-ons/saveselection/) | 7384 | GPL-3.0-or-later | 4.2.0+ | makes collections/scenes; disk files |
| 548 | Light Generator | `light_generator` | [light-generator](https://extensions.blender.org/add-ons/light-generator/) | 7380 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes lights/objects; disk files |
| 549 | Controller Link | `controller_link` | [controller-link](https://extensions.blender.org/add-ons/controller-link/) | 7352 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes node_groups/objects |
| 550 | Highlighter | `highlighter` | [highlighter](https://extensions.blender.org/add-ons/highlighter/) | 7251 | GPL-3.0-or-later | 4.2.0+ | makes curves/fonts/materials/node_groups/objects |
| 551 | SPArk Sequencer | `spa_sequencer` | [spa-sequencer](https://extensions.blender.org/add-ons/spa-sequencer/) | 7235 | GPL-3.0-or-later | 4.5.0+ | props on Scene/WindowManager; makes cameras/collections/objects/scenes; disk files; handlers |
| 552 | Essential Brush Saver | `essential_brush_saver` | [essential-brush-saver](https://extensions.blender.org/add-ons/essential-brush-saver/) | 7213 | GPL-3.0-or-later | 4.3.0+ | makes libraries; disk files ; permissions: files |
| 553 | BVE Import/Export | `bve_import_export` | [bve-import-export](https://extensions.blender.org/add-ons/bve-import-export/) | 7204 | GPL-3.0-or-later | 4.3.0+ | node classes; makes images/materials/meshes/objects; disk files ; permissions: files |
| 554 | Node Tree Screenshot | `node_tree_screenshot` | [node-tree-screenshot](https://extensions.blender.org/add-ons/node-tree-screenshot/) | 7153 | GPL-3.0-or-later | 5.1.0+ | none found |
| 555 | Easy Pivot | `easy_pivot` | [easy-pivot](https://extensions.blender.org/add-ons/easy-pivot/) | 7058 | GPL-3.0-or-later | 4.2.0+ | none found |
| 556 | EasySlice Print | `easy_slice_print` | [easy-slice-print](https://extensions.blender.org/add-ons/easy-slice-print/) | 7058 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/materials/meshes/objects; disk files; handlers ; permissions: files |
| 557 | Spline Generator | `spline_generator` | [spline-generator](https://extensions.blender.org/add-ons/spline-generator/) | 7057 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes curves/objects |
| 558 | Decentraland Tools | `decentraland_tools` | [decentraland-tools](https://extensions.blender.org/add-ons/decentraland-tools/) | 7019 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; node classes; makes actions/armatures/cameras/collections/images/libraries/lights/materials; disk files ; permissions: files/network |
| 559 | BUILD Map Importer | `io_import_build_map` | [io-import-build-map](https://extensions.blender.org/add-ons/io-import-build-map/) | 6994 | GPL-3.0-or-later | 4.2.0+ | makes collections/images/materials/meshes/objects ; permissions: files |
| 560 | Clear Filepaths | `clear_filepaths` | [clear-filepaths](https://extensions.blender.org/add-ons/clear-filepaths/) | 6979 | GPL-3.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 561 | Sculpt Subtools | `sculpt_subtools` | [sculpt-subtools](https://extensions.blender.org/add-ons/sculpt-subtools/) | 6961 | GPL-3.0-or-later | 5.0.0+ | props on Collection/Object/Scene; makes collections/meshes/objects; handlers |
| 562 | MarkCam | `markcam` | [markcam](https://extensions.blender.org/add-ons/markcam/) | 6919 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes cameras/objects |
| 563 | Auto Sort Collections | `Auto_Sort_Collections` | [auto-sort-collections](https://extensions.blender.org/add-ons/auto-sort-collections/) | 6915 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections |
| 564 | DriverHelper | `driver_helper` | [driver-helper](https://extensions.blender.org/add-ons/driver-helper/) | 6871 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 565 | View Layer Plus | `use_for_rendering_plus` | [use-for-rendering-plus](https://extensions.blender.org/add-ons/use-for-rendering-plus/) | 6870 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 566 | rotor | `rotor` | [rotor](https://extensions.blender.org/add-ons/rotor/) | 6825 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes objects |
| 567 | Snap Bisect | `snap_bisect` | [snap-bisect](https://extensions.blender.org/add-ons/snap-bisect/) | 6784 | GPL-3.0-or-later | 4.2.0+ | none found |
| 568 | Link Parents | `link_parents` | [link-parents](https://extensions.blender.org/add-ons/link-parents/) | 6783 | GPL-3.0-or-later | 4.2.0+ | props on Object; disk files |
| 569 | FK/IK Snapping Tools | `fk_ik_snapping_tools` | [fk-ik-snapping-tools](https://extensions.blender.org/add-ons/fk-ik-snapping-tools/) | 6760 | GPL-3.0-or-later | 4.2.0+ | props on Object |
| 570 | Collection Switcher | `collection_switcher` | [collection-switcher](https://extensions.blender.org/add-ons/collection-switcher/) | 6743 | GPL-3.0-or-later | 4.2.0+ | none found |
| 571 | Sync Material Viewport Color | `sync_material_viewport_color` | [sync-material-viewport-color](https://extensions.blender.org/add-ons/sync-material-viewport-color/) | 6722 | GPL-3.0-or-later | 4.2.0+ | none found |
| 572 | LODGen | `lod_gen` | [lod-gen](https://extensions.blender.org/add-ons/lod-gen/) | 6714 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes collections/objects |
| 573 | Format Rename | `format_rename` | [format-rename](https://extensions.blender.org/add-ons/format-rename/) | 6691 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 574 | Blendtopo - Topology Optimization | `blendtopo` | [blendtopo](https://extensions.blender.org/add-ons/blendtopo/) | 6682 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/materials/meshes/node_groups/objects; disk files ; permissions: files |
| 575 | MIDI To Visuals | `M2V` | [m2v](https://extensions.blender.org/add-ons/m2v/) | 6643 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes cameras/collections/materials/meshes/node_groups/objects/particles |
| 576 | Secondary Language | `secondary_language` | [secondary-language](https://extensions.blender.org/add-ons/secondary-language/) | 6576 | GPL-3.0-or-later | 5.0.0+ | none found |
| 577 | Texture Wrangler | `texture_wrangler` | [texture-wrangler](https://extensions.blender.org/add-ons/texture-wrangler/) | 6551 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; disk files ; permissions: files |
| 578 | Show Object/Data Users in Viewport | `Show_Object_Data_Users_in_Viewport` | [show-object-data-users-in-viewport](https://extensions.blender.org/add-ons/show-object-data-users-in-viewport/) | 6538 | GPL-3.0-or-later | 4.2.0+ | props on Object/WindowManager; node classes |
| 579 | Tracker to Nuke | `Tracker2Nuke` | [tracker2nuke](https://extensions.blender.org/add-ons/tracker2nuke/) | 6534 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 580 | Camera Grid | `camera_grid` | [camera-grid](https://extensions.blender.org/add-ons/camera-grid/) | 6528 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes images; handlers |
| 581 | BH Smart Sym | `bh_smart_sym` | [bh-smart-sym](https://extensions.blender.org/add-ons/bh-smart-sym/) | 6527 | GPL-3.0-or-later | 4.4.0+ | disk files |
| 582 | Arc Edge | `arc_edge` | [arc-edge](https://extensions.blender.org/add-ons/arc-edge/) | 6521 | GPL-3.0-or-later | 5.0.1+ | props on Scene; makes materials/meshes/node_groups/objects |
| 583 | Pseudo Rendering Farm | `pseudo_rendering_farm` | [pseudo-rendering-farm](https://extensions.blender.org/add-ons/pseudo-rendering-farm/) | 6438 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 584 | Selection Mode Cycler | `selection_mode_cycler` | [selection-mode-cycler](https://extensions.blender.org/add-ons/selection-mode-cycler/) | 6429 | GPL-3.0-or-later | 5.0.0+ | none found |
| 585 | Anim Reviewer | `anim_reviewer` | [anim-reviewer](https://extensions.blender.org/add-ons/anim-reviewer/) | 6426 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files; handlers ; permissions: files |
| 586 | Animated Texture Brush | `animated_brush` | [animated-brush](https://extensions.blender.org/add-ons/animated-brush/) | 6422 | GPL-3.0-or-later | 5.0.0+ | handlers |
| 587 | Set Vertex Distance | `set_vertex_distance` | [set-vertex-distance](https://extensions.blender.org/add-ons/set-vertex-distance/) | 6404 | GPL-3.0-or-later | 4.2.0+ | none found |
| 588 | Separate Loose Plus | `separate_loose_plus` | [separate-loose-plus](https://extensions.blender.org/add-ons/separate-loose-plus/) | 6387 | GPL-3.0-or-later | 4.2.0+ | none found |
| 589 | CCNCAnimationObjects | `ccnc_animation_objects` | [ccnc-animation-objects](https://extensions.blender.org/add-ons/ccnc-animation-objects/) | 6355 | GPL-3.0-or-later | 4.4.3+ | props on Scene; node classes; makes actions/collections/materials/meshes/node_groups/objects/particles; disk files; handlers ; permissions: files |
| 590 | vmdesk | `VMD` | [vmd](https://extensions.blender.org/add-ons/vmd/) | 6342 | GPL-3.0-or-later | 5.1.0 to <5.2.0 | property groups (attachment not found); makes node_groups/particles/textures; disk files; handlers ; permissions: files/clipboard |
| 591 | FTW3DForge Image Projector | `ftw3dforge_image_projector` | [ftw3dforge-image-projector](https://extensions.blender.org/add-ons/ftw3dforge-image-projector/) | 6274 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images/materials/meshes/objects ; permissions: files |
| 592 | SCO ButtObjects | `sco_buttobjects` | [sco-buttobjects](https://extensions.blender.org/add-ons/sco-buttobjects/) | 6256 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 593 | Palette | `palette` | [palette](https://extensions.blender.org/add-ons/palette/) | 6233 | GPL-3.0-or-later | 4.5.0+ | props on WindowManager; disk files ; permissions: files/network |
| 594 | PinSolver | `pin_solver` | [pin-solver](https://extensions.blender.org/add-ons/pin-solver/) | 6214 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) |
| 595 | Dynamic Head Property Manager | `dynamic_head_property_manager` | [dynamic-head-property-manager](https://extensions.blender.org/add-ons/dynamic-head-property-manager/) | 6211 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files; handlers |
| 596 | i32 the Mandelbrot Set | `i32_the_mandelbrot_set` | [i32-the-mandelbrot-set](https://extensions.blender.org/add-ons/i32-the-mandelbrot-set/) | 6207 | GPL-3.0-or-later | 5.2.0+ | makes node_groups |
| 597 | ToothPaste (Paste SVGs) | `toothpaste` | [toothpaste](https://extensions.blender.org/add-ons/toothpaste/) | 6183 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes collections/curves/fonts/images/materials/meshes/objects; disk files ; permissions: files/clipboard |
| 598 | Select Mode Keymaps | `SelectModeKeymaps` | [selectmodekeymaps](https://extensions.blender.org/add-ons/selectmodekeymaps/) | 6123 | GPL-3.0-or-later | 4.5.0+ | none found |
| 599 | Fabnodes | `Fabnodes` | [fabnodes](https://extensions.blender.org/add-ons/fabnodes/) | 6111 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes texts; disk files |
| 600 | Select Similar Geometry | `select_similar_geometry` | [select-similar-geometry](https://extensions.blender.org/add-ons/select-similar-geometry/) | 6053 | GPL-3.0-or-later | 5.0.0+ | none found |
| 601 | SRT Subtitle Importer/Exporter | `VSE_SRT_Subtitle_Importer_4_2_extension` | [vse-srt-subtitle-importer-4-2-extension](https://extensions.blender.org/add-ons/vse-srt-subtitle-importer-4-2-extension/) | 6025 | GPL-3.0-or-later | 5.0.0+ | props on Scene; disk files |
| 602 | QuickSnap | `quicksnap` | [quicksnap](https://extensions.blender.org/add-ons/quicksnap/) | 6017 | GPL-3.0-or-later | 5.0.0+ | makes images; disk files |
| 603 | Armature Deform with Linked Groups | `armature_deform_with_linked_groups` | [armature-deform-with-linked-groups](https://extensions.blender.org/add-ons/armature-deform-with-linked-groups/) | 6005 | GPL-3.0-or-later | 4.2.0+ | none found |
| 604 | Frame Focus | `frame_focus` | [frame-focus](https://extensions.blender.org/add-ons/frame-focus/) | 5998 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 605 | MeshCheck HUD | `yl_meshcheckhud` | [yl-meshcheckhud](https://extensions.blender.org/add-ons/yl-meshcheckhud/) | 5957 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files; handlers |
| 606 | Grease Pencil Nudge Frames | `greasepencil_nudge_frames` | [greasepencil-nudge-frames](https://extensions.blender.org/add-ons/greasepencil-nudge-frames/) | 5952 | GPL-3.0-or-later | 4.3.1+ | none found |
| 607 | MetahumanToManny | `MetahumanToManny` | [metahumantomanny](https://extensions.blender.org/add-ons/metahumantomanny/) | 5911 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes objects; disk files |
| 608 | Lutaya Viewport Camera | `viewport_camera_positions` | [viewport-camera-positions](https://extensions.blender.org/add-ons/viewport-camera-positions/) | 5860 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: files |
| 609 | Smart Selection Propagation | `smart_selection_propagation` | [smart-selection-propagation](https://extensions.blender.org/add-ons/smart-selection-propagation/) | 5839 | GPL-3.0-or-later | 4.2.0+ | none found |
| 610 | PTerrain | `pterrain` | [pterrain](https://extensions.blender.org/add-ons/pterrain/) | 5815 | GPL-3.0-or-later | 4.2.21+ | props on Scene; makes images/materials/meshes/objects; disk files ; permissions: files/network |
| 611 | LUT Exporter and Importer | `blender_lut_exporter` | [blender-lut-exporter](https://extensions.blender.org/add-ons/blender-lut-exporter/) | 5764 | GPL-3.0-or-later | 5.0.0+ | makes images; disk files |
| 612 | Achievements | `achievements` | [achievements](https://extensions.blender.org/add-ons/achievements/) | 5753 | GPL-3.0-or-later | 4.4.0+ | props on WindowManager; makes images; disk files; handlers ; permissions: files |
| 613 | AltView | `altview` | [altview](https://extensions.blender.org/add-ons/altview/) | 5720 | GPL-3.0-or-later | 4.2.5+ | none found |
| 614 | K-Tools: Texture Map Loader | `k_tools_texture_map_loader` | [k-tools-texture-map-loader](https://extensions.blender.org/add-ons/k-tools-texture-map-loader/) | 5702 | GPL-3.0-or-later | 5.2.0+ | props on WindowManager; makes images/libraries; disk files ; permissions: files |
| 615 | Teeworlds and DDNet Map import | `twformats` | [twformats](https://extensions.blender.org/add-ons/twformats/) | 5619 | GPL-3.0-or-later | 4.2.0+ | makes actions/cameras/images/materials/meshes/node_groups/objects ; permissions: files |
| 616 | Import PNG Palette | `import_png_palette` | [import-png-palette](https://extensions.blender.org/add-ons/import-png-palette/) | 5601 | GPL-3.0-or-later | 4.2.0+ | makes images/palettes |
| 617 | Splashsurf Studio | `splashsurf_studio` | [splashsurf-studio](https://extensions.blender.org/add-ons/splashsurf-studio/) | 5569 | GPL-3.0-or-later | 4.5.0+ | props on Mesh/Object/Scene; makes meshes/objects; handlers |
| 618 | Texture Pipeline Studio | `texture_pipeline_studio` | [texture-pipeline-studio](https://extensions.blender.org/add-ons/texture-pipeline-studio/) | 5559 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes images ; permissions: files |
| 619 | Bas Relief | `bas_relief` | [bas-relief](https://extensions.blender.org/add-ons/bas-relief/) | 5512 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/libraries/materials/node_groups/textures |
| 620 | Timeline Audio Visualizer | `timeline_audio_visualizer` | [timeline-audio-visualizer](https://extensions.blender.org/add-ons/timeline-audio-visualizer/) | 5494 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers ; permissions: files |
| 621 | Core Debug Tools | `core_debug_tools` | [core-debug-tools](https://extensions.blender.org/add-ons/core-debug-tools/) | 5484 | GPL-3.0-or-later | 4.3.0+ | none found ; permissions: files |
| 622 | Shape Key &amp; Vertex Groups Utilities Enhanced | `shape_key_utilities_enhanced` | [shape-key-utilities-enhanced](https://extensions.blender.org/add-ons/shape-key-utilities-enhanced/) | 5480 | GPL-3.0-or-later | 4.5.0+ | props on Mesh/Scene; handlers |
| 623 | Point Cloud I/O | `point_cloud_io` | [point-cloud-io](https://extensions.blender.org/add-ons/point-cloud-io/) | 5470 | GPL-3.0-or-later | 5.1.0+ | props on PointCloud; makes materials/meshes/objects; disk files ; permissions: files |
| 624 | Edit Layers | `edit_layers` | [edit-layers](https://extensions.blender.org/add-ons/edit-layers/) | 5462 | GPL-3.0-or-later | 5.0.0+ | props on Object; makes meshes; disk files; handlers |
| 625 | Node Editor Pro | `node_editor_pro` | [node-editor-pro](https://extensions.blender.org/add-ons/node-editor-pro/) | 5459 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 626 | Flat UV Mapper | `flat_uv_mapper` | [flat-uv-mapper](https://extensions.blender.org/add-ons/flat-uv-mapper/) | 5421 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 627 | Developer Utilities | `developer_utilities` | [developer-utilities](https://extensions.blender.org/add-ons/developer-utilities/) | 5409 | GPL-3.0-or-later | 4.3.0+ | props on Scene; makes texts; disk files ; permissions: files |
| 628 | Servo Animation | `servo_animation` | [servo-animation](https://extensions.blender.org/add-ons/servo-animation/) | 5391 | GPL-3.0-or-later | 4.2.0+ | props on Bone/WindowManager; disk files; handlers |
| 629 | K-Tools: Mode Highlight | `k_tools_mode_highlight` | [k-tools-mode-highlight](https://extensions.blender.org/add-ons/k-tools-mode-highlight/) | 5385 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files; handlers |
| 630 | ShapeKey Axis Control | `shapekey_axis_control` | [shapekey-axis-control](https://extensions.blender.org/add-ons/shapekey-axis-control/) | 5380 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; disk files |
| 631 | 3D Rotate | `rotate_3d` | [rotate-3d](https://extensions.blender.org/add-ons/rotate-3d/) | 5355 | GPL-3.0-or-later | 4.2.0+ | none found |
| 632 | Face Angle Analyzer | `face_angle_analyzer` | [face-angle-analyzer](https://extensions.blender.org/add-ons/face-angle-analyzer/) | 5344 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 633 | Lay Flat | `object_lay_flat` | [object-lay-flat](https://extensions.blender.org/add-ons/object-lay-flat/) | 5320 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 634 | Flow | `festivity_flow` | [festivity-flow](https://extensions.blender.org/add-ons/festivity-flow/) | 5318 | GPL-3.0-or-later | 4.4.0+ | props on PoseBone; makes actions/collections/objects; disk files; handlers ; permissions: files |
| 635 | Lutiy Timeline | `lutiy_timeline` | [lutiy-timeline](https://extensions.blender.org/add-ons/lutiy-timeline/) | 5234 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: files |
| 636 | Frame By Plane | `frame_by_plane` | [frame-by-plane](https://extensions.blender.org/add-ons/frame-by-plane/) | 5192 | GPL-3.0-or-later | 5.2.0 to <5.4.0 | props on Collection/Light/Object/Scene; node classes; makes armatures/cameras/collections/curves/grease_pencils/images/lattices/libraries; disk files; handlers ; permissions: files/clipboard |
| 637 | Armature to Mesh | `armature_to_mesh` | [armature-to-mesh](https://extensions.blender.org/add-ons/armature-to-mesh/) | 5188 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes meshes/objects |
| 638 | MatColeX | `matcolex` | [matcolex](https://extensions.blender.org/add-ons/matcolex/) | 5171 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 639 | Edge Length Measure | `edge_length_measure` | [edge-length-measure](https://extensions.blender.org/add-ons/edge-length-measure/) | 5169 | GPL-3.0-or-later | 5.0.0+ | props on Scene; handlers |
| 640 | Math Controller | `o_oo_math_controller` | [o-oo-math-controller](https://extensions.blender.org/add-ons/o-oo-math-controller/) | 5157 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes node_groups |
| 641 | Edit Poly Modifier [编辑多边形修改器] | `edit_mesh_modifier` | [edit-mesh-modifier](https://extensions.blender.org/add-ons/edit-mesh-modifier/) | 5142 | GPL-3.0-or-later | 4.2.0+ | makes libraries/meshes/objects; disk files; handlers |
| 642 | Bone Math | `bone_math` | [bone-math](https://extensions.blender.org/add-ons/bone-math/) | 5139 | GPL-3.0-or-later | 4.5.0+ | none found |
| 643 | Cut Sym | `cut_sym` | [cut-sym](https://extensions.blender.org/add-ons/cut-sym/) | 5138 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 644 | Structural Topology Optimization | `struct_topo_opt` | [struct-topo-opt](https://extensions.blender.org/add-ons/struct-topo-opt/) | 5122 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes images/materials/meshes/objects |
| 645 | [BAM] Decalit | `BAM_Decalit` | [bam-decalit](https://extensions.blender.org/add-ons/bam-decalit/) | 5055 | GPL-3.0-or-later | 5.0.0+ | props on Object/Scene; makes collections/images/libraries/meshes/node_groups/objects/scenes; disk files; handlers ; permissions: files |
| 646 | Easy Arrangement | `easy_arrangement` | [easy-arrangement](https://extensions.blender.org/add-ons/easy-arrangement/) | 5006 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); handlers |
| 647 | BagaPaste | `bagapaste` | [bagapaste](https://extensions.blender.org/add-ons/bagapaste/) | 4969 | GPL-3.0-or-later | 5.0.0+ | disk files ; permissions: files/network/clipboard |
| 648 | Global Copy Nodes | `global_copy_nodes` | [global-copy-nodes](https://extensions.blender.org/add-ons/global-copy-nodes/) | 4958 | GPL-3.0-or-later | 4.2.0+ | node classes; disk files ; permissions: files |
| 649 | Symple (symmetry groups) | `symple` | [symple](https://extensions.blender.org/add-ons/symple/) | 4912 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects; disk files |
| 650 | Render from Terminal | `Render_from_Terminal` | [render-from-terminal](https://extensions.blender.org/add-ons/render-from-terminal/) | 4909 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 651 | Vertex Color Forge | `yl_vertexcolforge` | [yl-vertexcolforge](https://extensions.blender.org/add-ons/yl-vertexcolforge/) | 4891 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes libraries/palettes; disk files; handlers |
| 652 | On-Screen Numpad | `on_screen_numpad` | [on-screen-numpad](https://extensions.blender.org/add-ons/on-screen-numpad/) | 4886 | GPL-3.0-or-later | 4.2.0 to <6.0.0 | none found |
| 653 | E Motion | `org_eridanus_emotion` | [org-eridanus-emotion](https://extensions.blender.org/add-ons/org-eridanus-emotion/) | 4886 | GPL-3.0-or-later | 5.0.0+ | props on Scene/WindowManager; node classes; makes node_groups; disk files; handlers ; permissions: files |
| 654 | Overscan Addon | `overscan_addon` | [overscan-addon](https://extensions.blender.org/add-ons/overscan-addon/) | 4863 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 655 | QuickRef | `quickref` | [quickref](https://extensions.blender.org/add-ons/quickref/) | 4862 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes cameras/collections/images/objects ; permissions: files |
| 656 | Snapline | `snapline` | [snapline](https://extensions.blender.org/add-ons/snapline/) | 4830 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 657 | Simply Loopy | `SimplyLoopy` | [simplyloopy](https://extensions.blender.org/add-ons/simplyloopy/) | 4803 | GPL-3.0-or-later | 4.2.0+ | none found |
| 658 | Batch Render Cameras | `batch_camera_render` | [batch-camera-render](https://extensions.blender.org/add-ons/batch-camera-render/) | 4799 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: files |
| 659 | Theme Updater | `theme_updater` | [theme-updater](https://extensions.blender.org/add-ons/theme-updater/) | 4781 | GPL-3.0-or-later | 5.0.0+ | none found |
| 660 | Dolly Zoom | `dolly_zoom` | [dolly-zoom](https://extensions.blender.org/add-ons/dolly-zoom/) | 4776 | GPL-3.0-or-later | 4.2.0+ | props on Camera/WindowManager |
| 661 | Motion Style | `blender_speed_curve` | [blender-speed-curve](https://extensions.blender.org/add-ons/blender-speed-curve/) | 4772 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 662 | Eye Animation | `eye_animation` | [eye-animation](https://extensions.blender.org/add-ons/eye-animation/) | 4747 | GPL-3.0-or-later | 5.0.1+ | props on Scene |
| 663 | 360 PhotoLab | `photo360_lab` | [photo360-lab](https://extensions.blender.org/add-ons/photo360-lab/) | 4746 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes cameras/collections/curves/images/materials/meshes/objects/worlds; disk files ; permissions: files |
| 664 | B Guides | `b_guides` | [b-guides](https://extensions.blender.org/add-ons/b-guides/) | 4724 | GPL-3.0-or-later | 4.2.0 to <5.3.0 | props on Camera/Image/Scene; disk files; handlers |
| 665 | Holey Tools | `holey_tools` | [holey-tools](https://extensions.blender.org/add-ons/holey-tools/) | 4722 | GPL-3.0-or-later | 5.2.0+ | props on Scene; makes libraries/materials/meshes/node_groups/objects; disk files |
| 666 | Clip Tools | `Clip_Tools` | [clip-tools](https://extensions.blender.org/add-ons/clip-tools/) | 4712 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/materials/node_groups/objects |
| 667 | Reference Scale | `reference_scale` | [reference-scale](https://extensions.blender.org/add-ons/reference-scale/) | 4691 | GPL-3.0-or-later | 4.2.0+ | makes collections/images |
| 668 | Compressed GLB Importer | `model_decompressor` | [model-decompressor](https://extensions.blender.org/add-ons/model-decompressor/) | 4659 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files |
| 669 | Vray Arena Setup | `vray_arena_setup` | [vray-arena-setup](https://extensions.blender.org/add-ons/vray-arena-setup/) | 4637 | GPL-3.0-or-later | 4.4.0+ | props on Scene; disk files ; permissions: files |
| 670 | Favorite Objects | `FavoriteObjects` | [favoriteobjects](https://extensions.blender.org/add-ons/favoriteobjects/) | 4584 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 671 | Mesh Analysis Overlay | `mesh_analysis_overlay` | [mesh-analysis-overlay](https://extensions.blender.org/add-ons/mesh-analysis-overlay/) | 4580 | GPL-3.0-or-later | 4.5.0+ | props on Scene; disk files; handlers |
| 672 | Align-Distribute Grease Pencil Strokes | `distribute_grease_pencil_strokes` | [distribute-grease-pencil-strokes](https://extensions.blender.org/add-ons/distribute-grease-pencil-strokes/) | 4562 | GPL-3.0-or-later | 4.4.0+ | props on Scene |
| 673 | Color Grid Texture Generator | `color_grid_texture_gen` | [color-grid-texture-gen](https://extensions.blender.org/add-ons/color-grid-texture-gen/) | 4533 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images ; permissions: clipboard |
| 674 | Dynamic Rig UI | `dynamic_rig_ui` | [dynamic-rig-ui](https://extensions.blender.org/add-ons/dynamic-rig-ui/) | 4528 | GPL-3.0-or-later | 5.0.0+ | props on Scene |
| 675 | Shape Fitter | `shapeFitter` | [shapefitter](https://extensions.blender.org/add-ons/shapefitter/) | 4526 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 676 | Background Timesheet | `anime_shynez_bg_timesheet` | [anime-shynez-bg-timesheet](https://extensions.blender.org/add-ons/anime-shynez-bg-timesheet/) | 4508 | GPL-3.0-or-later | 4.2.0 to <6.0.0 | props on Camera/Scene; makes images |
| 677 | UbiSoft Pod formats | `io_scene_pod` | [io-scene-pod](https://extensions.blender.org/add-ons/io-scene-pod/) | 4491 | GPL-3.0-or-later | 5.1.0+ | props on Action/Image/Material/Object/Scene/WindowManager/World; node classes; makes actions/collections/curves/images/lights/materials/meshes/objects; disk files; handlers |
| 678 | SymTrz | `symtrz` | [symtrz](https://extensions.blender.org/add-ons/symtrz/) | 4491 | GPL-3.0-or-later | 4.2.0+ | none found |
| 679 | Advanced Align View | `AdvancedAlignView` | [advancedalignview](https://extensions.blender.org/add-ons/advancedalignview/) | 4482 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager |
| 680 | Poly Copy Paste | `poly_copy_paste` | [poly-copy-paste](https://extensions.blender.org/add-ons/poly-copy-paste/) | 4480 | GPL-3.0-or-later | 4.5.0+ | none found |
| 681 | AC Replay Importer | `acreplay_importer` | [acreplay-importer](https://extensions.blender.org/add-ons/acreplay-importer/) | 4464 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes actions ; permissions: files |
| 682 | Vectart Animation | `vectart_animation` | [vectart-animation](https://extensions.blender.org/add-ons/vectart-animation/) | 4439 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes actions |
| 683 | NFC Card and Keychain Generator | `nfc_card_keychain_generator` | [nfc-card-keychain-generator](https://extensions.blender.org/add-ons/nfc-card-keychain-generator/) | 4419 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes fonts/libraries/meshes/objects/scenes; disk files ; permissions: files |
| 684 | Chunk Render | `chunk_render` | [chunk-render](https://extensions.blender.org/add-ons/chunk-render/) | 4408 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images; disk files; handlers ; permissions: files |
| 685 | Gamepad Control | `gamepadcontrol` | [gamepadcontrol](https://extensions.blender.org/add-ons/gamepadcontrol/) | 4406 | GPL-3.0-or-later | 5.0.0+ | props on WindowManager; makes images/objects; disk files; handlers ; permissions: files |
| 686 | Normalize and Resize Curve Handles | `normalize_resize_handles` | [normalize-resize-handles](https://extensions.blender.org/add-ons/normalize-resize-handles/) | 4395 | GPL-3.0-or-later | 4.2.0+ | none found |
| 687 | Camera Sensor Database | `camera_sensor_database` | [camera-sensor-database](https://extensions.blender.org/add-ons/camera-sensor-database/) | 4370 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files/network |
| 688 | Add Std Paper-Format | `add_std_paper_size` | [add-std-paper-size](https://extensions.blender.org/add-ons/add-std-paper-size/) | 4350 | GPL-3.0-or-later | 4.2.0+ | none found |
| 689 | Physical Motion Blur | `Physical_Motion_Blur` | [physical-motion-blur](https://extensions.blender.org/add-ons/physical-motion-blur/) | 4349 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 690 | Anim Offset Pro | `anim_offset_pro` | [anim-offset-pro](https://extensions.blender.org/add-ons/anim-offset-pro/) | 4340 | GPL-3.0-or-later | 4.4.0+ | props on Scene; handlers |
| 691 | Amarillo's VRM Toolkit | `amarillos_vrm_toolkit` | [amarillos-vrm-toolkit](https://extensions.blender.org/add-ons/amarillos-vrm-toolkit/) | 4332 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes armatures/collections/images/materials/meshes/objects; disk files; handlers ; permissions: files/clipboard |
| 692 | Run Scripts From Folder | `blender_Run_Scripts_From_Folder` | [blender-run-scripts-from-folder](https://extensions.blender.org/add-ons/blender-run-scripts-from-folder/) | 4318 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes texts ; permissions: files |
| 693 | MatGeo | `matgeo` | [matgeo](https://extensions.blender.org/add-ons/matgeo/) | 4296 | GPL-3.0-or-later | 5.0.0+ | makes node_groups |
| 694 | Slot Link | `slot_link` | [slot-link](https://extensions.blender.org/add-ons/slot-link/) | 4281 | GPL-3.0-or-later | 4.5.0+ | props on Action; makes actions; disk files |
| 695 | NodeVoidKeeper | `node_void_keeper` | [node-void-keeper](https://extensions.blender.org/add-ons/node-void-keeper/) | 4262 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 696 | Texture Flow | `texture_manager` | [texture-manager](https://extensions.blender.org/add-ons/texture-manager/) | 4252 | GPL-3.0-or-later | 5.1.0+ | property groups (attachment not found); disk files; handlers ; permissions: files/network |
| 697 | Gizmo Resizer | `gizmo_resizer` | [gizmo-resizer](https://extensions.blender.org/add-ons/gizmo-resizer/) | 4229 | GPL-3.0-or-later | 4.2.0+ | none found |
| 698 | Trimmer | `trimmer` | [trimmer](https://extensions.blender.org/add-ons/trimmer/) | 4221 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 699 | Export Object Dimensions | `export_object_dimensions` | [export-object-dimensions](https://extensions.blender.org/add-ons/export-object-dimensions/) | 4212 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 700 | Goblend: Export to Godot | `goblend` | [goblend](https://extensions.blender.org/add-ons/goblend/) | 4205 | GPL-3.0-or-later | 4.5.7+ | property groups (attachment not found); node classes; makes images; disk files; handlers ; permissions: files |
| 701 | Stop Motion Animator | `stop_motion_style_animator` | [stop-motion-style-animator](https://extensions.blender.org/add-ons/stop-motion-style-animator/) | 4192 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes collections/materials/objects |
| 702 | Mirror Image | `mirror_image` | [mirror-image](https://extensions.blender.org/add-ons/mirror-image/) | 4178 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 703 | Sakura's Rig Interfaces | `Sakura_Rig_GUI` | [sakura-rig-gui](https://extensions.blender.org/add-ons/sakura-rig-gui/) | 4177 | GPL-3.0-or-later | 4.2.0+ | disk files ; permissions: files/network |
| 704 | Arch Generator | `arch_generator` | [arch-generator](https://extensions.blender.org/add-ons/arch-generator/) | 4177 | GPL-3.0-or-later | 5.0.0+ | props on Object; makes meshes/objects |
| 705 | Select By Index | `select_by_index` | [select-by-index](https://extensions.blender.org/add-ons/select-by-index/) | 4147 | GPL-3.0-or-later | 4.2.0+ | none found |
| 706 | SciBlend | `sciblend` | [sciblend](https://extensions.blender.org/add-ons/sciblend/) | 4145 | GPL-3.0-or-later | 5.1.0+ | not scanned (archive over 25 MB) |
| 707 | Sculpt Navigation | `sculpt_navigation` | [sculpt-navigation](https://extensions.blender.org/add-ons/sculpt-navigation/) | 4107 | GPL-3.0-or-later | 5.0.0+ | props on Scene/WindowManager |
| 708 | BL Fast Start (MP4/MOV) | `BL_FastStart` | [bl-faststart](https://extensions.blender.org/add-ons/bl-faststart/) | 4096 | GPL-3.0-or-later | 4.4.0+ | props on Scene; disk files |
| 709 | NLA Midi Copier | `nla_midi_copier` | [nla-midi-copier](https://extensions.blender.org/add-ons/nla-midi-copier/) | 4031 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; handlers ; permissions: files |
| 710 | Splats | `splats` | [splats](https://extensions.blender.org/add-ons/splats/) | 4019 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes cameras/objects; disk files ; permissions: files |
| 711 | Right-Angled Node Connection | `right_angled` | [right-angled](https://extensions.blender.org/add-ons/right-angled/) | 3993 | GPL-3.0-or-later | 4.2.0+ | props on Node; node classes |
| 712 | OEBS Icon Viewer | `oebs_icon_viewer` | [oebs-icon-viewer](https://extensions.blender.org/add-ons/oebs-icon-viewer/) | 3964 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: clipboard |
| 713 | EdgeFlowDraw | `edgeflowdraw_extension` | [edgeflowdraw-extension](https://extensions.blender.org/add-ons/edgeflowdraw-extension/) | 3963 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects |
| 714 | Image Sequence to MP4 Video Converter | `image_sequence_to_mp4_video_converter` | [image-sequence-to-mp4-video-converter](https://extensions.blender.org/add-ons/image-sequence-to-mp4-video-converter/) | 3922 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images/scenes; disk files ; permissions: files |
| 715 | MAT Helper | `mat_helperr` | [mat-helperr](https://extensions.blender.org/add-ons/mat-helperr/) | 3896 | GPL-3.0-or-later | 4.2.0+ | makes images; disk files |
| 716 | MikuMikuToon | `miku_miku_toon` | [miku-miku-toon](https://extensions.blender.org/add-ons/miku-miku-toon/) | 3875 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); makes cameras/images/materials/node_groups/objects; disk files; handlers ; permissions: files |
| 717 | Sequence Loader | `sequence_loader` | [sequence-loader](https://extensions.blender.org/add-ons/sequence-loader/) | 3846 | GPL-3.0-or-later | 4.2.0+ | props on Mesh/Object/Scene; makes collections/meshes/objects; disk files; handlers ; permissions: files |
| 718 | PyBtnBox | `py_btn_box` | [py-btn-box](https://extensions.blender.org/add-ons/py-btn-box/) | 3845 | GPL-3.0-or-later | 5.2.0+ | props on Scene; disk files ; permissions: files |
| 719 | Merge Selected Cameras | `Merge_selected_cameras` | [merge-selected-cameras](https://extensions.blender.org/add-ons/merge-selected-cameras/) | 3818 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 720 | Math Art | `math_art` | [math-art](https://extensions.blender.org/add-ons/math-art/) | 3797 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes cameras/collections/curves/images/lights/materials/meshes/node_groups; disk files; handlers |
| 721 | VRse FBX Batch Exporter | `vrsefbxbatchexporter` | [vrsefbxbatchexporter](https://extensions.blender.org/add-ons/vrsefbxbatchexporter/) | 3793 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 722 | Gp Select | `gp_select` | [gp-select](https://extensions.blender.org/add-ons/gp-select/) | 3783 | GPL-3.0-or-later | 4.5.0+ | props on Scene/WindowManager; makes curves/lattices/meshes/objects; handlers |
| 723 | ARKit Blendshape Helper | `arkit_blendshape_tools` | [arkit-blendshape-tools](https://extensions.blender.org/add-ons/arkit-blendshape-tools/) | 3770 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 724 | StepForge | `step_forge` | [step-forge](https://extensions.blender.org/add-ons/step-forge/) | 3718 | GPL-3.0-or-later | 4.2.0+ | makes collections/materials/meshes/objects; disk files ; permissions: files |
| 725 | Mass Keyframe | `mass_keyframe` | [mass-keyframe](https://extensions.blender.org/add-ons/mass-keyframe/) | 3704 | GPL-3.0-or-later | 5.1.0+ | none found |
| 726 | TopoPot - Retopology Tool | `topopot_retopo_tool` | [topopot-retopo-tool](https://extensions.blender.org/add-ons/topopot-retopo-tool/) | 3701 | GPL-3.0-or-later | 5.0.0+ | props on Scene/WindowManager; makes collections/meshes/objects; handlers |
| 727 | Navigation Puck Addon | `navigation_puck_addon` | [navigation-puck-addon](https://extensions.blender.org/add-ons/navigation-puck-addon/) | 3664 | GPL-3.0-or-later | 4.2.0+ | makes images |
| 728 | INU Tools (GTA SA) | `inu_tools_gta_sa` | [inu-tools-gta-sa](https://extensions.blender.org/add-ons/inu-tools-gta-sa/) | 3656 | GPL-3.0-or-later | 4.2.0 to <5.2.3 | props on Material/Mesh/Object/Scene/WindowManager; makes actions/armatures/cameras/collections/curves/images/libraries/lights; disk files; handlers ; permissions: files |
| 729 | Photo Relief | `photo_relief` | [photo-relief](https://extensions.blender.org/add-ons/photo-relief/) | 3653 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/meshes/objects ; permissions: files |
| 730 | K-Tools: Render Preset Manager | `k_tools_render_preset_manager` | [k-tools-render-preset-manager](https://extensions.blender.org/add-ons/k-tools-render-preset-manager/) | 3585 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes texts; disk files ; permissions: files |
| 731 | BFDS fire simulations | `bfds` | [bfds](https://extensions.blender.org/add-ons/bfds/) | 3566 | GPL-3.0-or-later | 5.2.0+ | property groups (attachment not found); makes collections/materials/meshes/objects/scenes/texts; disk files ; permissions: files/network |
| 732 | RollLux | `rolllux` | [rolllux](https://extensions.blender.org/add-ons/rolllux/) | 3562 | GPL-3.0-or-later, CC0-1.0 | 5.0.0+ | props on Object/Scene; makes collections/images/lights/objects/worlds; disk files; handlers ; permissions: files |
| 733 | Attribute Cleaner | `attribute_sweep` | [attribute-sweep](https://extensions.blender.org/add-ons/attribute-sweep/) | 3543 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 734 | Batch Render Actions | `batch_render_actions` | [batch-render-actions](https://extensions.blender.org/add-ons/batch-render-actions/) | 3540 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 735 | Geo Bake Batch | `geo_bake_batch` | [geo-bake-batch](https://extensions.blender.org/add-ons/geo-bake-batch/) | 3538 | GPL-3.0-or-later | 4.2.0+ | none found |
| 736 | Pie Customizer | `pie_customizer` | [pie-customizer](https://extensions.blender.org/add-ons/pie-customizer/) | 3522 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes libraries/objects; disk files ; permissions: files |
| 737 | MidiController | `midicontroller` | [midicontroller](https://extensions.blender.org/add-ons/midicontroller/) | 3521 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes texts; disk files; handlers |
| 738 | Quick Sidebar Switcher | `quick_sidebar_switcher` | [quick-sidebar-switcher](https://extensions.blender.org/add-ons/quick-sidebar-switcher/) | 3471 | GPL-3.0-or-later | 5.0.1+ | property groups (attachment not found) |
| 739 | Tetrominode | `tetrominode` | [tetrominode](https://extensions.blender.org/add-ons/tetrominode/) | 3466 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes collections/materials/meshes/node_groups/objects; disk files |
| 740 | Focal Length Tweaker | `FocalLengthTweaker` | [focallengthtweaker](https://extensions.blender.org/add-ons/focallengthtweaker/) | 3458 | GPL-3.0-or-later | 4.2.0+ | none found |
| 741 | Compositor File Output Replacer | `compositor_file_output_replacer` | [compositor-file-output-replacer](https://extensions.blender.org/add-ons/compositor-file-output-replacer/) | 3457 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 742 | Bugsnax Cache Importer/Exporter | `io_bugsnax` | [io-bugsnax](https://extensions.blender.org/add-ons/io-bugsnax/) | 3457 | GPL-3.0-or-later | 4.2.0+ | makes actions/armatures/collections/images/materials/meshes/objects; disk files |
| 743 | RenderCue | `rendercue` | [rendercue](https://extensions.blender.org/add-ons/rendercue/) | 3425 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes images/scenes/texts; disk files; handlers ; permissions: files/network |
| 744 | Restart | `restart` | [restart](https://extensions.blender.org/add-ons/restart/) | 3409 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 745 | Section Analysis Tool | `section_analysis_tool` | [section-analysis-tool](https://extensions.blender.org/add-ons/section-analysis-tool/) | 3409 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes materials |
| 746 | Smart Transform | `smart_transform` | [smart-transform](https://extensions.blender.org/add-ons/smart-transform/) | 3393 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 747 | Bake To Single Material | `bake_to_single_material` | [bake-to-single-material](https://extensions.blender.org/add-ons/bake-to-single-material/) | 3381 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes images/materials; disk files |
| 748 | Stroke Material Display | `stroke_material_display` | [stroke-material-display](https://extensions.blender.org/add-ons/stroke-material-display/) | 3367 | GPL-3.0-or-later | 4.5.0+ | props on WindowManager |
| 749 | MatWerk Picker | `matwerk_picker` | [matwerk-picker](https://extensions.blender.org/add-ons/matwerk-picker/) | 3345 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; node classes; makes images/materials |
| 750 | Exact Radius | `exact_radius` | [exact-radius](https://extensions.blender.org/add-ons/exact-radius/) | 3343 | GPL-3.0-or-later | 4.2.0+ | none found |
| 751 | OnlyBlends.Gamepad | `only_blends_gamepad` | [only-blends-gamepad](https://extensions.blender.org/add-ons/only-blends-gamepad/) | 3328 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes node_groups; disk files; handlers |
| 752 | Add Shader Attribute | `AddShaderAttribute` | [addshaderattribute](https://extensions.blender.org/add-ons/addshaderattribute/) | 3319 | GPL-3.0-or-later | 4.5.0+ | none found |
| 753 | Viewport FPS | `viewport_fps` | [viewport-fps](https://extensions.blender.org/add-ons/viewport-fps/) | 3316 | GPL-3.0-or-later | 4.2.0+ | none found |
| 754 | Visual limits | `visual_limits` | [visual-limits](https://extensions.blender.org/add-ons/visual-limits/) | 3310 | GPL-3.0-or-later | 4.3.0+ | none found |
| 755 | CamFree | `camfree` | [camfree](https://extensions.blender.org/add-ons/camfree/) | 3264 | GPL-3.0-or-later | 4.2.0+ | none found |
| 756 | Relief Rebake | `relief_rebake` | [relief-rebake](https://extensions.blender.org/add-ons/relief-rebake/) | 3261 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects |
| 757 | Smart Box Select | `smart_box_select` | [smart-box-select](https://extensions.blender.org/add-ons/smart-box-select/) | 3249 | GPL-3.0-or-later | 4.2.0+ | none found |
| 758 | SilhouetteToole | `SilhouetteToole` | [silhouettetoole](https://extensions.blender.org/add-ons/silhouettetoole/) | 3248 | GPL-3.0-or-later | 4.5.0+ | props on Scene |
| 759 | SimpleMIDI | `SimpleMIDI` | [simplemidi](https://extensions.blender.org/add-ons/simplemidi/) | 3246 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files; handlers ; permissions: files |
| 760 | TexOps | `texops` | [texops](https://extensions.blender.org/add-ons/texops/) | 3243 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files; handlers |
| 761 | Sculpt Stroke Replay | `sculpt_stroke_replay` | [sculpt-stroke-replay](https://extensions.blender.org/add-ons/sculpt-stroke-replay/) | 3224 | GPL-3.0-or-later | 4.2.0+ | makes objects |
| 762 | Script Launcher | `script_launcher` | [script-launcher](https://extensions.blender.org/add-ons/script-launcher/) | 3201 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes texts; handlers ; permissions: files |
| 763 | Pro 3D Dimension Tool | `pro_3d_dimension_tool` | [pro-3d-dimension-tool](https://extensions.blender.org/add-ons/pro-3d-dimension-tool/) | 3190 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/curves/fonts/materials/meshes/objects; disk files; handlers |
| 764 | Dynamic Render Border | `dynamic_render_border` | [dynamic-render-border](https://extensions.blender.org/add-ons/dynamic-render-border/) | 3172 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 765 | Ani Offset | `ani_offset` | [ani-offset](https://extensions.blender.org/add-ons/ani-offset/) | 3168 | GPL-3.0-or-later | 5.0.0+ | props on Scene |
| 766 | PropGon UV Trim | `propgon_uv_trim` | [propgon-uv-trim](https://extensions.blender.org/add-ons/propgon-uv-trim/) | 3165 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files ; permissions: files |
| 767 | R3F JSX/TSX Exporter | `br3f` | [br3f](https://extensions.blender.org/add-ons/br3f/) | 3158 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes texts; disk files ; permissions: files |
| 768 | LaTeX Text Generator | `latex_text_generator` | [latex-text-generator](https://extensions.blender.org/add-ons/latex-text-generator/) | 3143 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/curves/fonts/meshes/objects/texts ; permissions: files |
| 769 | MacBlend | `macblend` | [macblend](https://extensions.blender.org/add-ons/macblend/) | 3138 | GPL-3.0-or-later | 4.2.0+ | props on Image/Scene; makes images/node_groups; disk files; handlers ; permissions: files |
| 770 | Target Weld | `target_weld` | [target-weld](https://extensions.blender.org/add-ons/target-weld/) | 3121 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 771 | Transform Tools Core | `transform_tools_core_yiws` | [transform-tools-core-yiws](https://extensions.blender.org/add-ons/transform-tools-core-yiws/) | 3099 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 772 | GZM 3D model format | `gzm_mod` | [gzm-mod](https://extensions.blender.org/add-ons/gzm-mod/) | 3098 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes actions/armatures/collections/images/meshes/objects; disk files |
| 773 | KN5 Tools | `kn5_blender_tools` | [kn5-blender-tools](https://extensions.blender.org/add-ons/kn5-blender-tools/) | 3098 | GPL-3.0-or-later | 5.0.0+ | props on Collection/Scene; makes collections/images/materials/meshes/objects; disk files ; permissions: files |
| 774 | FreePicker | `freepicker` | [freepicker](https://extensions.blender.org/add-ons/freepicker/) | 3089 | GPL-3.0-or-later | 5.0.0+ | props on Object/Scene; disk files ; permissions: files |
| 775 | Tree Clipper | `tree_clipper` | [tree-clipper](https://extensions.blender.org/add-ons/tree-clipper/) | 3066 | GPL-3.0-or-later | 5.0.0 to <5.3.0 | props on Scene; node classes; makes curves/libraries/materials/node_groups; disk files |
| 776 | Zeeks Flow | `zeeks_flow` | [zeeks-flow](https://extensions.blender.org/add-ons/zeeks-flow/) | 3062 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes node_groups; disk files; handlers |
| 777 | OMI Physics Body glTF Extension | `omi_physics_body_gltf_extension` | [omi-physics-body-gltf-extension](https://extensions.blender.org/add-ons/omi-physics-body-gltf-extension/) | 3056 | GPL-3.0-or-later | 5.0.0+ | props on Object; disk files ; permissions: files |
| 778 | Xbox Controller Camera | `xbox_controller_camera` | [xbox-controller-camera](https://extensions.blender.org/add-ons/xbox-controller-camera/) | 3051 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 779 | Editable Motion Paths | `editable_motion_paths` | [editable-motion-paths](https://extensions.blender.org/add-ons/editable-motion-paths/) | 3051 | GPL-3.0-or-later | 4.4.0+ | props on Scene/WindowManager; makes actions/collections/curves/images/materials/meshes/objects/scenes; disk files; handlers ; permissions: files |
| 780 | LinkFlow | `linkflow` | [linkflow](https://extensions.blender.org/add-ons/linkflow/) | 3028 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes texts; disk files ; permissions: clipboard |
| 781 | Pataz Auto Hide Overlays | `pataz_auto_hide_overlays` | [pataz-auto-hide-overlays](https://extensions.blender.org/add-ons/pataz-auto-hide-overlays/) | 3023 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 782 | Batch Bone Constraints | `batch_bone_constraints` | [batch-bone-constraints](https://extensions.blender.org/add-ons/batch-bone-constraints/) | 3005 | GPL-3.0-or-later | 4.2.0+ | none found |
| 783 | MaskToVertexColorPro | `Mask_To_Vertex_Color_Pro` | [mask-to-vertex-color-pro](https://extensions.blender.org/add-ons/mask-to-vertex-color-pro/) | 2989 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images ; permissions: files |
| 784 | Marching Cube | `marchingcube` | [marchingcube](https://extensions.blender.org/add-ons/marchingcube/) | 2986 | GPL-3.0-or-later | 5.1.0+ | not scanned (archive over 25 MB) |
| 785 | Reset Workspace | `reset_workspace` | [reset-workspace](https://extensions.blender.org/add-ons/reset-workspace/) | 2947 | GPL-3.0-or-later | 4.2.0+ | none found |
| 786 | Smart Mesh Cleaner Pro | `smart_mesh_cleaner_pro` | [smart-mesh-cleaner-pro](https://extensions.blender.org/add-ons/smart-mesh-cleaner-pro/) | 2930 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections |
| 787 | Zeeks Auto UV Unwrap | `zeeks_auto_uv_unwrap` | [zeeks-auto-uv-unwrap](https://extensions.blender.org/add-ons/zeeks-auto-uv-unwrap/) | 2927 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 788 | Keychain Builder | `keychain_builder` | [keychain-builder](https://extensions.blender.org/add-ons/keychain-builder/) | 2921 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes fonts/meshes/metaballs/objects |
| 789 | SoftViz Pro | `softviz_pro` | [softviz-pro](https://extensions.blender.org/add-ons/softviz-pro/) | 2900 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes node_groups; disk files; handlers |
| 790 | VMC Link | `vmc_link` | [vmc-link](https://extensions.blender.org/add-ons/vmc-link/) | 2897 | GPL-3.0-or-later | 4.2.0+ | makes armatures/objects ; permissions: network |
| 791 | Edit Instanced Collection | `edit_instanced_collection` | [edit-instanced-collection](https://extensions.blender.org/add-ons/edit-instanced-collection/) | 2889 | GPL-3.0-or-later | 4.2.0+ | makes scenes |
| 792 | QuickPath RKNZ | `quickpath_rknz` | [quickpath-rknz](https://extensions.blender.org/add-ons/quickpath-rknz/) | 2887 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 793 | All Objects into Assets | `all_objects_into_assets` | [all-objects-into-assets](https://extensions.blender.org/add-ons/all-objects-into-assets/) | 2884 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); makes collections ; permissions: files |
| 794 | Pascal | `pascal` | [pascal](https://extensions.blender.org/add-ons/pascal/) | 2884 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes cameras/collections/images/lights/materials/meshes/objects/worlds; disk files ; permissions: files/network |
| 795 | Show Curve Length | `show_curve_length` | [show-curve-length](https://extensions.blender.org/add-ons/show-curve-length/) | 2879 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes node_groups |
| 796 | Face Shape Key Rig | `face_shapekey_rig` | [face-shapekey-rig](https://extensions.blender.org/add-ons/face-shapekey-rig/) | 2874 | GPL-3.0-or-later | 5.2.0+ | props on PoseBone/Scene; makes armatures/collections/curves/fonts/images/materials/meshes/node_groups; disk files; handlers ; permissions: files/network |
| 797 | The Better Baker - PBR Baker | `thebetterbaker` | [thebetterbaker](https://extensions.blender.org/add-ons/thebetterbaker/) | 2874 | GPL-3.0-or-later | 5.1.0+ | props on Scene; node classes; makes images; disk files ; permissions: files |
| 798 | Batch Texture Converter | `batch_texture_converter` | [batch-texture-converter](https://extensions.blender.org/add-ons/batch-texture-converter/) | 2863 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images; disk files ; permissions: files |
| 799 | Origin Master Tools | `origin_point_tools` | [origin-point-tools](https://extensions.blender.org/add-ons/origin-point-tools/) | 2845 | GPL-3.0-or-later | 5.0.0+ | props on Scene |
| 800 | Helio | `helio` | [helio](https://extensions.blender.org/add-ons/helio/) | 2826 | GPL-3.0-or-later | 5.0.0+ | props on Scene; node classes; makes worlds |
| 801 | Camera2View | `marko_camera2view` | [marko-camera2view](https://extensions.blender.org/add-ons/marko-camera2view/) | 2825 | GPL-3.0-or-later | 4.2.0 to <4.5.0 | props on Camera; makes cameras/objects; handlers |
| 802 | Toggle Emulate 3 Button Mouse | `EMU3BM` | [emu3bm](https://extensions.blender.org/add-ons/emu3bm/) | 2814 | GPL-3.0-or-later | 4.2.0+ | none found |
| 803 | 3D Cursor Transform | `cursor_transform` | [cursor-transform](https://extensions.blender.org/add-ons/cursor-transform/) | 2810 | GPL-3.0-or-later | 4.5.0+ | session props only (WindowManager/Screen/Workspace) |
| 804 | expLODe | `expLODe` | [explode](https://extensions.blender.org/add-ons/explode/) | 2805 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 805 | Text editor for Development | `text_editor_for_development` | [text-editor-for-development](https://extensions.blender.org/add-ons/text-editor-for-development/) | 2788 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes texts ; permissions: files/network |
| 806 | Dissolve 2-Edge Vertices | `Dissolve2EdgeVertices` | [dissolve2edgevertices](https://extensions.blender.org/add-ons/dissolve2edgevertices/) | 2785 | GPL-3.0-or-later | 4.2.0+ | none found |
| 807 | E57 Point Cloud Importer | `import_e57` | [import-e57](https://extensions.blender.org/add-ons/import-e57/) | 2757 | GPL-3.0-or-later | 5.0.1+ | makes materials/meshes/objects |
| 808 | UVO | `uvo_overlays` | [uvo-overlays](https://extensions.blender.org/add-ons/uvo-overlays/) | 2751 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; handlers |
| 809 | Animal Animator | `animal_animator` | [animal-animator](https://extensions.blender.org/add-ons/animal-animator/) | 2743 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes actions; disk files ; permissions: files |
| 810 | Unreal Groom Importer | `ue_groom_importer` | [ue-groom-importer](https://extensions.blender.org/add-ons/ue-groom-importer/) | 2730 | GPL-3.0-or-later | 5.2.0+ | makes libraries; disk files ; permissions: files |
| 811 | Theme Property Finder | `theme_property_finder` | [theme-property-finder](https://extensions.blender.org/add-ons/theme-property-finder/) | 2725 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 812 | Keymap Visualizer | `keymap_visualizer` | [keymap-visualizer](https://extensions.blender.org/add-ons/keymap-visualizer/) | 2717 | GPL-3.0-or-later | 5.1.0+ | makes images; disk files ; permissions: files/clipboard |
| 813 | Scene Duration Display | `Scene_Duration_Display` | [scene-duration-display](https://extensions.blender.org/add-ons/scene-duration-display/) | 2678 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 814 | Folded Paper Engine | `folded_paper_engine` | [folded-paper-engine](https://extensions.blender.org/add-ons/folded-paper-engine/) | 2676 | GPL-3.0-or-later, MIT | 4.4.0+ | props on Action/Material/Object/Scene; makes actions; disk files |
| 815 | JSBSim Viewer | `io_scene_jsbsim` | [io-scene-jsbsim](https://extensions.blender.org/add-ons/io-scene-jsbsim/) | 2673 | GPL-3.0-or-later | 4.2.0 to <6.0.0 | makes collections |
| 816 | Rig Bridge | `humanoid_remap_studio` | [humanoid-remap-studio](https://extensions.blender.org/add-ons/humanoid-remap-studio/) | 2647 | GPL-3.0-or-later | 4.2.0 to <5.3.0 | props on Scene; makes actions; disk files |
| 817 | NLA Empty Track Cleanup RKNZ | `delete_empty_nla_tracks` | [delete-empty-nla-tracks](https://extensions.blender.org/add-ons/delete-empty-nla-tracks/) | 2639 | GPL-3.0-or-later | 4.2.0+ | none found |
| 818 | Damped Track Chain | `damped_track_chain` | [damped-track-chain](https://extensions.blender.org/add-ons/damped-track-chain/) | 2639 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 819 | GhostView | `ghostview` | [ghostview](https://extensions.blender.org/add-ons/ghostview/) | 2627 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager |
| 820 | Multi Files Bookmark | `Multi_Files_Bookmark` | [multi-files-bookmark](https://extensions.blender.org/add-ons/multi-files-bookmark/) | 2607 | GPL-3.0-or-later | 5.0.0+ | props on WindowManager; makes images; disk files; handlers |
| 821 | Chord Song | `chordsong` | [chordsong](https://extensions.blender.org/add-ons/chordsong/) | 2582 | GPL-3.0-or-later | 5.0.0+ | property groups (attachment not found); makes texts; disk files; handlers |
| 822 | BL Easy Crop | `BL_EasyCrop` | [bl-easycrop](https://extensions.blender.org/add-ons/bl-easycrop/) | 2577 | GPL-3.0-or-later | 4.4.0+ | disk files |
| 823 | Attrio CSV | `attrio_csv` | [attrio-csv](https://extensions.blender.org/add-ons/attrio-csv/) | 2557 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes libraries/meshes/objects; disk files |
| 824 | Local View by collection | `local_view_collection` | [local-view-collection](https://extensions.blender.org/add-ons/local-view-collection/) | 2537 | GPL-3.0-or-later | 4.2.0+ | none found |
| 825 | FTW Flattening Toolset | `ftw_flattening_toolset` | [ftw-flattening-toolset](https://extensions.blender.org/add-ons/ftw-flattening-toolset/) | 2505 | GPL-3.0-or-later | 5.0.0+ | props on Object/Scene; makes curves/images/materials/meshes/objects; handlers |
| 826 | ID Tools | `data_scale` | [data-scale](https://extensions.blender.org/add-ons/data-scale/) | 2493 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; node classes; makes scenes; disk files ; permissions: files |
| 827 | Text Helper | `TextHelper` | [texthelper](https://extensions.blender.org/add-ons/texthelper/) | 2478 | GPL-3.0-or-later | 5.2.0+ | props on WindowManager; makes curves/fonts/objects; disk files; handlers ; permissions: files/clipboard |
| 828 | Planar Sculpting | `sculpting_planar_clo` | [sculpting-planar-clo](https://extensions.blender.org/add-ons/sculpting-planar-clo/) | 2476 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects; disk files; handlers |
| 829 | ParaRig | `para_rig` | [para-rig](https://extensions.blender.org/add-ons/para-rig/) | 2474 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/curves/materials/meshes/objects; handlers |
| 830 | Reset Custom Properties | `bl_reset_custom_properties` | [bl-reset-custom-properties](https://extensions.blender.org/add-ons/bl-reset-custom-properties/) | 2473 | GPL-3.0-or-later | 4.2.0+ | none found |
| 831 | LookDeck | `pbr_lookdev` | [pbr-lookdev](https://extensions.blender.org/add-ons/pbr-lookdev/) | 2473 | GPL-3.0-or-later | 5.1.0+ | props on Material/WindowManager; node classes; makes cameras/collections/images/materials/meshes/objects/worlds; disk files ; permissions: files |
| 832 | Startup Preset Manager | `preset_startup_manager` | [preset-startup-manager](https://extensions.blender.org/add-ons/preset-startup-manager/) | 2422 | GPL-3.0-or-later | 4.5.0+ | props on WindowManager; makes texts; disk files; handlers |
| 833 | GS Model Helper | `goldsrc_model_helper` | [goldsrc-model-helper](https://extensions.blender.org/add-ons/goldsrc-model-helper/) | 2421 | GPL-3.0-or-later | 4.2.0+ | props on Scene ; permissions: files |
| 834 | Auto Paint Boundaries | `auto_paint_boundaries` | [auto-paint-boundaries](https://extensions.blender.org/add-ons/auto-paint-boundaries/) | 2408 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; handlers |
| 835 | Unitypackage Importer | `unitypackage_loader` | [unitypackage-loader](https://extensions.blender.org/add-ons/unitypackage-loader/) | 2396 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); makes cameras/collections/images/libraries/lights/materials/meshes/node_groups; disk files ; permissions: files |
| 836 | Quill Import/Export | `quill` | [quill](https://extensions.blender.org/add-ons/quill/) | 2381 | GPL-3.0-or-later | 4.2.0+ | props on Mesh/Object; makes cameras/curves/grease_pencils/grease_pencils_v3/images/materials/meshes/objects; disk files ; permissions: files |
| 837 | Areas by Materials | `Areas_by_Materials` | [areas-by-materials](https://extensions.blender.org/add-ons/areas-by-materials/) | 2364 | GPL-3.0-or-later | 4.2.0+ | none found |
| 838 | Render Notifications | `render_notifications_extension` | [render-notifications-extension](https://extensions.blender.org/add-ons/render-notifications-extension/) | 2358 | GPL-3.0-or-later | 4.3.2+ | props on Scene; disk files ; permissions: network |
| 839 | Ichno | `ichno` | [ichno](https://extensions.blender.org/add-ons/ichno/) | 2356 | GPL-3.0-or-later | 4.3.0+ | props on Scene/WindowManager; makes cameras/images/materials/meshes/objects; disk files; handlers ; permissions: files |
| 840 | Rig UE5 Exporter | `blender2ue_rig_exporter` | [blender2ue-rig-exporter](https://extensions.blender.org/add-ons/blender2ue-rig-exporter/) | 2343 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 841 | B3D UI Language Loop | `b3d_ui_langloop` | [b3d-ui-langloop](https://extensions.blender.org/add-ons/b3d-ui-langloop/) | 2331 | GPL-3.0-or-later | 5.0.0+ | none found |
| 842 | Auto Track Weights | `auto_track_weights` | [auto-track-weights](https://extensions.blender.org/add-ons/auto-track-weights/) | 2312 | GPL-3.0-or-later | 4.2.0+ | none found |
| 843 | Render Webhook | `render_webhook` | [render-webhook](https://extensions.blender.org/add-ons/render-webhook/) | 2305 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: network |
| 844 | Gather Resources | `gather_resources` | [gather-resources](https://extensions.blender.org/add-ons/gather-resources/) | 2305 | GPL-3.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 845 | Shape Key Helper | `shape_key_helper` | [shape-key-helper](https://extensions.blender.org/add-ons/shape-key-helper/) | 2301 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 846 | VSE Shapes | `vse_shapes` | [vse-shapes](https://extensions.blender.org/add-ons/vse-shapes/) | 2296 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files; handlers ; permissions: files |
| 847 | UV Layers Tools (ULT) | `uv_layers_tools_ult` | [uv-layers-tools-ult](https://extensions.blender.org/add-ons/uv-layers-tools-ult/) | 2292 | GPL-3.0-or-later | 4.5.0+ | props on Scene; handlers |
| 848 | Time Theme Switcher | `time_theme_switcher` | [time-theme-switcher](https://extensions.blender.org/add-ons/time-theme-switcher/) | 2284 | GPL-3.0-or-later | 4.2.0+ | handlers ; permissions: files |
| 849 | JCut - Cut faster with a hotkey | `jcut` | [jcut](https://extensions.blender.org/add-ons/jcut/) | 2274 | GPL-3.0-or-later | 4.2.0+ | none found |
| 850 | Generate Tree Plugin | `generate_tree_plugin` | [generate-tree-plugin](https://extensions.blender.org/add-ons/generate-tree-plugin/) | 2260 | GPL-3.0-or-later | 5.0.1+ | props on Scene; makes collections/materials/meshes/objects; disk files |
| 851 | Smart Rotation Reset | `smart_rotation_reset` | [smart-rotation-reset](https://extensions.blender.org/add-ons/smart-rotation-reset/) | 2256 | GPL-3.0-or-later | 4.2.0+ | none found |
| 852 | Shirakumo SF3 IO | `SHIRAKUMO_sf3_io` | [shirakumo-sf3-io](https://extensions.blender.org/add-ons/shirakumo-sf3-io/) | 2238 | GPL-3.0-or-later, Zlib | 4.2.0+ | makes images/materials/meshes/objects; disk files ; permissions: files |
| 853 | Quick N-panel | `quick_n_panel` | [quick-n-panel](https://extensions.blender.org/add-ons/quick-n-panel/) | 2236 | GPL-3.0-or-later, CC0-1.0 | 5.0.0+ | property groups (attachment not found); makes images; disk files; handlers ; permissions: files |
| 854 | Multirow | `multirow` | [multirow](https://extensions.blender.org/add-ons/multirow/) | 2233 | GPL-3.0-or-later | 4.4.3+ | props on Text; makes texts |
| 855 | Three d Cursor Snap | `Three_d_Cursor_Snap` | [three-d-cursor-snap](https://extensions.blender.org/add-ons/three-d-cursor-snap/) | 2229 | GPL-3.0-or-later | 4.2.0+ | none found |
| 856 | Spine IO | `spine_io` | [spine-io](https://extensions.blender.org/add-ons/spine-io/) | 2225 | GPL-3.0-or-later | 4.2.0+ | props on Material; node classes; makes node_groups; disk files ; permissions: files |
| 857 | Sprite Sheet Generator | `sprite_sheet_generator` | [sprite-sheet-generator](https://extensions.blender.org/add-ons/sprite-sheet-generator/) | 2215 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files ; permissions: files |
| 858 | Mat-Baker | `mat_baker` | [mat-baker](https://extensions.blender.org/add-ons/mat-baker/) | 2211 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/materials/meshes/objects/scenes; disk files ; permissions: files |
| 859 | Cut Plane | `cut_plane` | [cut-plane](https://extensions.blender.org/add-ons/cut-plane/) | 2198 | GPL-3.0-or-later, CC0-1.0 | 4.5.0+ | props on WindowManager; makes meshes; disk files; handlers ; permissions: clipboard |
| 860 | QuickSigns | `quick_signs` | [quick-signs](https://extensions.blender.org/add-ons/quick-signs/) | 2186 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes fonts/materials; disk files ; permissions: files/network |
| 861 | TRIDENT | `trident` | [trident](https://extensions.blender.org/add-ons/trident/) | 2184 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes materials/meshes/node_groups/objects/scenes; disk files ; permissions: files |
| 862 | NURBS/Poly Fillet Tool | `curve_fillet_tool` | [curve-fillet-tool](https://extensions.blender.org/add-ons/curve-fillet-tool/) | 2169 | GPL-3.0-or-later | 4.2.5+ | none found |
| 863 | Linkage Marking Menu | `LinkageMarkingMenu` | [linkagemarkingmenu](https://extensions.blender.org/add-ons/linkagemarkingmenu/) | 2164 | GPL-3.0-or-later | 4.2.0+ | none found |
| 864 | RootMaker | `root_maker` | [root-maker](https://extensions.blender.org/add-ons/root-maker/) | 2164 | GPL-3.0-or-later | 5.0.0+ | props on Scene |
| 865 | OnlyBlends.Mixer | `only_blends_mixer` | [only-blends-mixer](https://extensions.blender.org/add-ons/only-blends-mixer/) | 2161 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes actions/meshes/node_groups/objects/sounds; handlers |
| 866 | Export Curve To Json | `export_curve_to_json` | [export-curve-to-json](https://extensions.blender.org/add-ons/export-curve-to-json/) | 2158 | GPL-3.0-or-later | 4.2.0+ | makes curves/objects; disk files |
| 867 | Randomize Noise Offset | `randomize_noise_offset` | [randomize-noise-offset](https://extensions.blender.org/add-ons/randomize-noise-offset/) | 2131 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 868 | Replace With Copy | `replace_with_copy` | [replace-with-copy](https://extensions.blender.org/add-ons/replace-with-copy/) | 2124 | GPL-3.0-or-later | 4.2.0+ | none found |
| 869 | Erosion terrain generator | `erosion_terrain_extension` | [erosion-terrain-extension](https://extensions.blender.org/add-ons/erosion-terrain-extension/) | 2095 | GPL-3.0-or-later | 5.2.0+ | props on Scene; makes materials/meshes/objects |
| 870 | Monty Batch Exporter | `batch_exporter` | [batch-exporter](https://extensions.blender.org/add-ons/batch-exporter/) | 2086 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files ; permissions: files |
| 871 | Hair Net | `hair_net` | [hair-net](https://extensions.blender.org/add-ons/hair-net/) | 2082 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes collections |
| 872 | tmeasure | `tmeasure` | [tmeasure](https://extensions.blender.org/add-ons/tmeasure/) | 2081 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 873 | NK Auto IK | `nk_auto_ik` | [nk-auto-ik](https://extensions.blender.org/add-ons/nk-auto-ik/) | 2077 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes meshes/objects |
| 874 | VRML2 Exporter | `io_scene_vrml2_export` | [io-scene-vrml2-export](https://extensions.blender.org/add-ons/io-scene-vrml2-export/) | 2059 | GPL-3.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 875 | Multi Adjust | `multi_adjust` | [multi-adjust](https://extensions.blender.org/add-ons/multi-adjust/) | 2038 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 876 | Sculpt Pose Chain Tool | `sculpt_pose_chain_tool` | [sculpt-pose-chain-tool](https://extensions.blender.org/add-ons/sculpt-pose-chain-tool/) | 2008 | GPL-3.0-or-later | 4.3.0+ | props on Object; makes armatures/objects |
| 877 | Dynamic Color Palette | `dynamic_color_palette` | [dynamic-color-palette](https://extensions.blender.org/add-ons/dynamic-color-palette/) | 2002 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images/materials; disk files; handlers |
| 878 | MasterMoldSizer | `moldsizer` | [moldsizer](https://extensions.blender.org/add-ons/moldsizer/) | 1998 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections; disk files; handlers ; permissions: files/clipboard |
| 879 | Handheld Loop | `handheld_loop` | [handheld-loop](https://extensions.blender.org/add-ons/handheld-loop/) | 1995 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files |
| 880 | Photometric Light Plus | `photometric_light_plus` | [photometric-light-plus](https://extensions.blender.org/add-ons/photometric-light-plus/) | 1942 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); makes lights/objects/texts; disk files ; permissions: files |
| 881 | Sierpinski Triangle | `sierpinski_triangle` | [sierpinski-triangle](https://extensions.blender.org/add-ons/sierpinski-triangle/) | 1935 | GPL-3.0-or-later | 4.2.0+ | makes meshes/objects |
| 882 | GeneradorMapsPbr | `tu_addon_id` | [tu-addon-id](https://extensions.blender.org/add-ons/tu-addon-id/) | 1931 | GPL-3.0-or-later | 4.4.0+ | makes images |
| 883 | Viewport Rulers | `viewport_rulers` | [viewport-rulers](https://extensions.blender.org/add-ons/viewport-rulers/) | 1929 | GPL-3.0-or-later | 5.2.0+ | props on Scene |
| 884 | VNF Export Extension | `blender_vnf_exporter_extension` | [blender-vnf-exporter-extension](https://extensions.blender.org/add-ons/blender-vnf-exporter-extension/) | 1907 | GPL-3.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 885 | Formula to Nodes | `formula_to_nodes` | [formula-to-nodes](https://extensions.blender.org/add-ons/formula-to-nodes/) | 1897 | GPL-3.0-or-later | 5.2.0+ | props on Scene; makes node_groups/texts; disk files; handlers ; permissions: files/network/clipboard |
| 886 | Isometric Scene Setup | `isometric_scene_setup` | [isometric-scene-setup](https://extensions.blender.org/add-ons/isometric-scene-setup/) | 1887 | GPL-3.0-or-later, MIT | 4.2.0+ | props on Scene; makes cameras/materials/objects |
| 887 | Theme Tamer | `Theme_Tamer` | [theme-tamer](https://extensions.blender.org/add-ons/theme-tamer/) | 1866 | GPL-3.0-or-later | 5.2.0+ | props on WindowManager; disk files; handlers |
| 888 | SnapSplit | `snapsplit` | [snapsplit](https://extensions.blender.org/add-ons/snapsplit/) | 1860 | GPL-3.0-or-later | 4.2.0+ | props on Scene/WindowManager; makes collections/materials/meshes/objects; disk files; handlers |
| 889 | Sprocket Tools | `sprocket_tools` | [sprocket-tools](https://extensions.blender.org/add-ons/sprocket-tools/) | 1856 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes meshes/objects; disk files ; permissions: files |
| 890 | GDSII Importer | `import_gdsii` | [import-gdsii](https://extensions.blender.org/add-ons/import-gdsii/) | 1838 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) |
| 891 | OBJSequence | `stop_motion_obj2` | [stop-motion-obj2](https://extensions.blender.org/add-ons/stop-motion-obj2/) | 1831 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes collections/meshes/objects; handlers ; permissions: files |
| 892 | BatchForge: Batch Export Tool | `batchforge_batch_export` | [batchforge-batch-export](https://extensions.blender.org/add-ons/batchforge-batch-export/) | 1827 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes objects/scenes; disk files ; permissions: files |
| 893 | Zeeks Hair | `zephyrhair_dynamics` | [zephyrhair-dynamics](https://extensions.blender.org/add-ons/zephyrhair-dynamics/) | 1799 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes lattices/objects |
| 894 | Leaf Gen | `leaf_gen` | [leaf-gen](https://extensions.blender.org/add-ons/leaf-gen/) | 1799 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) |
| 895 | Retro Console Lite | `retro_console_lite` | [retro-console-lite](https://extensions.blender.org/add-ons/retro-console-lite/) | 1788 | GPL-3.0-or-later | 4.4.3 to <5.0.0 | makes images |
| 896 | Papercraft Pro | `papercraft_pro` | [papercraft-pro](https://extensions.blender.org/add-ons/papercraft-pro/) | 1782 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes armatures/cameras/collections/images/lights/materials/meshes/node_groups; disk files; handlers ; permissions: files |
| 897 | HABD Loop Reducer | `habd_loop_reducer` | [habd-loop-reducer](https://extensions.blender.org/add-ons/habd-loop-reducer/) | 1766 | GPL-3.0-or-later | 5.2.0+ | props on Scene |
| 898 | Blend Project Packer | `blend_project_packer` | [blend-project-packer](https://extensions.blender.org/add-ons/blend-project-packer/) | 1755 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); disk files; handlers ; permissions: files |
| 899 | Section Cut | `slice_plane` | [slice-plane](https://extensions.blender.org/add-ons/slice-plane/) | 1739 | GPL-3.0-or-later | 4.2.0+ | makes curves/meshes/objects; disk files |
| 900 | Unravel | `unravel` | [unravel](https://extensions.blender.org/add-ons/unravel/) | 1729 | GPL-3.0-or-later | 5.2.0+ | props on Object; makes collections/curves/hair_curves/libraries/materials/meshes/objects; disk files |
| 901 | Scene Retimer | `scene_retimer` | [scene-retimer](https://extensions.blender.org/add-ons/scene-retimer/) | 1721 | GPL-3.0-or-later | 4.2.0+ | props on Scene; handlers |
| 902 | dy Pack Master | `dy_pack_master` | [dy-pack-master](https://extensions.blender.org/add-ons/dy-pack-master/) | 1707 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files; handlers ; permissions: files |
| 903 | Frame Flow Beta | `FrameFlowBlender` | [frameflowblender](https://extensions.blender.org/add-ons/frameflowblender/) | 1697 | GPL-3.0-or-later | 4.3.0+ | props on Scene; makes texts |
| 904 | three.js ObjectLoader | `io_mesh_threejs_objectloader` | [io-mesh-threejs-objectloader](https://extensions.blender.org/add-ons/io-mesh-threejs-objectloader/) | 1692 | GPL-3.0-or-later | 4.2.0+ | makes cameras/lights/materials/meshes/objects; disk files ; permissions: files |
| 905 | SPEEDZONE | `speedzone` | [speedzone](https://extensions.blender.org/add-ons/speedzone/) | 1690 | GPL-3.0-or-later | 4.3.0 to <5.1.0 | props on Scene; makes curves/materials/objects |
| 906 | Asset Shelf Shortcut Display | `asset_shelf_shortcut_display` | [asset-shelf-shortcut-display](https://extensions.blender.org/add-ons/asset-shelf-shortcut-display/) | 1672 | GPL-3.0-or-later | 5.0.1+ | none found |
| 907 | Viewport Navigation Display | `viewport_navigation_display` | [viewport-navigation-display](https://extensions.blender.org/add-ons/viewport-navigation-display/) | 1664 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 908 | Batch STL Export with geometry nodes overrides | `fast_batch_stl_exporter` | [fast-batch-stl-exporter](https://extensions.blender.org/add-ons/fast-batch-stl-exporter/) | 1658 | GPL-3.0-or-later | 5.2.0+ | props on Scene; node classes; disk files |
| 909 | Pataz Thumbnail Toolz | `pataz_thumbnail_toolz` | [pataz-thumbnail-toolz](https://extensions.blender.org/add-ons/pataz-thumbnail-toolz/) | 1653 | GPL-3.0-or-later | 4.2.0+ | makes images ; permissions: files |
| 910 | Keyboard Layout Emulation | `keyboard_layout_emulation` | [keyboard-layout-emulation](https://extensions.blender.org/add-ons/keyboard-layout-emulation/) | 1637 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; disk files; handlers ; permissions: files |
| 911 | Screenwriter | `screenwriter` | [screenwriter](https://extensions.blender.org/add-ons/screenwriter/) | 1632 | GPL-3.0-or-later | 4.2.0+ | makes scenes/texts; disk files; handlers ; permissions: files |
| 912 | BLeQ | `BLeQ_Extension` | [bleq-extension](https://extensions.blender.org/add-ons/bleq-extension/) | 1622 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 913 | RefBoard | `refboard` | [refboard](https://extensions.blender.org/add-ons/refboard/) | 1620 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); node classes; makes images/node_groups; disk files ; permissions: files |
| 914 | Unity Style Walk Navigation | `unity_style_walk_navigation` | [unity-style-walk-navigation](https://extensions.blender.org/add-ons/unity-style-walk-navigation/) | 1614 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 915 | Palette Colorizer | `palette_colorizer` | [palette-colorizer](https://extensions.blender.org/add-ons/palette-colorizer/) | 1612 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images/materials; disk files; handlers ; permissions: files/clipboard |
| 916 | Toggle Orbit Method (Turntable / Trackball) | `toggle_orbit_method` | [toggle-orbit-method](https://extensions.blender.org/add-ons/toggle-orbit-method/) | 1603 | GPL-3.0-or-later | 4.2.0+ | none found |
| 917 | IFC Mesh Importer | `ifc_mesh_importer` | [ifc-mesh-importer](https://extensions.blender.org/add-ons/ifc-mesh-importer/) | 1602 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) ; permissions: files |
| 918 | UV Islands Edge | `uv_islands_edge` | [uv-islands-edge](https://extensions.blender.org/add-ons/uv-islands-edge/) | 1595 | GPL-3.0-or-later | 5.0.0+ | props on Scene; disk files; handlers ; permissions: files |
| 919 | Themeable Modes and Views | `themeable_local_view` | [themeable-local-view](https://extensions.blender.org/add-ons/themeable-local-view/) | 1590 | GPL-3.0-or-later | 4.2.0+ | handlers |
| 920 | Frames Per Beat | `frames_per_beat` | [frames-per-beat](https://extensions.blender.org/add-ons/frames-per-beat/) | 1556 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 921 | Black Hole Studio | `blackhole_studio` | [blackhole-studio](https://extensions.blender.org/add-ons/blackhole-studio/) | 1556 | GPL-3.0-or-later | 4.2.0+ | props on Object; makes cameras/images/materials/meshes/node_groups/objects/texts/worlds |
| 922 | Image Dimensions Viewer | `image_dimensions_viewer` | [image-dimensions-viewer](https://extensions.blender.org/add-ons/image-dimensions-viewer/) | 1555 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 923 | Beyond Channel Packer | `beyond_channel_packer` | [beyond-channel-packer](https://extensions.blender.org/add-ons/beyond-channel-packer/) | 1553 | GPL-3.0-or-later | 4.2.0 to <5.9.999 | props on Scene |
| 924 | Offset Rest Pose | `offset_rest_pose` | [offset-rest-pose](https://extensions.blender.org/add-ons/offset-rest-pose/) | 1553 | GPL-3.0-or-later | 5.2.0+ | none found |
| 925 | Majik Blender Edu | `majik_blender_edu_teacher` | [majik-blender-edu-teacher](https://extensions.blender.org/add-ons/majik-blender-edu-teacher/) | 1546 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes texts; disk files; handlers ; permissions: files/network |
| 926 | Omoospace | `omoospace` | [omoospace](https://extensions.blender.org/add-ons/omoospace/) | 1540 | GPL-3.0-or-later | 4.2.0+ | props on WindowManager; makes texts; disk files; handlers ; permissions: files |
| 927 | Bake Info | `cycles_bake_info` | [cycles-bake-info](https://extensions.blender.org/add-ons/cycles-bake-info/) | 1538 | GPL-3.0-or-later | 4.2.0+ | none found |
| 928 | CurioMesh | `curiomesh` | [curiomesh](https://extensions.blender.org/add-ons/curiomesh/) | 1529 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes curves/images/lattices/materials/meshes/objects; disk files; handlers ; permissions: files |
| 929 | Tracking Toolkit | `tracking_toolkit` | [tracking-toolkit](https://extensions.blender.org/add-ons/tracking-toolkit/) | 1522 | GPL-3.0-or-later | 5.0.0+ | props on Scene/WindowManager; makes actions/armatures/collections/objects; handlers ; permissions: files |
| 930 | img2cube | `img2cube` | [img2cube](https://extensions.blender.org/add-ons/img2cube/) | 1522 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes cameras/collections/objects |
| 931 | Momentum | `momentum` | [momentum](https://extensions.blender.org/add-ons/momentum/) | 1515 | GPL-3.0-or-later | 5.0.0+ | none found |
| 932 | NodeSync | `nodesync` | [nodesync](https://extensions.blender.org/add-ons/nodesync/) | 1486 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found); makes images/lights/materials/node_groups/worlds; disk files; handlers ; permissions: files/network |
| 933 | Any Image | `anyimage` | [anyimage](https://extensions.blender.org/add-ons/anyimage/) | 1481 | GPL-3.0-or-later | 4.5.0+ | not scanned (archive over 25 MB) ; permissions: files/clipboard |
| 934 | Croquis | `croquis` | [croquis](https://extensions.blender.org/add-ons/croquis/) | 1465 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files ; permissions: files |
| 935 | MeshDataTransfer | `mesh_data_transfer` | [mesh-data-transfer](https://extensions.blender.org/add-ons/mesh-data-transfer/) | 1450 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes meshes/objects |
| 936 | Auto-Scale FPS | `auto_scale_fps` | [auto-scale-fps](https://extensions.blender.org/add-ons/auto-scale-fps/) | 1444 | GPL-3.0-or-later | 5.2.0+ | props on WindowManager |
| 937 | GLB External Textures | `glb_external_textures` | [glb-external-textures](https://extensions.blender.org/add-ons/glb-external-textures/) | 1444 | GPL-3.0-or-later | 4.2.0+ | disk files ; permissions: files |
| 938 | Atlas2Mesh | `atlas2mesh` | [atlas2mesh](https://extensions.blender.org/add-ons/atlas2mesh/) | 1443 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/images/materials/meshes/objects ; permissions: files |
| 939 | Stack | `stack_node` | [stack-node](https://extensions.blender.org/add-ons/stack-node/) | 1432 | GPL-3.0-or-later | 4.5.0+ | property groups (attachment not found); makes node_groups |
| 940 | Backdrop | `backdrop` | [backdrop](https://extensions.blender.org/add-ons/backdrop/) | 1432 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes materials/meshes/objects |
| 941 | Batch Render View Layers | `BRVLayers` | [brvlayers](https://extensions.blender.org/add-ons/brvlayers/) | 1426 | GPL-3.0-or-later | 4.3.0+ | props on Scene/WindowManager; disk files |
| 942 | DepotKit | `depotkit` | [depotkit](https://extensions.blender.org/add-ons/depotkit/) | 1402 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 943 | Lightsaber VFX | `Lightsaber_VFX` | [lightsaber-vfx](https://extensions.blender.org/add-ons/lightsaber-vfx/) | 1395 | GPL-3.0-or-later | 5.0.1+ | props on Scene; makes collections/images/materials/movieclips/node_groups; disk files ; permissions: files |
| 944 | Custom Sky Texture | `custom_sky_texture` | [custom-sky-texture](https://extensions.blender.org/add-ons/custom-sky-texture/) | 1378 | GPL-3.0-or-later | 5.1.0+ | makes images/node_groups; handlers |
| 945 | Perspective Match | `perspective_match` | [perspective-match](https://extensions.blender.org/add-ons/perspective-match/) | 1367 | GPL-3.0-or-later | 5.2.0+ | props on Camera/Scene; makes cameras/images/objects ; permissions: files |
| 946 | STL Frame Sequence Exporter | `stl_frame_sequence_exporter` | [stl-frame-sequence-exporter](https://extensions.blender.org/add-ons/stl-frame-sequence-exporter/) | 1359 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes objects; disk files ; permissions: files |
| 947 | AutoAOV | `siemen_lens_blender_autoaov` | [siemen-lens-blender-autoaov](https://extensions.blender.org/add-ons/siemen-lens-blender-autoaov/) | 1358 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes node_groups; disk files ; permissions: files |
| 948 | Separate by Collision | `separate_by_collision` | [separate-by-collision](https://extensions.blender.org/add-ons/separate-by-collision/) | 1351 | GPL-3.0-or-later | 4.2.0+ | makes meshes |
| 949 | Y.A.H.A | `yaha` | [yaha](https://extensions.blender.org/add-ons/yaha/) | 1343 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images/lights/node_groups/objects/worlds; disk files ; permissions: files |
| 950 | Shaping Recorder | `shapingrecorder` | [shapingrecorder](https://extensions.blender.org/add-ons/shapingrecorder/) | 1327 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes meshes; disk files; handlers ; permissions: files |
| 951 | Frame Range Renderer | `frame_range_renderer` | [frame-range-renderer](https://extensions.blender.org/add-ons/frame-range-renderer/) | 1299 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 952 | Image Remap Canvas | `image_remap` | [image-remap](https://extensions.blender.org/add-ons/image-remap/) | 1298 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images; disk files |
| 953 | Attribute Baker | `attribute_baker` | [attribute-baker](https://extensions.blender.org/add-ons/attribute-baker/) | 1297 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes images/materials/objects; disk files ; permissions: files |
| 954 | H-Style RBD Nodes | `h_style_rbd_nodes` | [h-style-rbd-nodes](https://extensions.blender.org/add-ons/h-style-rbd-nodes/) | 1295 | GPL-3.0-or-later | 5.2.0+ | node classes; makes actions/armatures/collections/images/meshes/node_groups/objects/scenes; disk files; handlers ; permissions: files |
| 955 | Pataz Notes | `pataz_notes` | [pataz-notes](https://extensions.blender.org/add-ons/pataz-notes/) | 1294 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 956 | STMap Exporter | `stmap_exporter` | [stmap-exporter](https://extensions.blender.org/add-ons/stmap-exporter/) | 1290 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes images; disk files |
| 957 | SoleShapper | `soleshapper` | [soleshapper](https://extensions.blender.org/add-ons/soleshapper/) | 1266 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes materials/meshes/objects; disk files; handlers ; permissions: files |
| 958 | CV Auto Track | `cv_autotrack` | [cv-autotrack](https://extensions.blender.org/add-ons/cv-autotrack/) | 1261 | GPL-3.0-or-later | 4.2.0+ | not scanned (archive over 25 MB) |
| 959 | Material Randomizer Pro | `randomizer` | [randomizer](https://extensions.blender.org/add-ons/randomizer/) | 1258 | GPL-3.0-or-later | 5.0.0+ | props on Material/Node/NodeSocket; node classes; makes images; disk files |
| 960 | Unit to pixel converter | `unit_to_pixel_converter` | [unit-to-pixel-converter](https://extensions.blender.org/add-ons/unit-to-pixel-converter/) | 1242 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 961 | VoxelSim FEA - Linear FEA | `blendfea` | [blendfea](https://extensions.blender.org/add-ons/blendfea/) | 1241 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes collections/materials/meshes/node_groups/objects; disk files ; permissions: files |
| 962 | RMB Sort View Layers Alphabetically in Outliner-Scenes | `sort_viewlayers_rmb` | [sort-viewlayers-rmb](https://extensions.blender.org/add-ons/sort-viewlayers-rmb/) | 1235 | GPL-3.0-or-later | 4.2.0+ | none found |
| 963 | K3D UV Islands Keeper | `K3D_UV_Islands_Keeper` | [k3d-uv-islands-keeper](https://extensions.blender.org/add-ons/k3d-uv-islands-keeper/) | 1214 | GPL-3.0-or-later | 4.2.0+ | props on Object; disk files |
| 964 | Magic Wand | `magic_wand` | [magic-wand](https://extensions.blender.org/add-ons/magic-wand/) | 1213 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 965 | Image Zoom Overlay | `image_zoom_overlay` | [image-zoom-overlay](https://extensions.blender.org/add-ons/image-zoom-overlay/) | 1199 | GPL-3.0-or-later | 5.0.0+ | props on Scene ; permissions: files |
| 966 | Axonobox Lite | `anotherv_sketchtools_lite` | [anotherv-sketchtools-lite](https://extensions.blender.org/add-ons/anotherv-sketchtools-lite/) | 1198 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 967 | Time Stretch Sync | `time_stretch_sync` | [time-stretch-sync](https://extensions.blender.org/add-ons/time-stretch-sync/) | 1186 | GPL-3.0-or-later | 4.2.0+ | property groups (attachment not found) |
| 968 | Sculptools: Layers | `sculptools_layers` | [sculptools-layers](https://extensions.blender.org/add-ons/sculptools-layers/) | 1186 | GPL-3.0-or-later | 4.5.0+ | props on Object/Scene; makes collections/meshes/objects; handlers |
| 969 | Color Palette | `wittyming_color_palette` | [wittyming-color-palette](https://extensions.blender.org/add-ons/wittyming-color-palette/) | 1181 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes images; disk files; handlers |
| 970 | CryptoMatte ID Color | `CryptoMatte_ID_Color` | [cryptomatte-id-color](https://extensions.blender.org/add-ons/cryptomatte-id-color/) | 1178 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes node_groups; disk files; handlers |
| 971 | Texel Kit | `texel_kit` | [texel-kit](https://extensions.blender.org/add-ons/texel-kit/) | 1174 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes images/materials |
| 972 | Batch Asset Placer | `batch_asset_placer` | [batch-asset-placer](https://extensions.blender.org/add-ons/batch-asset-placer/) | 1166 | GPL-3.0-or-later | 4.5.0+ | props on Scene; makes libraries/objects |
| 973 | Object Reporter | `object_reporter` | [object-reporter](https://extensions.blender.org/add-ons/object-reporter/) | 1145 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 974 | Copy Relative Transform | `copy_relative_transform` | [copy-relative-transform](https://extensions.blender.org/add-ons/copy-relative-transform/) | 1136 | GPL-3.0-or-later | 4.2.0+ | none found |
| 975 | FlexyTrack | `flexytrack` | [flexytrack](https://extensions.blender.org/add-ons/flexytrack/) | 1136 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 976 | NoDot Names | `nodot_names` | [nodot-names](https://extensions.blender.org/add-ons/nodot-names/) | 1112 | GPL-3.0-or-later | 4.5.0+ | props on Scene; disk files |
| 977 | Render Subcollections | `render_subcollections` | [render-subcollections](https://extensions.blender.org/add-ons/render-subcollections/) | 1111 | GPL-3.0-or-later | 4.2.0+ | props on Collection/Scene; disk files |
| 978 | Reforge | `reforge` | [reforge](https://extensions.blender.org/add-ons/reforge/) | 1104 | GPL-3.0-or-later | 4.2.0+ | props on Scene; node classes; makes images; disk files |
| 979 | Comparable | `comparable` | [comparable](https://extensions.blender.org/add-ons/comparable/) | 1099 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 980 | Flattice | `flattice` | [flattice](https://extensions.blender.org/add-ons/flattice/) | 1098 | GPL-3.0-or-later | 4.2.0+ | props on Scene; makes lattices/objects |
| 981 | Fill Select Between | `fill_select_between` | [fill-select-between](https://extensions.blender.org/add-ons/fill-select-between/) | 1088 | GPL-3.0-or-later | 4.2.0+ | none found |
| 982 | Curve Profile Creator | `curve_profile_creator` | [curve-profile-creator](https://extensions.blender.org/add-ons/curve-profile-creator/) | 1081 | GPL-3.0-or-later | 5.2.0+ | props on Object/Scene; makes collections/curves/images/libraries/objects; disk files; handlers ; permissions: files |
| 983 | NLA Batch Editor | `nla_batch_editor` | [nla-batch-editor](https://extensions.blender.org/add-ons/nla-batch-editor/) | 1080 | GPL-3.0-or-later | 4.2.0+ | props on Scene |
| 984 | Mesh Expression Retargeter | `mesh_expression_retargeter` | [mesh-expression-retargeter](https://extensions.blender.org/add-ons/mesh-expression-retargeter/) | 1076 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files ; permissions: files |
| 985 | Robotics Animation Bone Coordinate Exporter | `robotics_animation_bone_coordinate_exporter` | [robotics-animation-bone-coordinate-exporter](https://extensions.blender.org/add-ons/robotics-animation-bone-coordinate-exporter/) | 1074 | GPL-3.0-or-later | 4.2.0+ | disk files |
| 986 | IMEBridge | `IMEBridge` | [imebridge](https://extensions.blender.org/add-ons/imebridge/) | 1073 | GPL-3.0-or-later | 5.0.0 to <5.3.0 | none found |
| 987 | Scene Director | `h4rb_scene_director` | [h4rb-scene-director](https://extensions.blender.org/add-ons/h4rb-scene-director/) | 1057 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes collections/images/libraries/lights/node_groups/objects/worlds; disk files |
| 988 | SciGraphs | `scigraphs` | [scigraphs](https://extensions.blender.org/add-ons/scigraphs/) | 1055 | GPL-3.0-or-later | 5.1.0+ | not scanned (archive over 25 MB) ; permissions: files/network |
| 989 | Output Setup Helper | `output_setup_helper` | [output-setup-helper](https://extensions.blender.org/add-ons/output-setup-helper/) | 1048 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes node_groups |
| 990 | Render Commander | `render_commander` | [render-commander](https://extensions.blender.org/add-ons/render-commander/) | 1041 | GPL-3.0-or-later | 5.2.0+ | property groups (attachment not found); makes texts; disk files ; permissions: files |
| 991 | Curve Forge | `bevel_curve_points` | [bevel-curve-points](https://extensions.blender.org/add-ons/bevel-curve-points/) | 1030 | GPL-3.0-or-later | 5.0.0+ | makes curves/meshes/objects |
| 992 | Sculpt Pose Sync | `sculpt_pose_sync` | [sculpt-pose-sync](https://extensions.blender.org/add-ons/sculpt-pose-sync/) | 1029 | GPL-3.0-or-later | 4.2.0+ | props on Object/Scene; makes collections |
| 993 | Mockup Screenshoter | `mockup_screenshoter` | [mockup-screenshoter](https://extensions.blender.org/add-ons/mockup-screenshoter/) | 1023 | GPL-3.0-or-later | 5.0.0+ | makes images; disk files ; permissions: files/clipboard |
| 994 | theme dictionary | `theme_dictionary` | [theme-dictionary](https://extensions.blender.org/add-ons/theme-dictionary/) | 1016 | GPL-3.0-or-later | 5.0.0+ | props on WindowManager; makes images; disk files |
| 995 | A3DA Parser | `a3da_parser` | [a3da-parser](https://extensions.blender.org/add-ons/a3da-parser/) | 1010 | GPL-3.0-or-later | 4.5.0+ | props on Object; node classes; makes actions/armatures/cameras/libraries/objects; disk files ; permissions: files |
| 996 | Mandelbulb Generator | `mandelbulb` | [mandelbulb](https://extensions.blender.org/add-ons/mandelbulb/) | 1008 | GPL-3.0-or-later | 5.1.0+ | props on Scene; makes meshes/objects |
| 997 | Global Custom Properties | `global_custom_properties` | [global-custom-properties](https://extensions.blender.org/add-ons/global-custom-properties/) | 1007 | GPL-3.0-or-later | 5.0.0+ | props on Collection/Object/Scene; disk files; handlers |
| 998 | Driver Copy IO | `driver_copy_io` | [driver-copy-io](https://extensions.blender.org/add-ons/driver-copy-io/) | 1005 | GPL-3.0-or-later | 4.2.0+ | props on Scene; disk files |
| 999 | Sound Planes | `soundPlanes` | [soundplanes](https://extensions.blender.org/add-ons/soundplanes/) | 997 | GPL-3.0-or-later | 5.0.0+ | props on Scene; makes collections/sounds |
| 1000 | Print Prep | `print_prep` | [print-prep](https://extensions.blender.org/add-ons/print-prep/) | 993 | GPL-3.0-or-later | 5.1.1+ | not scanned (download failed) |
## Paid add-ons (can only be tested if a copy is provided)

Marked **PAID**. Order is the order on the sources, not a measured rank. Id, licence, Blender versions and source page were read from
public storefront pages (mostly Superhive, looked up 2026-11-24); they move with each release. No page showed the add-on id
(Python module name), so every id is **unknown** (it would show in a purchased copy). A licence marked "snippet only" came from a
search result, not a fetched page. "Data" is still from general knowledge and the vendor's descriptions; no copy was available, so every Data cell is **unverified**.
Prices from the storefronts that day.

| # | Name | Vendor | Price | Seen in | Id | Licence | Blender versions | Source page | Data it likely keeps in the .blend (unverified) |
|---|---|---|---|---|---|---|---|---|---|
| P1 | Auto-Rig Pro | Artell | $25 to $227 | Superhive top sellers; learn-blender | unknown (no page read shows the module name) | GPL in the details table; page also says "multiple licenses" | 2.93 to 5.3 | <https://superhivemarket.com/products/auto-rig-pro> | Armature and bone custom properties, shape keys, scene props, drivers, rig-ui data |
| P2 | Hard Ops / BoxCutter Ultimate Bundle | TeamC | $38 | Superhive top sellers; learn-blender | unknown (no page read shows the module name) | GPL (search snippet only) | 3.5 to 5.2 | <https://superhivemarket.com/products/hard-ops--boxcutter-ultimate-bundle> | Props on Object and Scene, boolean modifier stacks, bevel data, collections of cutters |
| P3 | MACHIN3tools | MACHIN3 | $2 to $20 | learn-blender | unknown (no page read shows the module name) | GPL (search snippet only) | 4.2 to 5.2 | <https://superhivemarket.com/products/machin3tools> | Scene and Object props, collections, group/empty setups |
| P4 | MESHmachine | MACHIN3 | $44.99 to $344.99 | Superhive top sellers; learn-blender | unknown (no page read shows the module name) | GPL (search snippet only) | 4.2 to 5.2 | <https://superhivemarket.com/products/meshmachine> | Mesh attributes and custom data layers, stash objects, props on Object |
| P5 | DECALmachine | MACHIN3 | $54.99 to $454.99 | learn-blender | unknown (no page read shows the module name) | GPL (search snippet only) | 4.3 to 5.2 | <https://superhivemarket.com/products/decalmachine> | Decal objects and materials, node groups, image datablocks, atlases on disk |
| P6 | UVPackmaster | glukoz | $55 to $349 | Superhive top sellers; learn-blender | unknown (no page read shows the module name) | Blender add-on GPL, engine under the vendor EULA (UVPackmaster 4 listing) | unknown (fetched page gave no range; the old v3 listing said 2.83+) | <https://superhivemarket.com/products/uvpackmaster/> | Scene props and per-object UV state; packing runs in a separate engine |
| P7 | FLIP Fluids | RLGUY | $79 to $299 | Superhive top sellers; learn-blender | unknown (no page read shows the module name) | GPL on the storefront; GitHub says add-on GPL, engine MIT, some content royalty-free | 4.5 to 5.3 | <https://superhivemarket.com/products/flipfluids> | Many scene and object property groups, cache files on disk (simulation data not in the .blend) |
| P8 | Geo-Scatter | bd3d | $99 to $899 | learn-blender | unknown (no page read shows the module name) | Split: add-on code GPL v3; scatter output under a royalty-free style EULA | 2.83 to 5.2 | <https://superhivemarket.com/products/scatter> | Geometry node groups, particle-like system data in scene props, materials, collections |
| P9 | Faceit | not named | $78 to $289 | Superhive weekly | unknown (no page read shows the module name) | GPL (version not stated) | 3.0 to 5.2 | <https://superhivemarket.com/products/faceit> | Armature, shape keys, drivers, scene and object props |
| P10 | Human Generator Ultimate | Oliver J Post | $68 to $128 | Superhive weekly; learn-blender | unknown (no page read shows the module name) | GPL on the storefront; the older listing said Royalty Free with a separate commercial-use version (conflict, unresolved) | 3.6 to 5.2 | <https://superhivemarket.com/products/humgen3d> | Meshes, shape keys, materials, node groups, object props |
| P11 | RetopoFlow 4 | not named | $59.99 | Superhive weekly | unknown (no page read shows the module name) | GPL on the storefront; GitHub: code GPL 3.0, non-code assets other terms | 4.2 to 5.2 | <https://superhivemarket.com/products/retopoflow> | Mostly session state; meshes it edits |
| P12 | Cleave | not named | $23 to $28 | Superhive weekly | unknown (no page read shows the module name) | GPL-3.0-or-later (add-on only, not your models) | 4.2 LTS and newer; tested on 4.2 and 5.2 LTS | <https://superhivemarket.com/products/cleave> | Meshes and boolean data; connector objects |
| P13 | Adaptive Auto Skinning | not named | $29.75 to $38.25 | Superhive weekly | unknown (no page read shows the module name) | GPL | 4.2 to 5.3 | <https://superhivemarket.com/products/adaptive-auto-skinning> | Vertex groups and armature weights |
| P14 | Nitro Retopo | not named | $25 | Superhive weekly | unknown (no page read shows the module name) | GPL | 5.2 to 5.3 | <https://superhivemarket.com/products/nitro-retopo> | Meshes; scene props |
| P15 | Botaniq (Trees) | polygoniq | $1.99 to $299.99 | learn-blender | unknown (no page read shows the module name) | Royalty Free (storefront licence; text not read) | 4.2 to 5.3 | <https://superhivemarket.com/products/botaniq-trees> | Asset-pack collections, linked or appended objects and materials, scene props |
| P16 | Poly Haven Asset Browser | Poly Haven | $69 | learn-blender | unknown (no page read shows the module name) | GPL-3.0 per its GitHub repo; storefront licence field not read | unknown (README gives none; docs say 5.2 needs add-on 1.2.2+) | <https://github.com/Poly-Haven/polyhavenassets> | Appended datablocks, images, materials; files on disk |
| P17 | Simply Cloth | VjaceslavT | $0 to $270 | learn-blender | unknown (no page read shows the module name) | MIT per the details table; paid tiers sold as commercial licences | 4.0 to 5.2 | <https://superhivemarket.com/products/simply-cloth> | Cloth modifier settings, object props, pinning vertex groups |
| P18 | SimpleBake | HaughtyGrayAlien | $20 to $80 | learn-blender | unknown (no page read shows the module name) | GPL | 5.0 to 5.2 | <https://superhivemarket.com/products/simplebake---simple-pbr-and-other-baking-in-blender-2> | Scene props, baked images and materials |
| P19 | OCD (One Click Damage) | vfxguide | $2.99 to $180 | learn-blender | unknown (no page read shows the module name) | GPL | 4.5 to 5.2 | <https://superhivemarket.com/products/ocd> | Node groups, materials, object props |
| P20 | Physical Starlight and Atmosphere | Physical Addons | $70 to $350 | learn-blender | unknown (no page read shows the module name) | GPL | 2.81 to 5.2 in the details table; developer text says 2.81 to 4.5 | <https://superhivemarket.com/products/physical-starlight-and-atmosphere> | World node tree, scene props, lights |
| P21 | Cablerator | Sergey Kritskiy | $15 to $100 | Superhive top 40; learn-blender | unknown (no page read shows the module name) | unknown (storefront page returned HTTP 429; docs show no licence) | 2.8+ per docs (separate steps for 4.2+) | <https://cablerator.readthedocs.io/> | Curve and mesh objects, object props |
| P22 | Fluent 4 (Hard Surface) | CG Thoughts | $20 to $57 | learn-blender | unknown (no page read shows the module name) | GPL | 3.6 to 5.1 in the details table; version history says 5.2 LTS added in 4.3.1 | <https://superhivemarket.com/products/fluent/versions> | Props on Object and Scene, modifier stacks, helper objects |
| P23 | Zen UV | Sergey Tyapkin | $39 to $499 | learn-blender | unknown (no page read shows the module name) | GPL | 4.2 to 5.2 | <https://superhivemarket.com/products/zen-uv> | Scene props, UV data and attributes on meshes |
| P24 | Better FBX Importer and Exporter | Mesh Online | $25 to $750 | learn-blender | unknown (no page read shows the module name) | GPL (from its FAQ) | 3.6 to 5.3; ships as two add-ons, importer and exporter (ids unknown) | <https://superhivemarket.com/products/better-fbx-importer--exporter/faq> | Imported datablocks; exporter state in scene props |

Not found in any source read: Hair Tool, Archipack, Scatter (the older one). They were left out rather than guessed.

Vendor "not named" means the sources did not name the seller.

### Third-party add-ons run so far (#15, 2026-12-14)

Fetched with `tests/addons/fetch_addons.py` (pinned in `tests/addons/addons.lock.json`, sha256 checked), installed in each run through
`bpy.ops.extensions.package_install_files` into the user repository (`bl_ext.user_default.<id>`) and removed after. Blender 4.2.23 and
5.3.0 (test venvs). All 12 pass on both (`tests/addon_harness.py --addons-dir`). "0 ops" means the harness has no scenario for the
add-on's operators and no setting on a datablock: only loading, saving, reopening and reopening with it missing were checked, not its
tools (the seven are now covered, see below). Still to do: the rest of the #12 list.

| Add-on (version) | ops / steps / settings swept (both Blenders) |
|---|---|
| antlandscape 0.2.0 | 40 / 40 / 40 (of 469) |
| archimesh 1.2.5 | 12 / 12 / 12 |
| auto_mirror 2.5.4 | 9 / 9 / 9 |
| print3d_toolbox 1.5.0 | 13 / 12 / 12 |
| ucupaint 3.0.2 | 40 / 40 / 40 |
| boltfactory 0.7.1 | 1 / 1 / 0 (add a bolt) |
| cell_fracture 0.2.1 | 1 / 1 / 0 (fracture a mesh into cells) |
| copy_attributes_menu 0.6.3 | 2 / 2 / 0 (modifier added, copied to a second object) |
| extra_mesh_objects 0.4.1 | 3 / 3 / 0 (diamond, star, gear) |
| f2 1.8.5 | 2 / 2 / 0 (a ring, then F2's face-from-an-edge, Edit Mode; the operator itself needs a key event) |
| looptools 4.7.7 | 4 / 4 / 0 (a ring, then flatten, circle, space, in Edit Mode) |
| extra_curve_objectes 0.2.0 | 3 / 3 / 0: **fails on 4.2, 5.0, 5.1, 5.2, 5.3** (its curves are left in Edit Mode; a walk raises, issue #241) |

Second pass (same day): operator scenarios for the seven that had none, on Blender 4.2.23, 5.0.1, 5.1.2, 5.2.2 and 5.3.0 (engine API 24
from per-version `.deps-<ver>` built from the wheel). Six pass on all five (record, scrub, reload, add-on missing). Extra Curve Objects
fails on all five for #241 (`tests/test_bl_t1_curve_edit_walk.py`, a failing test until that is fixed). Its Torus Knot, Taper, Smooth and
Bounce operators need a window or a 3D View headless and were not used.

### Batch 3 (#15, 2026-12-15)

Six more from the #12 list (rank 18 and 20 to 24), pinned in `tests/addons/addons.lock.json`, sweep on, Blender 4.2.23 and 5.3.0.

| Add-on (version) | 4.2.23 | 5.3.0 |
|---|---|---|
| edit_mesh_tools 0.3.6 | pass (6 ops, 4 steps) | pass (6, 4) |
| import_autocad_dxf_format_dxf 0.9.10 | pass (1, 1) | pass (1, 1) |
| node_arrange 1.12.1 | pass (14, 13, 12 settings swept) | pass (14, 13, 12) |
| modifier_tools 0.2.7 | needs 4.3+ | pass (4, 4) |
| measureit 1.8.4 | needs 5.0+ | **fails**: its segment is lost on going back and forward (issue linked in the PR; `tests/test_bl_addon_measureit.py`) |
| io_scene_max 1.9.2 | pass, no scenario | pass, no scenario: its importer needs a .max file and none is available here |
