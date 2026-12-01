# Hindsight for Unity: repository notes

This folder is the Unity package `com.hindsight` for Unity 6 (6000.0) or newer. To install it, choose **Window > Package Manager > + > Install package from git URL** and enter `https://github.com/Min3scon/Hindsight.git?path=/unity`.

## Layout

- `package.json`: the package manifest.
- `Editor/`: the baseline code, as imported, in two Editor-only assemblies: `Hindsight.Data` (journal and data layer) and `Hindsight.Editor` in `Editor/UI` (capture, timeline, replay, time-lapse export, settings).
- `Prefs/`: the default preferences and colour assets.
- `Tests/Editor/`: Unity Test Framework edit-mode tests (`Hindsight.Editor.Tests`). They pin what the baseline does: objects created, deleted and moved are recorded, Undo of each is recorded too, and the steps reach the journal and replay in the Scene View preview. `SceneEventsTests` covers the scene steps.
- `.TestProject/`: a small Unity 6 test host project. It loads this package by local path (`file:../..`) and lists it under `testables`. Unity skips folders whose names start with a dot, so this project is never imported with the package.

The baseline is the teacher's `Hindsight.unitypackage` (Editor-only C#, `.hnd` journal, Scene View timeline, MP4/GIF time-lapse export), used with permission. `tools/unity_import.py` extracts it again, keeping every `.meta` GUID: `python -I tools/unity_import.py path/to/Hindsight.unitypackage`. The only change on top of it so far: `HindsightSettings.PreferencesPath` finds the preferences asset by its GUID, so recording also starts when the package lives in `Packages/com.hindsight`. The "Git URL status" section below describes the baseline before that change.

## Tests

Run from the repository root, where `<Unity>` is the Unity 6 editor executable (on Windows, `Editor\Unity.exe` in the Unity Hub folder for 6000.0.56f1). The first run imports the project, which takes a minute or two. The test framework (1.5.1) is built into the editor, so nothing is downloaded.

```
<Unity> -batchmode -nographics -quit -projectPath unity/.TestProject -logFile compile.log
<Unity> -batchmode -nographics -projectPath unity/.TestProject -runTests -testPlatform EditMode -testResults results.xml -logFile tests.log
```

The first command compiles the package; search `compile.log` for `error CS` and `warning CS`. The second runs the tests and exits with 0 when all pass and 2 when any fail; the results are NUnit XML in `results.xml`. The tests write a history journal to `unity/.TestProject/.hindsight/`, which git ignores, as it does Unity's `Library`, `Temp`, `Logs` and `UserSettings` folders.


# Hindsight: lightweight scene history

## Install and share Hindsight

Hindsight is an Editor-only tool for Unity 6 (6000.0) or newer. It has no third-party package, Python runtime, native plugin or external encoder dependency.

### Create a clean Unity package

Create a `.unitypackage` from the Unity Editor when you want to share the tool without a project's recorded history:

1. In the Project window, select `Assets/Plugins/Hindsight/Editor`, `Assets/Plugins/Hindsight/Prefs` and `Assets/Plugins/Hindsight/README.md`.
2. Choose **Assets > Export Package...**.
3. In the export list, confirm that only those Hindsight files and their `.meta` files are selected. Keep **Include dependencies** off.
4. Save the package as `Hindsight.unitypackage`.

Do not export the whole `Assets/Plugins/Hindsight` folder: its `Exports` subfolder can contain local MP4/GIF captures. The `Tests~` folder is development-only. Hindsight history is stored separately at the project root in `.hindsight/history.hnd`; it is not part of the selected Assets and is ignored by the project `.gitignore`.

### Install the package

In the receiving Unity 6 project, choose **Assets > Import Package > Custom Package...**, select `Hindsight.unitypackage`, review the import list, and click **Import**. Then open **Window > Hindsight Settings**, enable **Recording Enabled**, and turn on Hindsight in the Scene View Overlays menu if its timeline is hidden. Hindsight creates a new local journal at `.hindsight/history.hnd` when recording starts. No history is bundled or transmitted.

### Git URL status

The current repository is a complete Unity project, not a UPM package. Although Unity supports installing a package from a Git subfolder, that folder must contain `package.json`; Hindsight also currently loads its editable preference asset from the fixed `Assets/Plugins/Hindsight/Prefs/DefaultPreferences.asset` path. A Git UPM install would place files under `Packages` and would not find or be able to edit that asset. Use the `.unitypackage` workflow above until package preferences are made project-local and package-path aware.

## Scene View GUI

Open **Window > Hindsight Settings** to show the native dockable settings window. The Hindsight timeline defaults to the Scene View's bottom toolbar and can be moved using Unity's normal overlay handle. If it is hidden by the Editor layout, enable Hindsight in the Scene View Overlays menu and ensure Show Timeline is enabled in Hindsight Settings.

The toolbar draws the orange history track from the supplied reference. It resizes with the Scene View and grows up to 1080 pixels, then fits within the available toolbar width. Any recorded history fills the full track. Dividers show individual steps for short histories, then group changes into at most 50 readable segments (about 100 changes each for 5,000 steps at full width). Scrubbing still selects exact steps; the count remains exact. Preview reads records from the journal on demand and applies them in configurable batches. Scene roots are cloned incrementally. Drag the playhead to preview a point in the active Scene. **Exit Preview** or Escape returns to the live Scene.

`Prefs/DefaultPreferences.asset` is the shared project default and the file the window edits. Its boolean preferences are Recording Enabled (true), Show Timeline (true), and Show Position (false). Preview Operations Per Update defaults to 256 and Preview Roots Per Update defaults to 8. Recording Enabled starts Edit Mode scene capture; turning it off stops capture. `Prefs/Colours.asset` is a separate ScriptableObject colour configuration referenced by the default preferences. Expand Colours in the window to edit elapsed, remaining and playhead colours. Changes are saved immediately and support Unity Undo/Redo. These project assets travel with the plugin, rather than living in machine-local EditorPrefs.

The Capture Timelapse button replays the selected Scene history into a temporary Preview Scene and writes the selected MP4 or animated GIF plus a JSON manifest. MP4 encoding uses Unity's built-in Editor `MediaEncoder`; GIF encoding uses Hindsight's package-free GIF89a writer with a fixed 3-3-2 color palette. No external encoder or additional package is required. GIF output is limited to 256 colors, loops continuously, and can be much larger and slower to export than MP4. The default destination is `Assets/Plugins/Hindsight/Exports`; choose another folder inside `Assets` in Hindsight Settings. The frame limit defaults to 300 and can be raised to 1,000. Resolution presets are 720p, 1080p, 1440p and 4K; MP4 exports at 30 fps and GIF uses centisecond frame delays that preserve the requested duration. Capture Camera can use the current Scene View, perspective or orthographic projection, or Top Down, Front and Side orthographic views centered on the Scene View pivot. Drag a GameObject from a loaded Scene into Center Point to aim the capture camera at it and follow its recorded position during replay; clear the field to use the Scene View pivot. The selected object is stored by its Hindsight history ID, not as a scene-object reference in the preferences asset. IDs for objects in saved Scenes are stable; unsaved Scene IDs last for the Editor session and should be reassigned after saving. Scrubbing and capture leave the live Scene untouched. Existing objects retain their current components in the preview, while objects recreated from deletion records receive their recorded component types; serialized component fields are not captured yet. All capture, replay and GUI code lives in Editor-only assemblies. Keep the included `.meta` files with the scripts and preference assets to preserve their GUID references.

Hindsight records locally and does not permanently restore scenes or transmit over a network. Timelapse output is encoded locally through Unity's Editor media API for MP4 and the C# standard library for GIF. There are no external packages, processes, runtimes, or native plugins. The core uses the C# standard library; capture, replay, scheduling, MP4 encoding and asset-lifetime adapters use UnityEditor. The assemblies are Editor-only.

## Scene change capture

When Recording Enabled is on, Hindsight opens `Path.Combine(projectRoot, ".hindsight", "history.hnd")`. The project `.gitignore` excludes this local history folder. Capture runs only in Edit Mode. The initial loaded scenes provide an in-memory baseline and do not create history records by themselves.

Capture observes Unity hierarchy and Undo events. It records `object-created`, `object-deleted`, and `transform-changed` records. Position, rotation, scale, and reparenting changes from one Undo operation become separate ordered records. Repeated internal updates within the same Undo group are coalesced, and a new group commits the previous one immediately. This preserves separate editor actions while avoiding one record per drag frame. It does not scan the scene on each journal poll. A hierarchy event scans loaded scene objects to find additions and removals. Scene open/close and save-as changes establish a fresh baseline instead of creating false mass additions or deletions; each of them is also a scene step (see "Scene steps" below).

Saved scenes use their asset GUID and saved scene objects use Unity GlobalObjectIds. Unsaved scenes use session IDs; unsaved object IDs last for the current Unity Editor session. A record payload is UTF-8 JSON schema version 1 with the object ID, name, parent ID, sibling order, active state, component type names and before/after Transform values. This first replay format does not serialize component field values or provide a complete restore snapshot. Branching is still a future step.

Each record carries source asset GUIDs found in the object's serialized component references, prefab source and recursive asset dependencies. If the asset scan cannot complete, the manifest is marked unknown so the deletion policy can remove it conservatively. Component value changes such as assigning a different material are not recorded in this milestone. The capture queue is in memory until the journal flushes and acknowledges each record; a crash can lose changes that had not yet been flushed.

## Scene steps

`Editor/UI/HindsightSceneEvents.cs` records what happens to a whole scene as a step in that scene's own timeline, in order with its object steps (the Blender add-on's "New Scene" and "Delete Scene" steps, #110). The payload is UTF-8 JSON schema version 1: the scene's ID, name and path, and the fields each kind adds.

| What you do | Step | It adds |
| --- | --- | --- |
| **File > New Scene**, alone or additively | `scene-created` | `mode`: `single` or `additive` |
| **Open Scene**, alone or additively, or **Load Scene** on an unloaded one | `scene-opened` | `mode`: `single`, `additive` or `additive-without-loading` |
| **Unload Scene**, **Remove Scene**, or a scene closed by opening or making another alone | `scene-closed` | `removed`: it left the Hierarchy (Remove, or replaced) or stayed there unloaded; `discardedChanges`: it had unsaved changes |
| The first save of an untitled scene, or **Save As** | `scene-saved` | `previousSceneId`, `previousName`, `previousPath` |
| Renaming or moving the scene asset in the Project | `scene-renamed` | `previousName`, `previousPath` |

The capture records the closing scene's pending changes before its `scene-closed` step, so a change made just before closing isn't lost. A plain save is not a step: it changes nothing in the scene. Saving under a new path gives the scene a new ID (an untitled scene's `session:` ID, or the old asset's GUID, becomes the new asset's GUID), so the new timeline starts with the `scene-saved` step, which names the timeline it came from. Renaming or moving keeps the GUID, so the scene keeps its history.

What this can't do, and why:

- **A scene deleted in the Project takes its history with it.** The asset-deletion policy above removes every record of a deleted scene asset, its scene steps included, so there is no step to go back over and Hindsight can't bring the scene back. In Blender a scene lives inside the .blend and its deletion is a step; in Unity a scene is its own asset file.
- **Scene steps change nothing in the preview.** The preview replays objects in one scene's timeline, starting from the live scene, so a scene step is a marker: scrubbing over it moves the playhead without changing an object. Going back over a `scene-created` step doesn't remove the objects the new scene started with (the template's camera and light): they are its baseline, not steps. Steps recorded before a `scene-closed` with `discardedChanges` were thrown away with the scene, so the preview of earlier steps may not match the file.
- **The scene's first state is not recorded.** As before, a scene's objects when it is made, opened or loaded are its baseline: changes made to the file outside Unity, or while capture was off, are not steps.
- **Play Mode** scene loads are not recorded; capture runs only in Edit Mode.
- **Untitled scenes share one ID per Editor session.** Unsaved scenes are keyed by their name, which is empty for every untitled scene, so two untitled scenes (made one after another, or open together) share one timeline. Each `scene-created` step marks where a new one began. Saving gives a scene its own ID.
- **Never recorded:** the window layout (windows, docked tabs, the Scene View camera), the selection, and the Hierarchy's folding, visibility and picking. These are Editor state, not scene content, and Unity's own Undo leaves most of them out too. `HindsightSceneEvents.NeverRecorded` holds this sentence for the UI to show.

## Data flow

`IHistorySource.TryPeek -> HistoryDataLayer.Poll -> HistoryJournal.Append -> flush -> source.Acknowledge`

Readers use `ReadPage` to obtain ordered records with a byte-offset cursor. Multiple collectors feed one sequence; scene and branch identifiers let future readers select the relevant timeline. Sequence is commit order; UTC ticks describe capture time, which can move backwards when the system clock changes. Records are immutable, and payload bytes are defensively copied at the public boundary.

An envelope contains a stable GUID, UTC ticks, scene ID, branch ID, a kind string, payload schema version, and opaque payload bytes. The current scene collector writes UTF-8 JSON schema version 1 for object lifecycle and Transform changes. This layer does not claim that arbitrary payloads are valid scene history. Branching and checkpoint creation are not implemented yet.

## Asset deletion policy

Deleting a source asset from the Project/Assets folder removes its retained payload from all branches. Deleting only a GameObject from a scene does not trigger this policy. Asset moves/renames retain their GUID and history. Folder deletion, externally deleted files after asset refresh, missing dependencies on journal open, and late queued records are covered by the Editor adapter.

Collectors must declare the complete `assetGuids` manifest on each HistoryRecord, including transitive dependencies of copied mesh/material/prefab data. Sub-assets use their source file GUID. Pass an empty collection only for genuinely asset-independent data. The optional null manifest exists for compatibility; on a detected asset deletion, unclassified records are conservatively cleared because their opaque payload cannot be inspected safely. Legacy records cannot identify assets deleted offline before the dependency manifest existed. The current scene collector records dependencies from serialized object references, prefab sources and recursive dependencies.

Purge replaces dependent records with empty `asset-deleted` markers, retaining record ID, sequence, scene, branch and dependency identifiers. If one record combines affected and unaffected payload, its entire payload is removed; this layer cannot safely edit opaque data. Independent, explicitly classified records remain intact. Future replay must treat these markers as unavailable data, never as a restorable checkpoint. A scene's own GUID is also considered a dependency.

A per-journal `.deleted-assets` sidecar durably records deletion intent before an atomic journal replacement, without keeping an old-payload backup. Reopening completes an interrupted purge before history becomes readable. The writer `.lock` file protects replacements; a `.redacting` temporary file only receives sanitized records. Failed cleanup is reported and retried; a journal faulted by an I/O error refuses further reads/writes until closed and reopened. This is logical removal from Hindsight-managed history, not secure disk erasure or deletion of external OS/VCS backups. Deletion rules persist even if the source asset is later restored, so old queued payloads cannot resurrect it.

`HistoryPage.Revision` changes after a rewrite. Readers must discard cached pages and restart at StartOffset after a revision mismatch, passing `expectedRevision` when continuing pagination. Already returned byte arrays cannot be revoked; future preview/export caches must follow this contract. The Editor adapter checks active journals and closed `*.hnd` journals beneath the project `.hindsight` folder. Custom-path journals are checked when opened. No scene assets are modified by cleanup.

## Storage and wire format v2

All integers use little-endian encoding. Header: ASCII `HNDS`, followed by a 32-bit format version (`2`). Each frame contains a 32-bit body length, its bitwise complement, CRC-32/ISO-HDLC of the body, and the body. CRC detects accidental corruption; it is not encryption or authentication. Version 1 journals remain readable and are upgraded on the next append or purge; old plugin versions must not write to version 2 journals.

Body field order: 64-bit sequence, 16 GUID bytes in .NET `Guid.ToByteArray` layout, 64-bit UTC ticks, scene/branch/kind strings (each prefixed by a 32-bit UTF-8 byte count), 32-bit payload version, 32-bit payload length, payload bytes, 32-bit dependency count (-1 for unclassified, 0 for asset-independent), then 16 bytes per asset GUID in the same .NET layout. Manifests are normalized, unique and sorted, with a maximum of 1024 dependencies. Legacy bodies lack the manifest suffix and are treated as unclassified. UTF-8 is strict. Payloads are limited to 4 MiB; each metadata string to 1024 characters and 4096 encoded bytes. Large future checkpoints must be chunked with a separately specified commit contract; do not silently split them here.

The capture owner supplies a full journal path, normally `Path.Combine(projectRoot, ".hindsight", "history.hnd")`. No machine-specific paths are embedded. Keep this local data outside Assets and exclude it from source control. The folder is created when capture opens the journal.

Opening scans and validates the journal. In-memory indexes store record IDs, byte offsets, and per-scene sequence numbers; payloads are not retained by the journal index. Preview keeps only a scene's sequence numbers and reads each payload from disk when replay needs it. Index memory remains linear in record count, and startup remains O(records). Preview setup clones roots over multiple Editor updates, and replay applies a configurable number of changes per update. A single root with a very large hierarchy can still take time to clone. There is no compression, retention deletion, or persistent disk index yet; those should be justified by measurements.

Appending flushes a complete frame to disk before acknowledging its source. An identical ID and body is an idempotent retry; conflicting reuse is rejected. One writer owns a file. Calls are synchronous and must run on the owning thread. Local filesystem paths work across Unity-supported desktop operating systems; those OSes still need execution testing. Network shares and simultaneous writers are not a supported durability contract.

An incomplete final frame is excluded from reads and reported through `IncompleteTailBytes`; it is only removed when appending new data. Complete checksum failures, malformed frames, and unsupported formats stop opening without rewriting the file. An incomplete file header requires explicit recovery rather than silently resetting history. A disk-write failure faults the journal: dispose and reopen it for validation before retrying the source. Flushing reduces crash loss but cannot guarantee survival of hardware failures. This is persistent journaling, not a second independent backup copy.

## Capture lifecycle

`HindsightSceneCapture` owns the project journal, source queue, data layer and `EditorHistoryPolling` adapter. It starts when the saved preference is enabled and disposes its callbacks, poller and journal when disabled, before assembly reload and on Editor quit. Poll errors stop draining and are shown in Hindsight Settings; turn recording off and on after resolving the cause to reopen the journal.

Records stay queued with the same ID until the journal flush succeeds and acknowledges them. The in-memory queue is not crash-persistent. Reopening a journal validates committed records before capture resumes.

Polling runs every 100 ms, at most 32 records and a soft 4 ms work budget per call. The budget is checked between records; an individual journal flush can exceed it. Transform events are grouped until 250 ms of inactivity. The full loaded-scene baseline is read once when capture starts, and hierarchy changes trigger later structural scans. The scene is not scanned on each poll.

Saved scenes use their asset GUID, and unsaved scenes use a `session:<guid>` namespace because bare 32-character GUID scene IDs are treated as source-asset dependencies. Saved object IDs use Unity GlobalObjectIds; unsaved object IDs are session-scoped. Records currently use the `main` branch. Restore actions will need to create branch relations before subsequent changes; no scene mutation is performed by capture. Eventual export file-size caps are independent of history storage limits.

## Checks for this step

`Tests~/DataLayerChecks.cs` is a standalone executable test harness, ignored by Unity's asset importer. Compile it together with HistoryRecord.cs, HistoryCodec.cs, HistoryJournal.cs, HistoryDataLayer.cs and AssetDeletionPolicy.cs using the compiler/runtime bundled with Unity. It needs no test framework or downloaded package. It creates and removes only its own uniquely named temporary directory.

The 18 checks cover the original data foundation plus dependency manifests, cross-branch purge, unrelated data preservation, stale-page rejection, queued-record resurrection prevention, interrupted purge recovery, legacy migration, incomplete tails, scene-asset deletion and corrupt deletion policies. These execute using Unity 6000.0.56f1's Mono runtime on Windows. Actual OS process-crash testing, hardware-failure recovery and macOS/Linux execution have not yet been verified.

Unity 6000.0.56f1 batch-mode checks in a separate temporary project also exercised real asset deletion, folder deletion, asset moves, scene-GameObject deletion, unrelated-data retention, queued deleted references and a newly opened journal's incoming-record gate. These checks did not delete or modify assets in the working project.

Asset-deletion implementation files: modified `Editor/HistoryRecord.cs`, `Editor/HistoryCodec.cs`, `Editor/HistoryJournal.cs`, `Editor/HistoryDataLayer.cs`; added `Editor/AssetDeletionPolicy.cs` and `Editor/AssetHistoryCleanup.cs`; updated `Tests~/DataLayerChecks.cs` and this README.
