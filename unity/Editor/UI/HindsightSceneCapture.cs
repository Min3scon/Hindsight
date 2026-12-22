using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using Hindsight.Data;
using UnityEditor;
using UnityEditor.SceneManagement;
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
        /// <summary>The object ID of a scene's lighting and render settings in a step.</summary>
        public const string SceneSettingsId = "scene-settings";
        /// <summary>The names of the one step a scene gets when capture adopts it and it differs from the recorded state at
        /// its position (#269): changed while Record was off, or outside Hindsight (a git pull, another tool, a session
        /// without Hindsight). The Blender add-on's labels.</summary>
        public const string ChangesWhileOff = "Changes While Off", ChangesOutside = "Changes Outside Hindsight";

        // The last recorded state.
        private static readonly Dictionary<(SessionId scene, string id), ObjectSnapshot> knownObjects = new Dictionary<(SessionId scene, string id), ObjectSnapshot>(); // two open scenes can hold the same ID (#367)
        private static readonly Dictionary<SessionId, ObjectSnapshot> knownInstances = new Dictionary<SessionId, ObjectSnapshot>();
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
        private static readonly HashSet<SessionId> rootScenes = new HashSet<SessionId>();
        // Values at the end of the previous operation for targets the next one had already changed when it began.
        private static readonly Dictionary<SessionId, Dictionary<string, string>> overrides = new Dictionary<SessionId, Dictionary<string, string>>();
        // Objects whose known subtree may hold destroyed objects, and scenes whose known roots may.
        private static readonly HashSet<SessionId> destroyedRoots = new HashSet<SessionId>();
        private static readonly HashSet<SessionId> restructuredRoots = new HashSet<SessionId>();
        // Known objects by parent ("root:<scene handle>" for roots), so a delete looks at its subtree only.
        private static readonly Dictionary<(SessionId scene, string parent), HashSet<string>> childrenOf = new Dictionary<(SessionId scene, string parent), HashSet<string>>();
        // Changes made without Undo (#194): Unity reports none, but counts each object's changes (its dirty count).
        // The selected and recently changed objects and the scene settings are watched; a root whose transform count
        // moved is walked for objects added, removed or moved below it.
        private static readonly Dictionary<SessionId, int> dirtyCounts = new Dictionary<SessionId, int>();
        // Objects a jump wrote, with their dirty counts then: Unity reports those writes next update (#179).
        private static readonly Dictionary<SessionId, int> adoptedCounts = new Dictionary<SessionId, int>();
        private static readonly Dictionary<SessionId, int> hierarchyCounts = new Dictionary<SessionId, int>();
        private static readonly List<SessionId> recent = new List<SessionId>();
        private static readonly HashSet<SessionId> walkedRoots = new HashSet<SessionId>();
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
        // Per scene the objects named by the steps it moved over.
        private static int undoGroup;
        private static readonly Dictionary<string, HashSet<string>> undoCrossed = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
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

        /// <summary>An error keeps the recorder off: a changed asset is remembered for the catch-up step (#411).</summary>
        internal static bool OffAfterError => retryAt > 0 && !IsRecording && !HindsightTimelineReplay.IsPreviewing && !Suspended
            && !PlayModeChanging && !EditorApplication.isPlayingOrWillChangePlaymode;

        /// <summary>An asset changed (#195): it joins the current operation's step. False when nothing is being recorded.</summary>
        internal static bool AssetChanged()
        {
            if (!Active) return OffAfterError;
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

        /// <summary>A history file arrived or changed: what was read before is read again (not while recording).</summary>
        internal static void FileImported()
        {
            if (snapshot == null) return;
            snapshot = null;
            HistoryChanged?.Invoke();
        }

        /// <summary>Deleted assets (#198): the engine journal's and every .hindsight file's steps that hold them keep
        /// only their identity. A deleted scene's own history stays, for when the scene comes back (#310).</summary>
        public static void PurgeAssets(IEnumerable<string> assetGuids)
        {
            string[] files = Directory.GetFiles(Application.dataPath, "*." + HindsightFile.Extension, SearchOption.AllDirectories);
            if (defaultWriter == null && files.Length == 0 && !File.Exists(EngineJournalPath)) return; // no history: nothing to open or create
            EngineStepWriter temporary = null;
            try
            {
                EngineStepWriter writer = defaultWriter ?? (temporary = new EngineStepWriter(EngineJournalPath));
                // shortcut: reads every scene's file on each deletion; an asset list in the index part would skip most.
                var copies = new List<string>();
                foreach (string file in files)
                {
                    string scene = "Assets" + Path.ChangeExtension(file, ".unity").Substring(Application.dataPath.Length).Replace('\\', '/');
                    string id = AssetDatabase.AssetPathToGUID(scene, AssetPathToGUIDOptions.OnlyExistingAssets);
                    if (string.IsNullOrEmpty(id) || writer.StepCount(id) == 0) copies.Add(file); // StepCount reads the scene's file
                }
                writer.PurgeAssets(assetGuids);
                foreach (string file in copies)
                    try { EngineStepWriter.PurgeCopy(file, assetGuids); }
                    catch (Exception e) when (e is IOException || e is UnauthorizedAccessException || e is InvalidDataException)
                    {
                        Debug.LogError("Hindsight could not remove deleted assets from " + file + " (" + e.Message + "). It is left as it is.");
                    }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException || e is InvalidDataException)
            {
                Debug.LogError("Hindsight could not remove deleted assets from the history (" + e.Message + "). Their steps stay in the history.");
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
                throw new InvalidOperationException("Hindsight stopped recording after an error. It starts again by itself: clear the history once it records, so that no other scene loses its latest changes.", LastError);

            long? seen = (defaultWriter ?? snapshot)?.FileSeen(sceneId); // the file whose steps the user was asked about
            return WhileStopped(() =>
            {
                snapshot = null;
                if (!File.Exists(EngineJournalPath) && !File.Exists(OldJournalPath)) return 0;
                using (var writer = new EngineStepWriter(EngineJournalPath, null, OldJournalPath))
                {
                    int cleared = writer.ClearScene(sceneId, keepLastSteps, seen);
                    HindsightUndoSteps.instance.Forget(sceneId);
                    return cleared;
                }
            });
        }

        /// <summary>Runs <paramref name="action"/> with the preview ended, capture stopped (what was pending written
        /// first) and no journal open, then records again when Record Everything is on.</summary>
        internal static T WhileStopped<T>(Func<T> action)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            bool resumeRecording = prefs != null && prefs.recordingEnabled;
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            // Deleting or writing a .hindsight file raises projectChanged, and so Configure: a second writer would open the
            // journal in the middle of the action, and record into a file that is then replaced.
            bool outer = configuring;
            configuring = true;
            try
            {
                StopCapture();
                HindsightTimelineReplay.ClearHistoryCache();   // the timeline reopened them when told the capture stopped
                return action();
            }
            finally
            {
                configuring = outer;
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
            // Going in is isPlayingOrWillChangePlaymode's. A Play that a script cancels sends ExitingPlayMode without
            // EnteredPlayMode, and nothing after it (#370).
            EditorApplication.playModeStateChanged += change =>
            {
                SessionState.SetBool(PlayModeChangeKey, change == PlayModeStateChange.EnteredPlayMode || change == PlayModeStateChange.ExitingPlayMode && PlayModeChanging);
                // Without a domain reload (the default from Unity 6000.7) nothing else closes a preview before Play Mode.
                if (change == PlayModeStateChange.ExitingEditMode && HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            };
            HindsightSettings.Changed += Configure;
            EditorApplication.delayCall += Configure;
            AssemblyReloadEvents.beforeAssemblyReload += Shutdown;
            EditorApplication.quitting += Shutdown;
        }

        private static bool configuring, configureAgain;

        // Opening the journal can move steps into a scene's .hindsight file, whose import raises projectChanged and so the
        // settings' Changed: run inside this one, that started capture twice and hooked every event twice (#199).
        internal static void Configure()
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
            if (!shouldRecord) { SessionState.SetBool(RecordOffKey, true); ForgetErrors(); }
            if (shouldRecord == (defaultWriter != null)) return;
            if (!shouldRecord) { StopCapture(); return; }
            if (captureError != null && retryAt > 0) return; // tried again when it is due, not on every project change
            if (HindsightAssetHistory.RecoverMissed()) SessionState.SetBool(RecordErrorKey, true);
            bool missed = SessionState.GetBool(RecordErrorKey, false);
            // Play Mode's scenes are adopted without a step, which would hide what an error missed: after it.
            if (missed && (PlayModeChanging || EditorApplication.isPlayingOrWillChangePlaymode)) { WaitForRetry(EditorApplication.timeSinceStartup); return; }

            try
            {
                // Run the persisted deletion policy before taking a fresh baseline. Otherwise
                // objects that already reference a deleted asset could be recorded as clean.
                AssetHistoryCleanup.ValidatePendingDeletions();
                snapshot = null;
                defaultWriter = new EngineStepWriter(EngineJournalPath, OnStepWritten, OldJournalPath);

                // Play Mode's scenes are no edits: adopted as before, with no step.
                catchUpName = PlayModeChanging || EditorApplication.isPlayingOrWillChangePlaymode ? null
                    : SessionState.GetBool(RecordOffKey, false) ? ChangesWhileOff : missed ? ChangesAfterError : ChangesOutside;
                unreadAtStart = false;
                try { SeedLoadedScenes(); }
                finally { catchUpName = ChangesOutside; }
                SessionState.EraseBool(RecordOffKey);
                if (retryAt == 0) SessionState.EraseBool(RecordErrorKey); // else the catch-up could not read an asset again
                initialized = true;
                ObjectChangeEvents.changesPublished += OnChangesPublished;
                Undo.postprocessModifications += OnPostprocessModifications;
                Undo.undoRedoEvent += OnUndoRedo;
                EditorApplication.hierarchyChanged += OnHierarchyChanged;
                Selection.selectionChanged += OnSelectionChanged;
                EditorApplication.update += PollDirty;
                EditorSceneManager.newSceneCreated += OnNewScene;
                EditorSceneManager.sceneOpened += OnSceneOpened;
                EditorSceneManager.sceneClosing += OnSceneClosing;
                EditorSceneManager.sceneClosed += OnSceneClosed;
                EditorSceneManager.sceneSaving += OnSceneSaving;
                EditorSceneManager.sceneSaved += OnSceneSaved;
                EditorApplication.update += CompactWhenIdle;
                EditorApplication.playModeStateChanged += OnPlayModeStateChanged;
                bool onlyUnread = captureError == null;
                captureError = null;
                // An error that came back before: only a step recorded since proves it is over. An unreadable object: this whole read does.
                if (retryAt == 0 && (failures <= 1 || onlyUnread)) Notice = null;
                NotifyStatusChanged();
                Tell(() => CaptureSessionChanged?.Invoke());
                Tell(() => HistoryChanged?.Invoke());
                if (unreadAtStart) RetryLater(NotEveryObject);
            }
            catch (Exception exception)
            {
                StopCapture();
                captureError = exception;
                Say("Hindsight could not start recording and will try again by itself: " + exception.Message, true);
                RetryLater("Recording could not start and is tried again by itself. What you change until then becomes one step. (" + exception.Message + ")");
            }
        }

        private static bool Active => initialized && LastError == null && !HindsightTimelineReplay.IsPreviewing
            && !Suspended && !EditorApplication.isPlayingOrWillChangePlaymode;

        // ---- Jumps (#179): a restore writes the past into the scene; that is not a user step.

        /// <summary>True while a jump writes into the scene: what Unity reports then is not recorded.</summary>
        public static bool Suspended;
        private const string RestoredKey = "Hindsight.ObjectRestored.";
        // Objects a jump made, by instance: saving turns their own IDs into aliases of the recorded ones.
        private static readonly Dictionary<SessionId, string> restoredObjects = new Dictionary<SessionId, string>();

        /// <summary>The object of <paramref name="scene"/> with this history ID, or null.</summary>
        internal static GameObject FindLive(Scene scene, string objectId)
            => objectId != null && knownObjects.TryGetValue((SessionId.Of(scene), objectId), out ObjectSnapshot known) && !Gone(known) ? known.Target : null;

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
                    if (live && HindsightRecordFilter.Excludes(gameObject)) continue;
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
            KeepId(gameObject, SceneIdOf(gameObject.scene), objectId);
        }

        private const string InstanceKey = "Hindsight.ObjectInstance.";
        /// <summary>An object has an ID per scene it was in (#367), so one moved to another open scene and back is the same
        /// one again. shortcut: linked by instance, so only until its scene is closed; put the link in the step if that matters.</summary>
        internal static void KeepId(GameObject gameObject, string sceneId, string objectId)
        {
            SessionId instanceId = SessionId.Of(gameObject);
            var kept = new List<string> { sceneId, objectId };
            string[] old = SessionState.GetString(RestoredKey + instanceId, string.Empty).Split('\n');
            for (int i = 0; i + 1 < old.Length; i += 2) if (old[i] != sceneId) { kept.Add(old[i]); kept.Add(old[i + 1]); }
            SessionState.SetString(RestoredKey + instanceId, string.Join("\n", kept));
            SessionState.SetString(InstanceKey + sceneId + "\n" + objectId, instanceId.ToString());
        }

        private static string KeptId(SessionId instanceId, string sceneId)
        {
            string[] kept = SessionState.GetString(RestoredKey + instanceId, string.Empty).Split('\n');
            for (int i = 0; i + 1 < kept.Length; i += 2) if (kept[i] == sceneId) return kept[i + 1];
            return null;
        }

        /// <summary>The object that had this ID in <paramref name="scene"/> and is in another open scene now, or null.</summary>
        internal static GameObject FindMoved(Scene scene, string objectId)
        {
            var moved = SessionId.TryParse(SessionState.GetString(InstanceKey + SceneIdOf(scene) + "\n" + objectId, ""), out SessionId instanceId) ? SessionId.Find(instanceId) as GameObject : null;
            return moved != null && moved.scene != scene && IsCaptureScene(moved.scene) ? moved : null;
        }

        /// <summary>Another open scene this object was in, where its ID is free, and that ID.</summary>
        internal static bool FindHome(GameObject gameObject, out Scene home, out string objectId)
        {
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                home = SceneManager.GetSceneAt(i);
                if (home == gameObject.scene || !IsCaptureScene(home)) continue;
                objectId = KeptId(SessionId.Of(gameObject), SceneIdOf(home));
                if (objectId != null && FindLive(home, objectId) == null) return true;
            }
            home = default;
            objectId = null;
            return false;
        }

        /// <summary>Its ID is looked up again: Unity put it back into the scene it was in.</summary>
        internal static void ForgetId(GameObject gameObject) => objectIds.Remove(SessionId.Of(gameObject));

        // Objects a jump took out of another open scene, as that scene knew them.
        private static readonly HashSet<ObjectSnapshot> carriedAway = new HashSet<ObjectSnapshot>();

        /// <summary>A jump in one scene moved objects out of or into other open scenes: a step there, in the jump's Undo group.</summary>
        internal static void RecordCarried(List<(SessionId scene, string id)> left, List<GameObject> arrived, int group, string name)
        {
            if (!Active || left.Count + arrived.Count == 0) return;
            Timed(() =>
            {
                foreach ((SessionId scene, string id) key in left) if (knownObjects.TryGetValue(key, out ObjectSnapshot known) && Gone(known)) carriedAway.Add(known);
                foreach (GameObject gameObject in arrived) createdRoots.Add(SessionId.Of(gameObject));
                pending = true;
                pendingGroup = group;
                pendingSerial = ++operationSerial;
                pendingName = name;
                CommitPending();
                operationSerial++;
            });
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
                    Each(gameObject, () => Values(gameObject));
                    foreach (Component component in gameObject.GetComponents<Component>())
                        if (component != null) Each(component, () => Values(component));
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
                        if (knownObjects.TryGetValue((SessionId.Of(scene), id), out ObjectSnapshot gone)) destroyedRoots.Add(gone.InstanceId);
                    }
                    else if (!knownObjects.ContainsKey((SessionId.Of(scene), id))) createdRoots.Add(SessionId.Of(gameObject));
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

        /// <summary>A jump or its Undo made these objects of <paramref name="scene"/> the recorded state: they become the
        /// known state without a step, and their values are read again when next needed.</summary>
        internal static void Adopt(Scene scene, ICollection<string> ids, Func<string, GameObject> find)
        {
            if (!initialized) return;
            Timed(() =>
            {
                string sceneId = SceneIdOf(scene);
                var live = new Dictionary<string, GameObject>(StringComparer.Ordinal);
                foreach (string id in ids)
                {
                    if (id == SceneSettingsId) continue;
                    GameObject gameObject = find(id);
                    if (gameObject != null) { Bind(gameObject, id); live[id] = gameObject; }
                    else if (knownObjects.TryGetValue((SessionId.Of(scene), id), out ObjectSnapshot old))
                    {
                        ForgetValues(old);
                        RemoveKnown(old);
                        objectIds.Remove(old.InstanceId);
                    }
                }
                var parents = new HashSet<Transform>();
                bool roots = false;
                foreach (KeyValuePair<string, GameObject> pair in live) Each(pair.Value, () =>
                {
                    knownObjects.TryGetValue((SessionId.Of(scene), pair.Key), out ObjectSnapshot old);
                    if (old != null) ForgetValues(old);
                    ObjectSnapshot snapshot = CaptureSnapshot(pair.Value, sceneId, old, old == null);
                    SetKnown(snapshot);
                    ForgetValues(snapshot);
                    adoptedCounts[SessionId.Of(pair.Value)] = EditorUtility.GetDirtyCount(pair.Value);
                    Transform root = pair.Value.transform.root;
                    hierarchyCounts[SessionId.Of(root.gameObject)] = root.hierarchyCount;
                    foreach (SessionId component in snapshot.ComponentIds)
                        if (!component.IsNone) adoptedCounts[component] = SessionId.DirtyCount(component);
                    if (pair.Value.transform.parent != null) parents.Add(pair.Value.transform.parent);
                    else roots = true;
                });
                // Their siblings moved up or down with them: their known indices follow, or they would be a step.
                var siblings = new List<GameObject>();
                foreach (Transform parent in parents) foreach (Transform child in parent) siblings.Add(child.gameObject);
                if (roots || parents.Count < live.Count) siblings.AddRange(scene.GetRootGameObjects());
                foreach (GameObject sibling in siblings)
                {
                    if (!knownInstances.TryGetValue(SessionId.Of(sibling), out ObjectSnapshot known) || live.ContainsKey(known.ObjectId)) continue;
                    known.SiblingIndex = sibling.transform.GetSiblingIndex();
                }
                knownRootCounts[SessionId.Of(scene)] = scene.rootCount;
            });
        }

        private static bool IsCaptureScene(Scene scene)
            => scene.IsValid() && scene.isLoaded && !EditorSceneManager.IsPreviewScene(scene);

        // ---- Baselines: a scene is adopted, without steps, when it is created, opened or saved under a new ID.

        private static void SeedLoadedScenes()
        {
            knownObjects.Clear();
            knownInstances.Clear();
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

        private static void SeedScene(Scene scene)
        {
            string sceneId = GetSceneId(scene);
            knownSceneIds[SessionId.Of(scene)] = sceneId;
            knownRootCounts[SessionId.Of(scene)] = scene.rootCount;
            // The one whole-scene read: the first checkpoint (#196); later ones come from the steps, not the scene. A scene
            // opened as its file was when last saved or opened is the state kept there, so it isn't read (#199, U032).
            SceneState state = null;
            if ((StepWriter ?? defaultWriter) is ISceneCheckpointWriter checkpoints)
            {
                // The fingerprint sits in front of #269's compare, but only describes a scene as loaded: edits made while
                // Record was off without Undo leave it clean, so then it is read and compared.
                string file = catchUpName != ChangesWhileOff && catchUpName != ChangesAfterError && !scene.isDirty && !string.IsNullOrEmpty(scene.path) ? SceneFileFingerprint(scene.path) : null;
                state = checkpoints.Reopened(sceneId, file);
                if (state == null)
                {
                    sceneReads.TryGetValue(sceneId, out int reads);
                    sceneReads[sceneId] = reads + 1;
                    checkpoints.Baseline(sceneId, state = SceneState.Read(scene, GetObjectIdForHistory), catchUpName, catchUpName != null ? LeftOutIds(scene) : null);
                    if (configuring) unreadAtStart |= state.Unread.Count > 0; else RetryUnread(state);
                    // As its file holds it (opened, or saved under a new ID): opened again after closing without saving, it is here.
                    if (!scene.isDirty && !string.IsNullOrEmpty(scene.path)) checkpoints.Saved(sceneId, opened: true, file: state.Unread.Count > 0 ? null : file);
                }
            }
            // Each object's asset manifest comes from that state's values, not from a second pass over the scene (#199, U033).
            foreach (GameObject root in scene.GetRootGameObjects())
            {
                hierarchyCounts[SessionId.Of(root)] = root.transform.hierarchyCount;
                Walk(root.transform, gameObject => Each(gameObject, () =>
                {
                    if (state == null || !state.Objects.TryGetValue(GetObjectId(gameObject, sceneId), out RecordedObject recorded))
                    {
                        SetKnown(CaptureSnapshot(gameObject, sceneId, null, true));
                        return;
                    }
                    ObjectSnapshot snapshot = CaptureSnapshot(gameObject, sceneId, null, false);
                    snapshot.AssetGuids = AssetGuidsOf(gameObject, snapshot, recorded, out snapshot.HasAssetManifest);
                    SetKnown(snapshot);
                }));
            }
        }

        private static readonly Dictionary<string, int> sceneReads = new Dictionary<string, int>(StringComparer.Ordinal);

        /// <summary>The history IDs of the scene's left-out objects (#271) and of its hidden ones, which never enter a
        /// catch-up step: a history from before may hold hidden objects, and a step that deletes them there would make a
        /// jump before it build them a second time.</summary>
        private static HashSet<string> LeftOutIds(Scene scene)
        {
            var ids = new HashSet<string>(StringComparer.Ordinal);
            void Add(Transform transform, bool hidden)
            {
                hidden |= (transform.gameObject.hideFlags & HideFlags.HideInHierarchy) != 0;
                if (hidden || HindsightRecordFilter.Excludes(transform.gameObject)) ids.Add(GetObjectIdForHistory(transform.gameObject));
                foreach (Transform child in transform) Add(child, hidden);
            }
            foreach (GameObject root in scene.GetRootGameObjects()) Add(root.transform, false);
            return ids.Count > 0 ? ids : null;
        }

        /// <summary>None while something could not be read (#411): the file may hold a change its history lacks, so the next
        /// opening, also in another session, reads the scene and compares.</summary>
        private static string SavedFingerprint(Scene scene) => SessionState.GetBool(RecordErrorKey, false) ? null : SceneFileFingerprint(scene.path);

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

        // A root's parent ID is empty.
        private static (SessionId scene, string parent) ParentKey(ObjectSnapshot snapshot) => (snapshot.SceneHandle, snapshot.ParentId);

        /// <summary>Destroyed, or moved to another scene: its own scene no longer has it.</summary>
        private static bool Gone(ObjectSnapshot snapshot) => snapshot.Target == null || SessionId.Of(snapshot.Target.scene) != snapshot.SceneHandle;

        private static void SetKnown(ObjectSnapshot snapshot)
        {
            if (knownObjects.TryGetValue((snapshot.SceneHandle, snapshot.ObjectId), out ObjectSnapshot old)) RemoveKnown(old);
            knownObjects[(snapshot.SceneHandle, snapshot.ObjectId)] = snapshot;
            knownInstances[snapshot.InstanceId] = snapshot;
            (SessionId, string) key = ParentKey(snapshot);
            if (!childrenOf.TryGetValue(key, out HashSet<string> children))
                childrenOf[key] = children = new HashSet<string>(StringComparer.Ordinal);
            children.Add(snapshot.ObjectId);
        }

        private static void RemoveKnown(ObjectSnapshot snapshot)
        {
            knownObjects.Remove((snapshot.SceneHandle, snapshot.ObjectId));
            if (knownInstances.TryGetValue(snapshot.InstanceId, out ObjectSnapshot known) && known == snapshot) knownInstances.Remove(snapshot.InstanceId);
            Unindex(snapshot);
        }

        private static void Unindex(ObjectSnapshot snapshot)
        {
            (SessionId, string) key = ParentKey(snapshot);
            if (!childrenOf.TryGetValue(key, out HashSet<string> children)) return;
            children.Remove(snapshot.ObjectId);
            if (children.Count == 0) childrenOf.Remove(key);
        }

        /// <summary>The known object of this instance and those under it that their scene no longer has.</summary>
        private static void CollectDestroyedFrom(SessionId instanceId, List<ObjectSnapshot> gone, HashSet<(SessionId, string)> visited, bool throughLive)
        {
            if (!knownInstances.TryGetValue(instanceId, out ObjectSnapshot snapshot) || !visited.Add((snapshot.SceneHandle, snapshot.ObjectId))) return;
            if (Gone(snapshot)) gone.Add(snapshot);
            if (Gone(snapshot) || throughLive) CollectDestroyed((snapshot.SceneHandle, snapshot.ObjectId), gone, visited, throughLive);
        }

        private static void CollectDestroyed((SessionId scene, string parent) key, List<ObjectSnapshot> gone, HashSet<(SessionId, string)> visited, bool throughLive)
        {
            if (!childrenOf.TryGetValue(key, out HashSet<string> children)) return;
            foreach (string childId in children)
            {
                if (!visited.Add((key.scene, childId)) || !knownObjects.TryGetValue((key.scene, childId), out ObjectSnapshot child)) continue;
                if (Gone(child)) gone.Add(child);
                if (Gone(child) || throughLive) CollectDestroyed((key.scene, childId), gone, visited, throughLive);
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
                if (keepIfSameId && knownSceneIds.TryGetValue(SessionId.Of(scene), out string known)
                    && string.Equals(known, GetSceneId(scene), StringComparison.Ordinal))
                {
                    ((StepWriter ?? defaultWriter) as ISceneCheckpointWriter)?.Saved(known, file: SavedFingerprint(scene));
                    WriteAliases(scene, known);
                    return;
                }
                ForgetScene(SessionId.Of(scene));
                SeedScene(scene);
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

        private static void OnSceneOpened(Scene scene, OpenSceneMode mode)
        {
            Rebaseline(scene, false);
            WriteSceneStep(HindsightSceneEvents.Step(HindsightSceneEvents.Opened, GetSceneId(scene), scene, HindsightSceneEvents.ModeName(mode)));
        }

        // A scene's ID, name and path before a save, so a save under a new path (a new ID) names where it came from.
        private static readonly Dictionary<SessionId, (SceneEvent before, string target)> savingScenes = new Dictionary<SessionId, (SceneEvent before, string target)>();
        private static void OnSceneSaving(Scene scene, string path)
        {
            if (Active && scene.IsValid()) savingScenes[SessionId.Of(scene)] = (new SceneEvent { sceneId = GetSceneId(scene), name = scene.name, path = scene.path }, path);
        }

        private static void OnSceneSaved(Scene scene)
        {
            bool noted = savingScenes.Remove(SessionId.Of(scene), out (SceneEvent before, string target) saving);
            // SaveScene(..., saveAsCopy: true), as backup tools do: the scene's own file, if it has one, is as old as before.
            if (scene.path.Length == 0 || !string.IsNullOrEmpty(saving.target)
                && !string.Equals(Path.GetFullPath(saving.target), Path.GetFullPath(scene.path), StringComparison.OrdinalIgnoreCase)) return;
            Rebaseline(scene, true);
            if (noted)
            {
                SceneEvent before = saving.before;
                // A plain save changes nothing in the scene; a save under a new path starts the new ID's timeline here.
                string sceneId = GetSceneId(scene);
                if (!string.Equals(sceneId, before.sceneId, StringComparison.Ordinal))
                {
                    // Undo of an older edit changes this scene now, not the one it was saved from: it is a step here.
                    HindsightUndoSteps.instance.Forget(before.sceneId);
                    SceneStep step = HindsightSceneEvents.Step(HindsightSceneEvents.Saved, sceneId, scene);
                    step.Scene.previousSceneId = before.sceneId;
                    step.Scene.previousName = before.name;
                    step.Scene.previousPath = before.path;
                    WriteSceneStep(step);
                    // The file holds the scene as at this step: reopened after closing without saving, it is here (#229).
                    if (Active && !scene.isDirty) ((StepWriter ?? defaultWriter) as ISceneCheckpointWriter)?.Saved(sceneId, opened: true, file: SavedFingerprint(scene));
                }
            }
            if (Active) CompactNow();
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
                catch (Exception exception) { ReportCaptureError(exception); }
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
                Debug.LogWarning("Hindsight could not make its history file smaller: " + EngineJournalPath + " (" + e.Message + "); the file is unchanged.");
            }
            catch (Exception exception) { ReportCaptureError(exception); return; }
            try { if (HindsightHistoryLimits.Apply(defaultWriter) > 0) Tell(() => HistoryChanged?.Invoke()); }   // #273: the step cap and the disk budget
            catch (Exception exception) { ReportCaptureError(exception); }
        }
        // The closing scene's objects still exist: a step still pending is recorded with their values now, not after
        // Unity destroyed them, which recorded nothing or deletes of them (found in #179).
        private static void OnSceneClosing(Scene scene, bool removingScene)
        {
            RetryNow(); // after an error: what it missed goes with the scene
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
            if (change == PlayModeStateChange.ExitingEditMode && initialized && LastError == null) Timed(CommitPending);
        }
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
                    Dictionary<string, string> before = null;
                    Each(pair.Key, () => before = ValuesBefore(pair.Key, pair.Value));
                    if (before == null) continue; // marked below all the same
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
                    if (IsCaptureScene(hierarchy.scene)) { createdRoots.Add(SessionId.Of(hierarchy)); restructuredRoots.Add(SessionId.Of(hierarchy)); }
                    break;
                case ObjectChangeKind.ChangeGameObjectParent:
                    stream.GetChangeGameObjectParentEvent(i, out var parent);
                    if (IsCaptureScene(parent.newScene) && !Adopted(SessionId.Of(parent))) dirtyObjects.Add(SessionId.Of(parent));
                    break;
                case ObjectChangeKind.UpdatePrefabInstances:
                    stream.GetUpdatePrefabInstancesEvent(i, out var prefabs);
                    if (!IsCaptureScene(prefabs.scene)) break;
                    foreach (SessionId id in SessionId.InstancesOf(prefabs)) { createdRoots.Add(id); restructuredRoots.Add(id); }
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
                CommitPending();
                operationSerial++;
                undoSerial = operationSerial;
                // Unity reports what its undo changed in the next frame, sometimes after starting another group.
                undoOpen = true;
                EditorApplication.delayCall += () => EditorApplication.delayCall += CloseUndo;
                undoName = (redo ? "Redo " : "Undo ") + name;
                undoGroup = group;
                undoCrossed.Clear();
                // A jump's group can hold steps of other scenes too: objects it moved between them.
                undoMatched = HindsightUndoSteps.instance.Move(group, redo, (sceneId, step) =>
                {
                    if (!((StepWriter ?? defaultWriter) is EngineStepWriter writer)) return;
                    string branch = writer.BranchOf(sceneId);
                    int from = writer.Position(sceneId), to = redo ? step : step - 1;
                    if (!undoCrossed.TryGetValue(sceneId, out HashSet<string> crossed)) undoCrossed[sceneId] = crossed = new HashSet<string>(StringComparer.Ordinal);
                    crossed.UnionWith(writer.ObjectsBetween(sceneId, branch, from, branch, to));
                    writer.MoveCursor(sceneId, branch, to);
                    HistoryChanged?.Invoke();
                }) > 0 || jump;
            });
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
                RecordKeptByUndo();
            });
        }

        /// <summary>A change made without Undo is a step of its own, or part of one, but Unity's undo leaves it in the scene
        /// while the position moves back over it: what stayed becomes one step at the new position, or the history would
        /// lose it. Every object those steps name is compared: one may be changed both with and without Undo (#394).</summary>
        private static void RecordKeptByUndo()
        {
            if ((StepWriter ?? defaultWriter) is EngineStepWriter writer)
                for (int i = 0; i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (!IsCaptureScene(scene)) continue;
                    string sceneId = SceneIdOf(scene);
                    if (!undoCrossed.TryGetValue(sceneId, out HashSet<string> crossed)) continue;
                    try
                    {
                        SceneStep step = writer.StateNow(sceneId).StepToLive(crossed, id => FindLive(scene, id), GetObjectIdForHistory, LiveValues, sceneId, undoName);
                        if (step.Objects.Count == 0) continue;
                        step.UtcTicks = DateTime.UtcNow.Ticks;
                        writer.Write(step);
                        HindsightUndoSteps.instance.Recorded(undoGroup, sceneId, writer.Position(sceneId));
                    }
                    catch (Exception exception) { ReportCaptureError(exception); }
                }
            undoCrossed.Clear();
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
            foreach (GameObject root in rootBuffer)
            {
                SessionId id = SessionId.Of(root);
                int transforms = root.transform.hierarchyCount;
                if (hierarchyCounts.TryGetValue(id, out int known) && known == transforms) continue;
                hierarchyCounts[id] = transforms;
                Touch();
                walkedRoots.Add(id);
            }
            if (count == scene.rootCount) return;
            Touch();
            knownRootCounts[SessionId.Of(scene)] = scene.rootCount;
            rootScenes.Add(SessionId.Of(scene));
            // Look now, so an object made by the next operation isn't put in this one.
            foreach (GameObject root in rootBuffer)
            {
                SessionId id = SessionId.Of(root);
                if (createdRoots.Contains(id)) continue;
                if (!knownInstances.TryGetValue(id, out ObjectSnapshot snapshot) || Gone(snapshot))
                    createdRoots.Add(id);
            }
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
                    Each(gameObject, () => Values(gameObject));
                    foreach (Component component in gameObject.GetComponents<Component>())
                        if (component != null) Each(component, () => Values(component));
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
            try
            {
                var loaded = new Dictionary<SessionId, Scene>();
                for (int i = 0; i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (IsCaptureScene(scene)) loaded[SessionId.Of(scene)] = scene;
                }

                // Deleted: only under what was reported destroyed or restructured, and the roots of scenes
                // whose root count moved.
                var gone = new List<ObjectSnapshot>(carriedAway);
                var visited = new HashSet<(SessionId, string)>();
                foreach (ObjectSnapshot snapshot in carriedAway) visited.Add((snapshot.SceneHandle, snapshot.ObjectId));
                // These look below live objects, so they go first: the others mark a live object visited without going down.
                foreach (SessionId id in restructuredRoots) CollectDestroyedFrom(id, gone, visited, true);
                foreach (SessionId id in walkedRoots) CollectDestroyedFrom(id, gone, visited, true);
                foreach (SessionId id in destroyedRoots) CollectDestroyedFrom(id, gone, visited, false);
                foreach (SessionId id in dirtyObjects) CollectDestroyedFrom(id, gone, visited, false); // moved to another scene
                foreach (SessionId id in createdRoots) CollectDestroyedFrom(id, gone, visited, false);
                foreach (SessionId handle in rootScenes)
                    if (loaded.ContainsKey(handle))
                        CollectDestroyed((handle, string.Empty), gone, visited, false);
                var moved = new HashSet<SessionId>();
                foreach (ObjectSnapshot snapshot in gone) if (snapshot.Target != null) moved.Add(snapshot.InstanceId);
                foreach (ObjectSnapshot snapshot in gone)
                {
                    RemoveKnown(snapshot);
                    if (snapshot.Target != null)
                    {
                        // In its new scene it is a new object, with an ID of that scene; its children come with it.
                        KeepId(snapshot.Target, snapshot.SceneId, snapshot.ObjectId);
                        objectIds.Remove(snapshot.InstanceId);
                        Transform parent = snapshot.Target.transform.parent;
                        if (carriedAway.Contains(snapshot)) { } // the jump took it in already
                        else if (parent == null || !moved.Contains(SessionId.Of(parent.gameObject))) createdRoots.Add(snapshot.InstanceId);
                    }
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

                var created = new HashSet<SessionId>();
                foreach (SessionId id in createdRoots)
                {
                    var root = SessionId.Find(id) as GameObject;
                    if (root == null || !IsCaptureScene(root.scene)) continue;
                    Walk(root.transform, gameObject => Each(gameObject, () => AddCreated(gameObject, steps, created)));
                }

                // Below a walked root: objects not known yet were added, known ones under a new parent moved.
                foreach (SessionId id in walkedRoots)
                {
                    var root = SessionId.Find(id) as GameObject;
                    if (root == null || !IsCaptureScene(root.scene)) continue;
                    string sceneId = SceneIdOf(root.scene);
                    // U036: the walk hands each object its id and its parent's, so none is looked up again through Unity.
                    WalkIds(root.transform, sceneId, ParentIdOf(root, sceneId), (gameObject, objectId, parentId) =>
                    {
                        if (created.Contains(SessionId.Of(gameObject))) return;
                        if (!knownObjects.TryGetValue((SessionId.Of(root.scene), objectId), out ObjectSnapshot known)) Each(gameObject, () => AddCreated(gameObject, steps, created));
                        else if (known.ParentId != parentId) dirtyObjects.Add(SessionId.Of(gameObject));
                    });
                }

                foreach (SessionId id in dirtyObjects)
                {
                    if (created.Contains(id)) continue;
                    var gameObject = SessionId.Find(id) as GameObject;
                    if (gameObject == null || !IsCaptureScene(gameObject.scene)) continue;
                    if (HindsightRecordFilter.Excludes(gameObject)) { leftOut.Add(id); continue; }
                    Each(gameObject, () =>
                    {
                        string sceneId = SceneIdOf(gameObject.scene);
                        if (!knownObjects.TryGetValue((SessionId.Of(gameObject.scene), GetObjectId(gameObject, sceneId)), out ObjectSnapshot before))
                        {
                            AddCreated(gameObject, steps, created);
                            return;
                        }
                        ObjectChange change = Compare(gameObject, sceneId, before);
                        if (change != null) Add(steps, sceneId, change);
                    });
                }

                if (settingsDirty) Each(null, () => AddSettings(steps));
                var assets = new List<AssetChange>();
                Each(null, () => assets = HindsightAssetHistory.Collect());
                Scene active = SceneManager.GetActiveScene();
                if (assets.Count > 0 && IsCaptureScene(active)) Step(steps, SceneIdOf(active)).Assets.AddRange(assets);
                dirtyObjects.ExceptWith(leftOut); // not watched: a tool rewriting a left-out object would keep the poll busy
                Remember(dirtyObjects);
                Remember(created);
            }
            catch (Exception exception) { ReportCaptureError(exception); }
            finally
            {
                dirtyObjects.Clear();
                dirtyTargets.Clear();
                deepObjects.Clear();
                createdRoots.Clear();
                carriedAway.Clear();
                rootScenes.Clear();
                overrides.Clear();
                destroyedRoots.Clear();
                restructuredRoots.Clear();
                walkedRoots.Clear();
                settingsDirty = false;
            }

            ISceneStepWriter writer = StepWriter ?? defaultWriter;
            long now = DateTime.UtcNow.Ticks;
            bool replay = pendingSerial == undoSerial;
            // Unity's undo or redo of a recorded group (or of a jump): the position moved and the known values are now
            // up to date, so it is no step.
            if (replay && undoMatched) steps.Clear();
            string name = replay ? undoName : Undo.GetCurrentGroup() == pendingGroup ? Undo.GetCurrentGroupName() : pendingName;
            foreach (SceneStep step in steps.Values)
            {
                step.UtcTicks = now;
                step.Name = name;
                try
                {
                    writer?.Write(step);
                    if (!replay && writer is EngineStepWriter engine) HindsightUndoSteps.instance.Recorded(pendingGroup, step.SceneId, engine.Position(step.SceneId));
                }
                catch (Exception exception)
                {
                    HindsightAssetHistory.NotWritten(step.Assets);
                    ReportCaptureError(exception);
                }
            }
            try
            {
                for (int i = 0; resync.Count > 0 && writer is ISceneCheckpointWriter checkpoints && i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (IsCaptureScene(scene) && resync.Contains(SceneIdOf(scene)))
                    {
                        SceneState state = SceneState.Read(scene, GetObjectIdForHistory);
                        checkpoints.Baseline(SceneIdOf(scene), state);
                        RetryUnread(state);
                    }
                }
            }
            catch (Exception exception) { ReportCaptureError(exception); }
            resync.Clear();
        }

        private static void AddCreated(GameObject gameObject, Dictionary<string, SceneStep> steps, HashSet<SessionId> created)
        {
            if (HindsightRecordFilter.Excludes(gameObject)) { leftOut.Add(SessionId.Of(gameObject)); return; }
            string sceneId = SceneIdOf(gameObject.scene);
            string objectId = GetObjectId(gameObject, sceneId);
            if (knownObjects.TryGetValue((SessionId.Of(gameObject.scene), objectId), out ObjectSnapshot before))
            {
                // Under a created or restructured root but already known: compare it like any other.
                if (created.Contains(SessionId.Of(gameObject))) return;
                deepObjects.Add(SessionId.Of(gameObject));
                ObjectChange changed = Compare(gameObject, sceneId, before);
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
            Each(gameObject, () => AddValuesAfter(change, HindsightPropertyValues.GameObjectKey, Store(SessionId.Of(gameObject), ValuesAtEnd(gameObject)), sceneId));
            Component[] components = gameObject.GetComponents<Component>();
            for (int i = 0; i < components.Length; i++)
            {
                Component component = components[i];
                string key = snapshot.ComponentKeys[i];
                if (component != null) Each(component, () => AddValuesAfter(change, key, Store(SessionId.Of(component), ValuesAtEnd(component)), sceneId));
            }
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
                    int n = i;
                    Each(components[n], () => AddValuesAfter(change, after.ComponentKeys[n], Store(id, HindsightPropertyValues.Read(components[n])), sceneId));
                }
                else if (deep || dirtyTargets.Contains(id) || (moved && i == 0))
                {
                    int n = i;
                    Each(components[n], () => Diff(id, components[n], after.ComponentKeys[n], change));
                }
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

        /// <summary>The values as they are now: the last read ones while Unity's dirty count has not moved since.</summary>
        private static Dictionary<string, string> LiveValues(UnityEngine.Object target)
        {
            SessionId id = SessionId.Of(target);
            return lastValues.TryGetValue(id, out Dictionary<string, string> values) && dirtyCounts.TryGetValue(id, out int count)
                && count == SessionId.DirtyCount(id) ? values : HindsightPropertyValues.Read(target);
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
            RetryNow(); // after an error: the jump would write over what it missed
            if (!Active) return;
            Timed(() =>
            {
                foreach (SessionId id in new List<SessionId>(objectIds.Keys))
                {
                    if (dirtyCounts.ContainsKey(id)) CheckDirty(id);
                    if (knownInstances.TryGetValue(id, out ObjectSnapshot snapshot))
                        foreach (SessionId component in snapshot.ComponentIds)
                            if (!component.IsNone && dirtyCounts.ContainsKey(component)) CheckDirty(component);
                }
            });
        }

        private static void CheckObject(SessionId id)
        {
            CheckDirty(id);
            if (knownInstances.TryGetValue(id, out ObjectSnapshot snapshot))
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
            if (!seen) { Each(target, () => Values(target)); return; }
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

        private static Dictionary<string, string> ValuesBefore(UnityEngine.Object target, List<PropertyModification> previous)
        {
            Dictionary<string, string> values = HindsightPropertyValues.Read(target);
            var shorter = new List<(string Elements, int Size)>();
            using (var serialized = new SerializedObject(target))
                foreach (PropertyModification modification in previous)
                    if (values.ContainsKey(modification.propertyPath)
                        && HindsightPropertyValues.TryReadPrevious(serialized, modification, out string value))
                    {
                        values[modification.propertyPath] = value;
                        if (modification.propertyPath.EndsWith(".Array.size", StringComparison.Ordinal) && int.TryParse(value, out int size))
                            shorter.Add((modification.propertyPath.Substring(0, modification.propertyPath.Length - 4) + "data[", size));
                    }
            // #187: the elements an array grew by were not there before, so the step records their values (a list element's
            // m_Active, say), and a jump forward writes them instead of leaving a new element's defaults.
            if (shorter.Count > 0)
                foreach (string path in new List<string>(values.Keys))
                    foreach ((string elements, int size) in shorter)
                        if (path.StartsWith(elements, StringComparison.Ordinal) && ElementIndex(path, elements.Length) >= size) { values.Remove(path); break; }
            return values;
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
                if (g.TryGetValue("m_Name", out string name)) snapshot.Name = name;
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

        private static void Walk(Transform transform, Action<GameObject> visit)
        {
            if (transform == null || (transform.gameObject.hideFlags & HideFlags.HideInHierarchy) != 0) return;
            visit(transform.gameObject);
            for (int i = 0; i < transform.childCount; i++) Walk(transform.GetChild(i), visit);
        }

        internal static void Timed(Action action)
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
            // session (domain reloads too) and through its first save, whose scene-saved step names this ID (#183, #178).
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

        /// <summary>The other live object of the same scene that has this ID, or null.</summary>
        private static GameObject Holder(GameObject gameObject, string objectId)
            => FindLive(gameObject.scene, objectId) is GameObject holder && holder != gameObject ? holder : null;

        private static string ResolveObjectId(GameObject gameObject, string sceneId, SessionId instanceId)
        {
            string kept = KeptId(instanceId, sceneId);
            if (kept != null && Holder(gameObject, kept) == null) return restoredObjects[instanceId] = kept;
            restoredObjects.Remove(instanceId); // its scene was saved under a new name, or it moved to another one: it gets an ID there (#367)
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
                    own = ((StepWriter ?? defaultWriter) as EngineStepWriter)?.AliasOf(own) ?? own;
                    GameObject holder = Holder(gameObject, own);
                    if (holder == null) return own;
                    // Moved here with the local ID of an object of this scene. Saving gives one of the two a new one, Unity
                    // decides which: both keep their history IDs through aliases.
                    Bind(holder, own);
                    Bind(gameObject, "session-object:" + Guid.NewGuid().ToString("N"));
                    return objectIds[instanceId];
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
            ephemeralIdentities[instanceId] = new EphemeralIdentity(gameObject, objectId);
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
            if (initialized && retryAt == 0) Notice = null; // a step of the user's own went in: it works again
            Tell(() => RecordCaptured?.Invoke(record));
            NotifyStatusChanged();
            Tell(() => HistoryChanged?.Invoke());
        }

        private static void ReportCaptureError(Exception exception)
        {
            captureError = exception;
            if (Say("Hindsight stopped recording after an error and will start again by itself: " + exception.Message, true))
                SceneView.lastActiveSceneView?.ShowNotification(new GUIContent("Hindsight stopped recording for a moment: see the Console"), 10);
            RetryLater("Recording stopped after an error and starts again by itself. What you change until then becomes one step. (" + exception.Message + ")");
        }

        private static void NotifyStatusChanged() => Tell(() => StatusChanged?.Invoke());

        // ---- After an error (#411): the recorder starts again by itself from the scene as it is, and what was missed is one
        // step. An error that keeps coming back is tried again less and less often.

        /// <summary>The name of the step that holds what changed while an error kept the recorder from recording it.</summary>
        public const string ChangesAfterError = "Changes After an Error";
        private const string RecordErrorKey = "Hindsight.RecordError"; // kept through a domain reload
        internal static double[] RetrySeconds = { 3, 10, 30, 120, 300 };
        private const int SayLimit = 20;
        private static readonly HashSet<string> said = new HashSet<string>(StringComparer.Ordinal);
        private static int failures;
        private static double failedAt, retryAt, saidAt;
        private static bool unreadAtStart, assetUnread;
        private static readonly HashSet<UnityEngine.Object> unread = new HashSet<UnityEngine.Object>();

        /// <summary>What the Hindsight window says about the last error, until recording works again; null when it does.</summary>
        public static string Notice { get; private set; }

        /// <summary>Reads one object, component or asset: when that fails it alone is left out, until the next catch-up step.</summary>
        private static void Each(UnityEngine.Object target, Action read)
        {
            try { read(); }
            catch (Exception exception) { RetryLater(CouldNotRead(target, exception)); }
        }

        private const string NotEveryObject = "Hindsight could not read every object, so changes to those aren't recorded yet. Everything else is. The Console names them.";

        internal static void RetryUnread(SceneState state)
        {
            if (state.Unread.Count > 0) RetryLater(NotEveryObject);
        }

        internal static string CouldNotRead(UnityEngine.Object target, Exception exception)
        {
            string text = "Hindsight could not read " + (target != null ? "'" + target.name + "'" : "a setting or asset")
                + ", so its latest change isn't recorded yet. Everything else is. (" + exception.Message + ")";
            Say(text, false, target != null ? "read " + target.name : null); // once per object, also when its message changes
            if (target == null) return text;
            unread.Add(target);
            // Its last values are from before Unity's undo: compared with them later, the undo would be a step nobody made.
            if (undoCrossed.Count > 0) lastValues.Remove(SessionId.Of(target));
            return text;
        }

        internal static void AssetNotRead(string path, Exception exception)
        {
            assetUnread = true;
            RetryLater("Hindsight could not read " + path + ", so its latest change isn't recorded yet. Everything else is. (" + exception.Message + ")");
        }

        /// <summary>Objects are all that is missing and not one of them can be read yet: starting again would read every
        /// scene, which is felt, and find nothing new.</summary>
        private static bool NothingNewToRead()
        {
            if (!Active || captureError != null || assetUnread) return false;
            unread.RemoveWhere(target => target == null);
            foreach (UnityEngine.Object target in unread)
                try { HindsightPropertyValues.Read(target); return false; }
                catch (Exception) { } // said already
            return unread.Count > 0;
        }

        /// <summary>A window or tool that listens fails: the recorder and its step are fine.</summary>
        private static void Tell(Action listeners)
        {
            try { listeners(); }
            catch (Exception exception) { Say("A window that shows Hindsight's history failed; recording goes on: " + exception.Message, true); }
        }

        /// <summary>One Console line per cause, and at most <see cref="SayLimit"/>, until ten minutes pass without any. True when it was written now.</summary>
        internal static bool Say(string text, bool error, string cause = null)
        {
            double now = EditorApplication.timeSinceStartup;
            if (now - saidAt > 600) said.Clear(); // over since: the same error hours later is news
            saidAt = now;
            if (said.Count >= SayLimit || !said.Add(cause ?? text)) return false;
            if (error) Debug.LogError(text); else Debug.LogWarning(text);
            return true;
        }

        private static void RetryLater(string notice)
        {
            Notice = notice;
            SessionState.SetBool(RecordErrorKey, true);
            if (retryAt == 0)
            {
                double now = EditorApplication.timeSinceStartup;
                if (now - failedAt > 2 * RetrySeconds[RetrySeconds.Length - 1]) failures = 0;
                failedAt = now;
                WaitForRetry(now + RetrySeconds[Math.Min(failures++, RetrySeconds.Length - 1)]);
            }
            NotifyStatusChanged();
        }

        private static void WaitForRetry(double at)
        {
            retryAt = at;
            EditorApplication.update -= RetryWhenDue;
            EditorApplication.update += RetryWhenDue;
        }

        private static void RetryWhenDue()
        {
            // An operation still being gathered commits first; Animation Mode's sampled poses are no edits.
            if (EditorApplication.timeSinceStartup < retryAt || (pending && captureError == null) || AnimationMode.InAnimationMode()) return;
            RetryNow(due: true);
        }

        private static void RetryNow(bool due = false)
        {
            if (retryAt == 0 || configuring || Suspended || HindsightTimelineReplay.IsPreviewing || PlayModeChanging
                || EditorApplication.isPlayingOrWillChangePlaymode) return;
            retryAt = 0;
            if (due && NothingNewToRead()) { RetryLater(Notice); return; }
            EditorApplication.update -= RetryWhenDue;
            unread.Clear();
            assetUnread = false;
            StopCapture();
            Configure();
        }

        /// <summary>Record was turned off: turned on again it starts at once and says an error again.</summary>
        private static void ForgetErrors()
        {
            EditorApplication.update -= RetryWhenDue;
            retryAt = failedAt = 0;
            failures = 0;
            Notice = null;
            said.Clear();
            SessionState.EraseBool(RecordErrorKey);
        }

        internal static void Shutdown()
        {
            EditorApplication.delayCall -= Configure;
            EditorApplication.quitting -= Shutdown;
            AssemblyReloadEvents.beforeAssemblyReload -= Shutdown;
            HindsightSettings.Changed -= Configure;
            RetryNow(); // after an error: what it missed is still known here, not after the reload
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
            EditorSceneManager.sceneOpened -= OnSceneOpened;
            EditorSceneManager.sceneClosing -= OnSceneClosing;
            EditorSceneManager.sceneClosed -= OnSceneClosed;
            EditorSceneManager.sceneSaving -= OnSceneSaving;
            EditorSceneManager.sceneSaved -= OnSceneSaved;
            EditorApplication.update -= CompactWhenIdle;
            EditorApplication.playModeStateChanged -= OnPlayModeStateChanged;
            EditorApplication.update -= CommitWhenSettled;
            updateSubscribed = false;
            pending = false;
            initialized = false;

            EngineStepWriter old = defaultWriter;
            defaultWriter = null;
            try { old?.Dispose(); }   // a full disk: the journal is closed all the same, and the steps in it are whole
            catch (Exception exception) { Say("Hindsight could not finish writing its history: " + exception.Message, true); }
            snapshot = null;
            knownObjects.Clear();
            knownInstances.Clear();
            knownSceneIds.Clear();
            knownRootCounts.Clear();
            objectIds.Clear();
            ephemeralIdentities.Clear();
            lastValues.Clear();
            dirtyObjects.Clear();
            dirtyTargets.Clear();
            deepObjects.Clear();
            createdRoots.Clear();
            rootScenes.Clear();
            overrides.Clear();
            destroyedRoots.Clear();
            restructuredRoots.Clear();
            childrenOf.Clear();
            dirtyCounts.Clear();
            hierarchyCounts.Clear();
            recent.Clear();
            walkedRoots.Clear();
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
