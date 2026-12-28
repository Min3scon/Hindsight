# Changelog

All notable changes to Hindsight. Dates are when the release went out.

## 2.0.0 (V2, not released yet)

Record everything now covers almost everything in a file, add-ons' data included; Weight Paint, texture painting, Multires and Dyntopo can be recorded; Movie Mode sets up its own camera and lighting, a timelapse needs fewer frames and less time per frame, long sessions use less memory, and Hindsight now works on Blender 5.2 and 5.3.

Still to come in this section as their tickets land: the history always inside the .blend (no history folder option; files saved with V1 move in at the next save), Record everything as the default, and every step kept exactly.

Opening a file that was made on another system no longer adds a step "Changes Outside Hindsight", and moving the slider in it adds no step either: Blender writes the file's paths with its own slashes as it opens it, and that counted as a change. Slashes you change yourself are still a step (#901). The same for a computer with another number of processor cores: Blender counts them itself while Threads is on Auto-Detect (#971).
Moving a slider cuts far fewer steps: what the move itself leaves behind (a material or text nothing uses any more, an object's place in a scene that is gone, its hiding there) is no longer taken for your change, which cut all steps ahead. The same when you drag the timeline bar; what an add-on changes while you hold it is still recorded. And after Blender ended without saving: in 4.2, with a point cloud and a Grease Pencil added since the last save, moving the slider of the reopened file to the start and the end cut steps, and no longer does. Some cases stay open (#793).

Going back with the slider no longer cuts the Edit Mode step of an imported OBJ or of a mesh without a UV map, and an object with an empty mesh no longer stops it (#918, #955, #956).
With Global history, going back with the slider past an added shape key no longer brings the key back and cuts the steps ahead when the mesh was changed in Edit Mode after it (#987).
Going back with the slider in a file saved by an earlier version no longer cuts steps at the place where a mesh got its first UV map (#984).

With more than one scene, going back and forward no longer removes an object that was moved, linked or pasted into another scene; an object's own slider shows the object's own values and doesn't move it between scenes (#960). An object that was in the file in no collection stays in the file when you go back over linking it (#961).
Opening a file with unused data kept by a fake user (a mesh, a brush, a material) no longer makes Blender crash, at once or a while later (#868).
In Blender 5, moving the slider back and forward over Shade Auto Smooth no longer loses its node group and the steps after it. Such a group is also still there after saving and opening with the slider at a place that doesn't use it.

Blender 5.0 and older could close by itself while Hindsight was on (#481). Hindsight's background work there no longer runs in Python, so it can't happen that way any more.

Deleting a material whose nodes have keyframes no longer crashes Blender 4.4 and newer a moment later (#899).
The first change of a material, an action or particle settings that several objects use is recorded: before, in a file just opened or just switched on, only the second change became a step, and the first was lost. What changed on a shared material while recording was off is one step once the whole file is switched on again, in the history of an object that recorded it before.
A colour ramp, a curve (in nodes, modifiers and the view's colour management), a bevel's custom profile, the Normal node's direction and a light's nodes are recorded (#727). A file from an older version opens without a step for them. Still not recorded: a new keyframe in a light's nodes, and Video Editor strips (the notes in the panel say so when the scene has one, #732).

A change made soon after another one of the same setting is no longer joined to it when something else was recorded in between, on any object or the scene: Global history showed a mix of the two that was never on screen (#731). When several things change at the same moment, a step of the scene that adds something (an object, a collection) comes first, then the object being dragged, then the others; a scene setting changed during a drag comes after the drag. An object added in the middle of a drag ends that drag's step. An error while one object's change is recorded no longer loses the changes of the others or switches this recording off: that object is read again a moment later.

A join (Ctrl+J) that Blender refuses no longer removes the later steps of the selected objects: they go only once the join went through. When a join would drop later steps, its question says how many (all the objects together); a script is not asked (#739).

A change of a light, camera, curve, text, armature or other object data that several objects use (Alt+D) is recorded, once, with the first of them by name: before, it was not a step (a mesh's settings only when they were changed on the object that records the mesh). With thousands of objects on one datablock this costs time: with 4,000 of them, switching recording on takes about 0.13 s and a step back about 0.16 s (#780).

Going back over 10 or more steps and then sculpting, painting or changing the mesh in Edit Mode no longer takes the change away: it is recorded after the later steps, and all of them stay. With Global history on, Ctrl+Z after it stays in the same mode with the same object, and redo brings the change back.

An object with Geometry Nodes, or with a node group in its material, comes back when the Global slider goes to a place before the object was added and forward again. It was lost, with every step after that place.

Materials, a world, and a picture or script a material uses come back when the file was saved and opened with the slider before the step that added them. With an object's own history also a modifier's node group, an image empty's picture and an instance's collection. An empty with a picture also comes back in the Global history (part of #838).

An armature, light probe, hair curves object or point cloud comes back when the file was saved and opened with the slider before the step that added it, and curves and surfaces come back with the spline order they had: Blender leaves data nothing uses out of a file, and Hindsight now keeps what its steps need (#813).

A file recorded with Record everything in beta 2 keeps its later steps when a slider, an object's or the scene's, goes back to a step from beta 2: before, the next update or save cut them. With a second scene in such a file, the scene's slider at its start took the scene out of the file: it stays now. An object's custom properties, which beta 2 didn't record, stay as they are at those steps.

Two different changes made quickly after each other (Location X then Y, two settings of a constraint or modifier, two shape keys) are two steps, with the value in between on the slider; a drag is still one step, also one that moves several settings (#719).

A driver stays when you go back over it and forward again, and the value it took over is what it was at the places before it; files with such steps no longer lose any (#681, #682).

Keyframes come back on Blender 4.5 when the slider shows their step again, and Movie Mode finds its keyframes there when the scene shares its action with an object (#804).

Objects that share one action, and a shape key and its object, keep every keyframe step when the slider goes back and forward (#810).

When the object that a driver reads moves, the driven object no longer gets a step of its own for it, which could throw away its later steps: a Bevel's width, a Value or RGB node, node values that a script drives by name, and Geometry Nodes inputs (#715). In a vector or a colour with one item driven or keyed, what you change in the other items is now a step. A driver whose object was deleted reads it again when the slider brings the object back, and no step is lost (#697). A driver on a material's own value, such as Roughness, is still in no step (#716). A driver that stops working by itself (what it reads became 0 or was deleted) is no step, and what you type over it is; it runs again where the value is the driver's. A driver on a material's nodes that reads the same material comes back with what it reads, and one on a modifier runs again when the modifier comes back. In Blender 4.2 a driver typed into a field (`#frame/9`) comes back as it was: the slider no longer makes a step "Change" that nobody made, nor drops the steps after the driver's (#806). How a driver's curve goes on past its ends (constant or linear, set in the Drivers editor) is recorded and comes back. In Blender 4.2 to 5.1, opening a file with a Geometry Nodes modifier no longer adds a step "Changes Outside Hindsight", which could drop later steps (#797, #442). A damaged record of a driver's curve is refused before any driver is touched.

A custom property changed from 0 to False or from 1 to True (or back) is a step, and the slider gives the right type back, also in a list; opening a file in which Blender below 5.2 saved a Geometry Nodes modifier's False as 0 makes no step (#715).

History is never dropped (decision 3, #283): the Steps per object preference and its 10,000 step cap are gone, and past the memory limit the oldest steps are no longer dropped; a warning shows instead ("Memory limit passed"). Steps go only when you ask (Delete earlier steps, or recording after going back).

This build was tested headless on Blender 4.2 and 5.0 to 5.3, and in real Blender windows on 5.3 and 4.2: painting in every mode, Multires, Dyntopo, Movie Mode with its renders, the slider and the earlier test rounds. The release rounds on 5.0 to 5.2 in a window are still to come.

Damage in a crash record costs as little as possible (#646): before, one damaged byte lost every unsaved step behind it, and what couldn't be read was cut off. Now only the object whose step is damaged loses its steps from there on (with the objects tied to it, such as its parent, its children, what its modifiers point at or what was joined into it; a join that was finished before the damage stays whole), the others come back complete (one large operation, such as a deletion of many tied objects, stops as a whole), a message says so, and the damaged record is kept (the newest three of each .blend). A whole step with one wrong byte in the lines that describe it comes back when the steps before it confirm the rest.

A crash record that can't be read, because another program holds it or the disk gives an error, is kept (#646): before, it counted as empty and was deleted with every unsaved step in it. Now a message asks you to open the file again, and then the steps come back.

Deleting many objects at once (about ten or more) whose meshes have the objects' names is recorded whole (#646): before, recording could stop halfway, so that deletion was only partly in the history and moves of the objects left behind made no step.

New:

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
- Record everything records what no object uses, in the scene's history: texts (an add-on's settings, scripts), materials and worlds kept for later, and the custom properties and add-on data of images, actions, palettes and the file's other datablocks.
- Making or deleting a text, an unused material or world or a node group is taken back too. Going back over the making removes it if nothing uses it; going back over the deletion makes it again with what was recorded. Images, actions and palettes are not made again, but their properties are.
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

- Changing a mesh without Hindsight (the add-on off, another computer, a script) no longer deletes that object's steps when you open and save the file. If the last recorded mesh can still be had, the change is one more step and you can go back over it; if not, the earlier steps stay in the file behind a step "Changed outside Hindsight" that can't be crossed. A note tells you which of the two it is. Each object is compared by itself, also one that was renamed meanwhile, so one whose saved notes can't be read no longer holds up the others. A file saved before beta 2 has no such notes: its steps stay usable as long as the mesh still fits them.
- Steps that can't be reached any more are shown as such: greyed out in the step list with the reason in the tooltip, grey on the slider, and a jump that has to stop says why in the status bar.
- Pausing a recording and changing the object no longer loses anything: when you resume, save or move the slider, what you changed while paused becomes one step at the end, and the later steps stay. This also holds for every object of a joined history, for Edit Mode and Multires, and after Blender's own undo.
- Clear history and Delete earlier steps ask first, with the number of steps and the object's name.
- A jump that breaks off half way (a damaged step, not enough memory) takes the object back to where it was, so the step list and the mesh agree, as long as there is memory for that.
- Record everything: when there isn't enough memory to record a change beside a step that gave the object another mesh, the change waits and is tried again, and you are told once. Before, Record everything was off for the rest of the session.
- Blender could close by itself when the number of steps changed while the step slider was in use: in the header's open popover, under the mouse, in a drag or while typing a number.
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
- After a crash, strokes you made after moving the slider back past the last save come back. They were left out before, with a note, and the steps they had replaced came back in their place (#637). If you close without saving instead, strokes made below the last save are gone. An older Hindsight can't read such a crash record: it says to update, and keeps the record for when you do. If you go on working there and that is interrupted too, a note in the Undo History tab says that the first steps are kept.
- After a crash each object is shown at the step it stood on when Blender closed, also when you had moved its slider back (#671). Before, every object was put at its newest step.
- When a change can't be written to the crash record, for example because the disk is full, Hindsight says so at once and asks you to save the file (#680).
- After a crash the file opens with the unsaved steps brought back and says how many. Blender then asks to save before it closes. If you closed without saving, the next opening says how many steps are ahead. Before, it opened as last saved without a word, and the next stroke replaced all of them. A script that changes an object in the background no longer cuts them either.
- A crash in a file that was saved without any step yet (one saved with Hindsight off or before it was installed, or a new one saved before any change; an added object counts as a step) no longer loses the steps made after that save (#592). They come back when the file is opened again; closed without saving, the next opening offers them too. Steps of another file at the same place, or of another save of it, are kept aside and a message says so. An autosave opened instead says to open the .blend you saved.
- With the preference Record set to Sculpting only, strokes on an object that you first sculpted after the last save come back after a crash (#607). Before, the message said that they were brought back, but the object had its old shape and an empty slider. Steps of an object that isn't in the saved file are kept, and the message says that they can't be shown.
- After a crash in a file that was never saved with Hindsight, everything in the file is recorded again, as before the crash (#621). Before, recording was off without a word once an object had been added. An object added there comes back with its strokes.
- After a crash, an object whose unsaved steps can't be shown costs only itself (#628). Before, one such object put the steps of all others out of reach. Now the others come back complete, the message names the one that didn't, and its saved steps stay in reach. Its unsaved steps are kept, also after saving again or a second crash, and come back in reach with the next change to the object, which goes after them. When an error keeps a step from being put back on an object, the status bar names the object, and recording goes on; before, that kind of change was no longer recorded until Self-check.
- A step can hold a value that Blender doesn't take, from a newer Blender or a damaged file. The slider then says once that it could not show the step, or all of it, on that object, and no step is lost (#653). Before, nothing was said, and the difference became a step that nobody made.
- The slider brings back a shape key's value beyond 0 to 1 together with its range (#653). Before, the value was cut to the old range, and an extra step appeared.
- What you do on an object with a damaged step ahead on the slider, or one that a newer Hindsight saved, is recorded (#643). Before, strokes and other changes there were not recorded and nothing said so, and Join with History removed the steps ahead. Now those steps stay in the file, your change goes after them, and a message says so.
- If a stroke comes before Hindsight has read the mesh, a message says that it isn't a step (#643). Before, nothing said so. With Dyntopo on, or on an object with a Multires modifier, when their strokes aren't recorded, the message names that as the reason. The message says that the next stroke is recorded only when that is true.
- A scene that you change or delete while its steps wait after a crash keeps those steps, and your change goes after them (#643). Before, the steps ahead were removed.
- After "Clear and stop recording" and then "Record this object", the first change of the object's mesh is a step, even when it comes at once (#643). Before, it could be left out and nothing said so.
- When a file opens in Edit Mode, or an object is added in Edit Mode, an operator that leaves Edit Mode and changes the mesh is a step, even as the first thing you do (#643). Before, it was not recorded and nothing said so.
- When the slider brings a deleted object back, the first change of its mesh is a step (#643). Before, it could be left out and nothing said so.
- The slider keeps the steps of an object that came back after a crash (#623). Before, an object added after the last save got an extra step "Change" that nobody made, and dragging its slider back deleted the steps that had just been brought back. A new light, camera or empty is also shown as you left it; before, the message said that its steps can't be shown.
- If the names in a crash record are damaged, its steps are set aside on this computer and a message says so (#616). Before, they could end up in the history without their object, or be set aside without a word.
- The same file open in two Blenders: each one keeps its own unsaved steps, and gets them back after a crash. If another Blender that is still open has unsaved steps in the file, opening the file says how many. Before, both wrote into one record, and steps of one of them were lost without a word. Unsaved steps that belong to an earlier save are now kept on this computer instead of deleted. They come back when that saved file is put back under its name; steps of a save that only Blender 4.5 still reads come back when it is opened there. The status bar says so both times.
- If bringing the steps back after a crash fails (no memory, a full disk, steps of a newer Hindsight), they stay on this computer instead of being deleted. A message says so and what to do; they come back when the file is opened again, before it is saved, once the cause is gone.
- On Blender 4.2, opening a saved file no longer adds a step nobody made when a jump had brought back a line style.
- Brushes and paint curves are not recorded: they are tools, not part of the model. Changing one makes no step, and the slider never makes, removes or changes one. Steps of older files that hold brushes stay.
- Saving while recording is paused on an object that changed adds one step for those changes, so going back later starts from the right mesh.
- A saved history with a damaged step keeps the steps after it that can still be reached, instead of losing all of it.
- A file from Blender 4 that was saved in Blender 5 keeps the steps made there when Blender 4.5 opens it again. If an older Hindsight saved it in Blender 5, Blender 4.5 says that steps may be missing and how to get them back. If Hindsight was interrupted there with steps not saved yet, they stay for Blender 5 while the file is only open in Blender 4.5, and Blender 4.5 says so. Steps made in Blender 4.5 and not saved come back there too, or Hindsight says that they can't. A change made without Hindsight is no longer taken for such steps, so Hindsight doesn't warn when nothing is lost. When both Blenders left steps that were not saved yet, those that can't come back are kept in a file on the computer instead of being deleted, and Hindsight says so.
- Go back on the timeline, save, then open the file in another Blender version, or move something without Hindsight: the later steps stay. The change becomes a step after them. With Global history on, the slider then stands at the last position, the file as you saved it, and objects added or deleted in the later steps come and go with it.
- A jump over a step that can't be read stops beside it and says why. Before, the jumps after it could show the mesh of another position.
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
- Moving the slider past the adding or deleting of an object leaves objects linked from another file in the scene. They were taken out, or the scene's own steps (render settings, objects added) stopped being recorded until Blender was started again.
- Record everything: when only some items of a value are keyed (only X of Location), the others are recorded. Muted keys and drivers no longer stop a value from being recorded, and adding a keyframe makes no step.
- An object the global history deleted and brings back keeps its physics and particle settings: cloth, soft body, fluid, collision, particles, force field and rigid body. Dynamic Paint surfaces and baked caches still don't come back.
- An object the global history deleted and brings back keeps its Geometry Nodes inputs on Blender 5.2 and 5.3, and on every version its object inputs and other custom properties that point to something.
- A deleted object, or a duplicate, that comes back after the file was saved and opened again has its vertex groups, weights, shape keys, UV map order, active colours and custom properties, not only its shape (#497). A step saved by an older build never held these: such an object comes back with its shape only. The keyframes on its mesh's own properties come back too (#506); those on its shape keys don't yet. Not back yet: a material that only the deleted object used (#509). Deleting or duplicating an object with a big mesh no longer waits for the crash journal on Blender 5.1 and later: that is written in the background, as for other big steps (up to 5.0 Blender itself can crash when a script works meanwhile, so it waits there, #448), and the memory estimate counts these meshes. What a step holds is read-only from the moment it is recorded, so nothing can change an earlier step in place.
- Putting constraints back when one of them can't be made again no longer gives the others the wrong settings.
- Ctrl+S right after a stroke, a move or an edit saves its step too. Before, a save in the same moment left the last step out of the file's history (#572).
- After a crash, a change that another add-on makes before the steps that were brought back are shown goes after them. Before, it replaced them.
- With linked duplicates (Alt+D) in a file that was opened again, a jump past a step that changes the topology changes the mesh again. Before, it could be refused although nobody else had changed the mesh.
- Blender 4.2 to 5.0 could crash when a script or add-on opened a file with a history in it: a helper of Hindsight started working while the file was still opening. It starts after that now.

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
- Sculpting with Dyntopo as the first thing done to an object got no step (Record Dyntopo off, or a mesh over the face limit). The visit is now its first step, and the start of the slider is the mesh from before it.
- With recording paused, what you changed with Dyntopo was lost if Dyntopo was still on when you resumed, saved or moved the slider. It is now one step after the others.
- Blender 4.2: moving the slider to a step made with Dyntopo could show a torn mesh, with points in the wrong places. Every position now shows the shape the mesh had.
- Ctrl+Z in a second Dyntopo visit went back past the whole first visit. While you sculpt with Dyntopo, Ctrl+Z now takes back one stroke at a time, as in Blender alone. Once you leave it, the visit is one step and each Ctrl+Z goes one step back in the list, however many undo steps Blender keeps.
- On a large mesh, Ctrl+Z while sculpting with Dyntopo waited for the whole mesh to be read (about a second at 500,000 points). After a brush stroke it no longer does.
- After Ctrl+Z and Ctrl+Shift+Z over a Dyntopo visit, the next stroke could replace steps you had redone, or a step "Change" appeared that nobody made. Redone steps now stay.
- Switching Dyntopo on and off without a stroke is no step any more, and no longer removes undone steps (Blender 5; Blender 4.2 renumbers the vertices, so there it stays a step).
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
