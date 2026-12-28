# Changelog

All notable changes to Hindsight. Dates are when the release went out.

## 2.0.0 (V2, not released yet)

Record everything now covers almost everything in a file, add-ons' data included; Weight Paint, texture painting, Multires and Dyntopo can be recorded; Movie Mode sets up its own camera and lighting, a timelapse needs fewer frames and less time per frame, long sessions use less memory, and Hindsight now works on Blender 5.2 and 5.3.

Still to come in this section as their tickets land: the history always inside the .blend (no history folder option; files saved with V1 move in at the next save), Record everything as the default, and every step kept exactly.

This build was tested headless on Blender 4.2 and 5.0 to 5.3, and in real Blender windows on 5.3 and 4.2: painting in every mode, Multires, Dyntopo, Movie Mode with its renders, the slider and the earlier test rounds. The release rounds on 5.0 to 5.2 in a window are still to come.

New:

- Unity: the package compiles and records on Unity 6000.7 too (#305). On 6000.5 and later it did not compile. The whole package was run on 6000.0.56f1 and 6000.7.1f1; 6000.1 to 6000.6 were checked against Unity's upgrade guides, not run.
- Unity: a change that is too big for one step (more than 4 MiB, for example a list grown by 50,000 entries) no longer turns the recording off (#858, #545). The Console says which change is not on the timeline, every step keeps its values, and the next change is recorded with the scene as it is then. The same holds for a scene file changed that much outside Unity. A click on another step shows that step's own values, parents and order, also in a copy made with Save As; Undo brings the change back.
- Unity: the first save of a new scene and Save As keep the whole history: every step, its number and name, and all branches (#522). The save itself is no step. Scenes made from a scene template show their steps too, before and after that save. After Save As the old and the new scene each have a history of their own. Objects that Undo or Redo made again are still the same objects in the history after a save and a restart, also when scripts compiled in between, and for somebody who gets the scene passed on together with its `.meta` and its `.hindsight` file. An object that Undo or Redo brings back after a Save As is there once, not twice. Two scenes saved over each other again and again, or the same backup every evening, hold each step once: the history grows with the edits, not with the saves.
- Unity: Undo and Redo move the position in the timeline and change nothing else in it, however fast the keys are pressed (#522). Pressed quickly they could add steps nobody made, and a click in the timeline after that could take an object out of the scene. The same holds for a drag that is undone right away and for a change made straight after an undo.
- Unity: dragging an object onto another in the Hierarchy is one step (#522). A second one could follow for an object that only moved up or down with it.
- Unity: a click in the timeline before or after a step that only changed the order in the Hierarchy puts the order back (#522). It stayed as it was.
- Unity: a value changed inside an object that a `[SerializeReference]` field holds is a step (#743). It made none, and the next click in the
  timeline lost it. A field that was given another object, or none, gets back the one it held, with all its values and lists.
- Unity: an object that is hidden in the Hierarchy, as tools and packages make them, stays when you click a step (#928). After a
  change of order, a click on the step before removed it. Hindsight doesn't record such objects and now leaves them alone.
  What is made below one is recorded, as before. Undo of a click on a step that moved or deleted an object no longer adds a step.
- Unity: an array or a list that got shorter comes back with the values its elements had when the slider goes back (#822, #784). They came
  back as zeros or empty. This also helps histories recorded before; a value the old file does not hold still comes back wrong.
- Movie Mode keeps a camera on the whole model. While Movie Mode is on, Hindsight adds its own camera and places it so every step of the timelapse is in frame. Your own camera isn't moved, and it is the scene camera again when Movie Mode goes off.
- Lighting when the scene has none: three sun lamps around the model, added only while the scene has no light of its own, and taken out again with Movie Mode.
- Use this view points the Movie Mode camera from the direction your viewport looks. Frame the model places it again after the model has changed.
- Steps per frame. Quick auto key can move several steps on each frame, so a long history becomes a short movie with fewer frames to render. The panel shows how many frames and seconds the movie will have.
- Steps per object can be raised to 100,000 in Preferences (the default stays 10,000). With global history on, recording a step no longer rebuilds the whole timeline: at 50,000 steps that took 25 to 90 ms after every stroke, now 0.3 ms.
- Record everything records modifiers: adding, removing, reordering and their settings, Geometry Nodes inputs included. Going back over Apply Modifier gives the modifier back.
- Record everything records material slots: adding and removing them, which material each holds, linked to the object or the mesh, and the active slot.
- Record everything records materials: their settings and node trees, with nodes added and removed, links made and broken and every input value. A material several objects share is recorded once, with the first of them by name.
- Record everything records node groups: editing a Geometry Nodes group or a shader group inside a material is a step that comes back, inputs and outputs, zones and item lists included.
- Record everything records the compositor and node trees no object uses, add-ons' custom node trees included, in the scene's history.
- Record everything records what no object uses, in the scene's history: texts (an add-on's settings, scripts), materials and worlds kept for later, and the custom properties and add-on data of images, actions, palettes, brushes and the file's other datablocks.
- Making or deleting a text, an unused material or world or a node group is taken back too. Going back over the making removes it if nothing uses it; going back over the deletion makes it again with what was recorded. Images, actions, palettes and brushes are not made again, but their properties are.
- Record everything records custom properties and the data any add-on keeps on objects, scenes and materials (its settings, lists and links to other objects), on Blender 4 and 5.
- Record everything records the scene's settings in the scene's history: render and output settings, frame range, units, colour management, EEVEE and Workbench settings, view layer passes, the active camera, and the world with its node tree.
- Record everything records collection settings: hiding a collection, making it unselectable, its colour tag, and Exclude, Holdout and Indirect Only in each view layer.
- Record everything records an object's own settings (viewport display, ray visibility, instancing, empty display, locks) and the settings of lights, cameras, curves, text, metaballs, speakers, light probes and volumes, and a mesh's remesh settings.
- Record everything records posing: each bone's location, rotation, scale, constraints and custom properties, and the armature's Pose or Rest Position.
- Record everything records Edit Mode changes to bones: adding, removing, moving, rolling and parenting them, their settings and bone collections.
- Record everything records animation: inserting, moving and deleting keyframes, interpolation, deleting F-curves, which action an object plays, its drivers and its NLA tracks, and keyframes on lights, cameras, shape keys and material nodes.
- Record everything records the shape of curves, surfaces, lattices and metaballs: points, handles, splines and elements.
- Weight Paint strokes are steps, like sculpt and Vertex Paint strokes.
- Custom normals (Blender 5) are recorded with the mesh, so going back over Set Custom Normals gives the old normals back.
- Dyntopo strokes can be recorded (preference Record Dyntopo, off by default; meshes up to 200,000 faces): each stroke is a step, and going back turns Dyntopo on or off as it was.
- Without Record Dyntopo (or on bigger meshes), a Sculpt Mode visit with Dyntopo on is one step when it ends, so going back over it gives the mesh from before it. Its changes used to be taken as they were, and the earlier steps could no longer be gone back to correctly.
- Multires can be recorded (preference Record Multires, off by default): one step per Sculpt Mode visit.
- Edit Mode steps up to (preferences): how big a mesh can be for Edit Mode to be recorded one operation at a time (300,000 vertices by default; bigger meshes are recorded once per visit).
- Texture painting can be recorded too (preference Record texture painting, off by default; images up to 2K), in the 3D viewport and in the Image Editor's Paint mode (as a step of the active object).
- Record everything records Grease Pencil drawings: strokes drawn, erased and moved, their thickness, opacity and colour, frames and layers.
- Record everything records hair curves and point clouds through their attributes.
- Record everything records particle settings: count, hair length, emission and display.
- A deleted light, camera, curve, text, lattice, metaball or volume comes back with its settings and shape even after saving and opening the file.
- Bring back: when a step refers to a parent or constraint target that is deleted now, the Warnings panel offers to bring it back.
- Record everything: adding, removing, renaming and reordering vertex groups and shape keys, and switching the active UV map, now come back when you go back and forward.
- Going back over a remesh or another topology change gives back vertex group weights and shape keys, also without Record everything (meshes up to 300,000 vertices).

Faster and lighter:

- Playing or rendering a timelapse: Hindsight's own work per frame went from 22.6 ms to 2.7 ms at 5,000 steps on a 100k mesh. A frame that shows the same step as the one before costs about 0.1 ms.
- The global timeline writes each object once per jump over strokes made on several objects in turn, instead of once per stroke: with two 100k-vertex objects and 600 strokes, jumping to the start went from about 200 ms to 30 ms, and each step of a drag from 9 ms to under 2 ms.
- Dragging the global slider over long histories is faster: with 50,000 steps on 50 objects, a step of the drag went from about 60 ms to 7 ms; with Record everything on 500 objects, from 9 ms to under 2 ms.
- With global history on, the slider, the header and the sidebar no longer rebuild the whole timeline on every redraw. That took 18 ms each time at 10,000 steps.
- Saving and loading history works step by step. Peak memory while saving a 6,000-step history of a 100k mesh went from 89 MB to 43 MB, and loading from 141 MB to 83 MB. Recording a remesh at 1M vertices needs 426 MB instead of 609 MB.
- What Hindsight remembers about its own jumps for Blender's undo is kept only as far back as Blender can undo. It used to keep up to 512 copies of every recorded value.
- Once the memory limit is reached, a stroke no longer rescans every step.
- Saving with the history inside the .blend needs about half the extra memory it did: 74 to 86 MB instead of 143 MB at 6,000 steps.
- History inside the .blend (Save mode Embed or Both) is stored as it is instead of as text. With 6,000 steps of a 100k-vertex mesh, saving takes about 0.2 s instead of 0.4 s, opening 0.15 s instead of 0.35 s, and saving needs 54 MB of extra memory instead of 72 MB.
- A file saved without Compress File (the Blender 4.2 default) is about a quarter smaller with the history inside: 60 MB instead of 78 MB. Version 1.0.0-beta.2 opens such a file without its history.
- Opening a file after a crash keeps the recovered steps packed, as saved steps are, and reads the crash record once instead of twice. With 3,000 unsaved strokes of a 100k-vertex mesh, opening takes 0.14 s instead of 0.23 s, and the recovered history takes 32 MB of memory instead of 92 MB.
- Saving a 1M-vertex mesh right after sculpting is quicker: the newest strokes, kept unpacked for quick undo, are packed for the file on several cores. With 64 such strokes that part of the save takes 22 ms instead of 54 ms.
- Each recorded mesh needs less memory: while you pause, the mesh's connectivity that Hindsight keeps for comparison is packed. A 1.5M-vertex remeshed sculpt holds 87 MB instead of 140 MB, a 1M-vertex grid 12 MB instead of 61 MB.
- Shape keys are read and written about 200 times faster. With Record everything on a 40k-vertex mesh with 100 shape keys, moving a shape key slider costs Hindsight 18 ms instead of 230 ms.
- A topology change on a big mesh (Voxel Remesh, Dyntopo) hands control back sooner: its crash-recovery record is packed and written in the background. At 1M vertices Hindsight's share went from 0.76 s to 0.34 s.
- The Morph History brush is many times faster. On a 1M-vertex mesh a dab went from 38 ms to 14 ms by finding the vertices under the brush faster, then to about a quarter of that, worked out in one pass by the Rust engine.
- Starting a Morph History stroke is about 4 times faster after the first one: the target shape is kept between strokes (7 ms instead of 30 ms at 1M vertices).
- Movie Mode frames a long history about twice as fast when it starts: 0.25 s instead of 0.5 s for 300 steps of a 1M-vertex mesh.
- Background recompression of steps waits while you sculpt or scrub. It also starts after a file is opened now, not only after the first new stroke was packed.
- Redraws cost less. The on-screen slider keeps its drawing between redraws and rebuilds only the handle while you drag. The viewport warning and Collection Filtering do less work on each redraw: with 50 objects, global history and a filter list, a redraw went from 3.9 ms to 1.2 ms.
- Scrubbing and Movie Mode are 2 to 3 times faster through packed history: a run of steps is checked, unpacked and applied in one call of the Rust engine. A jump over 3,000 steps of a 1M-vertex mesh went from 1.4 s to 0.5 s.
- Edit Mode step by step and topology changes read the mesh's edges and corners through its attributes, which is many times faster than the old way.
- Record everything costs less in big scenes: with 500 recorded objects an operation is recorded in under half the time, and each object takes about a third less memory. With Record set to Sculpting only the recorder does no work.
- With Record everything, selecting (a click, box select, Select All and the other Select menu items) reads only the selected and active objects: with 500 recorded objects, Hindsight's work after a click went from 47 ms to 3 ms. The next operation that can change anything reads everything, as before.
- In Edit Mode, selecting no longer reads the mesh (36 ms at 300,000 vertices).
- Opening a file checks each recorded mesh once instead of twice (about 12 ms less per 100k-vertex mesh), and saving no longer reads every packed step again for its checksum (18 ms less per save with 6,000 steps of a 100k mesh).
- Saving and opening a file with big recorded meshes takes less time: the check of each mesh runs in the Rust engine. With three recorded 1M-vertex meshes, that check went from 0.36 s to 0.11 s per save, and opening the file from 0.79 s to 0.55 s. Older files open as before.
- With Record everything on 500 objects, the check that nothing changed runs in the Rust engine: 3.2 ms instead of 7.4 ms, about a tenth of each operation.
- Finding what a stroke changed uses two cores for big images and meshes. A texture paint stroke on a 2K image is recorded in 17 ms instead of 20 ms, a sculpt stroke on a 1M-vertex mesh in 3.9 ms instead of 4.4 ms.
- After a file is opened, packing its history tighter in the background takes about half the CPU: 1.0 ms instead of 2.0 ms per step of a 100k-vertex mesh, 15 ms instead of 25 ms at 1M vertices. The history is 0.4% larger.
- The engine that finds what a stroke changed and applies steps is now written in Rust, for Windows, macOS and Linux. Finding the changes of a stroke at 1M vertices takes 1.2 ms instead of 5.0 ms, and a 300-step jump about half the time. If it can't load, the Python version takes over.

Fixed:

- Unity: going to a step asks before it writes back an asset version this computer didn't record, or deletes an asset whose deletion it didn't record. Only the content of ordinary pictures and sounds is written back unasked, not their import settings. One yes covers the whole history for everyday kinds such as prefabs and materials. A file another program changed in the meantime is left as it is. A folder linked into Assets takes back only what this computer recorded there. Record turned on during a compile starts once the compile ends.
- Unity: going to a step no longer loses a change to an asset that was made outside Unity and not imported yet, for example with Auto Refresh off. It becomes a step of its own first, called Changed Outside This Scene. If the same asset was also edited in Unity, both versions are kept, also after a script reload. A file that can't be read is left as it is and named, and so is every other asset a jump leaves out. An asset that a jump back deletes keeps its steps in a history from another computer too, so going forward makes it again (#423, #540).
- Unity: the whole knob of the history slider can be grabbed when it stands at the start or at the newest step (#651). Its outer half did not take the mouse. The bar in the Scene view takes a press just beside its ends too.
- Unity: the Global history tick is kept for the project, so the timeline opens as it was left after closing the window or Unity. Tools > Hindsight > Global history always opens a closed timeline with it on (#652).
- Record everything: an object hidden, shown again and then deleted came back hidden when you went back over the delete. It comes back as it was.
- Record everything: dragging a value in a panel (an add-on's slider too) is one step, even when the viewport redraws slowly or right after another operation.
- Record everything records keys and drivers on the inputs inside a node group.
- The Movie Mode panel no longer cuts its labels at the sidebar's usual width.
- An animated object deleted and brought back by the global history keeps its animation.
- If one part of what an object records can't be read, only that part is left out; the rest of the object, and every other object, is still recorded.
- With Record everything, a keyed or driven shape key no longer makes a step every time the frame changes.
- If Hindsight's engine can't load (a damaged install, an unsupported platform), the sidebar now says so, with the reason, instead of listing parts that didn't start.
- On an object Record everything is on for, the sidebar no longer says modifiers, vertex groups, shape keys and materials aren't part of the history.
- The on-screen slider hung to the right of the viewport. The whole slider is centred now.
- Recovery after a crash (On open: Interrupted session) could bring back a history that didn't match the mesh in the file, so scrubbing showed shapes that never existed. It happened after the step cap or the memory limit dropped old steps, after going back past the last save and sculpting there, and after a join.
- Steps that can't be reached from the saved file are left out of the recovered history now. The Undo History tab says how many, and for which object.
- After opening a file that was changed without Hindsight, an interrupted session lost what was recorded next. Those steps come back now.
- Crash recovery no longer brings back steps from another save of the file (a .blend1 renamed back, a copy, a backup) or from the same file open in a second Blender.
- Crash recovery keeps one operation on several objects whole, and handles a crash in the middle of a join.
- Saving while recording is paused on an object that changed adds one step for those changes, so going back later starts from the right mesh.
- A saved history with a damaged step keeps the steps after it that can still be reached, instead of losing all of it.
- When the history can't be stored in the .blend (out of memory), it goes into the history folder next to it instead of being lost.
- Crash recovery on a full or failing disk: a record cut off part way no longer hides the steps written after it, and a save point that didn't reach the disk is reported.
- The memory limit could drop steps that an object you had scrubbed back hadn't reached yet. Going forward again then gave shapes that never existed.
- Blender 5.2 and 5.3: Remove Hindsight data from this file failed.
- Blender 5.3: switching an object to a paint mode and saving wrote a history for it, though nothing had been painted.
- Blender 5.0 and newer: Mask Extract failed, because Blender moved that operator. The Morph History brush was twice the size shown and ignored Lock size to Scene.
- Blender 5.0: scrubbing back over a colour layer could lose which layer is active.
- A damaged history block stored with LZ4 is refused cleanly now.
- After a long session a repeating error could fill the system console.
- Library overrides keep their history when the file is opened again.
- A mesh changed while Hindsight wasn't running keeps its history when Blender's backup copy of the file (.blend1) still holds the mesh as Hindsight saved it: the change becomes one step.
- Objects whose names were swapped come back with the right names when the global history goes back over the swap.
- Linked duplicates (Alt+D) share one history, as the tab says: going back on one no longer wipes strokes made on the other.
- Record everything: when only some items of a value are keyed (only X of Location), the others are recorded. Muted keys and drivers no longer stop a value from being recorded, and adding a keyframe makes no step.
- An object the global history deleted and brings back keeps its physics and particle settings: cloth, soft body, fluid, collision, particles, force field and rigid body. Dynamic Paint surfaces and baked caches still don't come back.
- An object the global history deleted and brings back keeps its Geometry Nodes inputs on Blender 5.2 and 5.3, and on every version its object inputs and other custom properties that point to something.
- Putting constraints back when one of them can't be made again no longer gives the others the wrong settings.

## 1.0.0-beta.2

This version records objects as well as sculpting. Object recording is off until you switch it on ([Install](https://min3scon.github.io/Hindsight/docs/install/#objects)). What it records and what it doesn't: [Limitations](https://min3scon.github.io/Hindsight/docs/limitations/).

New:

- Object recording: transforms, parenting, constraints, collections and visibility, and adding, deleting, duplicating and renaming objects. Set Record to Everything in the add-on preferences, then switch it on per object.
- Edit Mode step by step: each Edit Mode operation is its own step.
- Global history with one position per operation, so every object's steps sit on one timeline in the order you made them.
- Record: switches in the sidebar for the selected object and for objects added and deleted.

The big one: in beta 1 the add-on installed but most people saw nothing. Three things caused it.

- Fixed: recording stopped after you opened any file. Hindsight's recorder was dropped by Blender on every File > Open, File > New and double-click on a .blend, so no stroke was recorded and the slider never appeared. The recorder now survives file loads and puts itself back if anything removes it.
- Fixed: in Sculpt Mode on Blender 4.3 and newer the slider was drawn under the brush shelf. It now sits above the shelf and between the toolbar and the sidebar.
- Fixed: nothing showed until the first recorded stroke. In Sculpt Mode an empty slider now appears straight away, with a short hint.

New:

- The Undo History tab (press N) was rebuilt from standard Blender widgets. It has a real slider for the current step, back and forward buttons, a status line before the first stroke, and the options in collapsed panels.
- A header button with the same controls, next to the mode menus.
- F3 finds Step Back, Step Forward, Open History Menu, Run Self-check and Copy Diagnostics.
- Run self-check tests the add-on inside your session, including a record and jump round trip on a throwaway mesh. Copy diagnostics puts versions, settings and recent log lines on the clipboard for a bug report, with your paths removed.
- A one-line message in the status bar the first time Hindsight is switched on.
- History files now have a format version and a checksum per step. Damaged steps are never applied: the steps before them still load and the tab says what was lost. A file saved by a newer Hindsight is left untouched. Beta 1 files load as they are.
- History takes less memory and disk space: a typical stroke is stored 16 to 47% smaller, depending on the mesh, and still comes back exactly. Jumping through older steps is faster too.
- Beta 1 can open files saved by beta 2 but can't play back the steps recorded in beta 2. Don't go back to beta 1 with those files.
- A warning when the memory limit starts dropping old steps, and one for meshes over 1.5 million vertices.

Also fixed:

- Quick strokes, less than a fifth of a second apart, were merged into one step. Each stroke is now its own step.
- On a slow modifier stack one stroke could be split into several steps.
- Using Blender's own undo after a Hindsight jump in Sculpt Mode replayed old stroke data on top of the mesh and could drop later steps. Hindsight now reverses that and tells you to use Ctrl+Z or the slider.
- Filling a mask and then clearing it was taken for an undo and the clear was never recorded.
- A file saved in Edit Mode got an empty step as soon as you left Edit Mode.
- With Multires or Dyntopo on, the tab and the slider still invited a stroke. They now say recording is paused and why.
- Removed a note about moving objects that appeared on almost every object: moving an object doesn't change its sculpt history.
- A part of the add-on that fails now switches off on its own and says so, instead of printing the same error on every redraw. A module that fails to start no longer takes the whole add-on down with it.
- Ctrl+Z at the start of the history no longer falls through to Blender's undo once Hindsight has moved the mesh.
- The Morph History brush showed an error on every stroke in Blender 5.0 and newer, and its radius and strength settings were missing from the tool header.

Changed:

- History Menu and button labels are shorter and plainer, for example "Clear history" and "Pause recording".

Tested on Blender 5.0.1, 5.1.1 and 5.1.2 on Windows, in the real interface. See the docs for what was measured.

## 1.0.0-beta.1 (2026-10-14)

First public beta.

- Each object gets its own history of up to 10,000 steps, with a slider along the bottom of the viewport.
- History Menu, Morph History brush, Movie Mode, global history, Collection Filtering.
- Joining objects (Ctrl+J) merges their histories, and going back past the join brings the original objects back.
- History saved next to the .blend, inside it, or both, with crash recovery.
- Tested with Blender's Python module only, not in the real interface.

## 1.0.0 (2026-10-14)

Not released publicly. The first complete build, tested with Blender's Python module.
