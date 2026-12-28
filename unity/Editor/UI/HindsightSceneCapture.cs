using System;
using System.Collections.Generic;
using System.Linq;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using Hindsight.Data;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEditor.SceneTemplate;
using UnityEngine;
using UnityEngine.SceneManagement;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor
{
    /// <summary>Records each user operation in Edit Mode as one step holding only what changed (#177).
    /// Unity's own reports say what changed (Undo.postprocessModifications, ObjectChangeEvents, Undo and Redo,
    /// and a root count check for objects added or removed without Undo); only those objects are read again
    /// and compared with their last recorded values, never the whole scene. A step is committed when the next
    /// operation starts (a new Undo group) or once its changes have settled.</summary>
    [InitializeOnLoad]
    public static class HindsightSceneCapture
    {
        /// <summary>Blender's data recorder settle time (datarec.SETTLE). A slow drag stretches it to 1.5 times
        /// the gap between its last two updates when they come less than 1.5 s apart (datarec, D147).</summary>
        public const double SettleSeconds = 0.3;
        private const double ContinueSeconds = 1.5;
        private const int SelectionWarmLimit = 32;
        /// <summary>How often the dirty check looks at the watched objects for changes made without Undo.</summary>
        private const double PollSeconds = 0.25;
        private const int RecentLimit = 32;
        // shortcut: a step holds at most this many values of deleted objects, so a huge delete still fits the journal's
        // 4 MiB payload; objects past it keep their state only. Upgrade when a step can span records (#198).
        private const int StepValueBudget = 8192;
        private static int valuesLeft;
        /// <summary>Scenes whose step left out created values (over the budget): they get a fresh checkpoint (#196).</summary>
        private static readonly HashSet<string> resync = new HashSet<string>(StringComparer.Ordinal);
        /// <summary>Scene -> its objects with a change no step holds (#858): nothing is written for it, and the scene's next step names them and gets a checkpoint of the scene as it is then.</summary>
        internal static readonly Dictionary<string, HashSet<string>> refused = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
        internal static void Refuse(string sceneId, IEnumerable<string> ids)
        {
            if (!refused.TryGetValue(sceneId, out HashSet<string> all)) refused[sceneId] = all = new HashSet<string>(StringComparer.Ordinal);
            all.UnionWith(ids);
            if (all.Count == 0) refused.Remove(sceneId);
        }
        /// <summary>The object ID of a scene's lighting and render settings in a step.</summary>
        public const string SceneSettingsId = "scene-settings";
        /// <summary>The names of the one step a scene gets when capture adopts it and it differs from the recorded state at
        /// its position (#269): changed while Record was off, or outside Hindsight (a git pull, another tool, a session
        /// without Hindsight). The Blender add-on's labels.</summary>
        public const string ChangesWhileOff = "Changes While Off", ChangesOutside = "Changes Outside Hindsight";

        // The last recorded state.
        private static readonly Dictionary<string, ObjectSnapshot> knownObjects = new Dictionary<string, ObjectSnapshot>(StringComparer.Ordinal);
        private static readonly Dictionary<SessionId, string> knownSceneIds = new Dictionary<SessionId, string>();
        private static readonly Dictionary<SessionId, int> knownRootCounts = new Dictionary<SessionId, int>();
        private static readonly Dictionary<SessionId, string> objectIds = new Dictionary<SessionId, string>();
        private static readonly Dictionary<SessionId, EphemeralIdentity> ephemeralIdentities = new Dictionary<SessionId, EphemeralIdentity>();
        // Last recorded values per object or component instance, read when first needed (see Values).
        private static readonly Dictionary<SessionId, Dictionary<string, string>> lastValues = new Dictionary<SessionId, Dictionary<string, string>>();
        private static readonly Dictionary<string, string[]> assetDependencyCache = new Dictionary<string, string[]>(StringComparer.Ordinal);

        // The operation being gathered.
        private static readonly HashSet<SessionId> dirtyObjects = new HashSet<SessionId>();
        private static readonly HashSet<SessionId> dirtyTargets = new HashSet<SessionId>();
        private static readonly HashSet<SessionId> deepObjects = new HashSet<SessionId>();
        private static readonly HashSet<SessionId> createdRoots = new HashSet<SessionId>();
        // Values at the end of the previous operation for targets the next one had already changed when it began.
        private static readonly Dictionary<SessionId, Dictionary<string, string>> overrides = new Dictionary<SessionId, Dictionary<string, string>>();
        // Objects whose known subtree may hold destroyed objects.
        private static readonly HashSet<SessionId> destroyedRoots = new HashSet<SessionId>();
        private static readonly HashSet<SessionId> restructuredRoots = new HashSet<SessionId>();
        // Known objects by parent ("root:<scene handle>" for roots), so a delete looks at its subtree only.
        private static readonly Dictionary<string, HashSet<string>> childrenOf = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
        // Changes made without Undo (#194): Unity reports none, but counts each object's changes (its dirty count).
        // The selected and recently changed objects and the scene settings are watched; a root whose transform count
        // moved is walked for objects added, removed or moved below it.
        private static readonly Dictionary<SessionId, int> dirtyCounts = new Dictionary<SessionId, int>();
        // Objects a jump wrote, with their dirty counts then: Unity reports those writes next update (#179).
        private static readonly Dictionary<SessionId, int> adoptedCounts = new Dictionary<SessionId, int>();
        private static readonly Dictionary<SessionId, int> hierarchyCounts = new Dictionary<SessionId, int>();
        private static readonly List<SessionId> recent = new List<SessionId>();
        private static readonly List<GameObject> rootBuffer = new List<GameObject>();
        // Objects whose changes a filter left out of a step (#271): their known state stays the last recorded one.
        private static readonly HashSet<SessionId> leftOut = new HashSet<SessionId>();
        private static bool settingsDirty;
        private static double nextPollAt;
        // The active scene's RenderSettings and LightmapSettings objects; Unity has no public getter for either.
        private static readonly Func<UnityEngine.Object> renderSettings = SettingsGetter(typeof(RenderSettings), "GetRenderSettings");
        private static readonly Func<UnityEngine.Object> lightmapSettings = SettingsGetter(typeof(Lightmapping).Assembly.GetType("UnityEditor.LightmapEditorSettings"), "GetLightmapSettings");
        private static bool pending;
        private static int pendingGroup;
        private static int pendingSerial;
        private static string pendingName;
        // The operation that is Unity's last undo or redo, its name, and whether it moved the position (#178).
        private static int undoSerial = -1;
        private static bool undoOpen;
        private static string undoName;
        private static bool undoMatched;
        private static bool undoMixed;   // the scene also holds what no step has yet: compared with the recorded state (#522)
        private static bool undoOther;   // one of this update's undos had no step: what the report shows is its
        private static bool undoTaken;   // taken in at the event: what the report still shows is a change made since
        private static int redoneRest = -1; // the redone group, when a part of it had no step yet
        private static int undoGroup;       // Unity's group when it told of the undo: a later one is a change made since
        private static HashSet<string> undoTouched; // what the undo's steps name, while it is taken in
        private static int operationSerial;
        private static double lastEventAt;
        private static double eventGap;
        private static bool updateSubscribed;

        /// <summary>Compaction waits for this long without a change (#180).</summary>
        public const double CompactIdleSeconds = 5;
        private static EngineStepWriter defaultWriter;
        private static EngineStepWriter snapshot;   // the journal as read while not recording
        private static bool initialized;
        private static Exception captureError;
        private static readonly Stopwatch recorderClock = new Stopwatch();

        public static bool IsRecording => defaultWriter != null && LastError == null;
        public static long RecordCount => defaultWriter != null ? defaultWriter.TotalSteps : 0;
        public static Exception LastError => captureError;
        /// <summary>Total time spent in the recorder's editor callbacks, for budgets and benchmarks.</summary>
        public static TimeSpan RecorderTime => recorderClock.Elapsed;
        /// <summary>Where steps go instead of <see cref="DefaultWriter"/> when set.</summary>
        public static ISceneStepWriter StepWriter { get; set; }
        /// <summary>The engine writer (#189): the one source of history the timeline reads (#180).</summary>
        public static ISceneStepWriter DefaultWriter => defaultWriter;
        public static string EngineJournalPath => Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight", "engine.journal");
        /// <summary>The baseline journal, moved into the engine journal when capture or the timeline opens it.</summary>
        public static string OldJournalPath => Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight", "history.hnd");
        public static event Action StatusChanged;
        public static event Action HistoryChanged;
        public static event Action CaptureSessionChanged;
        public static event Action<HistoryRecord> RecordCaptured;

        public static string GetSceneIdForHistory(Scene scene) => GetSceneId(scene);
        /// <summary>The name of the step that records what changed on an object while it was left out (#271).</summary>
        public const string ChangesWhileExcluded = "Changes While Excluded";

        /// <summary>An asset changed (#195): it joins the current operation's step. False when nothing is being recorded.</summary>
        internal static bool AssetChanged()
        {
            if (!Active) return false;
            Timed(Touch);
            return true;
        }
        public static string GetObjectIdForHistory(GameObject gameObject)
            => GetObjectId(gameObject, GetSceneId(gameObject.scene));

        public static HindsightSceneHistory GetSceneHistory(string sceneId)
        {
            if (defaultWriter != null) return new HindsightSceneHistory(defaultWriter, sceneId);
            if (snapshot == null && (File.Exists(EngineJournalPath) || File.Exists(OldJournalPath) || File.Exists(HindsightFile.PathOfScene(sceneId) ?? string.Empty)))
                using (snapshot = new EngineStepWriter(EngineJournalPath, null, OldJournalPath)) { } // read, then let the file go
            return new HindsightSceneHistory(snapshot, sceneId);
        }

        /// <summary>Deleted assets (#198): the engine journal's and every .hindsight file's steps that hold them keep
        /// only their identity, and a deleted scene's history goes.</summary>
        public static void PurgeAssets(IEnumerable<string> assetGuids)
        {
            string[] files = Directory.GetFiles(Application.dataPath, "*." + HindsightFile.Extension, SearchOption.AllDirectories);
            if (defaultWriter == null && files.Length == 0 && !File.Exists(EngineJournalPath)) return; // no history: nothing to open or create
            EngineStepWriter temporary = null;
            try
            {
                EngineStepWriter writer = defaultWriter ?? (temporary = new EngineStepWriter(EngineJournalPath));
                // shortcut: reads every scene's file on each deletion; an asset list in the index part would skip most.
                foreach (string file in files)
                {
                    string scene = "Assets" + Path.ChangeExtension(file, ".unity").Substring(Application.dataPath.Length).Replace('\\', '/');
                    string id = AssetDatabase.AssetPathToGUID(scene, AssetPathToGUIDOptions.OnlyExistingAssets);
                    if (!string.IsNullOrEmpty(id)) writer.StepCount(id); // reads the scene's file
                }
                writer.PurgeAssets(assetGuids);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException || e is InvalidDataException)
            {
                Debug.LogError("Hindsight could not remove deleted assets from the history (" + e.Message + "). It is removed the next time an asset is deleted.");
            }
            finally
            {
                temporary?.Dispose();
                snapshot = null;
                HistoryChanged?.Invoke();
            }
        }

        public static int ClearSceneHistory(string sceneId, int keepLastSteps = -1)
        {
            if (string.IsNullOrWhiteSpace(sceneId)) throw new ArgumentException("Scene ID is required.", nameof(sceneId));
            if (keepLastSteps < -1) throw new ArgumentOutOfRangeException(nameof(keepLastSteps));
            if (defaultWriter != null && LastError != null)
                throw new InvalidOperationException("Resolve the capture error before clearing history so pending changes in other Scenes are not discarded.", LastError);

            return WhileStopped(() =>
            {
                snapshot = null;
                HindsightUndoSteps.instance.Forget(sceneId);
                if (!File.Exists(EngineJournalPath) && !File.Exists(OldJournalPath)) return 0;
                using (var writer = new EngineStepWriter(EngineJournalPath, null, OldJournalPath))
                    return writer.ClearScene(sceneId, keepLastSteps);
            });
        }

        /// <summary>Runs <paramref name="action"/> with the preview ended, capture stopped (what was pending written
        /// first) and no journal open, then records again when Record Everything is on.</summary>
        internal static T WhileStopped<T>(Func<T> action)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            bool resumeRecording = prefs != null && prefs.recordingEnabled;
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            StopCapture();
            HindsightTimelineReplay.ClearHistoryCache();   // the timeline reopened them when told the capture stopped

            try { return action(); }
            finally
            {
                // The timeline's histories may have read the journal while capture stopped: drop them.
                snapshot = null;
                CaptureSessionChanged?.Invoke();
                HistoryChanged?.Invoke();
                if (resumeRecording && prefs != null && prefs.recordingEnabled) Configure();
            }
        }

        static HindsightSceneCapture()
        {
            // Unity's own scene loads going into and out of Play Mode are no scene steps (#183). Kept in SessionState and
            // watched from here, as a domain reload can come in between and Configure runs only after it.
            EditorApplication.playModeStateChanged += change =>
            {
                SessionState.SetBool(PlayModeChangeKey, change != PlayModeStateChange.EnteredEditMode);
                // A script can cancel Play in this very event; Unity then never says EnteredEditMode (#370).
                if (change == PlayModeStateChange.ExitingEditMode)
                    EditorApplication.delayCall += () =>
                    {
                        if (!EditorApplication.isPlayingOrWillChangePlaymode && !EditorApplication.isPlaying) SessionState.EraseBool(PlayModeChangeKey);
                    };
                // Without a domain reload (the default from Unity 6000.7) nothing else closes a preview before Play Mode.
                if (change == PlayModeStateChange.ExitingEditMode && HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            };
            HindsightSettings.Changed += Configure;
            EditorApplication.delayCall += Configure;
            AssemblyReloadEvents.beforeAssemblyReload += Shutdown;
            EditorApplication.quitting += Shutdown;
            // Hooked with Record off too: a first save or Save As then keeps the steps from before as well (#522).
            EditorSceneManager.sceneSaving += (scene, path) => idsBeforeSave[SessionId.Of(scene)] = GetSceneId(scene);
            // Before Unity's own hook, which opens a scene made from a template again under its new ID.
            EditorSceneManager.sceneSaved += scene => { if (initialized) OnSceneSaved(scene); else OnSavedWhileOff(scene); };
        }

        private static readonly Dictionary<SessionId, string> idsBeforeSave = new Dictionary<SessionId, string>();

        private static void OnSavedWhileOff(Scene scene)
        {
            if (defaultWriter != null || !idsBeforeSave.TryGetValue(SessionId.Of(scene), out string from)) return;
            string to = GetSceneId(scene);
            if (string.Equals(from, to, StringComparison.Ordinal) || !IsCaptureScene(scene) || !File.Exists(EngineJournalPath)) return;
            WhileStopped(() =>
            {
                using (var writer = new EngineStepWriter(EngineJournalPath, null, OldJournalPath))
                    if (writer.HasSteps(from)) ContinueHistory(scene, from, to, writer);
                return 0;
            });
        }

        private static bool configuring, configureAgain;

        // Opening the journal can move steps into a scene's .hindsight file, whose import raises projectChanged and so the
        // settings' Changed: run inside this one, that started capture twice and hooked every event twice (#199).
        private static void Configure()
        {
            if (configuring) { configureAgain = true; return; }
            configuring = true;
            try
            {
                do { configureAgain = false; ConfigureOnce(); } while (configureAgain);
            }
            finally { configuring = false; }
        }

        private static void ConfigureOnce()
        {
            bool shouldRecord = HindsightSettings.Preferences != null && HindsightSettings.Preferences.recordingEnabled;
            // Kept through a domain reload: what changes until Record is on again is "Changes While Off" (#269).
            if (!shouldRecord) SessionState.SetBool(RecordOffKey, true);
            if (shouldRecord == (defaultWriter != null)) return;
            if (!shouldRecord) { StopCapture(); return; }
            // The deletion check below can't run now. A compile that fails ends without a domain reload, so nothing else would start capture then.
            if (EditorApplication.isCompiling || EditorApplication.isUpdating)
            {
                EditorApplication.delayCall -= Configure;
                EditorApplication.delayCall += Configure;
                return;
            }

            try
            {
                // Run the persisted deletion policy before taking a fresh baseline. Otherwise
                // objects that already reference a deleted asset could be recorded as clean.
                AssetHistoryCleanup.ValidatePendingDeletions();
                snapshot = null;
                defaultWriter = new EngineStepWriter(EngineJournalPath, OnStepWritten, OldJournalPath);

                AdoptLoadedScenes();
                initialized = true;
                ObjectChangeEvents.changesPublished += OnChangesPublished;
                Undo.postprocessModifications += OnPostprocessModifications;
                Undo.undoRedoEvent += OnUndoRedo;
                EditorApplication.hierarchyChanged += OnHierarchyChanged;
                Selection.selectionChanged += OnSelectionChanged;
                EditorApplication.update += PollDirty;
                EditorSceneManager.newSceneCreated += OnNewScene;
                SceneTemplateService.newSceneTemplateInstantiated += OnNewFromTemplate;
                EditorSceneManager.sceneOpened += OnSceneOpened;
                EditorSceneManager.sceneClosing += OnSceneClosing;
                EditorSceneManager.sceneClosed += OnSceneClosed;
                EditorApplication.update += CompactWhenIdle;
                EditorApplication.playModeStateChanged += OnPlayModeStateChanged;
                captureError = null;
                NotifyStatusChanged();
                CaptureSessionChanged?.Invoke();
                HistoryChanged?.Invoke();
            }
            catch (Exception exception)
            {
                StopCapture();
                captureError = exception;
                Debug.LogError("Hindsight could not start scene capture: " + exception.Message);
                NotifyStatusChanged();
            }
        }

        private static bool Active => initialized && LastError == null && !HindsightTimelineReplay.IsPreviewing
            // From Stop until the scene is back only isPlaying is still true: Play Mode's values are no step (#553).
            && !Suspended && !EditorApplication.isPlayingOrWillChangePlaymode && !EditorApplication.isPlaying;

        // ---- Jumps (#179): a restore writes the past into the scene; that is not a user step.

        /// <summary>True while a jump writes into the scene: what Unity reports then is not recorded.</summary>
        public static bool Suspended;
        private const string RestoredKey = "Hindsight.ObjectRestored.";
        // Per scene ID, the instances deleted from it (comma-separated): undo or redo can bring each back, also after a Save As (#522).
        private const string GoneKey = "Hindsight.ObjectsGone.";
        // Objects a jump made, by instance: saving turns their own IDs into aliases of the recorded ones.
        private static readonly Dictionary<SessionId, string> restoredObjects = new Dictionary<SessionId, string>();

        /// <summary>The loaded object of this scene with this history ID, or null: a jump touches no other scene's.</summary>
        internal static GameObject FindLive(string objectId, Scene scene)
            => objectId != null && knownObjects.TryGetValue(objectId, out ObjectSnapshot known) && known.Target != null && known.Target.scene == scene ? known.Target : null;

        /// <summary>The parent of a recorded object, when it isn't recorded itself (#928).</summary>
        internal static GameObject FindUnrecorded(string objectId, Scene scene)
            => string.IsNullOrEmpty(objectId) ? null : objectIds.Where(p => p.Value == objectId).Select(p => SessionId.Find(p.Key)).OfType<GameObject>().FirstOrDefault(g => g != null && g.scene == scene);

        /// <summary>Commits the operation being gathered now, so a jump never takes it in.</summary>
        internal static void CommitNow()
        {
            if (Active) Timed(CommitPending);
        }

        /// <summary>The filter changed (#271): what changed on each left-out object that is recorded again now becomes
        /// one step. shortcut: the left-out objects are kept in memory, so after a domain reload such changes are taken
        /// in without a step; keep them in SessionState if that matters.</summary>
        internal static void IncludeAgain()
        {
            if (!Active || leftOut.Count == 0) return;
            Timed(() =>
            {
                var included = new List<SessionId>();
                foreach (SessionId id in new List<SessionId>(leftOut))
                {
                    var gameObject = SessionId.Find(id) as GameObject;
                    bool live = gameObject != null && IsCaptureScene(gameObject.scene);
                    if (live && (HindsightRecordFilter.Excludes(gameObject) || PassedBy(gameObject))) continue;
                    leftOut.Remove(id);
                    if (live) included.Add(id);
                }
                if (included.Count == 0) return;
                CommitPending(); // the operation being gathered is a step of its own
                // A created root's walk compares a known object in full and creates the others, parents first.
                createdRoots.UnionWith(included);
                pending = true;
                pendingGroup = -1;
                pendingSerial = ++operationSerial;
                pendingName = ChangesWhileExcluded;
                CommitPending();
                operationSerial++;
            });
        }

        /// <summary>The history ID of a loaded object, through the recorder's caches (the filter's per-change check).</summary>
        internal static string IdOf(GameObject gameObject) => GetObjectId(gameObject, SceneIdOf(gameObject.scene));

        /// <summary>A jump made this object for a recorded one: it keeps that history ID (through domain reloads too).</summary>
        internal static void Bind(GameObject gameObject, string objectId)
        {
            SessionId instanceId = SessionId.Of(gameObject);
            objectIds[instanceId] = objectId;
            restoredObjects[instanceId] = objectId;
            SessionState.SetString(RestoredKey + instanceId, objectId);
        }

        /// <summary>Reads these objects' values now where they were not read yet, so what a restore writes to them is
        /// compared with what they held (#270).</summary>
        internal static void ReadValues(IEnumerable<string> ids, Func<string, GameObject> find)
        {
            if (!Active) return;
            Timed(() =>
            {
                foreach (string id in ids)
                {
                    GameObject gameObject = find(id);
                    if (gameObject == null) continue;
                    Values(gameObject);
                    foreach (Component component in gameObject.GetComponents<Component>())
                        if (component != null) Values(component);
                }
            });
        }

        /// <summary>A restore of some objects (#270) wrote them: what it made, changed or removed is one step now, of Undo
        /// group <paramref name="group"/> (so Undo of the group moves the position back over it), and Unity's later reports
        /// of those writes are dropped.</summary>
        internal static void RecordRestore(Scene scene, ICollection<string> ids, Func<string, GameObject> find, int group, string name)
        {
            if (!Active) return;
            Timed(() =>
            {
                CommitPending();
                foreach (string id in ids)
                {
                    GameObject gameObject = find(id);
                    if (gameObject == null)
                    {
                        if (knownObjects.TryGetValue(id, out ObjectSnapshot gone)) destroyedRoots.Add(gone.InstanceId);
                    }
                    else if (!knownObjects.ContainsKey(id)) createdRoots.Add(SessionId.Of(gameObject));
                    else
                    {
                        dirtyObjects.Add(SessionId.Of(gameObject));
                        deepObjects.Add(SessionId.Of(gameObject));
                    }
                }
                pending = true;
                pendingGroup = group;
                pendingName = name;
                pendingSerial = operationSerial;
                CommitPending();
            });
            Adopt(scene, ids, find);
        }

        internal const string ChangedOutside = "Changed Outside This Scene";

        /// <summary>A step of these assets alone, at the position now, written at once (#423). False: it could not be written.</summary>
        internal static bool RecordAssets(string sceneId, List<AssetChange> assets, string name = ChangedOutside)
        {
            ISceneStepWriter writer = StepWriter ?? defaultWriter;
            if (writer == null || LastError != null) return false;
            var step = new SceneStep { SceneId = sceneId, UtcTicks = DateTime.UtcNow.Ticks, Name = name };
            step.Assets.AddRange(assets);
            try { writer.Write(step); }
            catch (Exception exception) { ReportCaptureError(exception, HindsightAssetHistory.Names(assets.ConvertAll(asset => asset.path)), step.Written, false); return step.Written; }
            return true;
        }

        /// <summary>A jump or its Undo made these objects of <paramref name="scene"/> the recorded state: they become the
        /// known state without a step, and their values are read again when next needed.</summary>
        internal static void Adopt(Scene scene, ICollection<string> ids, Func<string, GameObject> find)
        {
            if (!initialized) return;
            Timed(() =>
            {
                string sceneId = SceneIdOf(scene);
                var left = new HashSet<string>(StringComparer.Ordinal); // parents that lost a child: the siblings there moved up
                var live = new Dictionary<string, GameObject>(StringComparer.Ordinal);
                foreach (string id in ids)
                {
                    if (id == SceneSettingsId) continue;
                    GameObject gameObject = find(id);
                    if (gameObject != null) { Bind(gameObject, id); live[id] = gameObject; }
                    else if (knownObjects.TryGetValue(id, out ObjectSnapshot old))
                    {
                        left.Add(ParentKey(old));
                        ForgetValues(old);
                        RemoveKnown(old);
                        objectIds.Remove(old.InstanceId);
                    }
                }
                var parents = new HashSet<Transform>();
                bool roots = false;
                foreach (KeyValuePair<string, GameObject> pair in live)
                {
                    knownObjects.TryGetValue(pair.Key, out ObjectSnapshot old);
                    if (old != null) ForgetValues(old);
                    ObjectSnapshot snapshot = CaptureSnapshot(pair.Value, sceneId, old, old == null);
                    if (old != null && ParentKey(old) != ParentKey(snapshot)) left.Add(ParentKey(old));
                    SetKnown(snapshot);
                    ForgetValues(snapshot);
                    adoptedCounts[SessionId.Of(pair.Value)] = EditorUtility.GetDirtyCount(pair.Value);
                    Transform root = pair.Value.transform.root;
                    hierarchyCounts[SessionId.Of(root.gameObject)] = root.hierarchyCount;
                    foreach (SessionId component in snapshot.ComponentIds)
                        if (!component.IsNone) adoptedCounts[component] = SessionId.DirtyCount(component);
                    if (pair.Value.transform.parent != null) parents.Add(pair.Value.transform.parent);
                    else roots = true;
                }
                // Their siblings moved up or down with them: their known indices follow, or they would be a step.
                var siblings = new List<GameObject>();
                foreach (Transform parent in parents) foreach (Transform child in parent) siblings.Add(child.gameObject);
                if (roots || parents.Count < live.Count) siblings.AddRange(scene.GetRootGameObjects());
                foreach (GameObject sibling in siblings)
                {
                    if (!objectIds.TryGetValue(SessionId.Of(sibling), out string siblingId) || live.ContainsKey(siblingId)
                        || !knownObjects.TryGetValue(siblingId, out ObjectSnapshot known) || known.Target != sibling) continue;
                    known.SiblingIndex = sibling.transform.GetSiblingIndex();
                }
                TakeInOrder(left);
                knownRootCounts[SessionId.Of(scene)] = scene.rootCount;
            });
        }

        private static bool IsCaptureScene(Scene scene)
            => scene.IsValid() && scene.isLoaded && !EditorSceneManager.IsPreviewScene(scene);

        // ---- Baselines: a scene is adopted, without steps, when it is created, opened or saved under a new ID.

        /// <summary>Not while it plays: Play Mode's values are no edits, so the scenes are adopted after Stop (#553).</summary>
        private static void AdoptLoadedScenes()
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isPlaying) return;
            catchUpName = SessionState.GetBool(RecordOffKey, false) ? ChangesWhileOff : ChangesOutside;
            try { SeedLoadedScenes(); }
            finally { catchUpName = ChangesOutside; }
            SessionState.EraseBool(RecordOffKey);
        }

        private static void SeedLoadedScenes()
        {
            knownObjects.Clear();
            childrenOf.Clear();
            knownSceneIds.Clear();
            knownRootCounts.Clear();
            lastValues.Clear();
            dirtyCounts.Clear();
            hierarchyCounts.Clear();
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (IsCaptureScene(scene)) SeedScene(scene);
            }
        }

        private static void SeedScene(Scene scene, bool savedAs = false)
        {
            string sceneId = GetSceneId(scene);
            // Saved for the first time while an error had stopped the capture: the steps are still under the untitled scene's ID.
            string untitled = string.IsNullOrEmpty(scene.path) ? string.Empty
                : SessionState.GetString("Hindsight.SceneSession.handle:" + SessionId.Of(scene), string.Empty);
            if (untitled.Length > 0 && ((StepWriter ?? defaultWriter) as EngineStepWriter)?.HasSteps("session:" + untitled) == true)
                ContinueHistory(scene, "session:" + untitled, sceneId, (StepWriter ?? defaultWriter) as EngineStepWriter);
            knownSceneIds[SessionId.Of(scene)] = sceneId;
            knownRootCounts[SessionId.Of(scene)] = scene.rootCount;
            // The one whole-scene read: the first checkpoint (#196); later ones come from the steps, not the scene. A scene
            // opened as its file was when last saved or opened is the state kept there, so it isn't read (#199, U032).
            SceneState state = null;
            if ((StepWriter ?? defaultWriter) is ISceneCheckpointWriter checkpoints)
            {
                // The fingerprint sits in front of #269's compare, but only describes a scene as loaded: edits made while
                // Record was off without Undo leave it clean, so then it is read and compared.
                string file = catchUpName != ChangesWhileOff && !readClean && !scene.isDirty && !string.IsNullOrEmpty(scene.path) ? SceneFileFingerprint(scene.path) : null;
                state = checkpoints.Reopened(sceneId, file);
                if (state == null)
                {
                    sceneReads.TryGetValue(sceneId, out int reads);
                    sceneReads[sceneId] = reads + 1;
                    state = SceneState.Read(scene, GetObjectIdForHistory);
                    // A copy of a scene with a change that was too big: that was said, and the next step holds it (#858).
                    if (!savedAs || !refused.ContainsKey(sceneId)) checkpoints.Baseline(sceneId, state, catchUpName, catchUpName != null ? LeftOutIds(scene) : null);
                    // As its file holds it (opened, or saved under a new ID): opened again after closing without saving, it is here.
                    if (!scene.isDirty && !string.IsNullOrEmpty(scene.path)) checkpoints.Saved(sceneId, opened: true, file: file);
                }
            }
            // Each object's asset manifest comes from that state's values, not from a second pass over the scene (#199, U033).
            foreach (GameObject root in scene.GetRootGameObjects())
            {
                hierarchyCounts[SessionId.Of(root)] = root.transform.hierarchyCount;
                Walk(root.transform, gameObject =>
                {
                    if (state == null || !state.Objects.TryGetValue(GetObjectId(gameObject, sceneId), out RecordedObject recorded))
                    {
                        SetKnown(CaptureSnapshot(gameObject, sceneId, null, true));
                        return;
                    }
                    ObjectSnapshot snapshot = CaptureSnapshot(gameObject, sceneId, null, false);
                    snapshot.AssetGuids = AssetGuidsOf(gameObject, snapshot, recorded, out snapshot.HasAssetManifest);
                    SetKnown(snapshot);
                });
            }
        }

        private static readonly Dictionary<string, int> sceneReads = new Dictionary<string, int>(StringComparer.Ordinal);

        /// <summary>The history IDs of the scene's left-out objects (#271), which never enter a catch-up step.</summary>
        private static HashSet<string> LeftOutIds(Scene scene)
        {
            var ids = new HashSet<string>(StringComparer.Ordinal);
            foreach (GameObject root in scene.GetRootGameObjects())
                Walk(root.transform, g => { if (HindsightRecordFilter.Excludes(g)) ids.Add(GetObjectIdForHistory(g)); });
            return ids.Count > 0 ? ids : null;
        }

        /// <summary>For tests: how often capture read the whole of a scene in this domain (#199).</summary>
        internal static int WholeSceneReads(string sceneId) => sceneReads.TryGetValue(sceneId, out int n) ? n : 0;

        /// <summary>What a whole-scene read of the scene file at <paramref name="path"/> would find, as one string (#199, U032):
        /// the file's size and CRC-32, Unity's hash of every asset it depends on (prefabs, models, materials, scripts), the
        /// editor version and the compiled script assemblies. A change to any of them reads the scene again. Null when the
        /// file can't be read.</summary>
        internal static string SceneFileFingerprint(string path)
        {
            try
            {
                byte[] bytes = File.ReadAllBytes(path);
                var text = new System.Text.StringBuilder("hs1|").Append(Application.unityVersion).Append('|').Append(bytes.Length).Append('|').Append(HindsightEngine.Crc32(bytes));
                string[] dependencies = AssetDatabase.GetDependencies(path, true);
                Array.Sort(dependencies, StringComparer.Ordinal);
                foreach (string dependency in dependencies)
                    if (dependency != path) text.Append('|').Append(dependency).Append('=').Append(AssetDatabase.GetAssetDependencyHash(dependency));
                // Scripts change what a component serializes, also through a base class in another file.
                var assemblies = new List<string>();
                foreach (Assembly assembly in AppDomain.CurrentDomain.GetAssemblies())
                    if (!assembly.IsDynamic && assembly.Location.Replace('\\', '/').Contains("/Library/ScriptAssemblies/"))
                        assemblies.Add(assembly.GetName().Name + "=" + assembly.ManifestModule.ModuleVersionId);
                assemblies.Sort(StringComparer.Ordinal);
                foreach (string assembly in assemblies) text.Append('|').Append(assembly);
                using (var sha = System.Security.Cryptography.SHA256.Create())
                    return BitConverter.ToString(sha.ComputeHash(System.Text.Encoding.UTF8.GetBytes(text.ToString()))).Replace("-", string.Empty);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException || e is NotSupportedException) { return null; }
        }

        private static string ParentKey(ObjectSnapshot snapshot)
            => snapshot.ParentId.Length > 0 ? snapshot.ParentId : "root:" + snapshot.SceneHandle;

        private static void SetKnown(ObjectSnapshot snapshot)
        {
            if (knownObjects.TryGetValue(snapshot.ObjectId, out ObjectSnapshot old)) Unindex(old);
            knownObjects[snapshot.ObjectId] = snapshot;
            string key = ParentKey(snapshot);
            if (!childrenOf.TryGetValue(key, out HashSet<string> children))
                childrenOf[key] = children = new HashSet<string>(StringComparer.Ordinal);
            children.Add(snapshot.ObjectId);
        }

        private static void RemoveKnown(ObjectSnapshot snapshot)
        {
            knownObjects.Remove(snapshot.ObjectId);
            Unindex(snapshot);
        }

        private static void Unindex(ObjectSnapshot snapshot)
        {
            string key = ParentKey(snapshot);
            if (!childrenOf.TryGetValue(key, out HashSet<string> children)) return;
            children.Remove(snapshot.ObjectId);
            if (children.Count == 0) childrenOf.Remove(key);
        }

        /// <summary>The known objects under <paramref name="key"/> (an object ID or a scene's root key) that
        /// Unity has destroyed, with their known descendants.</summary>
        private static void CollectDestroyedFrom(SessionId instanceId, List<ObjectSnapshot> gone, HashSet<string> visited, bool throughLive)
        {
            if (!objectIds.TryGetValue(instanceId, out string objectId) || !visited.Add(objectId)
                || !knownObjects.TryGetValue(objectId, out ObjectSnapshot snapshot)) return;
            if (snapshot.Target == null) gone.Add(snapshot);
            if (snapshot.Target == null || throughLive) CollectDestroyed(objectId, gone, visited, throughLive);
        }

        private static void CollectDestroyed(string key, List<ObjectSnapshot> gone, HashSet<string> visited, bool throughLive)
        {
            if (!childrenOf.TryGetValue(key, out HashSet<string> children)) return;
            foreach (string childId in children)
            {
                if (!visited.Add(childId) || !knownObjects.TryGetValue(childId, out ObjectSnapshot child)) continue;
                if (child.Target == null) gone.Add(child);
                if (child.Target == null || throughLive) CollectDestroyed(childId, gone, visited, throughLive);
            }
        }

        private static void ForgetScene(SessionId handle)
        {
            var gone = new List<ObjectSnapshot>();
            foreach (ObjectSnapshot snapshot in knownObjects.Values)
                if (snapshot.SceneHandle == handle) gone.Add(snapshot);
            foreach (ObjectSnapshot snapshot in gone)
            {
                RemoveKnown(snapshot);
                ForgetValues(snapshot);
                objectIds.Remove(snapshot.InstanceId);
            }
            knownSceneIds.Remove(handle);
            knownRootCounts.Remove(handle);
        }

        private static void Rebaseline(Scene scene, bool keepIfSameId)
        {
            if (!Active) return;
            Timed(() =>
            {
                CommitPending();
                if (!IsCaptureScene(scene)) { ForgetScene(SessionId.Of(scene)); return; }
                string sceneId = GetSceneId(scene), known = null;
                bool continues = keepIfSameId && knownSceneIds.TryGetValue(SessionId.Of(scene), out known);
                if (continues && string.Equals(known, sceneId, StringComparison.Ordinal))
                {
                    WriteAliases(scene, known); // before Saved, which writes them into the scene's .hindsight file
                    ((StepWriter ?? defaultWriter) as ISceneCheckpointWriter)?.Saved(known, file: SceneFileFingerprint(scene.path));
                    return;
                }
                if (continues) ContinueHistory(scene, known, sceneId, (StepWriter ?? defaultWriter) as EngineStepWriter);
                ForgetScene(SessionId.Of(scene));
                SeedScene(scene, continues);
                if (!continues) return;
                ((StepWriter ?? defaultWriter) as ISceneCheckpointWriter)?.Saved(sceneId, file: SceneFileFingerprint(scene.path));
                HistoryChanged?.Invoke();
            });
        }

        /// <summary>Saving gave the objects a jump made their own IDs: the journal keeps each as an alias of the recorded
        /// one, so a new editor session, without SessionState, still knows them (#179).</summary>
        private static void WriteAliases(Scene scene, string sceneId)
        {
            if (!((StepWriter ?? defaultWriter) is EngineStepWriter writer)) return;
            var gone = new List<SessionId>();
            foreach (KeyValuePair<SessionId, string> pair in restoredObjects)
            {
                if (!(SessionId.Find(pair.Key) is GameObject gameObject)) { gone.Add(pair.Key); continue; }
                if (gameObject.scene != scene) continue;
                GlobalObjectId globalId = GlobalObjectId.GetGlobalObjectIdSlow(gameObject);
                if (globalId.identifierType == 2 && globalId.targetObjectId != 0) writer.Alias(sceneId, globalId.ToString(), pair.Value);
            }
            foreach (SessionId instanceId in gone) restoredObjects.Remove(instanceId);
        }

        private static void OnNewScene(Scene scene, NewSceneSetup setup, NewSceneMode mode)
        {
            Rebaseline(scene, false);
            WriteSceneStep(HindsightSceneEvents.Step(HindsightSceneEvents.Created, GetSceneId(scene), scene, mode == NewSceneMode.Single ? "single" : "additive"));
        }

        // Unity opens a template's copy as a temporary asset and only then makes it untitled, which changes its ID (#522).
        private static void OnNewFromTemplate(SceneTemplateAsset template, Scene scene, SceneAsset asset, bool additive)
        {
            if (string.IsNullOrEmpty(scene.path)) OnNewScene(scene, NewSceneSetup.EmptyScene, additive ? NewSceneMode.Additive : NewSceneMode.Single);
        }

        private static void OnSceneOpened(Scene scene, OpenSceneMode mode)
        {
            Rebaseline(scene, false);
            WriteSceneStep(HindsightSceneEvents.Step(HindsightSceneEvents.Opened, GetSceneId(scene), scene, HindsightSceneEvents.ModeName(mode)));
        }

        private static void OnSceneSaved(Scene scene)
        {
            // A preview pauses the capture; a save that gives the scene a new ID must move its history all the same (#522).
            if (HindsightTimelineReplay.IsPreviewing && knownSceneIds.TryGetValue(SessionId.Of(scene), out string known) && known != GetSceneId(scene))
                HindsightTimelineReplay.EndPreview();
            Rebaseline(scene, true);
            if (Active) CompactNow();
        }

        /// <summary>The scene got a new ID by its first save or Save As (#522): its history goes on under it, and its objects
        /// keep the IDs they were recorded with, so no step, branch or undo is lost and the save is no step.</summary>
        private static void ContinueHistory(Scene scene, string from, string to, EngineStepWriter writer)
        {
            if (writer == null) return;
            bool untitled = from.StartsWith("session:", StringComparison.Ordinal);
            var fresh = new FreshIds(from, to);
            try
            {
                writer.Continue(from, to, untitled, fresh);
                if (refused.TryGetValue(from, out HashSet<string> unheld)) Refuse(to, new List<string>(unheld).ConvertAll(fresh.Text)); // the new file holds that change too (#858)
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                Debug.LogError("Hindsight could not carry the steps of " + scene.name + " over to its new file (" + e.Message + "). They are kept in " + EngineJournalPath + ".");
                return;
            }
            foreach (GameObject root in scene.GetRootGameObjects())
                foreach (Transform transform in root.GetComponentsInChildren<Transform>(true))
                {
                    GlobalObjectId globalId = GlobalObjectId.GetGlobalObjectIdSlow(transform.gameObject);
                    if (globalId.identifierType != 2 || globalId.targetObjectId == 0) continue;
                    string own = globalId.ToString();
                    SessionId instanceId = SessionId.Of(transform.gameObject);
                    if (!objectIds.TryGetValue(instanceId, out string recorded)) recorded = SessionState.GetString(RestoredKey + instanceId, string.Empty);
                    if (recorded.Length == 0)
                    {
                        string before = own.Replace(to, from);
                        recorded = untitled ? SessionState.GetString("Hindsight.ObjectSession." + from + "." + instanceId, string.Empty) : writer.AliasOf(before) ?? before;
                    }
                    if (recorded.Length == 0) continue;
                    if (!untitled)
                    {
                        recorded = fresh.Text(recorded);
                        if (restoredObjects.ContainsKey(instanceId)) restoredObjects[instanceId] = recorded;
                        if (SessionState.GetString(RestoredKey + instanceId, string.Empty).Length > 0) SessionState.SetString(RestoredKey + instanceId, recorded);
                    }
                    writer.Alias(to, own, recorded);
                }
            // Undo or redo can bring these back into this scene: then they are the copy's too.
            string gone = SessionState.GetString(GoneKey + from, string.Empty);
            SessionState.EraseString(GoneKey + from);
            SessionState.SetString(GoneKey + to, gone);
            if (!untitled)
                foreach (string text in new HashSet<string>(gone.Split(',')))
                {
                    if (!SessionId.TryParse(text, out SessionId instanceId) || SessionId.Find(instanceId) != null) continue;
                    objectIds.Remove(instanceId);
                    SessionState.SetString(RestoredKey + instanceId, fresh.Text(SessionState.GetString(RestoredKey + instanceId, string.Empty)));
                }
            HindsightUndoSteps.instance.Renamed(from, to);
            HindsightRestore.Renamed(from, to, untitled ? null : fresh);
        }

        /// <summary>Writes a scene step (#183) in order with the object steps. Not while the scene is behind its newest step
        /// (after a jump or Unity's undo): it changes nothing, so it must not start a branch.</summary>
        internal static void WriteSceneStep(SceneStep step)
        {
            if (!Active || PlayModeChanging) return;
            Timed(() =>
            {
                ISceneStepWriter writer = StepWriter ?? defaultWriter;
                if (writer is EngineStepWriter engine && engine.Position(step.SceneId) < engine.StepCount(step.SceneId, engine.BranchOf(step.SceneId))) return;
                step.UtcTicks = DateTime.UtcNow.Ticks;
                try { writer?.Write(step); }
                catch (Exception exception) { ReportCaptureError(exception, "\"" + step.Kind + "\"", step.Written, false); }
            });
        }

        private static void CompactWhenIdle()
        {
            if (Active && EditorApplication.timeSinceStartup - lastEventAt >= CompactIdleSeconds) CompactNow();
        }

        private static void CompactNow()
        {
            try { defaultWriter?.CompactIfWorthwhile(); }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight could not compact " + EngineJournalPath + " (" + e.Message + "); the journal is as it was.");
            }
            if (HindsightHistoryLimits.Apply(defaultWriter) > 0) HistoryChanged?.Invoke();   // #273: the step cap and the disk budget
        }
        // The closing scene's objects still exist: a step still pending is recorded with their values now, not after
        // Unity destroyed them, which recorded nothing or deletes of them (found in #179).
        private static void OnSceneClosing(Scene scene, bool removingScene)
        {
            // An object made without Undo just before the close has had no hierarchy report yet (#183): look first.
            // Not Play Mode's own scene closing as it ends: what was made in Play Mode is no step.
            if (Active && !PlayModeChanging && IsCaptureScene(scene)) Timed(() => CheckHierarchy(scene));
            CommitNow();
            if (scene.IsValid() && !EditorSceneManager.IsPreviewScene(scene))
                WriteSceneStep(HindsightSceneEvents.Step(HindsightSceneEvents.Closed, GetSceneId(scene), scene, null, removingScene, scene.isDirty));
        }
        // Play Mode is about to start (with the domain reload off no Shutdown runs): a step still pending is committed with
        // the edit-mode values now, not with Play Mode's once it settles (#225).
        private static void OnPlayModeStateChanged(PlayModeStateChange change)
        {
            // Unity loads the scene again after Play Mode with the same instance IDs: no other objects, so they keep their IDs (#553).
            if (change == PlayModeStateChange.ExitingPlayMode) ephemeralIdentities.Clear();
            if (change == PlayModeStateChange.ExitingEditMode && initialized && LastError == null) Timed(CommitPending);
            if (change != PlayModeStateChange.EnteredEditMode || !initialized || LastError != null) return;
            if (knownSceneIds.Count == 0) Timed(AdoptLoadedScenes);
            EditorApplication.delayCall += AdoptAgain;
        }
        /// <summary>A tick after Stop: what other scripts changed in that same event, reported or not, is a step too; an edit made since is committed first, as its own (#553).</summary>
        private static void AdoptAgain()
        {
            if (!Active || PlayModeChanging) return;
            readClean = true;
            try { Timed(() => { CommitPending(); AdoptLoadedScenes(); }); }
            finally { readClean = false; }
        }
        private static bool readClean; // a script can change a scene and leave it clean
        private const string PlayModeChangeKey = "Hindsight.PlayModeChange";
        private const string RecordOffKey = "Hindsight.RecordOff";
        // The name of the step a scene gets when capture adopts it changed (#269): a scene opened, or Record turned on.
        private static string catchUpName = ChangesOutside;
        private static bool PlayModeChanging => SessionState.GetBool(PlayModeChangeKey, false);
        private static void OnSceneClosed(Scene scene)
        {
            if (!Active) return;
            Timed(() => { CommitPending(); ForgetScene(SessionId.Of(scene)); });
        }

        // ---- What Unity reports. Each report first decides whether it starts a new operation, which commits
        // the one before it, and only then marks what it touched.

        private static UndoPropertyModification[] OnPostprocessModifications(UndoPropertyModification[] modifications)
        {
            if (!Active || modifications == null) return modifications;
            Timed(() =>
            {
                Dictionary<UnityEngine.Object, List<PropertyModification>> byTarget = null;
                foreach (UndoPropertyModification modification in modifications)
                {
                    PropertyModification previous = modification.previousValue;
                    UnityEngine.Object target = modification.currentValue?.target ?? previous?.target;
                    GameObject owner = OwnerOf(target);
                    if (previous == null || (owner != null ? !IsCaptureScene(owner.scene) : !IsSceneSettings(target))) continue;
                    if (byTarget == null) byTarget = new Dictionary<UnityEngine.Object, List<PropertyModification>>();
                    if (!byTarget.TryGetValue(target, out List<PropertyModification> list)) byTarget[target] = list = new List<PropertyModification>();
                    list.Add(previous);
                }
                if (byTarget == null) return;

                // The values are already set: rebuild the ones before this change from Unity's record of it,
                // as the last recorded values when there are none yet, and as the end of the previous operation,
                // which Touch commits next (even an object it created and has not committed yet).
                bool newOperation = StartsNewOperation();
                foreach (KeyValuePair<UnityEngine.Object, List<PropertyModification>> pair in byTarget)
                {
                    SessionId id = SessionId.Of(pair.Key);
                    bool known = lastValues.ContainsKey(id);
                    if (known && !newOperation) continue;
                    Dictionary<string, string> before = ValuesBefore(pair.Key, pair.Value, LostBytes / byTarget.Count);
                    if (newOperation) overrides[id] = before;
                    if (!known) Store(id, before);
                }
                Touch();
                foreach (UnityEngine.Object target in byTarget.Keys) MarkTarget(target);
            });
            return modifications;
        }

        private static void OnChangesPublished(ref ObjectChangeEventStream stream)
        {
            if (!Active || stream.length == 0) return;
            recorderClock.Start();
            try
            {
                bool touched = false;
                for (int i = 0; i < stream.length && !touched; i++)
                    touched = Relevant(ref stream, i);
                if (!touched) return;
                Touch();
                for (int i = 0; i < stream.length; i++) Mark(ref stream, i);
                if (undoOpen) CloseUndo();
            }
            catch (Exception exception) { ReportCaptureError(exception); }
            finally { recorderClock.Stop(); adoptedCounts.Clear(); }
        }

        private static bool Relevant(ref ObjectChangeEventStream stream, int i)
        {
            switch (stream.GetEventType(i))
            {
                case ObjectChangeKind.ChangeGameObjectOrComponentProperties:
                    stream.GetChangeGameObjectOrComponentPropertiesEvent(i, out var properties); return IsCaptureScene(properties.scene);
                case ObjectChangeKind.CreateGameObjectHierarchy:
                    stream.GetCreateGameObjectHierarchyEvent(i, out var created); return IsCaptureScene(created.scene);
                case ObjectChangeKind.DestroyGameObjectHierarchy:
                    stream.GetDestroyGameObjectHierarchyEvent(i, out var destroyed); return IsCaptureScene(destroyed.scene);
                case ObjectChangeKind.ChangeGameObjectStructure:
                    stream.GetChangeGameObjectStructureEvent(i, out var structure); return IsCaptureScene(structure.scene);
                case ObjectChangeKind.ChangeGameObjectStructureHierarchy:
                    stream.GetChangeGameObjectStructureHierarchyEvent(i, out var hierarchy); return IsCaptureScene(hierarchy.scene);
                case ObjectChangeKind.ChangeGameObjectParent:
                    stream.GetChangeGameObjectParentEvent(i, out var parent); return IsCaptureScene(parent.newScene);
                case ObjectChangeKind.UpdatePrefabInstances:
                    stream.GetUpdatePrefabInstancesEvent(i, out var prefabs); return IsCaptureScene(prefabs.scene);
                case ObjectChangeKind.ChangeChildrenOrder:
                    stream.GetChangeChildrenOrderEvent(i, out var children); return IsCaptureScene(children.scene);
                case ObjectChangeKind.ChangeRootOrder:
                    stream.GetChangeRootOrderEvent(i, out var roots); return IsCaptureScene(roots.scene);
                default:
                    return false;
            }
        }

        private static void Mark(ref ObjectChangeEventStream stream, int i)
        {
            switch (stream.GetEventType(i))
            {
                case ObjectChangeKind.ChangeGameObjectOrComponentProperties:
                    stream.GetChangeGameObjectOrComponentPropertiesEvent(i, out var properties);
                    if (IsCaptureScene(properties.scene)) MarkTarget(SessionId.Find(SessionId.Of(properties)));
                    break;
                case ObjectChangeKind.CreateGameObjectHierarchy:
                    stream.GetCreateGameObjectHierarchyEvent(i, out var created);
                    if (IsCaptureScene(created.scene) && !Adopted(SessionId.Of(created))) createdRoots.Add(SessionId.Of(created));
                    break;
                case ObjectChangeKind.DestroyGameObjectHierarchy:
                    stream.GetDestroyGameObjectHierarchyEvent(i, out var destroyed);
                    if (IsCaptureScene(destroyed.scene)) destroyedRoots.Add(SessionId.Of(destroyed));
                    break;
                case ObjectChangeKind.ChangeGameObjectStructure:
                    stream.GetChangeGameObjectStructureEvent(i, out var structure);
                    if (IsCaptureScene(structure.scene) && !Adopted(SessionId.Of(structure))) dirtyObjects.Add(SessionId.Of(structure));
                    break;
                case ObjectChangeKind.ChangeGameObjectStructureHierarchy:
                    // Children may have been added, removed or changed (a prefab applied or reverted).
                    stream.GetChangeGameObjectStructureHierarchyEvent(i, out var hierarchy);
                    if (IsCaptureScene(hierarchy.scene) && !PassedBy(SessionId.Find(SessionId.Of(hierarchy)) as GameObject)) { createdRoots.Add(SessionId.Of(hierarchy)); restructuredRoots.Add(SessionId.Of(hierarchy)); }
                    break;
                case ObjectChangeKind.ChangeGameObjectParent:
                    stream.GetChangeGameObjectParentEvent(i, out var parent);
                    if (IsCaptureScene(parent.newScene) && !Adopted(SessionId.Of(parent))) dirtyObjects.Add(SessionId.Of(parent));
                    break;
                case ObjectChangeKind.UpdatePrefabInstances:
                    stream.GetUpdatePrefabInstancesEvent(i, out var prefabs);
                    if (!IsCaptureScene(prefabs.scene)) break;
                    foreach (SessionId id in SessionId.InstancesOf(prefabs)) if (!PassedBy(SessionId.Find(id) as GameObject)) { createdRoots.Add(id); restructuredRoots.Add(id); }
                    break;
                case ObjectChangeKind.ChangeChildrenOrder:
                    // Every sibling may have moved; Compare keeps the ones whose index changed.
                    stream.GetChangeChildrenOrderEvent(i, out var children);
                    if (!IsCaptureScene(children.scene) || !(SessionId.Find(SessionId.Of(children)) is GameObject parentObject)) break;
                    foreach (Transform child in parentObject.transform) if (!Adopted(SessionId.Of(child.gameObject))) dirtyObjects.Add(SessionId.Of(child.gameObject));
                    break;
                case ObjectChangeKind.ChangeRootOrder:
                    stream.GetChangeRootOrderEvent(i, out var roots);
                    if (!IsCaptureScene(roots.scene)) break;
                    ReadRoots(roots.scene);
                    foreach (GameObject root in rootBuffer) if (!Adopted(SessionId.Of(root))) dirtyObjects.Add(SessionId.Of(root));
                    break;
            }
        }

        /// <summary>The one Undo handler (#219): Undo or Redo of a jump first, then of a recorded Undo group (#178), which
        /// moves the position of each scene it changed; what Unity then reports only brings the known values up to date.
        /// Undo of a group Hindsight has no step for (made before recording started) is recorded as a step of its own.</summary>
        private static void OnUndoRedo(in UndoRedoInfo info)
        {
            // Undo or Redo of a jump: the restore takes the scene in first, or the commit below would log it as a step.
            bool jump = HindsightRestore.OnUndoRedo(info);
            if (!initialized || LastError != null || EditorApplication.isPlayingOrWillChangePlaymode) return;
            // Unity's undo changed the live scene the preview was cloned from: back to the scene, at its position.
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            if (!Active) return;
            int group = info.undoGroup;
            bool redo = info.isRedo;
            string name = info.undoName;
            Timed(() =>
            {
                // Undo and Redo are operations of their own, even when Unity keeps the Undo group.
                // What the undone group had changed and no step has yet (a held drag, dragged on after a rest) goes with
                // the undo: compared now it would be a step back that nobody made (#522).
                // Not in the group the last undo left open: only Unity's late report of that undo comes there, nobody's change.
                bool rest = pending && !jump && !redo && (pendingGroup == group || pendingGroup > group && pendingGroup != undoGroup);
                var touched = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
                if (!jump) HindsightUndoSteps.instance.Look(group, redo, (sceneId, line, step) =>
                {
                    if (!((StepWriter ?? defaultWriter) is EngineStepWriter writer)) return;
                    string branch = writer.BranchOf(sceneId);
                    if (!touched.TryGetValue(sceneId, out HashSet<string> ids)) touched[sceneId] = ids = new HashSet<string>(StringComparer.Ordinal);
                    ids.UnionWith(writer.ObjectsBetween(sceneId, branch, writer.Position(sceneId), writer.LineOf(sceneId, line, step), redo ? step : step - 1));
                });
                // The scene has this undo in it already: what it touched can't tell any more what was changed before it.
                bool overlaps = pending && !rest && DropMarks(touched);
                if (!rest) CommitPending();
                operationSerial++;
                undoSerial = operationSerial;
                if (rest) pendingSerial = undoSerial;
                bool together = undoOpen;
                // Unity reports what its undo changed in the next frame, sometimes after starting another group.
                undoOpen = true;
                EditorApplication.delayCall += () => EditorApplication.delayCall += CloseUndo;
                undoName = (redo ? "Redo " : "Undo ") + name;
                bool restBack = redo && !jump && HindsightUndoSteps.instance.rest == group;
                bool matched = jump || HindsightUndoSteps.instance.Move(group, redo, (sceneId, line, step) =>
                {
                    if (!((StepWriter ?? defaultWriter) is EngineStepWriter writer)) return;
                    string to = writer.LineOf(sceneId, line, step);
                    foreach (KeyValuePair<string, AssetChange> asset in writer.AssetsBetween(sceneId, writer.BranchOf(sceneId), writer.Position(sceneId), to, redo ? step : step - 1))
                        HindsightAssetHistory.undone[asset.Key] = (asset.Value.after, asset.Value.metaAfter);
                    writer.MoveCursor(sceneId, to, redo ? step : step - 1, true);
                    HistoryChanged?.Invoke();
                }) > 0 || restBack;
                // Unity's redo brings that rest back: it gets its step then, and goes with the group from there on.
                redoneRest = restBack ? group : -1;
                if (restBack) HindsightUndoSteps.instance.rest = -1;
                if (rest && matched && !together) HindsightUndoSteps.instance.rest = group;
                // Unity reports the undos and redos of one update together, after the last one, and with them what was
                // changed after them. Each is taken in on its own, so what is left by then is no part of it (#522).
                undoOther &= together;
                undoMixed = rest || redoneRest >= 0 || overlaps || undoOther;
                undoTaken = false;
                undoMatched = matched;
                if (matched && !jump)
                {
                    var places = new Dictionary<string, int>(StringComparer.Ordinal);
                    var engine = (StepWriter ?? defaultWriter) as EngineStepWriter;
                    if (redoneRest >= 0 && engine != null) foreach (Scene scene in LoadedScenes()) places[SceneIdOf(scene)] = engine.Position(SceneIdOf(scene));
                    TakeIn(touched);
                    // What came back with the rest has its step now: taken in too, or Unity's late report is a second one.
                    undoMixed = false;
                    redoneRest = -1;
                    touched.Clear();
                    foreach (KeyValuePair<string, int> place in places)
                        if (engine.Position(place.Key) != place.Value)
                            touched[place.Key] = engine.ObjectsBetween(place.Key, engine.BranchOf(place.Key), place.Value, engine.BranchOf(place.Key), engine.Position(place.Key));
                    if (touched.Count > 0) TakeIn(touched);
                }
                undoMixed = false;
                undoOther |= !matched;
                undoMatched = false;
                undoTaken = !undoOther; // a jump's undo was taken in by Adopt
                undoGroup = Undo.GetCurrentGroup();
            });
        }

        /// <summary>Drops the marks on the objects an undo or redo touched; true when there were any.</summary>
        private static bool DropMarks(Dictionary<string, HashSet<string>> touched)
        {
            bool any = false;
            foreach (HashSet<string> ids in touched.Values)
                foreach (string id in ids)
                {
                    if (id == SceneSettingsId) { any |= settingsDirty; settingsDirty = false; continue; }
                    if (!knownObjects.TryGetValue(id, out ObjectSnapshot known)) continue;
                    any |= dirtyObjects.Remove(known.InstanceId) | createdRoots.Remove(known.InstanceId) | destroyedRoots.Remove(known.InstanceId);
                }
            return any;
        }

        /// <summary>An undo or redo moves the position and nothing else (#522). Unity has already changed the scene when it
        /// tells of it, so what the steps touched is taken in as the known state now: whatever Unity reports or a count shows
        /// later, however late, is compared with that and is no step unless somebody changed something since.</summary>
        private static void TakeIn(Dictionary<string, HashSet<string>> touched)
        {
            if (undoMixed) LoadedScenes().ForEach(CheckHierarchy); // what a script made is known before the state is compared
            var parents = new HashSet<string>(StringComparer.Ordinal);
            foreach (HashSet<string> ids in touched.Values) parents.UnionWith(ids); // Unity reports the order of their children too
            foreach (KeyValuePair<string, HashSet<string>> pair in touched)
            {
                var back = new HashSet<string>(StringComparer.Ordinal);
                foreach (string id in pair.Value)
                {
                    if (id == SceneSettingsId) { settingsDirty = true; continue; }
                    if (!knownObjects.TryGetValue(id, out ObjectSnapshot known)) { back.Add(id); continue; }
                    parents.Add(ParentKey(known));
                    if (known.Target == null) { destroyedRoots.Add(known.InstanceId); continue; }
                    dirtyObjects.Add(known.InstanceId);
                    deepObjects.Add(known.InstanceId);
                }
                if (back.Count == 0) continue;
                foreach (string text in SessionState.GetString(GoneKey + pair.Key, string.Empty).Split(','))
                    if (SessionId.TryParse(text, out SessionId instance) && back.Contains(SessionState.GetString(RestoredKey + instance, string.Empty))) createdRoots.Add(instance);
            }
            // Siblings move up or down when others come and go, as after a jump (Adopt): that is no change of theirs.
            TakeInOrder(parents);
            pending = true;
            pendingGroup = Undo.GetCurrentGroup();
            pendingName = undoName;
            pendingSerial = undoSerial;
            undoTouched = new HashSet<string>(StringComparer.Ordinal);
            foreach (HashSet<string> ids in touched.Values) undoTouched.UnionWith(ids);
            CommitPending();
            undoTouched = null;
            // Where they are now, for the ones that came back or have another parent.
            foreach (HashSet<string> ids in touched.Values)
                foreach (string id in ids)
                    if (knownObjects.TryGetValue(id, out ObjectSnapshot now)) parents.Add(ParentKey(now));
            TakeInOrder(parents);
        }

        private static void TakeInOrder(HashSet<string> parents)
        {
            foreach (string parent in parents)
                if (childrenOf.TryGetValue(parent, out HashSet<string> children))
                    foreach (string child in children)
                        if (knownObjects.TryGetValue(child, out ObjectSnapshot sibling) && sibling.Target != null)
                            sibling.SiblingIndex = sibling.Target.transform.GetSiblingIndex();
        }

        /// <summary>Everything reported up to the first change report after Unity's undo or redo (or two editor
        /// updates, when it changed nothing) is that undo or redo; later reports are new operations.</summary>
        private static void CloseUndo()
        {
            if (!undoOpen) return;
            undoOpen = false;
            if (!Active) { undoSerial = -1; return; }
            Timed(() =>
            {
                if (pending && pendingSerial == undoSerial) CommitPending();
                undoSerial = -1;
                operationSerial++;
            });
        }

        /// <summary>Objects added or removed without Undo report nothing but a hierarchy change. A root count
        /// that moved is the narrow check: only that scene's roots are looked at, when the step commits.</summary>
        private static void OnHierarchyChanged()
        {
            if (!Active) return;
            Timed(() =>
            {
                for (int i = 0; i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (IsCaptureScene(scene)) CheckHierarchy(scene);
                }
            });
        }

        /// <summary>The scene's roots, in rootBuffer. Unity 6000.7 leaves the list as it was when the scene has none.</summary>
        private static void ReadRoots(Scene scene)
        {
            rootBuffer.Clear();
            scene.GetRootGameObjects(rootBuffer);
        }

        private static void CheckHierarchy(Scene scene)
        {
            if (!knownRootCounts.TryGetValue(SessionId.Of(scene), out int count)) { SeedScene(scene); return; }
            ReadRoots(scene);
            // Objects added, removed or moved below a root without Undo: its transform count moved.
            List<GameObject> walked = rootBuffer.FindAll(root => !hierarchyCounts.TryGetValue(SessionId.Of(root), out int known) || known != root.transform.hierarchyCount);
            if (count == scene.rootCount && walked.Count == 0) return;
            if (StartsNewOperation()) CommitPending();
            // Look now, not when the step commits: the next operation's objects aren't this one's, and what Unity's next
            // undo takes away is no delete of the user's (#522).
            var gone = new List<ObjectSnapshot>();
            var visited = new HashSet<string>(StringComparer.Ordinal);
            var added = new List<SessionId>();
            var moved = new List<SessionId>();
            string sceneId = SceneIdOf(scene);
            foreach (GameObject root in walked)
            {
                hierarchyCounts[SessionId.Of(root)] = root.transform.hierarchyCount;
                CollectDestroyedFrom(SessionId.Of(root), gone, visited, true);
                // U036: the walk hands each object its id and its parent's, so none is looked up again through Unity.
                WalkIds(root.transform, sceneId, ParentIdOf(root, sceneId), (gameObject, objectId, parentId) =>
                {
                    if (!knownObjects.TryGetValue(objectId, out ObjectSnapshot known)) added.Add(SessionId.Of(gameObject));
                    else if (known.ParentId != parentId) moved.Add(SessionId.Of(gameObject));
                });
            }
            if (count != scene.rootCount)
            {
                knownRootCounts[SessionId.Of(scene)] = scene.rootCount;
                CollectDestroyed("root:" + SessionId.Of(scene), gone, visited, false);
                foreach (GameObject root in rootBuffer)
                {
                    SessionId id = SessionId.Of(root);
                    if (!objectIds.TryGetValue(id, out string objectId) || !knownObjects.ContainsKey(objectId)) added.Add(id);
                }
            }
            if (gone.Count + added.Count + moved.Count == 0) return; // the change report told it all
            Touch();
            foreach (ObjectSnapshot snapshot in gone) destroyedRoots.Add(snapshot.InstanceId);
            createdRoots.UnionWith(added);
            dirtyObjects.UnionWith(moved);
        }

        /// <summary>Reads the selected objects' values ahead of an edit, so a change that comes without Unity's
        /// record of the old values (Undo of an older edit, a component removed) still has them.</summary>
        private static void OnSelectionChanged()
        {
            if (!Active) return;
            Timed(() =>
            {
                int warmed = 0;
                foreach (GameObject gameObject in Selection.gameObjects)
                {
                    if (warmed++ >= SelectionWarmLimit) break;
                    if (gameObject == null || !IsCaptureScene(gameObject.scene)) continue;
                    Values(gameObject);
                    foreach (Component component in gameObject.GetComponents<Component>())
                        if (component != null) Values(component);
                }
            });
        }

        private static bool StartsNewOperation()
            => pending && !undoOpen && (Undo.GetCurrentGroup() != pendingGroup || operationSerial != pendingSerial);

        private static void Touch()
        {
            if (StartsNewOperation()) CommitPending();
            double now = EditorApplication.timeSinceStartup;
            if (!pending)
            {
                pending = true;
                pendingGroup = Undo.GetCurrentGroup();
                pendingSerial = operationSerial;
                eventGap = 0;
            }
            else
            {
                double gap = now - lastEventAt;
                if (gap > 0) eventGap = gap < ContinueSeconds ? gap : 0;
            }
            // Unity names a group when its changes are flushed, so the latest name is the group's.
            pendingName = Undo.GetCurrentGroupName();
            lastEventAt = now;
            if (!updateSubscribed)
            {
                EditorApplication.update += CommitWhenSettled;
                updateSubscribed = true;
            }
        }

        /// <summary>A jump's own write, untouched since: the recorder took it in already, so it is not read again (#179).</summary>
        private static bool Adopted(SessionId instanceId)
            => adoptedCounts.TryGetValue(instanceId, out int count) && count == SessionId.DirtyCount(instanceId);

        private static void MarkTarget(UnityEngine.Object target)
        {
            if (target != null && Adopted(SessionId.Of(target))) return;
            if (IsSceneSettings(target)) { settingsDirty = true; dirtyTargets.Add(SessionId.Of(target)); return; }
            GameObject owner = OwnerOf(target);
            if (owner == null) return;
            dirtyObjects.Add(SessionId.Of(owner));
            dirtyTargets.Add(SessionId.Of(target));
        }

        private static void CommitWhenSettled()
        {
            if (!pending)
            {
                EditorApplication.update -= CommitWhenSettled;
                updateSubscribed = false;
                return;
            }
            if (EditorApplication.timeSinceStartup - lastEventAt < Math.Max(SettleSeconds, 1.5 * eventGap)) return;
            Timed(CommitPending);
        }

        // ---- Commit: compare only what the operation touched with its last recorded values.

        private static void CommitPending()
        {
            if (!pending) return;
            pending = false;
            var steps = new Dictionary<string, SceneStep>(StringComparer.Ordinal);
            valuesLeft = StepValueBudget;
            // An undo without a step and a change made since come in one report: one step, the change's, tied to its group.
            bool since = pendingSerial == undoSerial && undoOther && !undoMatched && Undo.GetCurrentGroup() > undoGroup && !string.IsNullOrEmpty(Undo.GetCurrentGroupName());
            bool replay = pendingSerial == undoSerial && !undoTaken && !since;
            try
            {
                // Deleted: only under what was reported destroyed or restructured, or found gone when a count moved.
                var gone = new List<ObjectSnapshot>();
                var visited = new HashSet<string>(StringComparer.Ordinal);
                foreach (SessionId id in destroyedRoots) CollectDestroyedFrom(id, gone, visited, false);
                foreach (SessionId id in restructuredRoots) CollectDestroyedFrom(id, gone, visited, true);
                var goneIn = new Dictionary<string, StringBuilder>(StringComparer.Ordinal);
                foreach (ObjectSnapshot snapshot in gone)
                {
                    RemoveKnown(snapshot);
                    if (!goneIn.TryGetValue(snapshot.SceneId, out StringBuilder ids))
                        goneIn[snapshot.SceneId] = ids = new StringBuilder(SessionState.GetString(GoneKey + snapshot.SceneId, string.Empty));
                    ids.Append(snapshot.InstanceId).Append(',');
                    // Unity's undo or redo brings it back as the same instance, also after a script reload emptied objectIds (#522).
                    SessionState.SetString(RestoredKey + snapshot.InstanceId, snapshot.ObjectId);
                    var deleted = new ObjectChange
                    {
                        ObjectId = snapshot.ObjectId, Type = ObjectChangeType.Deleted, Before = ToState(snapshot),
                        AssetGuids = snapshot.HasAssetManifest ? snapshot.AssetGuids : null
                    };
                    // The values last read (selected or edited objects), so the preview can show it again.
                    if (lastValues.TryGetValue(snapshot.InstanceId, out Dictionary<string, string> values))
                        AddValues(deleted, HindsightPropertyValues.GameObjectKey, values);
                    for (int c = 0; c < snapshot.ComponentIds.Length; c++)
                        if (lastValues.TryGetValue(snapshot.ComponentIds[c], out values)) AddValues(deleted, snapshot.ComponentKeys[c], values);
                    ForgetValues(snapshot);
                    Add(steps, snapshot.SceneId, deleted);
                }
                foreach (KeyValuePair<string, StringBuilder> pair in goneIn) SessionState.SetString(GoneKey + pair.Key, pair.Value.ToString());

                var created = new HashSet<SessionId>();
                foreach (SessionId id in createdRoots)
                {
                    var root = SessionId.Find(id) as GameObject;
                    if (root == null || !IsCaptureScene(root.scene)) continue;
                    Walk(root.transform, gameObject => Take(gameObject, () => AddCreated(gameObject, steps, created)));
                }

                foreach (SessionId id in dirtyObjects)
                {
                    if (created.Contains(id)) continue;
                    var gameObject = SessionId.Find(id) as GameObject;
                    if (gameObject == null || !IsCaptureScene(gameObject.scene)) continue;
                    if (HindsightRecordFilter.Excludes(gameObject) || PassedBy(gameObject)) { leftOut.Add(id); continue; }
                    string sceneId = SceneIdOf(gameObject.scene);
                    if (!knownObjects.TryGetValue(GetObjectId(gameObject, sceneId), out ObjectSnapshot before))
                    {
                        Take(gameObject, () => AddCreated(gameObject, steps, created));
                        continue;
                    }
                    Take(gameObject, () =>
                    {
                        ObjectChange change = Compare(gameObject, sceneId, before);
                        if (change != null) Add(steps, sceneId, change);
                    });
                }

                if (settingsDirty) AddSettings(steps);
                // What an undo left in the scene has its step on the line left behind: the new line's first step has it too (#522).
                if (!replay && (StepWriter ?? defaultWriter) is EngineStepWriter line)
                    foreach (Scene scene in LoadedScenes())
                    {
                        if (!steps.TryGetValue(SceneIdOf(scene), out SceneStep first)) continue;
                        foreach (string id in StaysIn(scene, line))
                        {
                            ObjectSnapshot left = knownObjects[id];
                            first.Objects.RemoveAll(change => change.ObjectId == id);
                            RemoveKnown(left);
                            AddCreated(left.Target, steps, created);
                        }
                    }
                // Not for an undo's own reports: AfterUndo's TakeInOrder has them.
                if (!(replay && undoMatched)) TakeInMovedAlong(steps);
                Scene active = SceneManager.GetActiveScene();
                List<AssetChange> assets = HindsightAssetHistory.Collect(IsCaptureScene(active) ? SceneIdOf(active) : null);
                if (assets.Count > 0 && IsCaptureScene(active)) Step(steps, SceneIdOf(active)).Assets.AddRange(assets);
                dirtyObjects.ExceptWith(leftOut); // not watched: a tool rewriting a left-out object would keep the poll busy
                Remember(dirtyObjects);
                Remember(created);
            }
            catch (Exception exception)
            {
                ReportCaptureError(exception, "all of the last change");
                foreach (KeyValuePair<string, ObjectSnapshot> known in knownObjects)
                    if (dirtyObjects.Contains(known.Value.InstanceId)) Refuse(known.Value.SceneId, new[] { known.Key });
            }
            finally
            {
                dirtyObjects.Clear();
                dirtyTargets.Clear();
                deepObjects.Clear();
                createdRoots.Clear();
                overrides.Clear();
                destroyedRoots.Clear();
                restructuredRoots.Clear();
                settingsDirty = false;
            }

            ISceneStepWriter writer = StepWriter ?? defaultWriter;
            long now = DateTime.UtcNow.Ticks;
            if (since) pendingGroup = Undo.GetCurrentGroup();
            // Unity's undo or redo of a recorded group (or of a jump): the position moved and the known values are now
            // up to date, so it is no step.
            if (replay && undoMatched)
            {
                // Named by the undone steps, still there and not changed by the undo: a script's, and Unity leaves it.
                if (undoTouched != null)
                {
                    foreach (SceneStep step in steps.Values)
                        foreach (ObjectChange change in step.Objects) undoTouched.Remove(change.ObjectId);
                    foreach (string id in undoTouched)
                        if (knownObjects.TryGetValue(id, out ObjectSnapshot known) && known.Target != null && !HindsightUndoSteps.instance.stays.Contains(id))
                            HindsightUndoSteps.instance.stays.Add(id);
                }
                // Some had no step: what the recorded state at the position doesn't explain is theirs, and a step.
                // shortcut: reads the whole scene, only the touched objects if that shows in a big one
                if (undoMixed && (StepWriter ?? defaultWriter) is ISceneCheckpointWriter history)
                    foreach (Scene scene in LoadedScenes())
                    {
                        string sceneId = SceneIdOf(scene);
                        if (redoneRest < 0 && !steps.ContainsKey(sceneId)) continue;
                        var engine = history as EngineStepWriter;
                        int position = engine?.Position(sceneId) ?? 0;
                        HashSet<string> without = LeftOutIds(scene) ?? new HashSet<string>(StringComparer.Ordinal);
                        if (engine != null) without.UnionWith(StaysIn(scene, engine));
                        history.Baseline(sceneId, StateToKeep(scene, history), undoName, without);
                        if (redoneRest >= 0 && engine != null && engine.Position(sceneId) != position)
                            HindsightUndoSteps.instance.Recorded(redoneRest, sceneId, engine.BranchOf(sceneId), engine.Position(sceneId));
                        else if (engine != null && engine.Position(sceneId) != position) HindsightUndoSteps.instance.Parted(sceneId);
                    }
                steps.Clear();
            }
            string name = replay ? undoName : Undo.GetCurrentGroup() == pendingGroup ? Undo.GetCurrentGroupName() : pendingName;
            var writes = new List<SceneStep>(steps.Values);
            for (int w = 0; w < writes.Count; w++)
            {
                SceneStep step = writes[w];
                step.UtcTicks = now;
                step.Name = name;
                try
                {
                    if (refused.TryGetValue(step.SceneId, out HashSet<string> unheld)) step.Also = unheld;
                    writer?.Write(step);
                    if (step.Also != null && refused.Remove(step.SceneId)) resync.Add(step.SceneId);
                    if (!replay && writer is EngineStepWriter engine) HindsightUndoSteps.instance.Recorded(pendingGroup, step.SceneId, engine.BranchOf(step.SceneId), engine.Position(step.SceneId));
                }
                catch (Exception exception)
                {
                    List<string> names = step.Objects.ConvertAll(change => (change.After ?? change.Before)?.name ?? "the scene");
                    // What was too big doesn't take the assets with it: a step of their own, in halves while they are too many for one.
                    bool objects = names.Count > 0, split = !step.Written && step.Assets.Count > (objects ? 0 : 1) && !StopsRecording(exception);
                    int size = objects ? step.Assets.Count : (step.Assets.Count + 1) / 2;
                    for (int from = 0; split && from < step.Assets.Count; from += size)
                    {
                        writes.Add(new SceneStep { SceneId = step.SceneId });
                        writes[writes.Count - 1].Assets.AddRange(step.Assets.GetRange(from, Math.Min(size, step.Assets.Count - from)));
                    }
                    if (!split) names.AddRange(step.Assets.ConvertAll(asset => asset.path));
                    if (!split && !step.Written) HindsightAssetHistory.NotInAnyStep(step.Assets);
                    if (!split || objects) ReportCaptureError(exception, "\"" + step.Name + "\" on " + (names.Count > 0 ? HindsightAssetHistory.Names(names) : "the scene"), step.Written, objects);
                    if (step.Written) resync.Add(step.SceneId);
                    else if (objects) { resync.Remove(step.SceneId); Refuse(step.SceneId, step.Objects.ConvertAll(change => change.ObjectId)); } // the places keep their values
                }
            }
            if (resync.Count > 0 && writer is ISceneCheckpointWriter checkpoints)
                for (int i = 0; i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (!IsCaptureScene(scene) || !resync.Contains(SceneIdOf(scene))) continue;
                    try { checkpoints.Baseline(SceneIdOf(scene), StateToKeep(scene, checkpoints)); }
                    catch (Exception exception) { ReportCaptureError(exception, "the state of " + scene.name); }
                }
            resync.Clear();
        }

        /// <summary>The siblings of what a step made, deleted or moved to another place only moved up or down with it. Their
        /// known place follows now, or the next look at one of them would be a step nobody made (#522). Siblings that
        /// changed places among themselves were moved by something else: they stay as known, so that is still recorded.</summary>
        private static void TakeInMovedAlong(Dictionary<string, SceneStep> steps)
        {
            foreach (Scene scene in LoadedScenes())
            {
                string sceneId = SceneIdOf(scene);
                if (!steps.TryGetValue(sceneId, out SceneStep step)) continue;
                var parents = new HashSet<string>(StringComparer.Ordinal);
                var own = new HashSet<string>(StringComparer.Ordinal);
                foreach (ObjectChange change in step.Objects)
                {
                    own.Add(change.ObjectId);
                    if (change.Before?.parentId == change.After?.parentId && change.Before?.siblingIndex == change.After?.siblingIndex) continue;
                    foreach (SceneObjectState state in new[] { change.Before, change.After })
                        if (state != null) parents.Add(state.parentId ?? string.Empty);
                }
                foreach (string parent in parents)
                {
                    var live = new List<GameObject>();
                    string key = parent;
                    if (parent.Length == 0)
                    {
                        scene.GetRootGameObjects(live);
                        foreach (var known in knownSceneIds)
                            if (known.Value == sceneId) key = FormattableString.Invariant($"root:{known.Key}");
                    }
                    else if (knownObjects.TryGetValue(parent, out ObjectSnapshot above) && above.Target != null)
                        foreach (Transform child in above.Target.transform) live.Add(child.gameObject);
                    if (!childrenOf.TryGetValue(key, out HashSet<string> children)) continue;
                    var others = new List<ObjectSnapshot>();
                    foreach (string child in children)
                        if (!own.Contains(child) && knownObjects.TryGetValue(child, out ObjectSnapshot sibling) && sibling.Target != null) others.Add(sibling);
                    others.Sort((a, b) => a.SiblingIndex.CompareTo(b.SiblingIndex));
                    // One walk over the children: GetSiblingIndex for each would look through all of them again.
                    var now = new List<int>(others.Count);
                    for (int i = 0; i < live.Count && now.Count < others.Count; i++)
                        if (live[i] == others[now.Count].Target) now.Add(i);
                    if (now.Count < others.Count) continue;
                    for (int i = 0; i < now.Count; i++) others[i].SiblingIndex = now[i];
                }
            }
        }

        /// <summary>The objects in the scene that an undo left there and the state at its position doesn't have (#522).</summary>
        internal static List<string> StaysIn(Scene scene, EngineStepWriter writer)
        {
            List<string> here = HindsightUndoSteps.instance.stays.FindAll(id => knownObjects.TryGetValue(id, out ObjectSnapshot known)
                && known.Target is GameObject there && there != null && there.scene == scene);
            if (here.Count == 0) return here;
            SceneState now = writer.StateNow(SceneIdOf(scene));
            return now == null ? new List<string>() : here.FindAll(id => !now.Objects.ContainsKey(id));
        }

        /// <summary>The scene as the state at its position: without what an undo left there, or a click on that step would
        /// keep it (#522). The object is still in the scene and in its own step.</summary>
        private static SceneState StateToKeep(Scene scene, ISceneCheckpointWriter writer)
        {
            SceneState state = SceneState.Read(scene, GetObjectIdForHistory);
            if (writer is EngineStepWriter engine) state.TakeOut(StaysIn(scene, engine));
            return state;
        }

        private static List<Scene> LoadedScenes()
        {
            var scenes = new List<Scene>();
            for (int i = 0; i < SceneManager.sceneCount; i++)
                if (IsCaptureScene(SceneManager.GetSceneAt(i))) scenes.Add(SceneManager.GetSceneAt(i));
            return scenes;
        }

        private static void AddCreated(GameObject gameObject, Dictionary<string, SceneStep> steps, HashSet<SessionId> created)
        {
            if (HindsightRecordFilter.Excludes(gameObject)) { leftOut.Add(SessionId.Of(gameObject)); return; }
            string sceneId = SceneIdOf(gameObject.scene);
            string objectId = GetObjectId(gameObject, sceneId);
            // Unity's undo or redo made it again: the next save gives it another ID in the file, as with an object a jump made (#522).
            if (pendingSerial == undoSerial) Bind(gameObject, objectId);
            if (knownObjects.ContainsKey(objectId))
            {
                // Under a created or restructured root but already known: compare it like any other.
                if (created.Contains(SessionId.Of(gameObject))) return;
                deepObjects.Add(SessionId.Of(gameObject));
                ObjectChange changed = Compare(gameObject, sceneId, knownObjects[objectId]);
                if (changed != null) Add(steps, sceneId, changed);
                created.Add(SessionId.Of(gameObject));
                return;
            }
            ObjectSnapshot snapshot = CaptureSnapshot(gameObject, sceneId, null, true);
            ApplyOverrides(snapshot, gameObject);
            SetKnown(snapshot);
            created.Add(SessionId.Of(gameObject));
            var change = new ObjectChange
            {
                ObjectId = objectId, Type = ObjectChangeType.Created, After = ToState(snapshot),
                AssetGuids = snapshot.HasAssetManifest ? snapshot.AssetGuids : null
            };
            // Read now, so the next edit is compared with exactly what was created, a delete has the values, and a jump
            // rebuilds the object with them (#196).
            // The end of the operation being committed: a move reported in the next one already changed the live values (#214, #216).
            AddValuesAfter(change, HindsightPropertyValues.GameObjectKey, Store(SessionId.Of(gameObject), ValuesAtEnd(gameObject)), sceneId);
            Component[] components = gameObject.GetComponents<Component>();
            for (int i = 0; i < components.Length; i++)
                if (components[i] != null)
                    AddValuesAfter(change, snapshot.ComponentKeys[i], Store(SessionId.Of(components[i]), ValuesAtEnd(components[i])), sceneId);
            Add(steps, sceneId, change);
        }

        /// <summary>A created object's or added component's values as changes from nothing. Past the step's value budget
        /// they are left out and the scene gets a fresh checkpoint instead.</summary>
        private static void AddValuesAfter(ObjectChange change, string key, Dictionary<string, string> values, string sceneId)
        {
            if (values.Count > valuesLeft) { resync.Add(sceneId); return; }
            valuesLeft -= values.Count;
            foreach (KeyValuePair<string, string> pair in values)
                change.Properties.Add(new PropertyChange
                {
                    Component = key, Path = pair.Key, Before = string.Empty,
                    After = HindsightPropertyValues.ForHistory(pair.Value, GetObjectIdForHistory)
                });
        }

        private static ObjectChange Compare(GameObject gameObject, string sceneId, ObjectSnapshot before)
        {
            ObjectSnapshot after = CaptureSnapshot(gameObject, sceneId, before, false);
            ApplyOverrides(after, gameObject);
            var change = new ObjectChange { ObjectId = before.ObjectId, Type = ObjectChangeType.Changed, Before = ToState(before), After = ToState(after) };

            var kept = new HashSet<SessionId>(after.ComponentIds);
            for (int i = 0; i < before.ComponentIds.Length; i++)
                if (!kept.Contains(before.ComponentIds[i]))
                {
                    change.ComponentsRemoved.Add(before.ComponentKeys[i]);
                    lastValues.Remove(before.ComponentIds[i]);
                }
            var earlier = new HashSet<SessionId>(before.ComponentIds);
            Component[] components = gameObject.GetComponents<Component>();
            bool deep = deepObjects.Contains(SessionId.Of(gameObject));
            SessionId goId = SessionId.Of(gameObject);
            if (deep || dirtyTargets.Contains(goId)) Diff(goId, gameObject, HindsightPropertyValues.GameObjectKey, change);
            // A reparent keeping the world position moves the local values with no report of them (#225): the Transform
            // is compared too, with the known state's values when it was never read.
            bool moved = before.LocalPosition != after.LocalPosition || before.LocalRotation != after.LocalRotation || before.LocalScale != after.LocalScale;
            if (moved && components.Length > 0 && components[0] is Transform transform && !lastValues.ContainsKey(SessionId.Of(transform)))
                Store(SessionId.Of(transform), TransformValues(transform, before));
            for (int i = 0; i < after.ComponentIds.Length; i++)
            {
                SessionId id = after.ComponentIds[i];
                if (id.IsNone) continue;
                if (!earlier.Contains(id))
                {
                    change.ComponentsAdded.Add(after.ComponentKeys[i]);
                    AddValuesAfter(change, after.ComponentKeys[i], Store(id, HindsightPropertyValues.Read(components[i])), sceneId);
                }
                else if (deep || dirtyTargets.Contains(id) || (moved && i == 0)) Diff(id, components[i], after.ComponentKeys[i], change);
            }

            bool references = change.ComponentsAdded.Count > 0 || change.ComponentsRemoved.Count > 0;
            foreach (PropertyChange property in change.Properties)
                if (property.Before.StartsWith("asset:", StringComparison.Ordinal) || property.After.StartsWith("asset:", StringComparison.Ordinal)
                    || property.Before == "null" || property.After == "null") references = true;
            if (references) after.AssetGuids = CollectAssetGuids(gameObject, out after.HasAssetManifest);
            change.AssetGuids = MergeAssetGuids(before, after);
            SetKnown(after);

            if (change.Properties.Count == 0 && !references && SameState(before, after)) return null;
            return change;
        }

        /// <summary>The values the operation being committed ended with: the next one's Undo record of them, or the live ones.</summary>
        private static Dictionary<string, string> ValuesAtEnd(UnityEngine.Object target)
            => overrides.TryGetValue(SessionId.Of(target), out Dictionary<string, string> end) ? end : HindsightPropertyValues.Read(target);

        private static void Diff(SessionId id, UnityEngine.Object target, string key, ObjectChange change)
        {
            Dictionary<string, string> current = ValuesAtEnd(target);
            if (!lastValues.TryGetValue(id, out Dictionary<string, string> last))
            {
                // Nothing recorded to compare with (first seen through a report without old values).
                Store(id, current);
                return;
            }
            foreach (KeyValuePair<string, string> pair in current)
            {
                if (last.TryGetValue(pair.Key, out string old) && string.Equals(old, pair.Value, StringComparison.Ordinal)) continue;
                change.Properties.Add(new PropertyChange
                {
                    Component = key, Path = pair.Key,
                    Before = old == null ? string.Empty : HindsightPropertyValues.ForHistory(old, GetObjectIdForHistory),
                    After = HindsightPropertyValues.ForHistory(pair.Value, GetObjectIdForHistory)
                });
            }
            foreach (KeyValuePair<string, string> pair in last)
                if (!current.ContainsKey(pair.Key))
                    change.Properties.Add(new PropertyChange
                    {
                        Component = key, Path = pair.Key,
                        Before = HindsightPropertyValues.ForHistory(pair.Value, GetObjectIdForHistory), After = string.Empty
                    });
            Store(id, current);
        }

        private static Dictionary<string, string> Values(UnityEngine.Object target)
        {
            SessionId id = SessionId.Of(target);
            if (!lastValues.TryGetValue(id, out Dictionary<string, string> values))
                values = Store(id, HindsightPropertyValues.Read(target));
            return values;
        }

        /// <summary>Records the values last read, with the dirty count they go with, so the dirty check sees only
        /// changes made after them.</summary>
        private static Dictionary<string, string> Store(SessionId id, Dictionary<string, string> values)
        {
            lastValues[id] = values;
            dirtyCounts[id] = SessionId.DirtyCount(id);
            return values;
        }

        /// <summary>A deleted object's values as property changes to nothing, so the preview can rebuild it.</summary>
        private static void AddValues(ObjectChange change, string key, Dictionary<string, string> values)
        {
            if (values.Count > valuesLeft) return;
            valuesLeft -= values.Count;
            foreach (KeyValuePair<string, string> pair in values)
            {
                string value = HindsightPropertyValues.ForHistory(pair.Value, GetObjectIdForHistory);
                change.Properties.Add(new PropertyChange
                {
                    Component = key, Path = pair.Key, Before = value, After = string.Empty
                });
            }
        }

        private static string ParentIdOf(GameObject gameObject, string sceneId)
            => gameObject.transform.parent != null ? GetObjectId(gameObject.transform.parent.gameObject, sceneId) : string.Empty;

        // ---- Scene settings (#194): the active scene's lighting and render settings, as one object per scene.

        private static Func<UnityEngine.Object> SettingsGetter(Type type, string method)
        {
            MethodInfo getter = type?.GetMethod(method, BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic, null, Type.EmptyTypes, null);
            if (getter == null)
            {
                Debug.LogWarning("Hindsight can't record scene lighting changes in Unity " + Application.unityVersion + ": " + method + " is gone. Everything else is recorded.");
                return () => null;
            }
            try { return (Func<UnityEngine.Object>)Delegate.CreateDelegate(typeof(Func<UnityEngine.Object>), getter); }
            catch (ArgumentException) { return () => getter.Invoke(null, null) as UnityEngine.Object; }
        }

        private static bool IsSceneSettings(UnityEngine.Object target) => target is RenderSettings || target is LightmapSettings;

        private static void AddSettings(Dictionary<string, SceneStep> steps)
        {
            Scene scene = SceneManager.GetActiveScene();
            if (!IsCaptureScene(scene)) return;
            var change = new ObjectChange { ObjectId = SceneSettingsId, Type = ObjectChangeType.Changed };
            foreach (UnityEngine.Object settings in new[] { renderSettings(), lightmapSettings() })
                if (settings != null) Diff(SessionId.Of(settings), settings, settings.GetType().FullName, change);
            if (change.Properties.Count == 0) return;
            var guids = new SortedSet<string>(StringComparer.Ordinal);
            foreach (PropertyChange property in change.Properties)
                foreach (string value in new[] { property.Before, property.After })
                    if (value.StartsWith("asset:", StringComparison.Ordinal) && value.Length > 38) guids.Add(value.Substring(6, 32));
            change.AssetGuids = new List<string>(guids).ToArray();
            Add(steps, SceneIdOf(scene), change);
        }

        // ---- The dirty check: changes made without Undo.

        /// <summary>Looks at the watched objects' dirty counts, a few times a second; a count that moved marks its
        /// object as changed. The scene settings are always watched.</summary>
        private static void PollDirty()
        {
            // Not while an operation is being gathered: a change found after it commits is a step of its own anyway.
            // Not in Animation Mode (the Animation window's preview and record, #272): it moves the driven objects' dirty
            // counts every frame, which is no change of the user's; a count that moved is looked at once it ends.
            if (!Active || pending || AnimationMode.InAnimationMode() || EditorApplication.timeSinceStartup < nextPollAt) return;
            nextPollAt = EditorApplication.timeSinceStartup + PollSeconds;
            Timed(() =>
            {
                var selected = SessionId.Selected;
                for (int i = 0; i < selected.Length && i < SelectionWarmLimit; i++) CheckObject(selected[i]);
                // By index: a check can commit the previous operation, which updates the recent list.
                for (int i = 0; i < recent.Count; i++) CheckObject(recent[i]);
                UnityEngine.Object settings = renderSettings();
                if (settings != null) CheckDirty(SessionId.Of(settings));
                settings = lightmapSettings();
                if (settings != null) CheckDirty(SessionId.Of(settings));
            });
        }

        /// <summary>The dirty check on every object whose values were read, not only the watched ones: before a jump, so a
        /// change made without Undo on an object nothing watches any more is a step first (the review on #173, problem
        /// 10). shortcut: an object never read since its scene was adopted has no count to compare, so it is skipped
        /// (reading every one costs 2 s on 5,000 objects); read them at adoption if that case matters.</summary>
        internal static void CheckEveryObject()
        {
            if (!Active) return;
            Timed(() =>
            {
                foreach (SessionId id in new List<SessionId>(objectIds.Keys))
                {
                    if (dirtyCounts.ContainsKey(id)) CheckDirty(id);
                    if (objectIds.TryGetValue(id, out string objectId) && knownObjects.TryGetValue(objectId, out ObjectSnapshot snapshot))
                        foreach (SessionId component in snapshot.ComponentIds)
                            if (!component.IsNone && dirtyCounts.ContainsKey(component)) CheckDirty(component);
                }
            });
        }

        private static void CheckObject(SessionId id)
        {
            CheckDirty(id);
            if (objectIds.TryGetValue(id, out string objectId) && knownObjects.TryGetValue(objectId, out ObjectSnapshot snapshot))
                foreach (SessionId component in snapshot.ComponentIds)
                    if (!component.IsNone) CheckDirty(component);
        }

        private static void CheckDirty(SessionId id)
        {
            int count = SessionId.DirtyCount(id);
            bool seen = dirtyCounts.TryGetValue(id, out int known);
            if (seen && known == count) return;
            dirtyCounts[id] = count;
            UnityEngine.Object target = SessionId.Find(id);
            // Scene objects and settings only: a selected asset is the asset history's (#195).
            if (target == null || !(IsSceneSettings(target) || (OwnerOf(target) is GameObject owner && IsCaptureScene(owner.scene)))) return;
            // Never read: read its values now, so its next change has something to compare with.
            if (!seen) { Values(target); return; }
            Touch();
            MarkTarget(target);
        }

        /// <summary>Watches the objects a step just recorded, the most recent first.</summary>
        private static void Remember(HashSet<SessionId> ids)
        {
            foreach (SessionId id in ids)
            {
                if (recent.Count > 0 && recent[0] == id) continue;
                recent.Remove(id);
                recent.Insert(0, id);
                if (recent.Count > RecentLimit) recent.RemoveAt(RecentLimit);
            }
        }

        // shortcut: elements an array lost that would fill half of the journal's 4 MiB payload are not recorded, the smaller array is:
        // a payload past it is no step at all (#858). Upgrade when a step can span records (#198).
        private const int LostBytes = 2 << 20;

        private static Dictionary<string, string> ValuesBefore(UnityEngine.Object target, List<PropertyModification> previous, int room)
        {
            Dictionary<string, string> values = HindsightPropertyValues.Read(target);
            var shorter = new List<(string Elements, int Size)>();
            var replaced = new List<(string Path, string Id)>();
            using var serialized = new SerializedObject(target);
            SerializedObject was = null;
            bool longer = false;
            // Elements of one array are of one type, except what managed references hold: one FindProperty, which counts from the first on, serves all.
            bool managed = previous.Exists(m => m.propertyPath.StartsWith(Managed, StringComparison.Ordinal))
                || System.Linq.Enumerable.Any(values.Values, v => v.StartsWith("type:", StringComparison.Ordinal));
            Dictionary<string, List<string>> holders = managed ? Holders(serialized) : null;
            var places = new Dictionary<string, SerializedProperty>(StringComparer.Ordinal);
            foreach (PropertyModification modification in previous)
                foreach (string path in ReadPaths(holders, values, modification.propertyPath))
                {
                    // #822: an array that had more elements gets their places back in a copy that is never applied. From none: Unity does
                    // not report a lost element that was 0 or empty, and a place added after others is a copy of the last one.
                    if (room > 0 && path.EndsWith(".Array.size", StringComparison.Ordinal) && int.TryParse(modification.value, out int had)
                        && (values.TryGetValue(path, out string left) ? int.TryParse(left, out int have) && had > have : longer))
                        longer |= HindsightPropertyValues.TryWrite(was ??= new SerializedObject(target), path, "0", null, out _)
                            && HindsightPropertyValues.TryWrite(was, path, modification.value, null, out _);
                    string place = managed ? path : System.Text.RegularExpressions.Regex.Replace(path, @"\[\d+\]", "[]");
                    if (!places.TryGetValue(place, out SerializedProperty property) || property == null) places[place] = property = serialized.FindProperty(path) ?? was?.FindProperty(path);
                    if (property != null && property.propertyType == SerializedPropertyType.ManagedReference
                        && modification.value != property.managedReferenceId.ToString(CultureInfo.InvariantCulture)) replaced.Add((path, modification.value));
                    if ((longer || values.ContainsKey(path)) && HindsightPropertyValues.TryReadPrevious(property, modification, out string value))
                    {
                        values[path] = value;
                        if (path.EndsWith(".Array.size", StringComparison.Ordinal) && int.TryParse(value, out int size))
                            shorter.Add((path.Substring(0, path.Length - 4) + "data[", size));
                    }
                }
            if (longer) // what Unity did not report is as the new places have it
            {
                foreach (KeyValuePair<string, string> pair in HindsightPropertyValues.Read(was)) if (!values.ContainsKey(pair.Key)) values[pair.Key] = pair.Value;
                Dictionary<string, string> left = HindsightPropertyValues.Read(target);
                foreach (KeyValuePair<string, string> pair in values)
                    if ((!left.TryGetValue(pair.Key, out string value) || value != pair.Value) && room > 0)
                        room -= 60 + target.GetType().FullName.Length + System.Text.Encoding.UTF8.GetByteCount(pair.Key + pair.Value + value);
            }
            was?.Dispose();
            if (longer && room <= 0) return ValuesBefore(target, previous, 0);
            // Before #187's: an object that moved down the list (#784) is still found at its new place.
            Dictionary<string, string> now = replaced.Count == 0 ? null : new Dictionary<string, string>(values, StringComparer.Ordinal);
            // #187: the elements an array grew by were not there before, so the step records their values (a list element's
            // m_Active, say), and a jump forward writes them instead of leaving a new element's defaults.
            if (shorter.Count > 0)
                foreach (string path in new List<string>(values.Keys))
                    foreach ((string elements, int size) in shorter)
                        if (path.StartsWith(elements, StringComparison.Ordinal) && ElementIndex(path, elements.Length) >= size) { values.Remove(path); break; }
            if (replaced.Count == 0) return values;
            // After #187's: the sizes above are those of the object that is there now, not of the one put back.
            foreach ((string path, string id) in replaced) PutBack(holders, values, now, previous, path, id);
            // As Read has them: an object before what is in it, an array's size before its elements.
            return System.Linq.Enumerable.ToDictionary(System.Linq.Enumerable.OrderBy(values, p => p.Key.Length), p => p.Key, p => p.Value, StringComparer.Ordinal);
        }

        private const string Managed = "managedReferences[";

        /// <summary>The paths Read has for one Unity reports: a value inside a managed reference is reported once, by the
        /// object's ID, and read under every field that holds the object. None for a report of the object's type alone.</summary>
        private static List<string> ReadPaths(Dictionary<string, List<string>> holders, Dictionary<string, string> values, string reported)
        {
            if (!reported.StartsWith(Managed, StringComparison.Ordinal)) return new List<string> { reported };
            int end = reported.IndexOf(']');
            string id = end < 0 ? null : reported.Substring(Managed.Length, end - Managed.Length), rest = reported.Substring(end + 1);
            return rest.Length == 0 ? new List<string>() : Holders(holders, values, id).ConvertAll(path => path + rest);
        }

        private static List<string> Holders(Dictionary<string, List<string>> holders, Dictionary<string, string> values, string id)
            => holders == null || !holders.TryGetValue(id, out List<string> paths) ? new List<string>()
                : paths.FindAll(path => values.TryGetValue(path, out string value) && value.StartsWith("type:", StringComparison.Ordinal));

        /// <summary>Every managed reference's ID with the fields that hold it, from one walk.</summary>
        private static Dictionary<string, List<string>> Holders(SerializedObject serialized)
        {
            var holders = new Dictionary<string, List<string>>(StringComparer.Ordinal);
            SerializedProperty at = serialized.GetIterator();
            for (bool enter = true; at.Next(enter);)
            {
                HindsightPropertyValues.ValueOf(at, out enter);
                if (at.propertyType != SerializedPropertyType.ManagedReference) continue;
                string id = at.managedReferenceId.ToString(CultureInfo.InvariantCulture);
                if (!holders.TryGetValue(id, out List<string> paths)) holders[id] = paths = new List<string>();
                paths.Add(at.propertyPath);
            }
            return holders;
        }

        private sealed class Held : ScriptableObject { [SerializeReference] public object value; }

        /// <summary>The object a field held before another took its place: as another field still holds it, or as Unity
        /// reports it when none does. Then its type is made again on an object of our own, to read each value by its field's type.</summary>
        private static void PutBack(Dictionary<string, List<string>> holders, Dictionary<string, string> values, Dictionary<string, string> now, List<PropertyModification> previous, string path, string id)
        {
            bool In(string key, string top) => key == top || key.StartsWith(top + ".", StringComparison.Ordinal);
            foreach (string key in new List<string>(values.Keys)) if (In(key, path)) values.Remove(key);
            if (id == UnityEngine.Serialization.ManagedReferenceUtility.RefIdNull.ToString(CultureInfo.InvariantCulture)) { values[path] = "type:"; return; }
            string from = Holders(holders, now, id).Find(_ => true), root = Managed + id + "]";
            if (from != null) foreach (KeyValuePair<string, string> pair in now) if (In(pair.Key, from)) values[path + pair.Key.Substring(from.Length)] = pair.Value;
            string type = previous.Find(m => m.propertyPath == root)?.value;
            if (from != null || type == null) return;
            values[path] = "type:" + type;
            List<PropertyModification> others = previous.FindAll(m => !m.propertyPath.StartsWith(root, StringComparison.Ordinal)); // no endless loop
            Held held = ScriptableObject.CreateInstance<Held>();
            using (var old = new SerializedObject(held))
                if (HindsightPropertyValues.TryWrite(old, "value", values[path], null, out _) && old.ApplyModifiedPropertiesWithoutUndo())
                    foreach (PropertyModification part in previous.FindAll(m => In(m.propertyPath, root) && m.propertyPath != root))
                    {
                        string rest = part.propertyPath.Substring(root.Length);
                        SerializedProperty property = old.FindProperty("value" + rest);
                        if (property?.propertyType == SerializedPropertyType.ManagedReference) PutBack(holders, values, now, others, path + rest, part.value);
                        else if (HindsightPropertyValues.TryReadPrevious(property, part, out string value)) values[path + rest] = value;
                        if (rest.EndsWith(".Array.size", StringComparison.Ordinal)) HindsightPropertyValues.TryWrite(old, "value" + rest, part.value, null, out _);
                    }
            UnityEngine.Object.DestroyImmediate(held);
        }

        private static int ElementIndex(string path, int from)
        {
            int end = path.IndexOf(']', from);
            return end > from && int.TryParse(path.Substring(from, end - from), out int index) ? index : -1;
        }

        /// <summary>The previous operation ends with the values its successor's Undo record says were there.</summary>
        private static void ApplyOverrides(ObjectSnapshot snapshot, GameObject gameObject)
        {
            if (overrides.TryGetValue(SessionId.Of(gameObject.transform), out Dictionary<string, string> t))
            {
                snapshot.LocalPosition = new Vector3(F(t, "m_LocalPosition.x"), F(t, "m_LocalPosition.y"), F(t, "m_LocalPosition.z"));
                snapshot.LocalRotation = new Quaternion(F(t, "m_LocalRotation.x"), F(t, "m_LocalRotation.y"), F(t, "m_LocalRotation.z"), F(t, "m_LocalRotation.w"));
                snapshot.LocalScale = new Vector3(F(t, "m_LocalScale.x"), F(t, "m_LocalScale.y"), F(t, "m_LocalScale.z"));
            }
            if (overrides.TryGetValue(SessionId.Of(gameObject), out Dictionary<string, string> g))
            {
                if (g.TryGetValue("m_Name", out string name)) snapshot.Name = HindsightPropertyValues.ForHistory(name, null); // the name without its mark (#661)
                if (g.TryGetValue("m_IsActive", out string active)) snapshot.Active = active == "1";
            }
        }

        /// <summary>The Transform's values now, with the local position, rotation and scale of <paramref name="known"/>.</summary>
        private static Dictionary<string, string> TransformValues(Transform transform, ObjectSnapshot known)
        {
            Dictionary<string, string> values = HindsightPropertyValues.Read(transform);
            void Set(string path, float value)
            {
                if (values.ContainsKey(path)) values[path] = value.ToString("R", CultureInfo.InvariantCulture);
            }
            for (int i = 0; i < 3; i++)
            {
                string axis = "xyz".Substring(i, 1);
                Set("m_LocalPosition." + axis, known.LocalPosition[i]);
                Set("m_LocalScale." + axis, known.LocalScale[i]);
            }
            for (int i = 0; i < 4; i++) Set("m_LocalRotation." + "xyzw".Substring(i, 1), known.LocalRotation[i]);
            return values;
        }

        private static float F(Dictionary<string, string> values, string path)
            => values.TryGetValue(path, out string text) && float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out float value) ? value : 0f;

        private static void Add(Dictionary<string, SceneStep> steps, string sceneId, ObjectChange change) => Step(steps, sceneId).Objects.Add(change);

        private static SceneStep Step(Dictionary<string, SceneStep> steps, string sceneId)
        {
            if (!steps.TryGetValue(sceneId, out SceneStep step)) steps[sceneId] = step = new SceneStep { SceneId = sceneId };
            return step;
        }

        private static void ForgetValues(ObjectSnapshot snapshot)
        {
            lastValues.Remove(snapshot.InstanceId);
            foreach (SessionId id in snapshot.ComponentIds) lastValues.Remove(id);
        }

        private static GameObject OwnerOf(UnityEngine.Object target)
            => target as GameObject ?? (target as Component)?.gameObject;

        private static void WalkIds(Transform transform, string sceneId, string parentId, Action<GameObject, string, string> visit)
        {
            GameObject gameObject = transform.gameObject;
            if ((gameObject.hideFlags & HideFlags.HideInHierarchy) != 0) return;
            string objectId = GetObjectId(gameObject, sceneId);
            visit(gameObject, objectId, parentId);
            for (int i = 0; i < transform.childCount; i++) WalkIds(transform.GetChild(i), sceneId, objectId, visit);
        }

        /// <summary>Below a hidden object or hidden itself, and never recorded: only an object reported as made there is a new one (#928).</summary>
        private static bool PassedBy(GameObject g) => g != null && Hidden(g.transform) && !(objectIds.TryGetValue(SessionId.Of(g), out string id) && knownObjects.ContainsKey(id));
        private static bool Hidden(Transform t) => t != null && ((t.gameObject.hideFlags & HideFlags.HideInHierarchy) != 0 || Hidden(t.parent));

        private static void Walk(Transform transform, Action<GameObject> visit)
        {
            if (transform == null || (transform.gameObject.hideFlags & HideFlags.HideInHierarchy) != 0) return;
            visit(transform.gameObject);
            for (int i = 0; i < transform.childCount; i++) Walk(transform.GetChild(i), visit);
        }

        private static void Timed(Action action)
        {
            bool outer = !recorderClock.IsRunning;
            if (outer) recorderClock.Start();
            try { action(); }
            catch (Exception exception) { ReportCaptureError(exception); }
            finally { if (outer) recorderClock.Stop(); }
        }

        // ---- Snapshots, IDs and asset manifests (as the baseline recorded them).

        private static ObjectSnapshot CaptureSnapshot(GameObject gameObject, string sceneId, ObjectSnapshot previous, bool includeAssets)
        {
            Transform transform = gameObject.transform;
            Component[] components = gameObject.GetComponents<Component>();
            var types = new string[components.Length];
            var ids = new SessionId[components.Length];
            var keys = new string[components.Length];
            var seen = new Dictionary<string, int>(StringComparer.Ordinal);
            for (int i = 0; i < components.Length; i++)
            {
                Component component = components[i];
                types[i] = component == null ? "<missing>" : component.GetType().FullName;
                ids[i] = component == null ? default : SessionId.Of(component);
                seen.TryGetValue(types[i], out int index);
                seen[types[i]] = index + 1;
                keys[i] = types[i] + "#" + index.ToString(CultureInfo.InvariantCulture);
            }

            string[] assetGuids = previous != null ? previous.AssetGuids : null;
            bool hasAssetManifest = previous != null && previous.HasAssetManifest;
            if (includeAssets) assetGuids = CollectAssetGuids(gameObject, out hasAssetManifest);

            return new ObjectSnapshot
            {
                Target = gameObject,
                InstanceId = SessionId.Of(gameObject),
                SceneHandle = SessionId.Of(gameObject.scene),
                SceneId = sceneId,
                ObjectId = GetObjectId(gameObject, sceneId),
                Name = gameObject.name,
                ParentId = transform.parent != null ? GetObjectId(transform.parent.gameObject, sceneId) : string.Empty,
                SiblingIndex = transform.GetSiblingIndex(),
                Active = gameObject.activeSelf,
                LocalPosition = transform.localPosition,
                LocalRotation = transform.localRotation,
                LocalScale = transform.localScale,
                ComponentTypes = types,
                ComponentIds = ids,
                ComponentKeys = keys,
                AssetGuids = assetGuids,
                HasAssetManifest = hasAssetManifest
            };
        }

        /// <summary>For tests: how many objects were scanned for their assets in this domain (#199, U033).</summary>
        internal static int AssetScans;

        /// <summary>For tests: the asset manifest a scan of the object finds, or null when it is incomplete.</summary>
        internal static string[] ScanAssetGuids(GameObject gameObject)
        {
            string[] guids = CollectAssetGuids(gameObject, out bool complete);
            return complete ? guids : null;
        }

        private static string[] CollectAssetGuids(GameObject gameObject, out bool complete)
        {
            AssetScans++;
            complete = true;
            try
            {
                var assetPaths = new HashSet<string>(StringComparer.Ordinal);
                string prefabPath = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(gameObject);
                if (!string.IsNullOrEmpty(prefabPath)) assetPaths.Add(prefabPath);

                foreach (Component component in gameObject.GetComponents<Component>())
                {
                    if (component == null) { complete = false; continue; }
                    var serialized = new SerializedObject(component);
                    SerializedProperty property = serialized.GetIterator();
                    while (property.Next(true))
                    {
                        if (property.propertyType != SerializedPropertyType.ObjectReference
                            || property.objectReferenceValue == null) continue;
                        string path = AssetDatabase.GetAssetPath(property.objectReferenceValue);
                        if (!string.IsNullOrEmpty(path)) assetPaths.Add(path);
                    }
                }
                string[] guids = DependencyGuids(assetPaths);
                if (guids == null) complete = false;
                return guids;
            }
            catch
            {
                complete = false;
                return null;
            }
        }

        /// <summary>What <see cref="CollectAssetGuids"/> finds, from the object's recorded values instead of a scan (#199, U033):
        /// the assets its components reference (a scan's m_CorrespondingSourceObject, which values leave out, from Unity's
        /// prefab link) and its prefab, with everything they depend on.</summary>
        private static string[] AssetGuidsOf(GameObject gameObject, ObjectSnapshot snapshot, RecordedObject recorded, out bool complete)
        {
            complete = Array.IndexOf(snapshot.ComponentTypes, "<missing>") < 0;
            try
            {
                var assetPaths = new HashSet<string>(StringComparer.Ordinal);
                string prefabPath = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(gameObject);
                if (!string.IsNullOrEmpty(prefabPath))
                {
                    assetPaths.Add(prefabPath);
                    foreach (Component component in gameObject.GetComponents<Component>())
                    {
                        UnityEngine.Object source = component != null ? PrefabUtility.GetCorrespondingObjectFromSource(component) : null;
                        string path = source != null ? AssetDatabase.GetAssetPath(source) : null;
                        if (!string.IsNullOrEmpty(path)) assetPaths.Add(path);
                    }
                }
                foreach (string value in recorded.ComponentAssetValues())
                {
                    int end = value.IndexOf(':', 6); // asset:<guid>:<file ID>:<name>
                    string path = end > 6 ? AssetDatabase.GUIDToAssetPath(value.Substring(6, end - 6)) : null;
                    if (!string.IsNullOrEmpty(path)) assetPaths.Add(path);
                }
                string[] guids = DependencyGuids(assetPaths);
                if (guids == null) complete = false;
                return guids;
            }
            catch
            {
                complete = false;
                return null;
            }
        }

        /// <summary>Every asset the paths are or depend on, as sorted GUIDs; null past 1,024.</summary>
        private static string[] DependencyGuids(HashSet<string> assetPaths)
        {
            var guids = new SortedSet<string>(StringComparer.Ordinal);
            foreach (string path in assetPaths)
            {
                if (!assetDependencyCache.TryGetValue(path, out string[] dependencies))
                {
                    var dependencyGuids = new SortedSet<string>(StringComparer.Ordinal);
                    foreach (string dependency in AssetDatabase.GetDependencies(path, true))
                    {
                        string guid = AssetDatabase.AssetPathToGUID(dependency);
                        if (Guid.TryParseExact(guid, "N", out Guid parsed) && parsed != Guid.Empty)
                            dependencyGuids.Add(parsed.ToString("N"));
                    }
                    dependencies = new List<string>(dependencyGuids).ToArray();
                    assetDependencyCache[path] = dependencies;
                }
                foreach (string guid in dependencies)
                {
                    guids.Add(guid);
                    if (guids.Count > 1024) return null;
                }
            }
            return new List<string>(guids).ToArray();
        }

        private static string SceneIdOf(Scene scene)
            => knownSceneIds.TryGetValue(SessionId.Of(scene), out string sceneId) ? sceneId : GetSceneId(scene);

        private static string GetSceneId(Scene scene)
        {
            if (!string.IsNullOrEmpty(scene.path))
            {
                string guid = AssetDatabase.AssetPathToGUID(scene.path);
                if (Guid.TryParseExact(guid, "N", out Guid parsed) && parsed != Guid.Empty)
                    return parsed.ToString("N");
            }

            // Every untitled scene's name is empty, so an unsaved one is keyed by its handle, which Unity keeps for the
            // session (domain reloads too) and through its first save, which moves this ID's history to the saved scene (#178, #522).
            string sceneKey = !string.IsNullOrEmpty(scene.path) ? scene.path : "handle:" + SessionId.Of(scene);
            string key = "Hindsight.SceneSession." + sceneKey;
            string sessionId = SessionState.GetString(key, string.Empty);
            if (string.IsNullOrEmpty(sessionId))
            {
                sessionId = Guid.NewGuid().ToString("N");
                SessionState.SetString(key, sessionId);
            }
            return "session:" + sessionId;
        }

        /// <summary>The history ID of an object, kept per instance until its scene gets a new baseline, so the
        /// slow GlobalObjectId lookup runs once per object.</summary>
        private static string GetObjectId(GameObject gameObject, string sceneId)
        {
            SessionId instanceId = SessionId.Of(gameObject);
            if (objectIds.TryGetValue(instanceId, out string cached)) return cached;
            string objectId = ResolveObjectId(gameObject, sceneId, instanceId);
            objectIds[instanceId] = objectId;
            return objectId;
        }

        private static string ResolveObjectId(GameObject gameObject, string sceneId, SessionId instanceId)
        {
            string restored = SessionState.GetString(RestoredKey + instanceId, string.Empty);
            if (restored.Length > 0) { restoredObjects[instanceId] = restored; return restored; }
            if (!string.IsNullOrEmpty(gameObject.scene.path))
            {
                GlobalObjectId globalId = GlobalObjectId.GetGlobalObjectIdSlow(gameObject);
                string assetGuid = globalId.assetGUID.ToString();
                if (globalId.identifierType == 2 && globalId.targetObjectId != 0
                    && !string.IsNullOrEmpty(assetGuid)
                    && assetGuid != "00000000000000000000000000000000")
                {
                    ephemeralIdentities.Remove(instanceId);
                    string own = globalId.ToString();
                    return ((StepWriter ?? defaultWriter) as EngineStepWriter)?.AliasOf(own) ?? own;
                }
            }

            if (ephemeralIdentities.TryGetValue(instanceId, out EphemeralIdentity existing)
                && ReferenceEquals(existing.Target, gameObject)) return existing.Id;

            string key = "Hindsight.ObjectSession." + sceneId + "." + instanceId;
            string objectId = SessionState.GetString(key, string.Empty);
            if (ephemeralIdentities.TryGetValue(instanceId, out EphemeralIdentity collision)
                && !ReferenceEquals(collision.Target, gameObject)) objectId = string.Empty;
            if (string.IsNullOrEmpty(objectId))
            {
                objectId = "session-object:" + Guid.NewGuid().ToString("N");
                SessionState.SetString(key, objectId);
            }
            if (!EditorApplication.isPlaying) ephemeralIdentities[instanceId] = new EphemeralIdentity(gameObject, objectId);
            return objectId;
        }

        private static bool SameState(ObjectSnapshot left, ObjectSnapshot right)
        {
            if (!string.Equals(left.ParentId, right.ParentId, StringComparison.Ordinal)
                || left.SiblingIndex != right.SiblingIndex
                || !string.Equals(left.Name, right.Name, StringComparison.Ordinal)
                || left.Active != right.Active
                || left.LocalPosition != right.LocalPosition
                || left.LocalRotation != right.LocalRotation
                || left.LocalScale != right.LocalScale
                || left.ComponentTypes.Length != right.ComponentTypes.Length) return false;
            for (int i = 0; i < left.ComponentTypes.Length; i++)
                if (!string.Equals(left.ComponentTypes[i], right.ComponentTypes[i], StringComparison.Ordinal)) return false;
            return true;
        }

        private static string[] MergeAssetGuids(ObjectSnapshot before, ObjectSnapshot after)
        {
            if ((before != null && !before.HasAssetManifest) || (after != null && !after.HasAssetManifest)) return null;
            var guids = new SortedSet<string>(StringComparer.Ordinal);
            if (before != null) foreach (string guid in before.AssetGuids) guids.Add(guid);
            if (after != null) foreach (string guid in after.AssetGuids) guids.Add(guid);
            if (guids.Count > 1024) return null;
            return new List<string>(guids).ToArray();
        }

        private static SceneObjectState ToState(ObjectSnapshot snapshot)
            => new SceneObjectState
            {
                name = snapshot.Name,
                parentId = snapshot.ParentId,
                siblingIndex = snapshot.SiblingIndex,
                active = snapshot.Active,
                localPosition = snapshot.LocalPosition,
                localRotation = snapshot.LocalRotation,
                localScale = snapshot.LocalScale,
                componentTypes = snapshot.ComponentTypes
            };

        // ---- Journal plumbing.

        /// <summary>A step is in the engine journal and on the timeline: tell the overlay and windows.</summary>
        private static void OnStepWritten(HistoryRecord record)
        {
            RecordCaptured?.Invoke(record);
            NotifyStatusChanged();
            HistoryChanged?.Invoke();
        }

        private static readonly HashSet<string> said = new HashSet<string>(StringComparer.Ordinal);

        /// <summary>A step that can't be made is said, and the next change is recorded as always (#858). Only a history
        /// that can't be written stops the recording.</summary>
        internal static void ReportCaptureError(Exception exception, string what = null, bool written = false, bool inScene = true)
        {
            if (StopsRecording(exception)) captureError = exception;
            string message = captureError != null ? "Hindsight scene capture failed: " + exception.Message
                : written ? "Hindsight recorded " + what + ", but an error came after it: " + exception.Message
                : "Hindsight could not record " + (what ?? "a change") + " (" + exception.Message + "). It is not on the timeline; the next change is recorded as always."
                    + (what != null && inScene ? " Until then, going to another step takes it out of the scene, and only Undo brings it back." : "");
            if (what != null || said.Add(Undo.GetCurrentGroup() + message)) Debug.LogError(message); // once for each thing the user did, not at every frame
            NotifyStatusChanged();
        }

        private static bool StopsRecording(Exception exception) => exception is IOException || exception is UnauthorizedAccessException || exception is ObjectDisposedException;

        /// <summary>One object that can't be read doesn't take the others' changes with it: it is known as it is now.</summary>
        private static void Take(GameObject gameObject, Action read)
        {
            try { read(); }
            catch (Exception exception)
            {
                ReportCaptureError(new InvalidOperationException(exception.Message, exception), "a change of " + gameObject.name); // never the history's own error
                string sceneId = SceneIdOf(gameObject.scene);
                SetKnown(CaptureSnapshot(gameObject, sceneId, null, false));
                Refuse(sceneId, new[] { GetObjectId(gameObject, sceneId) });
            }
        }

        private static void NotifyStatusChanged() => StatusChanged?.Invoke();

        private static void Shutdown()
        {
            EditorApplication.delayCall -= Configure;
            EditorApplication.quitting -= Shutdown;
            AssemblyReloadEvents.beforeAssemblyReload -= Shutdown;
            HindsightSettings.Changed -= Configure;
            StopCapture();
        }

        private static void StopCapture()
        {
            if (initialized && LastError == null) CommitPending();
            ObjectChangeEvents.changesPublished -= OnChangesPublished;
            Undo.postprocessModifications -= OnPostprocessModifications;
            Undo.undoRedoEvent -= OnUndoRedo;
            EditorApplication.hierarchyChanged -= OnHierarchyChanged;
            Selection.selectionChanged -= OnSelectionChanged;
            EditorApplication.update -= PollDirty;
            EditorSceneManager.newSceneCreated -= OnNewScene;
            SceneTemplateService.newSceneTemplateInstantiated -= OnNewFromTemplate;
            EditorSceneManager.sceneOpened -= OnSceneOpened;
            EditorSceneManager.sceneClosing -= OnSceneClosing;
            EditorSceneManager.sceneClosed -= OnSceneClosed;
            EditorApplication.update -= CompactWhenIdle;
            EditorApplication.playModeStateChanged -= OnPlayModeStateChanged;
            EditorApplication.update -= CommitWhenSettled;
            updateSubscribed = false;
            pending = false;
            initialized = false;

            defaultWriter?.Dispose();
            defaultWriter = null;
            snapshot = null;
            knownObjects.Clear();
            knownSceneIds.Clear();
            knownRootCounts.Clear();
            objectIds.Clear();
            ephemeralIdentities.Clear();
            lastValues.Clear();
            dirtyObjects.Clear();
            dirtyTargets.Clear();
            deepObjects.Clear();
            createdRoots.Clear();
            overrides.Clear();
            destroyedRoots.Clear();
            restructuredRoots.Clear();
            childrenOf.Clear();
            dirtyCounts.Clear();
            hierarchyCounts.Clear();
            recent.Clear();
            leftOut.Clear();
            settingsDirty = false;
            NotifyStatusChanged();
            CaptureSessionChanged?.Invoke();
            HistoryChanged?.Invoke();
        }

        private sealed class ObjectSnapshot
        {
            public GameObject Target;
            public SessionId InstanceId;
            public SessionId SceneHandle;
            public string SceneId;
            public string ObjectId;
            public string Name;
            public string ParentId;
            public int SiblingIndex;
            public bool Active;
            public Vector3 LocalPosition;
            public Quaternion LocalRotation;
            public Vector3 LocalScale;
            public string[] ComponentTypes;
            public SessionId[] ComponentIds;
            public string[] ComponentKeys;
            public string[] AssetGuids;
            public bool HasAssetManifest;
        }

        private sealed class EphemeralIdentity
        {
            public readonly GameObject Target;
            public readonly string Id;
            public EphemeralIdentity(GameObject target, string id) { Target = target; Id = id; }
        }

        internal static void InvalidateAssetDependencyCache() => assetDependencyCache.Clear();
    }

    internal sealed class HindsightAssetDependencyCachePostprocessor : AssetPostprocessor
    {
        private static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
        {
            if (imported.Length > 0 || deleted.Length > 0 || moved.Length > 0)
                HindsightSceneCapture.InvalidateAssetDependencyCache();
        }
    }
}
