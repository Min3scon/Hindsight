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

The first command compiles the package; search `compile.log` for `error CS` and `warning CS`. The time-lapse video tests render frames, so `-nographics` skips them (Ignored): on a PC with a GPU, run the second command without `-nographics` to include them. Their size and quality checks use an `ffmpeg` on PATH when there is one. `TimelapseVideoBench` (explicit, about 5 minutes per case) holds the A/B rounds of the video size: run it alone with `-testFilter TimelapseVideoBench`; it appends its table to `%TEMP%/hindsight-video-bench.txt`. The second runs the tests and exits with 0 when all pass and 2 when any fail; the results are NUnit XML in `results.xml`. The tests write a history journal to `unity/.TestProject/.hindsight/`, which git ignores, as it does Unity's `Library`, `Temp`, `Logs` and `UserSettings` folders.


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

The Capture Timelapse button replays the selected Scene history into a temporary Preview Scene and writes the selected MP4 or animated GIF plus a JSON manifest. MP4 is H.264, written as small as the encoder allows (#185, #174): with an `ffmpeg` that has libx264 already on PATH (Hindsight never downloads one), constant quality CRF 26 with a key frame every 500 frames and the rate capped at 90% of the budget (3 minutes in at most 10 MB at 720p, 50 MB at 1080p, 100 MB above), so footage that compresses well comes out far smaller and hard footage still fits; otherwise Unity's built-in Editor `MediaEncoder` (High profile, a key frame every 500 frames, 2 B-frames) at that capped rate as its target, which it can overshoot on footage that never stops moving. A frame that barely differs from the last one written (no more than 1 pixel in 10,000 changed by more than 2 levels) is dropped, so steps that change nothing visible cost nothing; the first and last frames are always kept. The manifest names the encoder and the frames written. GIF encoding uses Hindsight's package-free GIF89a writer with a fixed 3-3-2 color palette. No additional package is required. GIF output is limited to 256 colors, loops continuously, and can be much larger and slower to export than MP4. The default destination is `Assets/Plugins/Hindsight/Exports`; choose another folder inside `Assets` in Hindsight Settings. Every recorded step is a frame, up to the frame limit (18,000, which is 10 minutes); past it, steps are sampled evenly. Resolution presets are 720p, 1080p, 1440p and 4K; MP4 exports at 30 fps and GIF uses centisecond frame delays that preserve the requested duration. Capture Camera can use the current Scene View, perspective or orthographic projection, or Top Down, Front and Side orthographic views centered on the Scene View pivot. Drag a GameObject from a loaded Scene into Center Point to aim the capture camera at it and follow its recorded position during replay; clear the field to use the Scene View pivot. The selected object is stored by its Hindsight history ID, not as a scene-object reference in the preferences asset. IDs for objects in saved Scenes are stable; unsaved Scene IDs last for the Editor session and should be reassigned after saving. Scrubbing and capture leave the live Scene untouched. The preview also sets each step's recorded field values on the preview objects through SerializedObject writes (arrays, nested structs, object and managed references included). Objects recreated from deletion records receive their recorded component types and the values the delete recorded. Scripts stay disabled in the preview, and scene lighting and render settings are recorded but never replayed, so the user's lighting is untouched. All capture, replay and GUI code lives in Editor-only assemblies. Keep the included `.meta` files with the scripts and preference assets to preserve their GUID references.

Hindsight records locally and does not permanently restore scenes or transmit over a network. Timelapse output is encoded locally through Unity's Editor media API for MP4 and the C# standard library for GIF. There are no external packages, processes or runtimes; the one native plugin is Hindsight's own engine. The core uses the C# standard library; capture, replay, scheduling, MP4 encoding and asset-lifetime adapters use UnityEditor. The assemblies are Editor-only.

## Scene change capture

When Recording Enabled is on, Hindsight opens `Path.Combine(projectRoot, ".hindsight", "engine.journal")` (see "Journal"). The project `.gitignore` excludes this local history folder. Capture runs only in Edit Mode. The initial loaded scenes provide an in-memory baseline and do not create history records by themselves.

Capture records one step per user operation, holding only what changed (#177). Unity's own reports say what changed: `Undo.postprocessModifications` (with the values before the change), `ObjectChangeEvents` (properties, components added or removed, parenting, objects created or destroyed, prefab updates), Undo and Redo, and the reorder events for siblings and roots. Changes made without Undo (by scripts and tools) report nothing, so a cheap dirty check finds them (#194): a few times a second it compares Unity's per-object change counter (`EditorUtility.GetDirtyCount`) for the selected objects, the 32 most recently changed ones and the scene settings, and on each hierarchy change it compares each root's transform count, walking only a root whose count moved to find objects added, removed or moved below it; a scene's root count catches roots added or removed. Nothing scans the whole scene, so a script that edits an object that is neither selected nor recently changed, without Undo, is not seen until that object is next touched. Only the objects and components named in those reports are read again (every serialized value, one entry per value path such as `m_LocalPosition.x`) and compared with their last recorded values, so no step appears without a real change and the scene is never scanned. A step is committed when the next operation starts (a new Undo group, or Undo/Redo) or once changes have settled for 0.3 s, stretched to 1.5 times the gap between updates during a slow drag, as Blender's data recorder does. A step still pending when a scene closes (switched, closed or unloaded), when Play Mode starts (also with the domain reload off), on a domain reload or on quitting is committed first, while its objects still exist; nothing done in Play Mode is recorded. A reparent that keeps the world position records the child's new local values too. Selecting objects reads their values ahead of an edit and records nothing. A new, opened or re-saved scene is adopted as a baseline at once, so its first change is recorded. Steps go through `ISceneStepWriter` (`HindsightSceneCapture.StepWriter`); the default writes the journal format below, and the engine bridge (#189) can swap in its own. On a 5,000-object scene the recorder spends a median of about 0.5 ms per property change and 1 ms per create (means 0.7 to 1.4 ms on a busy PC), and for changes made without Undo about 0.8 ms per property change and 1.4 ms per object added below a root (#194); the baseline spent a mean of 3.3 ms per change and 60 ms per create, from whole-scene scans.

Saved scenes use their asset GUID and saved scene objects use Unity GlobalObjectIds. Unsaved scenes use session IDs; unsaved object IDs last for the current Unity Editor session. A record payload is UTF-8 JSON schema version 2: `objects` lists each object the step created, deleted or changed with its before/after state (name, parent ID, sibling order, active state, Transform values, component type names), the properties that changed (component key such as `UnityEngine.BoxCollider#0`, value path, before, after; references as `asset:<guid>:<fileId>:<name>` or `scene:<object ID>`) and the components added or removed. The first object also fills the schema 1 fields (`objectId`, `before`, `after`). A deleted object's entry also holds its values as last read (after empty; objects are read when they are created, selected or edited), up to 8,192 values per step so a huge delete still fits the journal's 4 MiB payload. A created object's entry and an added component hold their values the same way, before empty (#196). The active scene's lighting and render settings (`RenderSettings` and `LightmapSettings`) are the object `scene-settings`, with the components `UnityEngine.RenderSettings` and `UnityEngine.LightmapSettings`; the contents of the `LightingSettings` asset it points to are left to the asset history (#195). Terrain and TerrainCollider components are recorded like any other; the `TerrainData` asset they point to (heights, splat maps, trees, details) is left to the asset history (#195). Replay applies the object states and the recorded field values. Branching is still a future step.

Each record carries source asset GUIDs found in the object's serialized component references, prefab source and recursive asset dependencies. If the asset scan cannot complete, the manifest is marked unknown so the deletion policy can remove it conservatively. A step that changes an object reference reads the object's asset manifest again. Each step is written to the engine journal and flushed when it is committed, with no queue in between; a crash loses at most the step still settling.

## Engine bridge

Steps go into the shared Rust engine, the one Blender's add-on uses (#189). `Editor/HindsightEngine.cs` is a thin layer over its C ABI (`native/cabi/include/hindsight.h`): one P/Invoke per function (a test checks each against the header), SafeHandles for the journal, records, step part and history handles, and each error code as an exception (`ArgumentException`, `IOException`, `ObjectDisposedException` for a closed journal, `InvalidDataException` for damaged bytes, `InvalidOperationException` for an engine bug). The engine catches its own panics, so nothing crosses the boundary. `EngineStepWriter` writes each step as one STEP record in `.hindsight/engine.journal` (its metadata JSON as the header, the payload above as the payload) and can pack the steps into a format 5 step part. The engine journal is the one source of history: the timeline, replay and time-lapse export read it (see "Journal").

| Platform | Plugin | Status |
| --- | --- | --- |
| Windows x64 | `Plugins/x86_64/hindsight.dll` | built (Editor only, Windows, x86_64) |
| macOS (Intel and Apple Silicon) | `Plugins/macOS/libhindsight.dylib` | to come from #201's CI |
| Linux x64 | `Plugins/Linux/x86_64/libhindsight.so` | to come from #201's CI |

Without its plugin, recording stops with an error naming the file and the platform. The Windows plugin is built from `native/` with `cargo zigbuild --release --package hindsight_cabi --target x86_64-pc-windows-gnu` (the wheel builds' toolchain, see `tools/build_native.sh`) and copied from `target/x86_64-pc-windows-gnu/release/hindsight.dll`.

## Checkpoints

A jump rebuilds the scene as it was at that step, not today's scene patched backwards (#196). `EngineStepWriter` keeps each scene's steps (the diffs) and full checkpoints of it: one when capture adopts the scene (the one whole-scene read: every object, component and value), one every `CheckpointEvery` steps (100) and one on save. A checkpoint is the writer's own `SceneState`, kept up to date by applying each step it writes, so no checkpoint scans the scene. It is serialised, compressed as the engine's codec 1 blob (zlib), checked by the engine's CRC-32 and written to `engine.journal` as a META record (header `{"kind":"checkpoint","scene","step","crc","raw"}`) beside the STEP records; reopening the journal reads them back. `StateAt(scene, k)` loads the nearest undamaged checkpoint at or before step k (or the last jump's state when that is nearer) and applies at most N-1 steps; the last decoded checkpoint is kept for jumps back inside its span. A damaged checkpoint is reported once and the one before it is used. Sibling order is kept as each parent's list of children, because a step records the index only of the objects it touched. `SceneRebuild.SyncTo(state)` builds the state in a preview scene: real objects, components in their recorded order, parents, sibling order and every value through SerializedObject writes; later syncs touch only the objects whose state differs. It never touches the user's scenes, lighting or Undo: restoring into the scene is #197, and Undo groups for jumps are #179. Steps carry the values of created objects and added components, so the diffs are complete; past a step's value budget the scene gets a fresh checkpoint instead.

`CheckpointTests` checks a random history of the real recorder (every step's state and rebuilt scene against the live scene there, value by value), the spacing, a damaged checkpoint and these budgets, about 3 times what was measured on 5,000 primitives with 1,000 one-object moves and N = 100, on a heavily loaded PC:

| Measure | Measured | Budget |
| --- | --- | --- |
| Reading the scene when capture adopts it | 3.6 to 4.1 s | 12 s |
| Worst step write (one with a checkpoint) | 0.61 to 0.69 s | 2 s |
| Disk per 1,000 steps | 3.6 MB | 11 MB |
| Memory per 1,000 steps | 5.9 to 7.8 MB | 22 MB |
| A far jump's state (decode, then the diffs) | 0.70 to 0.78 s | 2.4 s |
| First rebuild (all 5,000 objects) | 10.9 to 11.6 s | 33 s |
| A far jump with the scene built | 1.3 to 1.5 s | 4 s |

The C ABI has no codec, packer, checkpoint record or random read yet, so the C# side stands in. To move this into the engine (#203), the ABI should add: `hs_codec_compress` and `hs_codec_decompress` (replacing `ZlibCheckpointCodec`; its blobs already are codec 1's); a checkpoint record type, or snapshot parts with index entries in format 5, instead of META records with a kind; reading one record by offset (`hs_journal_read_at`), so checkpoints can stay on disk instead of in memory; the packer, to compress and strongly recompress checkpoints off the main thread; and the state model itself (apply a step, serialise, compare), shared with Blender.

## Journal

`.hindsight/engine.journal` is the one source of history (#180). Capture writes each step to it and the timeline, replay and time-lapse export read the steps `EngineStepWriter` holds (`HindsightSceneHistory` over the live writer while recording, or over the journal as read while not), so a step is on the timeline in the editor tick that wrote it. #189 wrote each step to the engine journal and to the baseline `history.hnd`, which the timeline read through the data layer's poll (32 records per 100 ms): 10,000 steps written in 1.2 s reached the timeline after about 288 s (#186). That double write is gone. An old `history.hnd` is moved in once when capture or the timeline opens the journal: its steps the engine journal lacks (by record ID; `asset-deleted` markers are left out) are appended, synced and checked, then the old file is deleted. A crash part way repeats the move, which adds nothing twice. Steps only the old journal has go after the engine journal's own: their order, unless the developer define `HINDSIGHT_BASELINE_WRITER` (now gone) recorded them before the engine writer did on the same project.

Recovery is the Blender journal's: opening the journal reads its records back and the engine cuts a torn tail (a record the crash cut short) off, so the next step follows the last whole one; a failed write is cut back by the engine. Compaction rewrites the journal crash-safely: the records to keep go into `engine.journal.compact`, which is synced and swapped in with `File.Replace`; a crash before the swap leaves the journal as it was and opening deletes the copy. It keeps every step and every checkpoint a jump can use, and drops a checkpoint hidden by a later, undamaged one of the same scene at the same step (each capture start, so each domain reload, adopts the loaded scenes again at the step they are at). It runs when a scene is saved, and after 5 s without a change, once the hidden checkpoints are at least a quarter of the journal. Clearing a scene's history in Hindsight Settings rewrites the journal the same way; when it keeps the last N steps they start from a new checkpoint of the state they were recorded from.

`JournalTests` checks 10,000 steps on the timeline at once, a torn write, a compaction cut short, compaction keeping every step and the state at every step, clearing and the move of an old journal. Intake, 10,000 one-object moves written through capture's writer, then editor ticks until the timeline counts them all (A: a probe on #196's code, B: `TenThousandStepsAreOnTheTimelineAtOnce`), batchmode, heavily loaded PC:

| Round | Write | On the timeline |
| --- | --- | --- |
| A1: #196's code (double write, timeline on `history.hnd`) | 1,861 ms | 0 right after |
| A2: the same, ticking up to 420 s | 1,005 ms | 3,469 after 420 s (1,160 ticks; #186 saw all after about 288 s) |
| B1 to B5: the engine journal as the one source | 1,188, 1,736 and 1,103 (full suites), 882, 819 ms | 10,000 at 1,189, 1,736, 1,104, 883, 820 ms |

Half of a write or more is `JournalStepWriter.ToRecord` (its JSON: 63 to 135 us a step, three rounds); the engine journal's append and flush are 24 to 36 us. That JSON is the next thing to make faster.

## History files (.hindsight)

Each saved scene's history lives in its own file next to it, `Level.unity` → `Level.hindsight` (#198), so it moves, copies and is committed with the scene. It is format 5, as Blender keeps its history: the header `HSU5`, the file version (1) and the index part's length (u32, little-endian), then the engine's index part (`hs_f5_index_build`; its JSON lists the scene, the step count and each part's first step, steps, length, unpacked length and CRC-32), then the step parts (`hs_f5_part_build`: about 4 MiB of steps and their metas each, packed whole as a codec 1 blob at zlib's Optimal level), then the checkpoints' codec 1 blobs. The C ABI has no codec yet (#203), so `ZlibCheckpointCodec` packs in C#; its blobs are already codec 1's.

Saving a scene writes its whole history into the file (crash-safely: a `.tmp` copy, read back and checked step by step, synced and swapped in) and then takes the scene's records out of `engine.journal`, which holds only the steps since the last save and the histories of unsaved scenes. Opening reads the file first and the journal's steps after it; a step both hold (a crash between the two writes) is taken once. On first open, a saved scene's steps in `engine.journal` (and in an old `history.hnd`, which moves into the journal first) go into its file, losslessly. A file Hindsight can't read is reported and never overwritten; the scene's new steps stay in the journal. A file holding another scene's id (a copied scene's twin) is not that scene's history.

`HindsightFileImporter` (a ScriptedImporter for `.hindsight`) shows the file in the Project with its scene, size, steps, checkpoints and newest ten steps. It only reads the file; a damaged file imports with its error shown. Moving or renaming a scene moves its file (`HindsightFilePostprocessor`); deleting it deletes the file.

`HindsightFileTests` checks saving, reloading and walking from the file, the move of old journals, a crash between the file and the journal, move, rename, copy and delete of a scene, about 60 damaged or crafted files (each opens with an `InvalidDataException`, a damaged checkpoint or the steps before a damaged part, never anything else) and the size: 1,000 one-object moves on 50 objects with checkpoints every 100 steps take 1,434,628 B in `engine.journal` and 65,202 to 65,521 B in the file (4.5%); the budget is a quarter of the journal and 200,000 B.

## Hostile and damaged files

Every reader turns a crafted, cut short, oversized or damaged input into a clear error (`InvalidDataException`, or a logged warning where opening goes on) and a safe state (#182). None sizes memory by what the input claims: the engine journal's records are bounded by the file and a header by 64 MiB (`MAX_HEADER`), a blob unpacks to at most 256 MiB and 1032 times its packed size, a checkpoint's counts and strings by the bytes left, JSON by 64 levels of nesting (`HindsightJson`; JsonUtility overflows the stack on a few thousand), and a jump writes no array longer than 1,048,576 elements. A damaged step part of a `.hindsight` file keeps the steps before it, as Blender's format 5 keeps what survives (#69): the timeline shows them, the importer says what is damaged, and the file is never overwritten. A damaged old journal or its deletion policy is kept and recording starts. No path read from a file reaches the disk: a scene's file is found by its GUID through the AssetDatabase, and the time-lapse folder must be under `Assets` with names Windows takes.

`HostileInputTests` holds hand-crafted cases for each reader. `FuzzTests` (category `Fuzz`) feeds each reader seeded mutations of real files: bits flipped, cut short, huge lengths, spans repeated or dropped, paths in names, deep JSON, half of them repacked with valid lengths and CRC-32s so they reach past the checksums. Each input runs on its own thread with a 10 s limit and a memory limit (64 MiB plus 512 times its size). It runs 3 s a reader with the other tests; for a long run:

```
set HINDSIGHT_FUZZ_SECONDS=100
<Unity> -batchmode -nographics -projectPath unity/.TestProject -runTests -testPlatform EditMode -testCategory Fuzz -testResults fuzz.xml -logFile fuzz.log
```

`HINDSIGHT_FUZZ_SEED` picks the seed (182). A failing input is saved under the temp folder's `hs-fuzz`.

## Restore

`HindsightRestore.Instance` (`IHistoryJumps`) restores the loaded scene to any step of any branch as one Undo group (#179, #197). Only the objects the steps between name are written, only the values that differ from the recorded ones, with one `Undo.RecordObjects` call; children are put in order only where their order changed. The recorder takes the result in without a step, and drops Unity's reports of the restore's own writes (an object whose dirty count has not moved since). Undo and Redo of a jump move the position back and forth; the recorder's Undo handler lets the restore take them in before it commits. Editing after a jump back starts a new branch and keeps the old one. The position is a META record (`cursor`) in `engine.journal`, so it survives a domain reload and reopening the project. Saving or opening a scene writes where its file is (a META record `saved`: branch and step); a scene closed without saving and opened again, in this session or the next, is the state at that step, so it is there again and the discarded steps stay ahead of it, restorable (a file changed outside the editor is adopted at the position, as before). Jumps run in Edit Mode only. An object a restore makes again keeps its history ID: through SessionState for the editor session, and, once its scene is saved, through a META record (`alias`: its own GlobalObjectId and the recorded ID) for later sessions.

On 5,000 objects and 1,000 steps (`RestoreTests.JumpBudgetsOnFiveThousandObjects`, a loaded PC): one step median 10 to 14 ms (budget 50 ms), far jumps median 0.37 to 0.41 s and worst 0.43 to 0.45 s (budget 1 s), the recorder 7 to 9 ms on a far jump's reports (budget 50 ms). Rounds U001 to U006 in `OPTIMISATION_LOG.md`.

## Data flow

The baseline data layer below is no longer what capture writes to (see "Journal"); it is kept to read and move old journals.

`IHistorySource.TryPeek -> HistoryDataLayer.Poll -> HistoryJournal.Append -> flush -> source.Acknowledge`

Readers use `ReadPage` to obtain ordered records with a byte-offset cursor. Multiple collectors feed one sequence; scene and branch identifiers let future readers select the relevant timeline. Sequence is commit order; UTC ticks describe capture time, which can move backwards when the system clock changes. Records are immutable, and payload bytes are defensively copied at the public boundary.

An envelope contains a stable GUID, UTC ticks, scene ID, branch ID, a kind string, payload schema version, and opaque payload bytes. The scene collector writes UTF-8 JSON schema version 2 (see above). This layer does not claim that arbitrary payloads are valid scene history. Branching is not implemented yet; checkpoints live in the engine journal (see "Checkpoints").

## Asset deletion policy

Deleting a source asset from the Project/Assets folder removes its retained payload from all branches. Deleting only a GameObject from a scene does not trigger this policy. Asset moves/renames retain their GUID and history. Folder deletion, externally deleted files after asset refresh, missing dependencies on journal open, and late queued records are covered by the Editor adapter.

Collectors must declare the complete `assetGuids` manifest on each HistoryRecord, including transitive dependencies of copied mesh/material/prefab data. Sub-assets use their source file GUID. Pass an empty collection only for genuinely asset-independent data. The optional null manifest exists for compatibility; on a detected asset deletion, unclassified records are conservatively cleared because their opaque payload cannot be inspected safely. Legacy records cannot identify assets deleted offline before the dependency manifest existed. The current scene collector records dependencies from serialized object references, prefab sources and recursive dependencies.

Purge replaces dependent records with empty `asset-deleted` markers, retaining record ID, sequence, scene, branch and dependency identifiers. If one record combines affected and unaffected payload, its entire payload is removed; this layer cannot safely edit opaque data. Independent, explicitly classified records remain intact. Future replay must treat these markers as unavailable data, never as a restorable checkpoint. A scene's own GUID is also considered a dependency.

A per-journal `.deleted-assets` sidecar durably records deletion intent before an atomic journal replacement, without keeping an old-payload backup. Reopening completes an interrupted purge before history becomes readable. The writer `.lock` file protects replacements; a `.redacting` temporary file only receives sanitized records. Failed cleanup is reported and retried; a journal faulted by an I/O error refuses further reads/writes until closed and reopened. This is logical removal from Hindsight-managed history, not secure disk erasure or deletion of external OS/VCS backups. Deletion rules persist even if the source asset is later restored, so old queued payloads cannot resurrect it.

`HistoryPage.Revision` changes after a rewrite. Readers must discard cached pages and restart at StartOffset after a revision mismatch, passing `expectedRevision` when continuing pagination. Already returned byte arrays cannot be revoked; future preview/export caches must follow this contract. The Editor adapter checks active journals and closed `*.hnd` journals beneath the project `.hindsight` folder. For `engine.journal` and the `.hindsight` files, `HindsightSceneCapture.PurgeAssets` runs on each deletion in the Editor: a deleted scene's history goes, and each step holding a deleted asset (or not saying which it holds) keeps only its identity as an empty `asset-deleted` step, in the file and the journal. Checkpoints stay: they hold the scene's values, not the asset. Assets deleted while Unity was closed are not yet found there. Custom-path journals are checked when opened. No scene assets are modified by cleanup.

## Storage and wire format v2

All integers use little-endian encoding. Header: ASCII `HNDS`, followed by a 32-bit format version (`2`). Each frame contains a 32-bit body length, its bitwise complement, CRC-32/ISO-HDLC of the body, and the body. CRC detects accidental corruption; it is not encryption or authentication. Version 1 journals remain readable and are upgraded on the next append or purge; old plugin versions must not write to version 2 journals.

Body field order: 64-bit sequence, 16 GUID bytes in .NET `Guid.ToByteArray` layout, 64-bit UTC ticks, scene/branch/kind strings (each prefixed by a 32-bit UTF-8 byte count), 32-bit payload version, 32-bit payload length, payload bytes, 32-bit dependency count (-1 for unclassified, 0 for asset-independent), then 16 bytes per asset GUID in the same .NET layout. Manifests are normalized, unique and sorted, with a maximum of 1024 dependencies. Legacy bodies lack the manifest suffix and are treated as unclassified. UTF-8 is strict. Payloads are limited to 4 MiB; each metadata string to 1024 characters and 4096 encoded bytes. Large future checkpoints must be chunked with a separately specified commit contract; do not silently split them here.

The capture owner supplies a full journal path, normally `Path.Combine(projectRoot, ".hindsight", "history.hnd")`. No machine-specific paths are embedded. Keep this local data outside Assets and exclude it from source control. The folder is created when capture opens the journal.

Opening scans and validates the journal. In-memory indexes store record IDs, byte offsets, and per-scene sequence numbers; payloads are not retained by the journal index. Preview keeps only a scene's sequence numbers and reads each payload from disk when replay needs it. Index memory remains linear in record count, and startup remains O(records). Preview setup clones roots over multiple Editor updates, and replay applies a configurable number of changes per update. A single root with a very large hierarchy can still take time to clone. There is no compression, retention deletion, or persistent disk index yet; those should be justified by measurements.

Appending flushes a complete frame to disk before acknowledging its source. An identical ID and body is an idempotent retry; conflicting reuse is rejected. One writer owns a file. Calls are synchronous and must run on the owning thread. Local filesystem paths work across Unity-supported desktop operating systems; those OSes still need execution testing. Network shares and simultaneous writers are not a supported durability contract.

An incomplete final frame is excluded from reads and reported through `IncompleteTailBytes`; it is only removed when appending new data. Complete checksum failures, malformed frames, and unsupported formats stop opening without rewriting the file. An incomplete file header requires explicit recovery rather than silently resetting history. A disk-write failure faults the journal: dispose and reopen it for validation before retrying the source. Flushing reduces crash loss but cannot guarantee survival of hardware failures. This is persistent journaling, not a second independent backup copy.

## Capture lifecycle

`HindsightSceneCapture` owns the engine journal's writer. It starts when the saved preference is enabled and disposes its callbacks and the writer when disabled, before assembly reload and on Editor quit. A write error stops capture and is shown in Hindsight Settings; turn recording off and on after resolving the cause to reopen the journal. Reopening a journal validates its records before capture resumes.

Transform events are grouped until 250 ms of inactivity. The full loaded-scene baseline is read once when capture starts, and hierarchy changes trigger later structural scans. The scene is not scanned on each poll.

Saved scenes use their asset GUID, and unsaved scenes use a `session:<guid>` namespace because bare 32-character GUID scene IDs are treated as source-asset dependencies. Saved object IDs use Unity GlobalObjectIds; unsaved object IDs are session-scoped. Records currently use the `main` branch. Restore actions will need to create branch relations before subsequent changes; no scene mutation is performed by capture. Eventual export file-size caps are independent of history storage limits.

## Checks for this step

`Tests~/DataLayerChecks.cs` is a standalone executable test harness, ignored by Unity's asset importer. Compile it together with HistoryRecord.cs, HistoryCodec.cs, HistoryJournal.cs, HistoryDataLayer.cs and AssetDeletionPolicy.cs using the compiler/runtime bundled with Unity. It needs no test framework or downloaded package. It creates and removes only its own uniquely named temporary directory.

The 18 checks cover the original data foundation plus dependency manifests, cross-branch purge, unrelated data preservation, stale-page rejection, queued-record resurrection prevention, interrupted purge recovery, legacy migration, incomplete tails, scene-asset deletion and corrupt deletion policies. These execute using Unity 6000.0.56f1's Mono runtime on Windows. Actual OS process-crash testing, hardware-failure recovery and macOS/Linux execution have not yet been verified.

Unity 6000.0.56f1 batch-mode checks in a separate temporary project also exercised real asset deletion, folder deletion, asset moves, scene-GameObject deletion, unrelated-data retention, queued deleted references and a newly opened journal's incoming-record gate. These checks did not delete or modify assets in the working project.

Asset-deletion implementation files: modified `Editor/HistoryRecord.cs`, `Editor/HistoryCodec.cs`, `Editor/HistoryJournal.cs`, `Editor/HistoryDataLayer.cs`; added `Editor/AssetDeletionPolicy.cs` and `Editor/AssetHistoryCleanup.cs`; updated `Tests~/DataLayerChecks.cs` and this README.
