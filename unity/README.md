# Hindsight for Unity: repository notes

This folder is the Unity package `com.hindsight` for Unity 6 (6000.0) or newer. To install it, choose **Window > Package Manager > + > Install package from git URL** and enter `https://github.com/Min3scon/Hindsight.git?path=/unity`.

## Layout

- `package.json`: the package manifest.
- `Editor/`: the baseline code, as imported, in two Editor-only assemblies: `Hindsight.Data` (journal and data layer) and `Hindsight.Editor` in `Editor/UI` (capture, timeline, replay, time-lapse export, settings).
- `Plugins/`: the shared Rust engine as a native plugin (see "Engine bridge" below).
- `Prefs/`: the default preferences and colour assets.
- `Tests/Editor/`: Unity Test Framework edit-mode tests (`Hindsight.Editor.Tests`). They pin what the baseline does: objects created, deleted and moved are recorded, Undo of each is recorded too, and the steps reach the journal and replay in the Scene View preview.
- `.TestProject/`: a small Unity 6 test host project. It loads this package by local path (`file:../..`) and lists it under `testables`. Unity skips folders whose names start with a dot, so this project is never imported with the package.

The baseline is the teacher's `Hindsight.unitypackage` (Editor-only C#, `.hnd` journal, Scene View timeline, MP4/GIF time-lapse export), used with permission. `tools/unity_import.py` extracts it again, keeping every `.meta` GUID: `python -I tools/unity_import.py path/to/Hindsight.unitypackage`. Changes on top of it: `HindsightSettings.PreferencesPath` finds the preferences asset by its GUID, so recording also starts when the package lives in `Packages/com.hindsight`; and the settings are kept for each project in `UserSettings/Hindsight/Settings.asset` (#176), not in the package's read-only asset. The "Git URL status" section below describes the baseline before that change.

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

In the receiving Unity 6 project, choose **Assets > Import Package > Custom Package...**, select `Hindsight.unitypackage`, review the import list, and click **Import**. **Record Everything** is on by default (change it in **Window > Hindsight Settings** or **Edit > Preferences > Hindsight**); turn on Hindsight in the Scene View Overlays menu if its timeline is hidden. Hindsight creates a new local journal at `.hindsight/history.hnd` when recording starts. No history is bundled or transmitted.

### Git URL status

The current repository is a complete Unity project, not a UPM package. Although Unity supports installing a package from a Git subfolder, that folder must contain `package.json`; Hindsight also currently loads its editable preference asset from the fixed `Assets/Plugins/Hindsight/Prefs/DefaultPreferences.asset` path. A Git UPM install would place files under `Packages` and would not find or be able to edit that asset. Use the `.unitypackage` workflow above until package preferences are made project-local and package-path aware.

## Scene View GUI

**Window > Hindsight > Timeline** (#186) is a dockable timeline in UI Toolkit: the history slider with a ruler, the step counter ("5,000 / 10,000"), step buttons and the steps around the handle, for the whole Scene or the selected object. It reads the active Scene's recorded steps and moves the Scene View preview, as the overlay does; an object's history is the steps that name it, and moving it moves the preview to that step. Messages say when the engine didn't load, when recording is off (with a button to turn it on), when the history can't be read and when a time-lapse capture locks it. **Edit > Preferences > Hindsight** shows every setting, grouped (Recording, Timeline, Preview, Time-lapse, Colours), with the notice, a Report a bug button and **Remove Hindsight data**, which lists what goes, asks, and deletes only the history files in `.hindsight` (the preferences and time-lapse exports stay; recording goes on into a new history while Record Everything is on; also in **Window > Hindsight**). A selected Scene object's Inspector shows a Hindsight panel under its header: where the object is in its own history, the step it shows (or why it has none), the step buttons and a Timeline button. The first time Hindsight runs in a project it says so once, in the Scene View and the Console.

Open **Window > Hindsight Settings** to show the native dockable settings window. The Hindsight timeline defaults to the Scene View's bottom toolbar and can be moved using Unity's normal overlay handle. If it is hidden by the Editor layout, enable Hindsight in the Scene View Overlays menu and ensure Show Timeline is enabled in Hindsight Settings.

The toolbar draws the orange history track from the supplied reference. It resizes with the Scene View and grows up to 1080 pixels, then fits within the available toolbar width. Any recorded history fills the full track. Dividers show individual steps for short histories, then group changes into at most 50 readable segments (about 100 changes each for 5,000 steps at full width). Scrubbing still selects exact steps; the count remains exact. Preview reads records from the journal on demand and applies them in configurable batches. Scene roots are cloned incrementally. Drag the playhead to preview a point in the active Scene. **Exit Preview** or Escape returns to the live Scene.

The settings live in `UserSettings/Hindsight/Settings.asset` in each project (one file with the colours), written the first time Hindsight runs and whenever a setting changes, so a package installed from git (read-only) can still save them and a package update keeps the choice. A fresh file starts from `Prefs/DefaultPreferences.asset`, which holds the shipped defaults; in a project that imported the old `.unitypackage` that asset is the one the old window edited, so its values carry over. The boolean preferences are Record Everything (true, labelled Recording Enabled before #176), Show Timeline (true), and Show Position (false). Preview Operations Per Update defaults to 256 and Preview Roots Per Update defaults to 8. Record Everything starts Edit Mode scene capture; turning it off stops capture after writing every pending change, and turning it back on carries on the same history. `Prefs/Colours.asset` holds the default colours. Expand Colours in the window to edit elapsed, remaining and playhead colours. Changes are saved immediately and support Unity Undo/Redo. The file is per project and per user (Unity's `UserSettings/` folder is usually not committed), rather than machine-wide EditorPrefs or the shared package.

The Capture Timelapse button replays the selected Scene history into a temporary Preview Scene and writes the selected MP4 or animated GIF plus a JSON manifest. MP4 encoding uses Unity's built-in Editor `MediaEncoder`; GIF encoding uses Hindsight's package-free GIF89a writer with a fixed 3-3-2 color palette. No external encoder or additional package is required. GIF output is limited to 256 colors, loops continuously, and can be much larger and slower to export than MP4. The default destination is `Assets/Plugins/Hindsight/Exports`; choose another folder inside `Assets` in Hindsight Settings. The frame limit defaults to 300 and can be raised to 1,000. Resolution presets are 720p, 1080p, 1440p and 4K; MP4 exports at 30 fps and GIF uses centisecond frame delays that preserve the requested duration. Capture Camera can use the current Scene View, perspective or orthographic projection, or Top Down, Front and Side orthographic views centered on the Scene View pivot. Drag a GameObject from a loaded Scene into Center Point to aim the capture camera at it and follow its recorded position during replay; clear the field to use the Scene View pivot. The selected object is stored by its Hindsight history ID, not as a scene-object reference in the preferences asset. IDs for objects in saved Scenes are stable; unsaved Scene IDs last for the Editor session and should be reassigned after saving. Scrubbing and capture leave the live Scene untouched. Existing objects retain their current components in the preview, while objects recreated from deletion records receive their recorded component types; serialized component fields are not captured yet. All capture, replay and GUI code lives in Editor-only assemblies. Keep the included `.meta` files with the scripts and preference assets to preserve their GUID references.

Hindsight records locally and does not permanently restore scenes or transmit over a network. Timelapse output is encoded locally through Unity's Editor media API for MP4 and the C# standard library for GIF. There are no external packages, processes or runtimes; the one native plugin is Hindsight's own engine. The core uses the C# standard library; capture, replay, scheduling, MP4 encoding and asset-lifetime adapters use UnityEditor. The assemblies are Editor-only.

## Scene change capture

When Recording Enabled is on, Hindsight opens `Path.Combine(projectRoot, ".hindsight", "history.hnd")`. The project `.gitignore` excludes this local history folder. Capture runs only in Edit Mode. The initial loaded scenes provide an in-memory baseline and do not create history records by themselves.

Capture records one step per user operation, holding only what changed (#177). Unity's own reports say what changed: `Undo.postprocessModifications` (with the values before the change), `ObjectChangeEvents` (properties, components added or removed, parenting, objects created or destroyed, prefab updates), Undo and Redo, and, for objects added or removed without Undo, a scene root count check. Only the objects and components named in those reports are read again (every serialized value, one entry per value path such as `m_LocalPosition.x`) and compared with their last recorded values, so no step appears without a real change and the scene is never scanned. A step is committed when the next operation starts (a new Undo group, or Undo/Redo) or once changes have settled for 0.3 s, stretched to 1.5 times the gap between updates during a slow drag, as Blender's data recorder does. Selecting objects reads their values ahead of an edit and records nothing. A new, opened or re-saved scene is adopted as a baseline at once, so its first change is recorded. Steps go through `ISceneStepWriter` (`HindsightSceneCapture.StepWriter`); the default writes the journal format below, and the engine bridge (#189) can swap in its own. On a 5,000-object scene the recorder spends a median of about 0.5 ms per property change and 1 ms per create (means 0.7 to 1.4 ms on a busy PC); the baseline spent a mean of 3.3 ms per change and 60 ms per create, from whole-scene scans.

Saved scenes use their asset GUID and saved scene objects use Unity GlobalObjectIds. Unsaved scenes use session IDs; unsaved object IDs last for the current Unity Editor session. A record payload is UTF-8 JSON schema version 2: `objects` lists each object the step created, deleted or changed with its before/after state (name, parent ID, sibling order, active state, Transform values, component type names), the properties that changed (component key such as `UnityEngine.BoxCollider#0`, value path, before, after; references as `asset:<guid>:<fileId>:<name>` or `scene:<object ID>`) and the components added or removed. The first object also fills the schema 1 fields (`objectId`, `before`, `after`). Replay applies the object states; it does not yet set component field values. Branching is still a future step.

Each record carries source asset GUIDs found in the object's serialized component references, prefab source and recursive asset dependencies. If the asset scan cannot complete, the manifest is marked unknown so the deletion policy can remove it conservatively. A step that changes an object reference reads the object's asset manifest again. The capture queue is in memory until the journal flushes and acknowledges each record; a crash can lose changes that had not yet been flushed.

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
