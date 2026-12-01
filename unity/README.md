# Hindsight for Unity: repository notes

This folder is the Unity package `com.hindsight` for Unity 6 (6000.0) or newer. To install it, choose **Window > Package Manager > + > Install package from git URL** and enter `https://github.com/Min3scon/Hindsight.git?path=/unity`.

## Layout

- `package.json`: the package manifest.
- `Editor/`: the baseline code, as imported, in two Editor-only assemblies: `Hindsight.Data` (journal and data layer) and `Hindsight.Editor` in `Editor/UI` (capture, timeline, replay, time-lapse export, settings).
- `Plugins/`: the shared Rust engine as a native plugin (see "Engine bridge" below).
- `Prefs/`: the default preferences and colour assets.
- `Tests/Editor/`: Unity Test Framework edit-mode tests (`Hindsight.Editor.Tests`). They pin what the baseline does: objects created, deleted and moved are recorded, Undo of each is recorded too, and the steps reach the journal and replay in the Scene View preview.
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

Hindsight is an Editor-only tool for Unity 6 (6000.0) or newer. It has no third-party package, Python runtime or external encoder dependency; its one native plugin is Hindsight's own engine.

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

The Capture Timelapse button replays the selected Scene history into a temporary Preview Scene and writes the selected MP4 or animated GIF plus a JSON manifest. MP4 encoding uses Unity's built-in Editor `MediaEncoder`; GIF encoding uses Hindsight's package-free GIF89a writer with a fixed 3-3-2 color palette. No external encoder or additional package is required. GIF output is limited to 256 colors, loops continuously, and can be much larger and slower to export than MP4. The default destination is `Assets/Plugins/Hindsight/Exports`; choose another folder inside `Assets` in Hindsight Settings. The frame limit defaults to 300 and can be raised to 1,000. Resolution presets are 720p, 1080p, 1440p and 4K; MP4 exports at 30 fps and GIF uses centisecond frame delays that preserve the requested duration. Capture Camera can use the current Scene View, perspective or orthographic projection, or Top Down, Front and Side orthographic views centered on the Scene View pivot. Drag a GameObject from a loaded Scene into Center Point to aim the capture camera at it and follow its recorded position during replay; clear the field to use the Scene View pivot. The selected object is stored by its Hindsight history ID, not as a scene-object reference in the preferences asset. IDs for objects in saved Scenes are stable; unsaved Scene IDs last for the Editor session and should be reassigned after saving. Scrubbing and capture leave the live Scene untouched. The preview also sets each step's recorded field values on the preview objects through SerializedObject writes (arrays, nested structs, object and managed references included). Objects recreated from deletion records receive their recorded component types and the values the delete recorded. Scripts stay disabled in the preview, and scene lighting and render settings are recorded but never replayed, so the user's lighting is untouched. All capture, replay and GUI code lives in Editor-only assemblies. Keep the included `.meta` files with the scripts and preference assets to preserve their GUID references.

Hindsight records locally and does not permanently restore scenes or transmit over a network. Timelapse output is encoded locally through Unity's Editor media API for MP4 and the C# standard library for GIF. There are no external packages, processes or runtimes; the one native plugin is Hindsight's own engine. The core uses the C# standard library; capture, replay, scheduling, MP4 encoding and asset-lifetime adapters use UnityEditor. The assemblies are Editor-only.

## Scene change capture

When Recording Enabled is on, Hindsight opens `Path.Combine(projectRoot, ".hindsight", "history.hnd")`. The project `.gitignore` excludes this local history folder. Capture runs only in Edit Mode. The initial loaded scenes provide an in-memory baseline and do not create history records by themselves.

Capture records one step per user operation, holding only what changed (#177). Unity's own reports say what changed: `Undo.postprocessModifications` (with the values before the change), `ObjectChangeEvents` (properties, components added or removed, parenting, objects created or destroyed, prefab updates), Undo and Redo, and the reorder events for siblings and roots. Changes made without Undo (by scripts and tools) report nothing, so a cheap dirty check finds them (#194): a few times a second it compares Unity's per-object change counter (`EditorUtility.GetDirtyCount`) for the selected objects, the 32 most recently changed ones and the scene settings, and on each hierarchy change it compares each root's transform count, walking only a root whose count moved to find objects added, removed or moved below it; a scene's root count catches roots added or removed. Nothing scans the whole scene, so a script that edits an object that is neither selected nor recently changed, without Undo, is not seen until that object is next touched. Only the objects and components named in those reports are read again (every serialized value, one entry per value path such as `m_LocalPosition.x`) and compared with their last recorded values, so no step appears without a real change and the scene is never scanned. A step is committed when the next operation starts (a new Undo group, or Undo/Redo) or once changes have settled for 0.3 s, stretched to 1.5 times the gap between updates during a slow drag, as Blender's data recorder does. Selecting objects reads their values ahead of an edit and records nothing. A new, opened or re-saved scene is adopted as a baseline at once, so its first change is recorded. Steps go through `ISceneStepWriter` (`HindsightSceneCapture.StepWriter`); the default writes the journal format below, and the engine bridge (#189) can swap in its own. On a 5,000-object scene the recorder spends a median of about 0.5 ms per property change and 1 ms per create (means 0.7 to 1.4 ms on a busy PC), and for changes made without Undo about 0.8 ms per property change and 1.4 ms per object added below a root (#194); the baseline spent a mean of 3.3 ms per change and 60 ms per create, from whole-scene scans.

Saved scenes use their asset GUID and saved scene objects use Unity GlobalObjectIds. Unsaved scenes use session IDs; unsaved object IDs last for the current Unity Editor session. A record payload is UTF-8 JSON schema version 2: `objects` lists each object the step created, deleted or changed with its before/after state (name, parent ID, sibling order, active state, Transform values, component type names), the properties that changed (component key such as `UnityEngine.BoxCollider#0`, value path, before, after; references as `asset:<guid>:<fileId>:<name>` or `scene:<object ID>`) and the components added or removed. The first object also fills the schema 1 fields (`objectId`, `before`, `after`). A deleted object's entry also holds its values as last read (after empty; objects are read when they are created, selected or edited), up to 8,192 values per step so a huge delete still fits the journal's 4 MiB payload. The active scene's lighting and render settings (`RenderSettings` and `LightmapSettings`) are the object `scene-settings`, with the components `UnityEngine.RenderSettings` and `UnityEngine.LightmapSettings`; the contents of the `LightingSettings` asset it points to are in the asset history below. Terrain and TerrainCollider components are recorded like any other; the `TerrainData` asset they point to (heights, splat maps, trees, details) is in the asset history below. Replay applies the object states and the recorded field values. Branching is still a future step.

Each record carries source asset GUIDs found in the object's serialized component references, prefab source and recursive asset dependencies. If the asset scan cannot complete, the manifest is marked unknown so the deletion policy can remove it conservatively. A step that changes an object reference reads the object's asset manifest again. The capture queue is in memory until the journal flushes and acknowledges each record; a crash can lose changes that had not yet been flushed.

## Asset history

Changes to project assets are steps too (#195): materials, textures and their import settings, meshes, ScriptableObjects, prefabs, animation clips, `TerrainData`, the `LightingSettings` asset and any other file under `Assets/`, except scenes (they have the scene history) and code (`.cs`, `.asmdef`, `.asmref`, `.dll`, `.rsp`, which would recompile on every walk). `Editor/UI/HindsightAssetHistory.cs` hears of them three ways: an edit in memory (`ObjectChangeEvents` asset events and `Undo.postprocessModifications`), Unity about to write a file or its `.meta` (`AssetModificationProcessor.OnWillSaveAssets`), and an import (`AssetPostprocessor`). The first two read the version on disk before it changes. When the operation's step commits, an asset edited in memory is saved (as Ctrl+S would), and its file and `.meta` are read and compared with the last recorded version. A step lists each changed asset under `assets` in its payload (GUID, path, and the content hashes of the file and `.meta` before and after, `""` when not known), in the active scene's history, with the kind `asset-changed` when it changes no scene object.

The bytes go into `.hindsight/assets/<2 hex>/<Hash128>`, one file per distinct content, so the same bytes saved twice or named by many steps cost one copy, and an import-setting change on a large texture stores only its new `.meta`. Each file is a blob in the engine's codec format (one codec id byte: 0 stored, 5 zlib). The C ABI has no codec yet, so C# compresses with zlib; reading checks the hash. Hashing runs at commit (about 13 ms for a step on a 4 MB texture); compressing and writing run on the thread pool and are flushed before a domain reload or quit. An asset that cannot be read gives a warning naming it, and the step goes on without it.

Walking the timeline writes each asset's recorded file and `.meta` back and imports it, once per batch of steps, so the asset keeps its GUID and every reference to it. A version from before the first one recorded is not known, so walking past it leaves the asset as it is. Closing the preview puts back the versions that were live before it, or the user's own where they changed an asset while previewing; `.hindsight/assets/live.json` keeps that list while the preview is open, so after a crash or domain reload mid-preview they are put back when the editor next loads. The scene's lighting and render settings are still never replayed; a `LightingSettings` asset is walked only because the user changed it.

### Prefabs and shared assets

Prefabs are walked like any other asset (#184): an edit in Prefab Mode, an applied override and a change to a base prefab are asset versions, and the scene step that records them also holds the changes Unity made to the scene's instances, so in the preview the instances, variants (a whole chain) and nested prefabs follow, and an instance's own overrides and reverts walk with its step. A prefab or model version that lacks an object (by file ID) the version on disk has is not written while an open scene holds an instance built on it: Unity would destroy that object in each instance, with what the instance added to it, its overrides and every reference to it. The prefab is left as it is, a message names the instances, and the preview still shows the scene's instances as recorded.

A change to a shared asset (a material, mesh or prefab used by many objects) is the asset's own version, recorded once, in the step and history of the operation that made it, never copied into each user's history. Walking that history writes the version in place, so every user of the asset shows it: when users outside the walked scene's history (objects in other open scenes, other prefabs built on it) would change, a message names them, once per asset per preview. A history's live end shows each asset's live version, not the one its own last step left, so walking one scene's history never hides a later edit another scene's history (or anything outside Hindsight) made to the asset; closing the preview puts every live version back. Unity keeps one history per scene, so "one object's history" here is the history of the scene the object is in.

## Engine bridge

Steps go into the shared Rust engine, the one Blender's add-on uses (#189). `Editor/HindsightEngine.cs` is a thin layer over its C ABI (`native/cabi/include/hindsight.h`): one P/Invoke per function (a test checks each against the header), SafeHandles for the journal, records, step part and history handles, and each error code as an exception (`ArgumentException`, `IOException`, `ObjectDisposedException` for a closed journal, `InvalidDataException` for damaged bytes, `InvalidOperationException` for an engine bug). The engine catches its own panics, so nothing crosses the boundary. `EngineStepWriter` writes each step as one STEP record in `.hindsight/engine.journal` (its metadata JSON as the header, the payload above as the payload) and can pack the steps into a format 5 step part. The timeline still reads the baseline journal, so the engine writer passes each record on to it until the `.hindsight` file (#198) takes over. Define `HINDSIGHT_BASELINE_WRITER` (for example in `Assets/csc.rsp`) to write the baseline journal alone.

| Platform | Plugin | Status |
| --- | --- | --- |
| Windows x64 | `Plugins/x86_64/hindsight.dll` | built (Editor only, Windows, x86_64) |
| macOS (Intel and Apple Silicon) | `Plugins/macOS/libhindsight.dylib` | to come from #201's CI |
| Linux x64 | `Plugins/Linux/x86_64/libhindsight.so` | to come from #201's CI |

Without its plugin, recording stops with an error naming the file and the platform. The Windows plugin is built from `native/` with `cargo zigbuild --release --package hindsight_cabi --target x86_64-pc-windows-gnu` (the wheel builds' toolchain, see `tools/build_native.sh`) and copied from `target/x86_64-pc-windows-gnu/release/hindsight.dll`.

## Data flow

`IHistorySource.TryPeek -> HistoryDataLayer.Poll -> HistoryJournal.Append -> flush -> source.Acknowledge`

Readers use `ReadPage` to obtain ordered records with a byte-offset cursor. Multiple collectors feed one sequence; scene and branch identifiers let future readers select the relevant timeline. Sequence is commit order; UTC ticks describe capture time, which can move backwards when the system clock changes. Records are immutable, and payload bytes are defensively copied at the public boundary.

An envelope contains a stable GUID, UTC ticks, scene ID, branch ID, a kind string, payload schema version, and opaque payload bytes. The scene collector writes UTF-8 JSON schema version 2 (see above). This layer does not claim that arbitrary payloads are valid scene history. Branching and checkpoint creation are not implemented yet.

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
