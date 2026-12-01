using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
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

        // The last recorded state.
        private static readonly Dictionary<string, ObjectSnapshot> knownObjects = new Dictionary<string, ObjectSnapshot>(StringComparer.Ordinal);
        private static readonly Dictionary<int, string> knownSceneIds = new Dictionary<int, string>();
        private static readonly Dictionary<int, int> knownRootCounts = new Dictionary<int, int>();
        private static readonly Dictionary<int, string> objectIds = new Dictionary<int, string>();
        private static readonly Dictionary<int, EphemeralIdentity> ephemeralIdentities = new Dictionary<int, EphemeralIdentity>();
        // Last recorded values per object or component instance, read when first needed (see Values).
        private static readonly Dictionary<int, Dictionary<string, string>> lastValues = new Dictionary<int, Dictionary<string, string>>();
        private static readonly Dictionary<string, string[]> assetDependencyCache = new Dictionary<string, string[]>(StringComparer.Ordinal);

        // The operation being gathered.
        private static readonly HashSet<int> dirtyObjects = new HashSet<int>();
        private static readonly HashSet<int> dirtyTargets = new HashSet<int>();
        private static readonly HashSet<int> deepObjects = new HashSet<int>();
        private static readonly HashSet<int> createdRoots = new HashSet<int>();
        private static readonly HashSet<int> rootScenes = new HashSet<int>();
        // Values at the end of the previous operation for targets the next one had already changed when it began.
        private static readonly Dictionary<int, Dictionary<string, string>> overrides = new Dictionary<int, Dictionary<string, string>>();
        // Objects whose known subtree may hold destroyed objects, and scenes whose known roots may.
        private static readonly HashSet<int> destroyedRoots = new HashSet<int>();
        private static readonly HashSet<int> restructuredRoots = new HashSet<int>();
        // Known objects by parent ("root:<scene handle>" for roots), so a delete looks at its subtree only.
        private static readonly Dictionary<string, HashSet<string>> childrenOf = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
        private static bool pending;
        private static int pendingGroup;
        private static int pendingSerial;
        private static string pendingName;
        private static int operationSerial;
        // The operation that is Unity's last undo or redo, its name, and whether it moved the cursor.
        private static int undoSerial = -1;
        private static bool undoOpen;
        private static string undoName;
        private static bool undoMatched;
        private static double lastEventAt;
        private static double eventGap;
        private static bool updateSubscribed;

        private static HistoryJournal journal;
        private static HistoryDataLayer data;
        private static EditorHistoryPolling polling;
        private static SceneChangeSource source;
        private static JournalStepWriter journalWriter;
        private static bool initialized;
        private static Exception captureError;
        private static readonly Stopwatch recorderClock = new Stopwatch();

        public static bool IsRecording => journal != null && LastError == null;
        public static long RecordCount => (journal != null ? journal.Count : 0) + (source != null ? source.PendingCount : 0);
        public static Exception LastError => captureError ?? (data != null ? data.LastError : null);
        /// <summary>Total time spent in the recorder's editor callbacks, for budgets and benchmarks.</summary>
        public static TimeSpan RecorderTime => recorderClock.Elapsed;
        /// <summary>Where steps go; null writes the baseline history format. The engine bridge (#189) sets its own.</summary>
        public static ISceneStepWriter StepWriter { get; set; }
        public static event Action StatusChanged;
        public static event Action HistoryChanged;
        public static event Action CaptureSessionChanged;
        public static event Action<HistoryRecord> RecordCaptured;

        public static string GetSceneIdForHistory(Scene scene) => GetSceneId(scene);
        public static string GetObjectIdForHistory(GameObject gameObject)
            => GetObjectId(gameObject, GetSceneId(gameObject.scene));

        public static HindsightSceneHistory GetSceneHistory(string sceneId)
        {
            string projectRoot = Path.GetDirectoryName(Application.dataPath);
            string path = Path.Combine(projectRoot, ".hindsight", "history.hnd");
            return new HindsightSceneHistory(path, sceneId);
        }

        public static int ClearSceneHistory(string sceneId, int keepLastSteps = -1)
        {
            if (string.IsNullOrWhiteSpace(sceneId)) throw new ArgumentException("Scene ID is required.", nameof(sceneId));
            if (keepLastSteps < -1) throw new ArgumentOutOfRangeException(nameof(keepLastSteps));
            if (journal != null && LastError != null)
                throw new InvalidOperationException("Resolve the capture error before clearing history so queued changes in other Scenes are not discarded.", LastError);

            HindsightPreferences prefs = HindsightSettings.Preferences;
            bool resumeRecording = prefs != null && prefs.recordingEnabled;
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            StopCapture();

            try
            {
                string projectRoot = Path.GetDirectoryName(Application.dataPath);
                string path = Path.Combine(projectRoot, ".hindsight", "history.hnd");
                HindsightUndoSteps.instance.Forget(sceneId);
                using (var historyJournal = new HistoryJournal(path))
                    return historyJournal.RemoveSceneRecords(sceneId, keepLastSteps);
            }
            finally
            {
                if (resumeRecording && prefs != null && prefs.recordingEnabled) Configure();
            }
        }

        static HindsightSceneCapture()
        {
            HindsightSettings.Changed += Configure;
            EditorApplication.delayCall += Configure;
            AssemblyReloadEvents.beforeAssemblyReload += Shutdown;
            EditorApplication.quitting += Shutdown;
        }

        private static void Configure()
        {
            bool shouldRecord = HindsightSettings.Preferences != null && HindsightSettings.Preferences.recordingEnabled;
            if (shouldRecord == (journal != null)) return;
            if (!shouldRecord) { StopCapture(); return; }

            try
            {
                // Run the persisted deletion policy before taking a fresh baseline. Otherwise
                // objects that already reference a deleted asset could be recorded as clean.
                AssetHistoryCleanup.ValidatePendingDeletions();
                string projectRoot = Path.GetDirectoryName(Application.dataPath);
                string path = Path.Combine(projectRoot, ".hindsight", "history.hnd");
                journal = new HistoryJournal(path);
                data = new HistoryDataLayer(journal);
                data.PollFailed += ReportCaptureError;
                data.RecordCommitted += OnRecordCommitted;
                source = new SceneChangeSource();
                data.AddSource(source);
                journalWriter = new JournalStepWriter(AppendRecord);

                SeedLoadedScenes();
                initialized = true;
                ObjectChangeEvents.changesPublished += OnChangesPublished;
                Undo.postprocessModifications += OnPostprocessModifications;
                Undo.undoRedoEvent += OnUndoRedo;
                EditorApplication.hierarchyChanged += OnHierarchyChanged;
                Selection.selectionChanged += OnSelectionChanged;
                EditorSceneManager.newSceneCreated += OnNewScene;
                EditorSceneManager.sceneOpened += OnSceneOpened;
                EditorSceneManager.sceneClosed += OnSceneClosed;
                EditorSceneManager.sceneSaved += OnSceneSaved;
                polling = new EditorHistoryPolling(data);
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
            && !EditorApplication.isPlayingOrWillChangePlaymode;

        private static bool IsCaptureScene(Scene scene)
            => scene.IsValid() && scene.isLoaded && !EditorSceneManager.IsPreviewScene(scene);

        // ---- Baselines: a scene is adopted, without steps, when it is created, opened or saved under a new ID.

        private static void SeedLoadedScenes()
        {
            knownObjects.Clear();
            childrenOf.Clear();
            knownSceneIds.Clear();
            knownRootCounts.Clear();
            lastValues.Clear();
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (IsCaptureScene(scene)) SeedScene(scene);
            }
        }

        private static void SeedScene(Scene scene)
        {
            string sceneId = GetSceneId(scene);
            knownSceneIds[scene.handle] = sceneId;
            knownRootCounts[scene.handle] = scene.rootCount;
            foreach (GameObject root in scene.GetRootGameObjects())
                Walk(root.transform, gameObject =>
                {
                    SetKnown(CaptureSnapshot(gameObject, sceneId, null, true));
                });
        }

        private static string ParentKey(ObjectSnapshot snapshot)
            => snapshot.ParentId.Length > 0 ? snapshot.ParentId : "root:" + snapshot.SceneHandle.ToString(CultureInfo.InvariantCulture);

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
        private static void CollectDestroyedFrom(int instanceId, List<ObjectSnapshot> gone, HashSet<string> visited, bool throughLive)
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

        private static void ForgetScene(int handle)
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
                if (!IsCaptureScene(scene)) { ForgetScene(scene.handle); return; }
                if (keepIfSameId && knownSceneIds.TryGetValue(scene.handle, out string known)
                    && string.Equals(known, GetSceneId(scene), StringComparison.Ordinal)) return;
                ForgetScene(scene.handle);
                SeedScene(scene);
            });
        }

        private static void OnNewScene(Scene scene, NewSceneSetup setup, NewSceneMode mode) => Rebaseline(scene, false);
        private static void OnSceneOpened(Scene scene, OpenSceneMode mode) => Rebaseline(scene, false);
        private static void OnSceneSaved(Scene scene) => Rebaseline(scene, true);
        private static void OnSceneClosed(Scene scene)
        {
            if (!Active) return;
            Timed(() => { CommitPending(); ForgetScene(scene.handle); });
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
                    if (previous == null || owner == null || !IsCaptureScene(owner.scene)) continue;
                    if (byTarget == null) byTarget = new Dictionary<UnityEngine.Object, List<PropertyModification>>();
                    if (!byTarget.TryGetValue(target, out List<PropertyModification> list)) byTarget[target] = list = new List<PropertyModification>();
                    list.Add(previous);
                }
                if (byTarget == null) return;

                // The values are already set: rebuild the ones before this change from Unity's record of it,
                // as the last recorded values when there are none yet, or as the end of the previous operation.
                bool newOperation = StartsNewOperation();
                foreach (KeyValuePair<UnityEngine.Object, List<PropertyModification>> pair in byTarget)
                {
                    int id = pair.Key.GetInstanceID();
                    bool known = lastValues.ContainsKey(id);
                    if (known && !(newOperation && dirtyTargets.Contains(id))) continue;
                    Dictionary<string, string> before = ValuesBefore(pair.Key, pair.Value);
                    if (known) overrides[id] = before;
                    else lastValues[id] = before;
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
            finally { recorderClock.Stop(); }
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
                    if (IsCaptureScene(properties.scene)) MarkTarget(EditorUtility.InstanceIDToObject(properties.instanceId));
                    break;
                case ObjectChangeKind.CreateGameObjectHierarchy:
                    stream.GetCreateGameObjectHierarchyEvent(i, out var created);
                    if (IsCaptureScene(created.scene)) createdRoots.Add(created.instanceId);
                    break;
                case ObjectChangeKind.DestroyGameObjectHierarchy:
                    stream.GetDestroyGameObjectHierarchyEvent(i, out var destroyed);
                    if (IsCaptureScene(destroyed.scene)) destroyedRoots.Add(destroyed.instanceId);
                    break;
                case ObjectChangeKind.ChangeGameObjectStructure:
                    stream.GetChangeGameObjectStructureEvent(i, out var structure);
                    if (IsCaptureScene(structure.scene)) dirtyObjects.Add(structure.instanceId);
                    break;
                case ObjectChangeKind.ChangeGameObjectStructureHierarchy:
                    // Children may have been added, removed or changed (a prefab applied or reverted).
                    stream.GetChangeGameObjectStructureHierarchyEvent(i, out var hierarchy);
                    if (IsCaptureScene(hierarchy.scene)) { createdRoots.Add(hierarchy.instanceId); restructuredRoots.Add(hierarchy.instanceId); }
                    break;
                case ObjectChangeKind.ChangeGameObjectParent:
                    stream.GetChangeGameObjectParentEvent(i, out var parent);
                    if (IsCaptureScene(parent.newScene)) dirtyObjects.Add(parent.instanceId);
                    break;
                case ObjectChangeKind.UpdatePrefabInstances:
                    stream.GetUpdatePrefabInstancesEvent(i, out var prefabs);
                    if (!IsCaptureScene(prefabs.scene)) break;
                    foreach (int id in prefabs.instanceIds) { createdRoots.Add(id); restructuredRoots.Add(id); }
                    break;
            }
        }

        /// <summary>Unity's undo or redo of a recorded Undo group moves the cursor of each scene it changed (an
        /// undo or redo record), and the changes it makes only bring the recorded values up to date. One of a group
        /// Hindsight has no step for (made before recording started) is recorded as a step of its own.</summary>
        private static void OnUndoRedo(in UndoRedoInfo info)
        {
            if (!initialized || LastError != null || EditorApplication.isPlayingOrWillChangePlaymode) return;
            // Unity's undo changed the live scene the preview was cloned from: back to the scene, at its cursor.
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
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
                // shortcut: cursor records go to the journal, not through StepWriter; the engine bridge (#189) routes them.
                undoMatched = HindsightUndoSteps.instance.Move(group, redo, sceneId => AppendRecord(new HistoryRecord(
                    Guid.NewGuid(), DateTime.UtcNow.Ticks, sceneId, JournalStepWriter.BranchId,
                    redo ? HistoryJournal.RedoKind : HistoryJournal.UndoKind, 1,
                    System.Text.Encoding.UTF8.GetBytes(JsonUtility.ToJson(new CursorPayload { name = name })),
                    Array.Empty<string>()))) > 0;
            });
        }

        [Serializable]
        private sealed class CursorPayload
        {
            public string name;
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
                    if (!IsCaptureScene(scene)) continue;
                    if (!knownRootCounts.TryGetValue(scene.handle, out int count)) { SeedScene(scene); continue; }
                    if (count == scene.rootCount) continue;
                    Touch();
                    knownRootCounts[scene.handle] = scene.rootCount;
                    rootScenes.Add(scene.handle);
                    // Look now, so an object made by the next operation isn't put in this one.
                    foreach (GameObject root in scene.GetRootGameObjects())
                    {
                        int id = root.GetInstanceID();
                        if (createdRoots.Contains(id)) continue;
                        if (!objectIds.TryGetValue(id, out string objectId) || !knownObjects.ContainsKey(objectId))
                            createdRoots.Add(id);
                    }
                }
            });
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

        private static void MarkTarget(UnityEngine.Object target)
        {
            GameObject owner = OwnerOf(target);
            if (owner == null) return;
            dirtyObjects.Add(owner.GetInstanceID());
            dirtyTargets.Add(target.GetInstanceID());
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
            try
            {
                var loaded = new Dictionary<int, Scene>();
                for (int i = 0; i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (IsCaptureScene(scene)) loaded[scene.handle] = scene;
                }

                // Deleted: only under what was reported destroyed or restructured, and the roots of scenes
                // whose root count moved.
                var gone = new List<ObjectSnapshot>();
                var visited = new HashSet<string>(StringComparer.Ordinal);
                foreach (int id in destroyedRoots) CollectDestroyedFrom(id, gone, visited, false);
                foreach (int id in restructuredRoots) CollectDestroyedFrom(id, gone, visited, true);
                foreach (int handle in rootScenes)
                    if (loaded.ContainsKey(handle))
                        CollectDestroyed("root:" + handle.ToString(CultureInfo.InvariantCulture), gone, visited, false);
                foreach (ObjectSnapshot snapshot in gone)
                {
                    RemoveKnown(snapshot);
                    ForgetValues(snapshot);
                    Add(steps, snapshot.SceneId, new ObjectChange
                    {
                        ObjectId = snapshot.ObjectId, Type = ObjectChangeType.Deleted, Before = ToState(snapshot),
                        AssetGuids = snapshot.HasAssetManifest ? snapshot.AssetGuids : null
                    });
                }

                var created = new HashSet<int>();
                foreach (int id in createdRoots)
                {
                    var root = EditorUtility.InstanceIDToObject(id) as GameObject;
                    if (root == null || !IsCaptureScene(root.scene)) continue;
                    Walk(root.transform, gameObject => AddCreated(gameObject, steps, created));
                }

                foreach (int id in dirtyObjects)
                {
                    if (created.Contains(id)) continue;
                    var gameObject = EditorUtility.InstanceIDToObject(id) as GameObject;
                    if (gameObject == null || !IsCaptureScene(gameObject.scene)) continue;
                    string sceneId = SceneIdOf(gameObject.scene);
                    if (!knownObjects.TryGetValue(GetObjectId(gameObject, sceneId), out ObjectSnapshot before))
                    {
                        AddCreated(gameObject, steps, created);
                        continue;
                    }
                    ObjectChange change = Compare(gameObject, sceneId, before);
                    if (change != null) Add(steps, sceneId, change);
                }

            }
            catch (Exception exception) { ReportCaptureError(exception); }
            finally
            {
                dirtyObjects.Clear();
                dirtyTargets.Clear();
                deepObjects.Clear();
                createdRoots.Clear();
                rootScenes.Clear();
                overrides.Clear();
                destroyedRoots.Clear();
                restructuredRoots.Clear();
            }

            bool replay = pendingSerial == undoSerial;
            // Unity's undo or redo of a recorded group: the cursor moved, the known values are now up to date.
            if (replay && undoMatched) return;
            string name = replay ? undoName : Undo.GetCurrentGroup() == pendingGroup ? Undo.GetCurrentGroupName() : pendingName;
            ISceneStepWriter writer = StepWriter ?? journalWriter;
            long now = DateTime.UtcNow.Ticks;
            if (!replay && steps.Count > 0) HindsightUndoSteps.instance.Recorded(pendingGroup, steps.Keys);
            foreach (SceneStep step in steps.Values)
            {
                step.UtcTicks = now;
                step.Name = name;
                try { writer?.Write(step); }
                catch (Exception exception) { ReportCaptureError(exception); }
            }
        }

        private static void AddCreated(GameObject gameObject, Dictionary<string, SceneStep> steps, HashSet<int> created)
        {
            string sceneId = SceneIdOf(gameObject.scene);
            string objectId = GetObjectId(gameObject, sceneId);
            if (knownObjects.ContainsKey(objectId))
            {
                // Under a created or restructured root but already known: compare it like any other.
                if (created.Contains(gameObject.GetInstanceID())) return;
                deepObjects.Add(gameObject.GetInstanceID());
                ObjectChange change = Compare(gameObject, sceneId, knownObjects[objectId]);
                if (change != null) Add(steps, sceneId, change);
                created.Add(gameObject.GetInstanceID());
                return;
            }
            ObjectSnapshot snapshot = CaptureSnapshot(gameObject, sceneId, null, true);
            SetKnown(snapshot);
            created.Add(gameObject.GetInstanceID());
            // Read now, so the next edit is compared with exactly what was created.
            lastValues[gameObject.GetInstanceID()] = HindsightPropertyValues.Read(gameObject);
            foreach (Component component in gameObject.GetComponents<Component>())
                if (component != null) lastValues[component.GetInstanceID()] = HindsightPropertyValues.Read(component);
            Add(steps, sceneId, new ObjectChange
            {
                ObjectId = objectId, Type = ObjectChangeType.Created, After = ToState(snapshot),
                AssetGuids = snapshot.HasAssetManifest ? snapshot.AssetGuids : null
            });
        }

        private static ObjectChange Compare(GameObject gameObject, string sceneId, ObjectSnapshot before)
        {
            ObjectSnapshot after = CaptureSnapshot(gameObject, sceneId, before, false);
            ApplyOverrides(after, gameObject);
            var change = new ObjectChange { ObjectId = before.ObjectId, Type = ObjectChangeType.Changed, Before = ToState(before), After = ToState(after) };

            var kept = new HashSet<int>(after.ComponentIds);
            for (int i = 0; i < before.ComponentIds.Length; i++)
                if (!kept.Contains(before.ComponentIds[i]))
                {
                    change.ComponentsRemoved.Add(before.ComponentKeys[i]);
                    lastValues.Remove(before.ComponentIds[i]);
                }
            var earlier = new HashSet<int>(before.ComponentIds);
            Component[] components = gameObject.GetComponents<Component>();
            bool deep = deepObjects.Contains(gameObject.GetInstanceID());
            int goId = gameObject.GetInstanceID();
            if (deep || dirtyTargets.Contains(goId)) Diff(goId, gameObject, HindsightPropertyValues.GameObjectKey, change);
            for (int i = 0; i < after.ComponentIds.Length; i++)
            {
                int id = after.ComponentIds[i];
                if (id == 0) continue;
                if (!earlier.Contains(id))
                {
                    change.ComponentsAdded.Add(after.ComponentKeys[i]);
                    lastValues[id] = HindsightPropertyValues.Read(components[i]);
                }
                else if (deep || dirtyTargets.Contains(id)) Diff(id, components[i], after.ComponentKeys[i], change);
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

        private static void Diff(int id, UnityEngine.Object target, string key, ObjectChange change)
        {
            Dictionary<string, string> current = overrides.TryGetValue(id, out Dictionary<string, string> end) ? end : HindsightPropertyValues.Read(target);
            if (!lastValues.TryGetValue(id, out Dictionary<string, string> last))
            {
                // Nothing recorded to compare with (first seen through a report without old values).
                lastValues[id] = current;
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
            lastValues[id] = current;
        }

        private static Dictionary<string, string> Values(UnityEngine.Object target)
        {
            int id = target.GetInstanceID();
            if (!lastValues.TryGetValue(id, out Dictionary<string, string> values))
                lastValues[id] = values = HindsightPropertyValues.Read(target);
            return values;
        }

        private static Dictionary<string, string> ValuesBefore(UnityEngine.Object target, List<PropertyModification> previous)
        {
            Dictionary<string, string> values = HindsightPropertyValues.Read(target);
            using (var serialized = new SerializedObject(target))
                foreach (PropertyModification modification in previous)
                    if (values.ContainsKey(modification.propertyPath)
                        && HindsightPropertyValues.TryReadPrevious(serialized, modification, out string value))
                        values[modification.propertyPath] = value;
            return values;
        }

        /// <summary>The previous operation ends with the values its successor's Undo record says were there.</summary>
        private static void ApplyOverrides(ObjectSnapshot snapshot, GameObject gameObject)
        {
            if (overrides.TryGetValue(gameObject.transform.GetInstanceID(), out Dictionary<string, string> t))
            {
                snapshot.LocalPosition = new Vector3(F(t, "m_LocalPosition.x"), F(t, "m_LocalPosition.y"), F(t, "m_LocalPosition.z"));
                snapshot.LocalRotation = new Quaternion(F(t, "m_LocalRotation.x"), F(t, "m_LocalRotation.y"), F(t, "m_LocalRotation.z"), F(t, "m_LocalRotation.w"));
                snapshot.LocalScale = new Vector3(F(t, "m_LocalScale.x"), F(t, "m_LocalScale.y"), F(t, "m_LocalScale.z"));
            }
            if (overrides.TryGetValue(gameObject.GetInstanceID(), out Dictionary<string, string> g))
            {
                if (g.TryGetValue("m_Name", out string name)) snapshot.Name = name;
                if (g.TryGetValue("m_IsActive", out string active)) snapshot.Active = active == "1";
            }
        }

        private static float F(Dictionary<string, string> values, string path)
            => values.TryGetValue(path, out string text) && float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out float value) ? value : 0f;

        private static void Add(Dictionary<string, SceneStep> steps, string sceneId, ObjectChange change)
        {
            if (!steps.TryGetValue(sceneId, out SceneStep step)) steps[sceneId] = step = new SceneStep { SceneId = sceneId };
            step.Objects.Add(change);
        }

        private static void ForgetValues(ObjectSnapshot snapshot)
        {
            lastValues.Remove(snapshot.InstanceId);
            foreach (int id in snapshot.ComponentIds) lastValues.Remove(id);
        }

        private static GameObject OwnerOf(UnityEngine.Object target)
            => target as GameObject ?? (target as Component)?.gameObject;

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
            var ids = new int[components.Length];
            var keys = new string[components.Length];
            var seen = new Dictionary<string, int>(StringComparer.Ordinal);
            for (int i = 0; i < components.Length; i++)
            {
                Component component = components[i];
                types[i] = component == null ? "<missing>" : component.GetType().FullName;
                ids[i] = component == null ? 0 : component.GetInstanceID();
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
                InstanceId = gameObject.GetInstanceID(),
                SceneHandle = gameObject.scene.handle,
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

        private static string[] CollectAssetGuids(GameObject gameObject, out bool complete)
        {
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
                        if (guids.Count > 1024) { complete = false; return null; }
                    }
                }
                return new List<string>(guids).ToArray();
            }
            catch
            {
                complete = false;
                return null;
            }
        }

        private static string SceneIdOf(Scene scene)
            => knownSceneIds.TryGetValue(scene.handle, out string sceneId) ? sceneId : GetSceneId(scene);

        private static string GetSceneId(Scene scene)
        {
            if (!string.IsNullOrEmpty(scene.path))
            {
                string guid = AssetDatabase.AssetPathToGUID(scene.path);
                if (Guid.TryParseExact(guid, "N", out Guid parsed) && parsed != Guid.Empty)
                    return parsed.ToString("N");
            }

            // Every untitled scene's name is empty, so an unsaved one is keyed by its handle, which Unity keeps for
            // the session (domain reloads too) and through its first save, whose scene step names this ID (#183).
            string sceneKey = !string.IsNullOrEmpty(scene.path) ? scene.path : "handle:" + scene.handle.ToString(CultureInfo.InvariantCulture);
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
            int instanceId = gameObject.GetInstanceID();
            if (objectIds.TryGetValue(instanceId, out string cached)) return cached;
            string objectId = ResolveObjectId(gameObject, sceneId, instanceId);
            objectIds[instanceId] = objectId;
            return objectId;
        }

        private static string ResolveObjectId(GameObject gameObject, string sceneId, int instanceId)
        {
            if (!string.IsNullOrEmpty(gameObject.scene.path))
            {
                GlobalObjectId globalId = GlobalObjectId.GetGlobalObjectIdSlow(gameObject);
                string assetGuid = globalId.assetGUID.ToString();
                if (globalId.identifierType == 2 && globalId.targetObjectId != 0
                    && !string.IsNullOrEmpty(assetGuid)
                    && assetGuid != "00000000000000000000000000000000")
                {
                    ephemeralIdentities.Remove(instanceId);
                    return globalId.ToString();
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

        private static void AppendRecord(HistoryRecord record)
        {
            if (source == null) return;
            source.Enqueue(record);
            RecordCaptured?.Invoke(record);
            HistoryChanged?.Invoke();
        }

        private static void ReportCaptureError(Exception exception)
        {
            captureError = exception;
            Debug.LogError("Hindsight scene capture failed: " + exception.Message);
            NotifyStatusChanged();
        }

        private static void OnRecordCommitted(HistoryRecord record)
        {
            NotifyStatusChanged();
            HistoryChanged?.Invoke();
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
            if (initialized && LastError == null)
            {
                CommitPending();
                DrainQueuedRecords();
            }
            ObjectChangeEvents.changesPublished -= OnChangesPublished;
            Undo.postprocessModifications -= OnPostprocessModifications;
            Undo.undoRedoEvent -= OnUndoRedo;
            EditorApplication.hierarchyChanged -= OnHierarchyChanged;
            Selection.selectionChanged -= OnSelectionChanged;
            EditorSceneManager.newSceneCreated -= OnNewScene;
            EditorSceneManager.sceneOpened -= OnSceneOpened;
            EditorSceneManager.sceneClosed -= OnSceneClosed;
            EditorSceneManager.sceneSaved -= OnSceneSaved;
            EditorApplication.update -= CommitWhenSettled;
            updateSubscribed = false;
            pending = false;
            initialized = false;

            if (polling != null) polling.Dispose();
            if (data != null)
            {
                data.PollFailed -= ReportCaptureError;
                data.RecordCommitted -= OnRecordCommitted;
            }
            if (journal != null) journal.Dispose();
            polling = null;
            journal = null;
            data = null;
            source = null;
            journalWriter = null;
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
            rootScenes.Clear();
            overrides.Clear();
            destroyedRoots.Clear();
            restructuredRoots.Clear();
            childrenOf.Clear();
            NotifyStatusChanged();
            CaptureSessionChanged?.Invoke();
            HistoryChanged?.Invoke();
        }

        private static void DrainQueuedRecords()
        {
            if (data == null || source == null) return;
            while (source.PendingCount > 0 && data.LastError == null)
            {
                int written = data.Poll(32, 4);
                if (written == 0) break;
            }
        }

        private sealed class SceneChangeSource : IHistorySource
        {
            private readonly Queue<HistoryRecord> records = new Queue<HistoryRecord>();
            public int PendingCount => records.Count;
            public IEnumerable<HistoryRecord> PendingRecords => records;

            public void Enqueue(HistoryRecord record) => records.Enqueue(record);

            public bool TryPeek(out HistoryRecord record)
            {
                if (records.Count == 0) { record = null; return false; }
                record = records.Peek();
                return true;
            }

            public void Acknowledge(Guid recordId)
            {
                if (records.Count == 0 || records.Peek().Id != recordId)
                    throw new InvalidOperationException("Hindsight capture acknowledged a record that was not at the queue head.");
                records.Dequeue();
            }
        }

        private sealed class ObjectSnapshot
        {
            public GameObject Target;
            public int InstanceId;
            public int SceneHandle;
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
            public int[] ComponentIds;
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
