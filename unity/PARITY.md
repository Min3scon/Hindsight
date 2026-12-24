# Unity parity with the Blender add-on

The check of #187: each thing a user of the Blender add-on can see or do (README.md, CHANGELOG.md 2.0.0, PARITY.md at the root, the panels, operators and preferences in `hindsight/bl`, `tests_ui`) against the Unity package on `v2/unity-integration` (#232, with #235 and #236 open on it), at commit 0b5e317.

Status: **done** (a test proves it), **partial**, **missing**, **n/a** (nothing like it in Unity). "Better" marks a row where Unity does more than Blender. A test is `Class.Method` in `unity/Tests/Editor`. A ticket in the last column holds the work left.

Baseline run on this commit: EditMode, batchmode with `-nographics`, 234 tests, 230 passed, 0 failed, 4 Ignored (the time-lapse video tests that need a GPU).

| Status | Rows |
| --- | --- |
| done | 73 |
| partial | 17 |
| missing | 3 |
| n/a | 10 |

## Recording

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 1 | Record everything is on by default; a stored choice survives an update | Record Everything on by default, kept in `UserSettings/Hindsight/Settings.asset` | done | HindsightSettingsTests.AFreshProjectRecordsEverythingAndStoresTheChoice, AStoredChoiceSurvivesAPackageUpdate, AnOldEditablePreferencesAssetIsMigrated |
| 2 | Record choice in Preferences (Everything or Sculpting only) | Record Everything in Edit > Preferences > Hindsight and in Hindsight Settings | done | HindsightSettingsTests.TheRecordChoiceIsInPreferencesAndSaysItIsOnByDefault; PreferencesPageTests.Build_LabelsTheRecordChoiceRecordEverything; HindsightSettingsTests.EverySettingCanBeEdited |
| 3 | Record per file and per object: Everything in this file, Everything on this object, Record this object, Objects added and deleted, Data kinds | Record this object (Inspector) and leave-out filters by tag, layer, name, component and asset folder; no per-scene or data-kind switch | partial | RecordFilterTests.AnObjectSwitchedOffMakesNoStepAndTheOthersStillRecord, TagLayerNameAndComponentFiltersLeaveObjectsOut; per scene and data kinds: no ticket |
| 4 | Collection Filtering (blacklist or whitelist); an excluded object's history is hidden, not deleted | leave-out filters (a blacklist, no whitelist); a left-out object's history is kept and a jump leaves it alone; including it again is one "Changes While Excluded" step | partial | RecordFilterTests.AJumpLeavesALeftOutObjectAlone, IncludingItAgainRecordsWhatChangedMeanwhileAsOneStep; whitelist: no ticket |
| 5 | Pause recording keeps the steps and the change still settling | Record off and on keeps the history and the pending edit | done | HindsightSettingsTests.TurningRecordOffAndOnKeepsTheHistory |
| 6 | Changes made while paused, or while Hindsight wasn't running, become one step | one "Changes While Off" or "Changes Outside Hindsight" step when capture adopts a scene that differs from the recorded state; going back over it gives the recorded values | done | RestoreTests.ChangesWhileRecordWasOffAreOneStepThatGoesBackToTheRecordedValues, ASceneFileChangedOutsideUnityIsOneStepWhenReopened, NoCatchUpStepWhenNothingChanged |
| 7 | One operation is one step; dragging a value is one step | one step per Undo group; moves settle after 250 ms | done | ChangeDetectionTests.ManyUpdatesInOneOperationAreOneStep, MovingTwoObjectsInOneOperationIsOneStep; UndoRedoTests.NestedGroupsAreOneStepEachAndUndoOneAtATime |
| 8 | Selecting records nothing | the same | done | ChangeDetectionTests.SelectionAndUnchangedValuesRecordNothing |
| 9 | Transforms and parenting | Transform values, parent and local position | done | BaselineRecordingTests.MoveIsRecordedAndUndoingItMovesThePositionBack; ChangeDetectionTests.ParentingIsOneStepWithTheNewParent, MovingOneAxisRecordsOnlyThatProperty; SceneCloseTests.ReparentingUnderAParentThatMovedRecordsTheChildsLocalPosition |
| 10 | Adding, deleting, duplicating and renaming objects | GameObjects made, deleted and renamed | done | BaselineRecordingTests.CreateIsRecordedAndUndoingItMovesThePositionBack, DeleteIsRecordedAndUndoingItMovesThePositionBack; ChangeDetectionTests.RenameIsRecordedAsTheNameProperty, FirstChangeInANewSceneIsRecorded |
| 11 | Order in the Outliner | sibling and root order | done | RecordEverythingTests.SiblingAndRootOrderAreOneStepEach |
| 12 | Object settings, custom properties and add-ons' data | every serialized field of every component, arrays, nested structs and managed references included | done | ChangeDetectionTests.ComponentFieldEditedInTheInspectorIsOneStep; RecordEverythingTests.ArraysAndNestedStructsAreRecorded, ManagedReferencesAreRecorded, PreviewReplaysFieldValues |
| 13 | Modifiers added and removed | components added and removed | done | ChangeDetectionTests.AddingAComponentIsOneStep, RemovingAComponentIsOneStep; CheckpointTests.ComponentsRemovedShiftTheLaterOnesOfTheirType |
| 14 | Reordering modifiers comes back | component order (Move Up, Move Down): no test, and no jump writes it (nothing calls `ComponentUtility.MoveComponent`) | missing | #194 (its "reordering components" box) |
| 15 | Material slots | a Renderer's materials | done | ChangeDetectionTests.MaterialOnARendererIsRecorded |
| 16 | Materials and their node trees | material assets | done | AssetHistoryTests.MaterialColourWalksBackAndForward |
| 17 | A shared material is recorded once; linked duplicates share one history | a shared asset's version is recorded once, and its users outside the walked history are named | done | PrefabHistoryTests.AMaterialSharedByTwoObjectsNamesTheOneOutsideTheWalkedHistory, WalkingOneHistoryKeepsAnotherHistorysLaterEdit, APositionKeepsAnotherHistorysEditMadeBeforeThisHistorysNextEdit |
| 18 | Scene settings: render, world, colour management | lighting and render settings, the LightingSettings asset | done | RecordEverythingTests.LightingAndRenderSettingsAreRecorded; AssetHistoryTests.LightingSettingsTheUserChangedWalkBackAndForward |
| 19 | File-wide settings (the owner's list on #173 names ProjectSettings) | `ProjectSettings/*.asset` are outside `Assets/` and not recorded | missing | #195 (its ProjectSettings box) |
| 20 | Collection settings: hide, unselectable, colour tag, Exclude | tag, layer, static flags, active | done | RecordEverythingTests.TagLayerStaticAndActiveAreOneStepEach |
| 21 | Texts (scripts, add-ons' settings) | text assets are stored; `.cs`, `.asmdef`, `.asmref`, `.dll`, `.rsp` and plug-in folders are left out (a walk would recompile); a jump asks before it writes back any version or makes any deletion this computer didn't record, except the content of ordinary pictures and sounds, and once for all versions of everyday kinds (`.prefab`, `.mat`, `.shadergraph`) | partial | AssetHistoryTests.TextAssetsAreStoredCompressed; scripts: #195 |
| 22 | Images and texture painting | textures and their import settings | done | AssetHistoryTests.TextureImportSettingWalksBackAndForward, ImportSettingOnALargeTextureCostsItsMetaOnly, SameBytesAreStoredOnce |
| 23 | Making and deleting texts, unused materials and node groups comes back | an asset deleted, or made again at its path, walks back | done | PrefabHistoryTests.ADeletedAssetIsMadeAgainWalkingBackAndDeletedAgainWalkingForward, AnAssetMadeAgainAtADeletedPathWalksBackToTheDeletedOne, AnotherAssetAtADeletedAssetsPathIsNeverOverwritten |
| 24 | Custom data on images, actions, brushes and other datablocks | ScriptableObjects | done | AssetHistoryTests.ScriptableObjectFieldWalksBackAndForward |
| 25 | Sculpt strokes (the add-on's core) | terrain height and painting (TerrainData) | done | AssetHistoryTests.TerrainHeightWalksBackAndForward |
| 26 | Mesh data: custom normals, vertex groups, shape keys, UV maps, topology | meshes and model files are stored as asset files; no test walks one | partial | #195 (meshes) |
| 27 | Posing: each bone's location, rotation and scale | bones are Transforms | done | as row 9 |
| 28 | Animation: keyframes, F-curves, drivers, NLA | animation clips (keys, tangents, events, settings), Animator controllers (parameters, states, transitions, layers) and avatar masks walk back and forward | done | AnimationHistoryTests.AnimationKeyAddedWalksBackAndForward, AnimatorStateChangedWalksBackAndForward, AnimationModeIsNoStepAndARecordedKeyIsOne |
| 29 | Library overrides keep their history | prefab overrides, applied overrides, variants, nested prefabs, Prefab Mode | done | RecordEverythingTests.PrefabOverridesAndRevertsAreOneStepEach; PrefabHistoryTests.AppliedOverrideAndRevertWalkBackThroughHindsight, AVariantChainAndANestedPrefabFollowTheirBase, PrefabModeEditWalksBackAndForwardAndTheInstancesFollow, WalkingAPrefabNeverDestroysPartsOfALiveInstance |
| 30 | Changes no operator reports (add-ons, scripts) | changes made without Undo, found by dirty counts | done | RecordEverythingTests.ChangesWithoutUndoAreRecorded, CostWithoutUndoOnA5000ObjectSceneIsSmall; RestoreTests.AJumpFirstRecordsAnEditNothingWatchedSoItRestoresThePastAndKeepsTheEdit |
| 31 | A deleted object comes back with its physics, particle and modifier settings | a deleted object's components and fields | done | RecordEverythingTests.PreviewRebuildsADeletedObjectsFields; RestoreTests.AnObjectARestoreMadeAgainKeepsItsHistoryIdInANewEditorSession |
| 32 | New Scene and Delete Scene are steps | new, open, close, unload, rename and delete; a first save and Save As keep the history and are no step (#522) | done | SceneEventsTests (9 tests); SceneCloseTests (10 tests); UndoRedoTests (TheFirstSave*, SaveAs*) |
| 33 | Says what can't be recorded | window layout, selection, Hierarchy folding, visibility and picking are named | done | SceneEventsTests.TheEditorStateThatIsNeverRecordedIsNamed |
| 34 | Tested with the most common add-ons (#12, #15, PR #86) | The package harness (Packages, below): Terrain, Cinemachine, Animation Rigging, Timeline, ProBuilder, Splines, TextMeshPro, Polybrush, VFX Graph, URP renderer features and HDRP volumes, in a Built-in, a URP and an HDRP project | done | `unity/Tests/Packages` PackageHarnessTests (each package one test), PackageFindingsTests |
| 35 | Edit Mode step by step; Edit Mode steps up to | Unity has no mesh Edit Mode (ProBuilder is row 34) | n/a | - |
| 36 | Record Dyntopo, Record Multires | nothing like them | n/a | - |
| 37 | Vertex Paint, Weight Paint, masks and Face Sets | no mesh painting in Unity (Polybrush is a package, row 34) | n/a | - |
| 38 | Join merges histories; Separate and Mask Extract start one | no mesh join or separate | n/a | - |
| 39 | Grease Pencil, metaballs, lattices, curve and surface points | nothing like them (Splines is row 34) | n/a | - |

## Undo and branches

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 40 | Works alongside Blender's undo | Unity's Undo and Redo move the position and make no step | done | UndoRedoTests.UndoAndRedoMoveTheCursorWithoutSteps, CollapsedGroupIsUndoneAndRedoneWhole, UndoAndRedoAfterADomainReloadMoveTheCursor, UndoWhilePreviewingEndsThePreviewAndMovesTheCursor |
| 41 | Step Back and Step Forward, with their keys | Unity's Undo keys; step buttons in the timeline and the Inspector panel | done | TimelineViewModelTests.StepButtons_MoveOneStepAndStopAtTheEnds |
| 42 | Editing after going back starts a new branch | starts a branch and keeps the old one (better) | done | RestoreTests.EditingAfterGoingBackStartsABranchAndKeepsTheOldOne; UndoRedoTests.AStepAfterUndoStartsABranchAndKeepsTheUndoneOne; HindsightFileTests.BranchesKeepEveryLineThroughTheFileCompactionAndReopening |
| 43 | Ask before dropping (the steps a branch would drop) | nothing is dropped | n/a | - |
| 44 | A step is named after its operation | after its Undo group | done | UndoRedoTests.StepIsNamedAfterItsUndoGroup; SceneHistorySourceTests.Label_NamesTheVerbAndTheObject |
| 45 | Adjust Last Operation (F9) changes the same step | Unity has no such panel | n/a | - |

## Slider and timeline

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 46 | Slider along the viewport, shown once there is history | Scene View overlay and Window > Hindsight > Timeline | done | TimelineViewTests.Shows_TheCounterStepLineFillAndHandle, ElementCount_DoesNotGrowWithTheHistory; TimelineViewModelTests.EmptyHistory_SaysRecordingStartsFromHere |
| 47 | Drag to go back and forth; live jumps throttled | the same; a cancelled drag goes back | done | TimelineViewModelTests.Drag_FollowsThePointerAtOnceAndThrottlesLiveJumps, CancelledDrag_GoesBackToWhereItStarted, PosFromX_RoundsToTheNearestStepAndClamps; TimelineViewTests.Drag_Across10000Steps_StaysSmooth |
| 48 | Step counter (214 / 10,000) | the same | done | TimelineViewModelTests.Counter_UsesThousandsSeparators |
| 49 | Slider settings: colours, size, margin, step counter on or off | colours, Show Timeline and Show Position; the overlay sets the size; no counter switch | partial | #274 |
| 50 | History Menu from the dot by the slider | the History Menu in the Timeline window and Tools > Hindsight, Blender's items in order | done | TimelineViewModelTests.HistoryMenu_HasBlendersItemsInOrder; SceneHistorySourceTests.TheTimelineWindowMenuListsTheBranches |
| 51 | Go to Step (a typed step) | Go to step: a number field that jumps on Enter | done | TimelineViewTests.GoToStep_ShowsANumberFieldThatJumpsOnEnterAndClosesOnEscape |
| 52 | (Blender shows the counter only) | step names under the pointer, the steps around the handle, ruler labels (better) | done | TimelineViewModelTests.HoverText_NamesTheStepUnderThePointer, StepRows_AreTheStepsAroundTheCursorNewestFirst, Ruler_UsesRoundStepsSpacedApart |
| 53 | Slider locked while Movie Mode plays | locked while a time-lapse captures | done | TimelineViewModelTests.Locked_SaysWhyAndIgnoresInput |

## Global and object history

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 54 | Global history: every object's steps on one timeline | the scene's steps, whatever is selected | done | TimelineViewModelTests.GlobalView_ShowsEveryStepWhateverIsSelected; TimelineViewTests.GlobalToggle_SwitchesTheView; SceneHistorySourceTests.Global_ReadsTheScenesStepsAndJumpsMoveThePreview |
| 55 | One timeline for the whole file | one per scene; scenes open together are separate timelines | partial | #179 ("all objects and scenes") |
| 56 | The active object's own history | the steps that name the selected object | done | TimelineViewModelTests.ObjectView_ShowsTheSelectedObjectsHistory; SceneHistorySourceTests.ObjectScope_ListsTheStepsThatNameTheObject |
| 57 | Moving an object's slider changes only that object | the object view restores only that object (or one component) as one step | done | ObjectRestoreTests.TheObjectViewRestoresOnlyThatObjectAndBKeepsItsLaterEdits, AComponentRestoreLeavesTheObjectsOtherComponentsAlone |
| 58 | Every jump lands exactly on the recorded state | the same, rebuilt from checkpoints | done | RestoreTests.JumpRestoresTheSceneExactlyAtEveryStep; CheckpointTests.JumpRebuildsTheRecordedSceneAtEveryStep |
| 59 | Position and history survive saving and reopening | position and branches survive a domain reload, reopening and saving | done | RestoreTests.PositionAndBranchesSurviveADomainReload, PositionAndBranchesSurviveReopeningTheJournal, RestoreSurvivesSavingAndReopeningTheScene |
| 60 | Bring Back a deleted parent or constraint target | a jump makes a deleted object again with its history id | done | RestoreTests.AnObjectARestoreMadeAgainKeepsItsHistoryIdInANewEditorSession |
| 61 | Preserve Modes, Follow object and mode | Unity objects have no modes | n/a | - |
| 62 | Set morph target, Morph History brush | no mesh sculpting; the nearest is restoring one object (#270) | n/a | - |

## Managing history

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 63 | Delete earlier steps | keep the last N steps when clearing | done | JournalTests.ClearingAScenesHistoryKeepsTheLastStepsFromTheirCheckpoint |
| 64 | Clear history for this object or for all | per scene only | partial | #271 |
| 65 | Clear and stop recording; Remove Hindsight Data from This File | Remove Hindsight data: asks first, takes the journal, the `.hindsight` files and the stored asset versions | done | HindsightDataTests.RemoveAsksFirstThenClearsTheRecordedHistory, AlsoDeletesTheScenesHistoryFilesAndTheStoredAssetCopies, DeletesOnlyHindsightsFiles, ThePreferencesPageOffersIt |
| 66 | Steps per object (10,000, up to 100,000) and a memory limit | 10,000 steps per scene by default and a 4,096 MB disk budget; the oldest steps and the asset versions only they used are dropped | done | HistoryLimitsTests.TheCapKeepsTheNewestStepsAndEveryPositionStillRestores, TheLimitsDropOnlyTheAssetVersionsOldStepsAloneUsed |
| 67 | Live memory and step readout | steps, memory and disk by kind against the budget, in the Timeline window and Preferences | done | HistoryLimitsTests.TheReadoutIsTheFilesSizes |

## Movie Mode and time-lapse

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 68 | Create time lapse | Capture Timelapse: MP4 or GIF and a JSON manifest | done | TimelapseCamrigTests.TheWindowsButtonStartsATimeLapse and AnMp4ExportWalksEveryStepIntoACompactVideo (GPU only); TimelapseVideoTests.EveryStepIsAFrameUpToTheFrameLimitThenStepsAreSampledEvenly |
| 69 | Movie Mode plays the history on the Timeline: a keyable step, Frames per step, Steps per frame | export only; nothing plays in the editor and no step can be keyed | partial | #185 ("Movie Mode playback in the editor") |
| 70 | Movie Mode never changes the history; your camera isn't moved | renders in a temporary preview scene; the scene's lighting and Undo stay untouched | done | TimelapseCamrigTests.ExportFramesEveryChangeAndLeavesTheSceneLightingAndUndoUntouched |
| 71 | Hindsight's camera keeps every step in frame | frames each step's changes, eases between shots, widens when they spread (better) | done | TimelapseCamrigTests.FramingCoversEveryChangedObjectAtEveryStep, PathEasesBetweenShotsWithoutJumps, TinyChangesDoNotZoomInAbsurdlyClose |
| 72 | Lights only while the scene has none, taken out after | Hindsight's lights exist only in the render; gone after a failure or a domain reload | done | TimelapseCamrigTests.AFailedExportRemovesItsCameraAndLights, AFailedMp4ExportLeavesNothingBehind, ADomainReloadRemovesALeftOverRig |
| 73 | Use this view; Frame the model | Capture Camera (Scene View) and a centre point; neither is tested | partial | #185 |
| 74 | Every object type renders at its recorded state, proven by rendering | the render tests need a GPU and are Ignored under `-nographics` | partial | #185 |
| 75 | (Blender renders through its own output settings) | H.264 by default (#283 decision 27), H.265 and AV1 as options, two passes to a size budget, near-duplicate frames dropped (better) | done | TimelapseVideoTests.FfmpegGetsH264ByDefaultAndH265AndAV1AsOptions, AFirstPassOverTheBudgetIsEncodedAgainInTwoPassesInsideIt, AShortClipStaysUnderThe720pBudget, NearDuplicateFramesAreDroppedButTheFirstAndLastAreKept, WithoutAWorkingFfmpegTheVideoFallsBackToMediaEncoder |

## Panels and messages

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 76 | Undo History tab in the sidebar | Hindsight Settings window, Inspector panel, Timeline window | done | FirstRunNoticeAndPanelTests.ThePanelShowsTheObjectsPlaceInItsHistory, ThePanelSaysWhyThereIsNoHistory, ThePanelIsOnSceneObjectsOnly |
| 77 | Add-on Preferences | Edit > Preferences > Hindsight | done | PreferencesPageTests.Build_ShowsTheNoticeSectionsAndAFieldPerPreference, Layout_GroupsEveryPreferenceOnce, Provider_IsEditPreferencesHindsight_AndShowsThePage |
| 78 | First-run notice | the same | done | FirstRunNoticeAndPanelTests.TheFirstRunNoticeShowsOnceAndIsRemembered, TheNoticeIsRememberedForTheProjectButIsNotASetting |
| 79 | The engine didn't load: says so with the reason | the same, with Copy diagnostics | done | TimelineViewModelTests.EngineMissing_SaysSoWithTheReasonAndOffersDiagnostics; TimelineViewTests.Messages_ReplaceTheTrackWhenTheEngineIsMissing |
| 80 | Messages when recording is off or the history can't be read | the same, with a Turn on button | done | TimelineViewModelTests.RecordingOff_IsShownWithATurnOnButtonAndTheHistoryStays, ReadFailure_SaysHistoryUnavailable, MissingItems_AreNamed |
| 81 | Help: Copy diagnostics, report a bug | Copy diagnostics and report a bug in the History Menu and Tools > Hindsight | done | HistoryMenuTests.ToolsMenu_CopiesDiagnosticsAtAnyTime; TimelineViewModelTests.Diagnostics_HoldVersionsSettingsAndHistoryButNoPathOrUserName |
| 82 | Run Self-check | Run Self-check names a missing plugin or a damaged checkpoint | done | HistoryMenuTests.SelfCheck_PassesOnAGoodInstall, SelfCheck_NamesTheFaultOnAMissingPlugin, SelfCheck_NamesADamagedCheckpoint |
| 83 | Warnings: linked duplicates share data; risky operations ask first | a shared asset names its other users; a prefab version that would destroy parts of an instance isn't written | done | PrefabHistoryTests.AMaterialSharedByTwoObjectsNamesTheOneOutsideTheWalkedHistory, WalkingAPrefabNeverDestroysPartsOfALiveInstance |
| 84 | Every public text checked against STYLE.md (`tools/check_copy.py`) | `tools/check_copy.py` scans the Unity package's strings; not `unity/README.md` yet | partial | #274 (unity/README.md) |

## Saving and recovery

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 85 | The history is saved with the file | `Level.unity` keeps its history in `Level.hindsight` beside it, format 5 | done | HindsightFileTests.ASavedHistoryReloadsAndWalksFromTheFile |
| 86 | A renamed or moved file: "Undo History Not Found" | the history moves, copies and is deleted with the scene (better) | done | HindsightFileTests.MovingRenamingDuplicatingAndDeletingTheSceneTakeItsHistoryAlong; SceneEventsTests.RenamingASceneInTheProjectIsAStepAndKeepsItsHistory, DeletingASceneInTheProjectRemovesItsHistory |
| 87 | Crash recovery (Interrupted session); a torn record is cut off | the same | done | JournalTests.ATornWriteIsCutOffAndRecordingGoesOn, ACompactionCutShortLeavesTheJournalWhole; SceneCloseTests.QuittingRecordsThePendingEdit |
| 88 | On open: Last saved | a scene closed without saving opens at its saved step, the discarded steps still ahead | done | SceneCloseTests.ReopeningASceneClosedWithoutSavingIsAtTheStepItWasSavedAt, ANewEditorSessionAfterClosingWithoutSavingIsAtTheStepItWasSavedAt |
| 89 | A copy or backup of the file never brings back another's steps | a file holding another scene's id is not that scene's history | done | HindsightFileTests.MovingRenamingDuplicatingAndDeletingTheSceneTakeItsHistoryAlong |
| 90 | A damaged history keeps what can be reached; crafted files are refused | the same, fuzzed | done | HostileInputTests.ADamagedStepPartKeepsTheStepsBeforeIt, CraftedJournalRecordsAreSkippedOrDamagedNeverAnotherError; HindsightFileTests.ADamagedOrCraftedFileOpensWithAnErrorAndNeverCrashes; FuzzTests (8 readers) |
| 91 | A full or failing disk, and a save point that didn't reach the disk, are reported | a write error stops capture and shows in Hindsight Settings; no fault-injection test | partial | #188 ("fault injection") |
| 92 | Format 5: a save writes only new steps; V1 formats are read | format 5 parts; a save packs only the steps after the parts the file holds; a newer file or format is refused and left as it is; old `.hnd` journals move in | done | HindsightFileTests.ASaveAfterNewStepsPacksOnlyThoseSteps, AStepChangedSinceTheLastSaveIsNeverTakenFromTheOldFile, ANewerFileVersionOrFormatIsRefusedByNameAndLeftUntouched, OldHistoriesMoveIntoTheSceneFileOnFirstOpenLosslessly; JournalTests.AnOldJournalMovesIntoTheEngineJournalOnce |
| 93 | Compression and Uncompressed steps preferences | packed without a choice (zlib; zstd in #236) | n/a | HindsightFileTests.TheFileTakesFarLessThanTheJournalPerThousandSteps |

## Engine and speed

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 94 | The Rust engine | the same engine through its C ABI, required | done | EngineBridgeTests.EveryFunctionInTheHeaderIsDeclaredWithItsTypes, StepsWrittenThroughTheBridgeReadBackIdentical, EngineErrorsBecomeExceptionsWithTheEnginesWords |
| 95 | Steps store only what changed; no rescans | checkpoints plus diffs; no whole-scene scan | done | CheckpointTests.CheckpointsAreEveryNStepsAndOnSave, DamagedCheckpointFallsBackToThePreviousOne; ChangeDetectionTests.CostPerChangeOnA5000ObjectSceneIsSmall |
| 96 | Benchmarks with budgets, A/B rounds | `PerfTests` budgets; rounds U001 to U032 in OPTIMISATION_LOG.md | done | PerfTests.BudgetsHold; CheckpointTests.BudgetsOnFiveThousandObjects; RestoreTests.JumpBudgetsOnFiveThousandObjects |
| 97 | Up to 10,000 steps | 10,000 steps on the timeline at once, a drag across them | done | JournalTests.TenThousandStepsAreOnTheTimelineAtOnce; SceneHistorySourceTests.Drag_Across10000RealSteps_RecordsTheCost |

## Install and tests

| # | Blender | Unity | Status | Test or ticket |
| --- | --- | --- | --- | --- |
| 98 | Install from a zip or the extension repository | git URL and `.unitypackage` | partial | #202, PR #235 (on this branch unity/README.md still says the git URL can't work) |
| 99 | Tested on Blender 4.2 to 5.3 | Unity 6000.0.56f1 only; 2022 LTS and later 6000.x untested | partial | #188 |
| 100 | Windows, macOS and Linux | four plugins built and their import settings checked; tests run on Windows only | partial | NativePluginTests.EachEditorPlatformImportsItsOwnPlugin, EachPluginExportsExactlyTheHeadersFunctions; #201, #188 |
| 101 | Headless suites | EditMode in batchmode | done | the baseline run above |
| 102 | Tests in a real window (`tests_ui` rounds and scenarios) | view-model and panel tests; nothing drives a real Editor window | missing | #186 ("UI tests") |
| 103 | Random histories, an equivalence corpus, fault injection | random histories and fuzzing; no corpus replay, no fault injection | partial | CheckpointTests.JumpRebuildsTheRecordedSceneAtEveryStep; FuzzTests; #188 |

## Unity only

Play Mode changes are not recorded and leave the history alone (PlayModeTests.WithTheSceneReloaded, WithoutTheSceneReloaded). Asset versions are stored once by content hash and walk back with their GUIDs (AssetHistoryTests). The `.hindsight` file shows its scene, size, steps and newest steps in the Project (HindsightFileImporter).

## Packages (#187)

The package harness (`Tests/Packages`, run in copies of `.TestProject`, `.TestProjectURP` and `.TestProjectHDRP` outside `unity/`) records each package's common edits one step each, walks them back and forward, and saves and reopens. What it found in Hindsight is fixed, each with a test that needs no package (`PackageFindingsTests`): a jump now walks the asset versions its steps recorded (Terrain, Timeline), a list element added to an object not yet read keeps its values (Animation Rigging's `RigLayer.m_Active`), and a jump that removes a component no longer rewrites the other components whole from the record (Cinemachine's `m_StreamingVersion`, which the camera sets itself without Undo), and a jump restores the asset versions before it writes the scene, so a reference to a sub-asset that a step in between added resolves (Timeline's binding of a new track, after reopening), and a jump back writes the values the steps it walks back over found, as the preview and Unity's Undo do, where the state it goes to lacks them or differs (Splines, below).

The cases: Terrain (sculpt, pixel error, a layer), Cinemachine (lens, target, follow offset, priority, a composer, disabling), Animation Rigging (a rig layer, a two-bone IK, weights), Timeline (a track, its binding, a clip, wrap mode), ProBuilder (move, extrude, colour and delete faces), Splines (move and add a knot, auto-smooth, close, a second spline), TextMeshPro (text, size, alignment, rect), Polybrush (start an edit, sculpt, paint vertex colours), VFX Graph (seed, initial event, a property binder and a position binder bound to a target; URP and HDRP), URP renderer features (add a Render Objects feature, its event and layers, turn it off; the camera's post-processing, anti-aliasing and shadows) and HDRP volumes (a bloom override on a profile, its intensity, the volume's weight and priority; the camera's background and anti-aliasing). Results on PR #278 and #187.

Splines (found walking back over "Auto-smooth tangents"): Splines fills a spline's tangent modes (`m_MetaData`) itself the first time it measures the spline (`Spline.EnsureMetaDataValid`, from `GetLength`), without Undo and without marking anything changed, when a spline was made from knots alone. No step records that, so Hindsight's state before the auto-smooth step had the new knot's mode only, while the step's own record has all four modes, 4 before and 0 after (traced with a step writer that logs each step: "Add: size[3->4] data[3].Mode[->4]", "Smooth: data[0..3].Mode[4->0]"). The jump wrote the state, so three knots kept auto-smooth; it now writes what the steps walked back over found (`EngineStepWriter.ValuesWalkedBack`; `PackageFindingsTests.WalkingBackOverAnEditWritesWhatItFoundThoughAPackageSetItWithoutUndo` shows it with a list filled without Undo).

Closing and opening a scene at its newest step are steps of its own (#183); the harness checks that the steps after its last edit are scene steps that change nothing.

Whose job (#283, decision 38; provisional, the recommended option, as no box was ticked by the deadline): what a package updates by itself is the package's. The harness leaves out four such states, each named with its reason where it is left out (`Driven`, `StaleAfterUndo`): the Unity camera that Cinemachine's brain moves, ProBuilder's and Polybrush's drawn meshes, and Splines' cached length. The details are below. If the other box is ticked, Hindsight must refresh them and these exclusions go.

What the packages do themselves:

- ProBuilder, Splines and Polybrush keep state derived from their serialized data (the drawn mesh; a spline's cached length; Polybrush's drawn mesh) and refresh it only from editor callbacks for the selection, an open inspector or the package's own window (ProBuilder's `UndoUtility`, Splines' `SplineContainerEditor`, the Polybrush window's `UndoRedoPerformed` for the objects it is editing). A jump that writes an unselected one leaves that state stale, as Unity's own Undo of an unselected one does. Their harness cases (`StaleAfterUndo`) check that state after the setup, each edit and reopening, not after a jump; with the check after a jump too, Polybrush fails "walking back to step 2: the drawn mesh is not Polybrush's vertices".
- Splines also fills what it builds lazily (the tangent modes, above) whenever it measures a spline, so the harness takes every snapshot after the case's check, as it takes the setup's and each edit's.
- Polybrush's `PolybrushMesh` and VFX Graph's binders are internal to their packages: their cases call them by reflection, as the packages' brushes and Add Binder menu do.
- Cinemachine's brain moves the Unity camera (its Transform and Camera) on every editor update from the live Cinemachine camera, without Undo and without marking it changed, so Hindsight cannot see those writes and records none. A jump restores the Cinemachine cameras and the brain moves the Unity camera on its next update; a jump past the step that disabled the last live camera leaves the Unity camera where the brain last put it. The harness case leaves the brain's camera out of its comparison (`Driven`).
- VFX Graph 17.0.4 logs "VisualEffectGraphResource without graph" while it first imports its own templates (`Editor/Templates`), and URP 17.0.4 logs "Cannot load ... AutodeskInteractive.shadergraph" during its first import: in a new (or moved) Library the first test of the run fails on those errors. Open the project once (`-batchmode -quit`) before the first test run; the next runs are clean.
- VFX Graph compiles a graph's compute shaders (sub-assets the `.vfx` import makes) in memory when it reimports the graph after sanitising it, and a reloaded graph has them uncompiled until it next runs; whether they were compiled before a reopen depends on how the package imported. They are Unity's GPU code, not anything a user or Hindsight writes, so the harness's snapshot leaves compute shader sub-assets out. With them in, the VFX Graph case failed "reopened differs" on #278's own head as on the merge.
- A Library folder that is a junction (or link) to another drive leaves the packages' scripts unbound (`MonoScript.GetClass()` is null): components are saved with scene-local scripts and are missing after reopening. So does a test project run in place: its Library sits inside the package folder, and Unity imports the packages' scripts with no class (empty `m_ClassName`), while they still compile. Run each project from a copy outside `unity/` (unity/README.md, Package harness); the harness's first check stops the run when the scripts are unbound. Keep each test project's Library a real folder.
- TextMeshPro needs a graphics device (run without `-nographics`) and its Essential Resources.
