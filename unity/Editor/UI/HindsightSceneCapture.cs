using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Hindsight.Data;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor
{
    /// <summary>Captures basic scene object lifecycle and Transform changes in Edit Mode.</summary>
    [InitializeOnLoad]
    public static class HindsightSceneCapture
    {
        private const string BranchId = "main";
        private const double TransformIdleSeconds = 0.25;

        private static readonly Dictionary<string, ObjectSnapshot> knownObjects = new Dictionary<string, ObjectSnapshot>(StringComparer.Ordinal);
        private static readonly Dictionary<int, string> knownSceneIds = new Dictionary<int, string>();
        private static readonly Dictionary<int, EphemeralIdentity> ephemeralIdentities = new Dictionary<int, EphemeralIdentity>();
        private static readonly Dictionary<string, PendingTransform> pendingTransforms = new Dictionary<string, PendingTransform>(StringComparer.Ordinal);
        private static readonly Dictionary<string, string[]> assetDependencyCache = new Dictionary<string, string[]>(StringComparer.Ordinal);

        private static HistoryJournal journal;
        private static HistoryDataLayer data;
        private static EditorHistoryPolling polling;
        private static SceneChangeSource source;
        private static bool initialized;
        private static bool hierarchyScheduled;
        private static bool transformUpdateSubscribed;
        private static double flushTransformsAt;
        private static int pendingUndoGroup;
        private static Exception captureError;

        public static bool IsRecording => journal != null && LastError == null;
        public static long RecordCount => (journal != null ? journal.Count : 0) + (source != null ? source.PendingCount : 0);
        public static Exception LastError => captureError ?? (data != null ? data.LastError : null);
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

                SeedLoadedScenes();
                HindsightSceneEvents.Attach(ReconcileHierarchy, record =>
                {
                    if (source == null) return;
                    source.Enqueue(record);
                    RecordCaptured?.Invoke(record);
                    HistoryChanged?.Invoke();
                });
                initialized = true;
                EditorApplication.hierarchyChanged += OnHierarchyChanged;
                Undo.postprocessModifications += OnPostprocessModifications;
                Undo.undoRedoPerformed += OnUndoRedo;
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

        private static void SeedLoadedScenes()
        {
            knownObjects.Clear();
            knownSceneIds.Clear();
            var instanceIds = new HashSet<int>();
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (!IsCaptureScene(scene)) continue;
                string sceneId = GetSceneId(scene);
                knownSceneIds[scene.handle] = sceneId;
                AddSceneObjects(scene, sceneId, knownObjects, null, instanceIds);
            }
            PruneEphemeralIdentities(instanceIds);
        }

        private static bool IsCaptureScene(Scene scene)
            => scene.IsValid() && scene.isLoaded && !EditorSceneManager.IsPreviewScene(scene);

        private static void OnHierarchyChanged()
        {
            if (!initialized || LastError != null || HindsightTimelineReplay.IsPreviewing || hierarchyScheduled) return;
            hierarchyScheduled = true;
            EditorApplication.delayCall += ReconcileHierarchy;
        }

        private static void OnUndoRedo() => OnHierarchyChanged();

        private static ObjectSnapshot CopySnapshot(ObjectSnapshot source, Vector3 localPosition, Quaternion localRotation,
            Vector3 localScale, string parentId = null, int siblingIndex = -1, string name = null, bool? active = null)
        {
            return new ObjectSnapshot
            {
                SceneHandle = source.SceneHandle,
                SceneId = source.SceneId,
                ObjectId = source.ObjectId,
                Name = name ?? source.Name,
                ParentId = parentId ?? source.ParentId,
                SiblingIndex = siblingIndex >= 0 ? siblingIndex : source.SiblingIndex,
                Active = active ?? source.Active,
                LocalPosition = localPosition,
                LocalRotation = localRotation,
                LocalScale = localScale,
                ComponentTypes = source.ComponentTypes,
                AssetGuids = source.AssetGuids,
                HasAssetManifest = source.HasAssetManifest
            };
        }

        private static bool ComponentTypesDiffer(string[] left, string[] right)
        {
            if (left.Length != right.Length) return true;
            for (int i = 0; i < left.Length; i++)
                if (!string.Equals(left[i], right[i], StringComparison.Ordinal)) return true;
            return false;
        }

        private static void QueueUndoPropertyChanges(ObjectSnapshot before, ObjectSnapshot after)
        {
            var state = before;
            if (before.LocalPosition != after.LocalPosition)
            {
                ObjectSnapshot next = CopySnapshot(state, after.LocalPosition, state.LocalRotation, state.LocalScale);
                QueueChange("transform-changed", state, next); state = next;
            }
            if (before.LocalRotation != after.LocalRotation)
            {
                ObjectSnapshot next = CopySnapshot(state, state.LocalPosition, after.LocalRotation, state.LocalScale);
                QueueChange("transform-changed", state, next); state = next;
            }
            if (before.LocalScale != after.LocalScale)
            {
                ObjectSnapshot next = CopySnapshot(state, state.LocalPosition, state.LocalRotation, after.LocalScale);
                QueueChange("transform-changed", state, next); state = next;
            }
            if (!string.Equals(state.ParentId, after.ParentId, StringComparison.Ordinal)
                || state.SiblingIndex != after.SiblingIndex)
            {
                ObjectSnapshot next = CopySnapshot(state, state.LocalPosition, state.LocalRotation, state.LocalScale,
                    after.ParentId, after.SiblingIndex);
                QueueChange("transform-changed", state, next); state = next;
            }
            if (!string.Equals(state.Name, after.Name, StringComparison.Ordinal) || state.Active != after.Active
                || ComponentTypesDiffer(state.ComponentTypes, after.ComponentTypes))
            {
                ObjectSnapshot next = CopySnapshot(after, state.LocalPosition, state.LocalRotation, state.LocalScale,
                    state.ParentId, state.SiblingIndex);
                QueueChange("object-state-changed", state, next);
            }
        }

        private static UndoPropertyModification[] OnPostprocessModifications(UndoPropertyModification[] modifications)
        {
            if (!initialized || LastError != null || HindsightTimelineReplay.IsPreviewing
                || EditorApplication.isPlayingOrWillChangePlaymode || modifications == null)
                return modifications;

            foreach (UndoPropertyModification modification in modifications)
            {
                PropertyModification currentValue = modification.currentValue;
                if (currentValue == null) continue;
                Transform changedTransform = currentValue.target as Transform;
                if (changedTransform == null) continue;

                try
                {
                    GameObject gameObject = changedTransform.gameObject;
                    string objectId = GetObjectId(gameObject, GetSceneId(gameObject.scene));
                    int undoGroup = Undo.GetCurrentGroup();
                    if (pendingTransforms.Count > 0 && pendingUndoGroup != undoGroup)
                        FlushPendingTransforms();
                    if (!knownObjects.TryGetValue(objectId, out ObjectSnapshot before)) continue;
                    if (!pendingTransforms.ContainsKey(objectId))
                    {
                        if (pendingTransforms.Count == 0) pendingUndoGroup = undoGroup;
                        pendingTransforms.Add(objectId, new PendingTransform(before, gameObject));
                    }
                    flushTransformsAt = EditorApplication.timeSinceStartup + TransformIdleSeconds;
                    SubscribeTransformFlush();
                }
                catch (Exception exception) { ReportCaptureError(exception); }
            }
            return modifications;
        }

        private static void SubscribeTransformFlush()
        {
            if (transformUpdateSubscribed) return;
            EditorApplication.update += FlushTransformsWhenIdle;
            transformUpdateSubscribed = true;
        }

        private static void FlushTransformsWhenIdle()
        {
            if (EditorApplication.timeSinceStartup < flushTransformsAt) return;
            FlushPendingTransforms();
        }

        private static void FlushPendingTransforms()
        {
            EditorApplication.update -= FlushTransformsWhenIdle;
            transformUpdateSubscribed = false;
            if (pendingTransforms.Count == 0) return;

            var pending = new List<PendingTransform>(pendingTransforms.Values);
            pendingTransforms.Clear();
            foreach (PendingTransform change in pending)
                FlushPendingTransform(change.Before.ObjectId, change);
        }

        private static void FlushPendingTransform(string objectId, PendingTransform change)
        {
            pendingTransforms.Remove(objectId);
            try
            {
                if (change.Target == null) return;
                ObjectSnapshot after = CaptureSnapshot(change.Target, change.Before, false);
                QueueUndoPropertyChanges(change.Before, after);
                knownObjects[after.ObjectId] = after;
            }
            catch (Exception exception) { ReportCaptureError(exception); }
        }

        private static void ReconcileHierarchy()
        {
            hierarchyScheduled = false;
            if (!initialized || EditorApplication.isPlayingOrWillChangePlaymode) return;

            FlushPendingTransforms();
            try
            {
                var current = new Dictionary<string, ObjectSnapshot>(StringComparer.Ordinal);
                var currentSceneIds = new Dictionary<int, string>();
                var loadedHandles = new HashSet<int>();
                var reseededHandles = new HashSet<int>();
                var instanceIds = new HashSet<int>();

                for (int i = 0; i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (!IsCaptureScene(scene)) continue;
                    string sceneId = GetSceneId(scene);
                    loadedHandles.Add(scene.handle);
                    currentSceneIds[scene.handle] = sceneId;
                    if (!knownSceneIds.TryGetValue(scene.handle, out string oldSceneId)
                        || !string.Equals(oldSceneId, sceneId, StringComparison.Ordinal))
                        reseededHandles.Add(scene.handle);
                    AddSceneObjects(scene, sceneId, current, knownObjects, instanceIds);
                }

                foreach (KeyValuePair<string, ObjectSnapshot> pair in knownObjects)
                {
                    if (current.ContainsKey(pair.Key)) continue;
                    if (reseededHandles.Contains(pair.Value.SceneHandle)) continue;
                    // Unloading a Scene removes its objects from the active hierarchy, not from history.
                    if (!loadedHandles.Contains(pair.Value.SceneHandle)) continue;
                    QueueChange("object-deleted", pair.Value, null);
                }

                foreach (KeyValuePair<string, ObjectSnapshot> pair in current)
                {
                    if (reseededHandles.Contains(pair.Value.SceneHandle)) continue;
                    if (!knownObjects.TryGetValue(pair.Key, out ObjectSnapshot before))
                    {
                        QueueChange("object-created", null, pair.Value);
                        continue;
                    }
                    if (SameTransform(before, pair.Value)) continue;
                    QueueChange("transform-changed", before, pair.Value);
                }

                knownObjects.Clear();
                foreach (KeyValuePair<string, ObjectSnapshot> pair in current) knownObjects.Add(pair.Key, pair.Value);
                knownSceneIds.Clear();
                foreach (KeyValuePair<int, string> pair in currentSceneIds) knownSceneIds.Add(pair.Key, pair.Value);
                PruneEphemeralIdentities(instanceIds);
            }
            catch (Exception exception) { ReportCaptureError(exception); }
        }

        private static void AddSceneObjects(Scene scene, string sceneId,
            Dictionary<string, ObjectSnapshot> destination, Dictionary<string, ObjectSnapshot> previous,
            HashSet<int> instanceIds)
        {
            GameObject[] roots = scene.GetRootGameObjects();
            foreach (GameObject root in roots)
                AddTransformTree(root.transform, sceneId, destination, previous, instanceIds);
        }

        private static void AddTransformTree(Transform transform, string sceneId,
            Dictionary<string, ObjectSnapshot> destination, Dictionary<string, ObjectSnapshot> previous,
            HashSet<int> instanceIds)
        {
            if (transform == null || (transform.gameObject.hideFlags & HideFlags.HideInHierarchy) != 0) return;

            instanceIds.Add(transform.gameObject.GetInstanceID());
            ObjectSnapshot prior = null;
            string objectId = GetObjectId(transform.gameObject, sceneId);
            if (previous != null) previous.TryGetValue(objectId, out prior);
            ObjectSnapshot snapshot = CaptureSnapshot(transform.gameObject, prior, prior == null);
            destination[objectId] = snapshot;

            for (int i = 0; i < transform.childCount; i++)
                AddTransformTree(transform.GetChild(i), sceneId, destination, previous, instanceIds);
        }

        private static ObjectSnapshot CaptureSnapshot(GameObject gameObject, ObjectSnapshot previous, bool includeAssets)
        {
            string sceneId = GetSceneId(gameObject.scene);
            string objectId = GetObjectId(gameObject, sceneId);
            Transform transform = gameObject.transform;
            var componentTypes = new List<string>();
            foreach (Component component in gameObject.GetComponents<Component>())
                componentTypes.Add(component == null ? "<missing>" : component.GetType().FullName);

            string[] assetGuids = previous != null ? previous.AssetGuids : null;
            bool hasAssetManifest = previous != null && previous.HasAssetManifest;
            if (includeAssets)
            {
                assetGuids = CollectAssetGuids(gameObject, out hasAssetManifest);
            }

            return new ObjectSnapshot
            {
                SceneHandle = gameObject.scene.handle,
                SceneId = sceneId,
                ObjectId = objectId,
                Name = gameObject.name,
                ParentId = transform.parent != null ? GetObjectId(transform.parent.gameObject, sceneId) : string.Empty,
                SiblingIndex = transform.GetSiblingIndex(),
                Active = gameObject.activeSelf,
                LocalPosition = transform.localPosition,
                LocalRotation = transform.localRotation,
                LocalScale = transform.localScale,
                ComponentTypes = componentTypes.ToArray(),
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

        private static string GetSceneId(Scene scene)
        {
            if (!string.IsNullOrEmpty(scene.path))
            {
                string guid = AssetDatabase.AssetPathToGUID(scene.path);
                if (Guid.TryParseExact(guid, "N", out Guid parsed) && parsed != Guid.Empty)
                    return parsed.ToString("N");
            }

            string sceneKey = !string.IsNullOrEmpty(scene.path) ? scene.path : scene.name;
            string key = "Hindsight.SceneSession." + sceneKey;
            string sessionId = SessionState.GetString(key, string.Empty);
            if (string.IsNullOrEmpty(sessionId))
            {
                sessionId = Guid.NewGuid().ToString("N");
                SessionState.SetString(key, sessionId);
            }
            return "session:" + sessionId;
        }

        private static string GetObjectId(GameObject gameObject, string sceneId)
        {
            int instanceId = gameObject.GetInstanceID();
            string objectId = null;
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

            if (string.IsNullOrEmpty(objectId))
            {
                string key = "Hindsight.ObjectSession." + sceneId + "." + instanceId;
                objectId = SessionState.GetString(key, string.Empty);
                if (ephemeralIdentities.TryGetValue(instanceId, out EphemeralIdentity collision)
                    && !ReferenceEquals(collision.Target, gameObject)) objectId = string.Empty;
                if (string.IsNullOrEmpty(objectId))
                {
                    objectId = "session-object:" + Guid.NewGuid().ToString("N");
                    SessionState.SetString(key, objectId);
                }
            }

            ephemeralIdentities[instanceId] = new EphemeralIdentity(gameObject, objectId);
            return objectId;
        }

        private static void PruneEphemeralIdentities(HashSet<int> activeInstanceIds)
        {
            var stale = new List<int>();
            foreach (int instanceId in ephemeralIdentities.Keys)
                if (!activeInstanceIds.Contains(instanceId)) stale.Add(instanceId);
            foreach (int instanceId in stale) ephemeralIdentities.Remove(instanceId);
        }

        private static bool SameTransform(ObjectSnapshot left, ObjectSnapshot right)
            => string.Equals(left.ParentId, right.ParentId, StringComparison.Ordinal)
                && left.SiblingIndex == right.SiblingIndex
                && left.LocalPosition == right.LocalPosition
                && left.LocalRotation == right.LocalRotation
                && left.LocalScale == right.LocalScale;

        private static void QueueChange(string kind, ObjectSnapshot before, ObjectSnapshot after)
        {
            ObjectSnapshot subject = after ?? before;
            if (source == null || subject == null) return;
            var payload = new SceneChangePayload
            {
                schemaVersion = 1,
                objectId = subject.ObjectId,
                before = before != null ? ToState(before) : null,
                after = after != null ? ToState(after) : null
            };
            byte[] bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(payload));
            string[] manifest = MergeAssetGuids(before, after);
            var record = new HistoryRecord(Guid.NewGuid(), DateTime.UtcNow.Ticks,
                subject.SceneId, BranchId, kind, 1, bytes, manifest);
            source.Enqueue(record);
            RecordCaptured?.Invoke(record);
            HistoryChanged?.Invoke();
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

        private static ObjectState ToState(ObjectSnapshot snapshot)
            => new ObjectState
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
            EditorApplication.delayCall -= ReconcileHierarchy;
            if (initialized && LastError == null)
            {
                hierarchyScheduled = false;
                ReconcileHierarchy();
                DrainQueuedRecords();
            }
            EditorApplication.hierarchyChanged -= OnHierarchyChanged;
            Undo.postprocessModifications -= OnPostprocessModifications;
            Undo.undoRedoPerformed -= OnUndoRedo;
            EditorApplication.update -= FlushTransformsWhenIdle;
            transformUpdateSubscribed = false;
            hierarchyScheduled = false;
            initialized = false;
            pendingTransforms.Clear();

            if (polling != null)
            {
                polling.Dispose();
            }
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
            knownObjects.Clear();
            knownSceneIds.Clear();
            ephemeralIdentities.Clear();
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
            public string[] AssetGuids;
            public bool HasAssetManifest;
        }

        private sealed class EphemeralIdentity
        {
            public readonly GameObject Target;
            public readonly string Id;
            public EphemeralIdentity(GameObject target, string id) { Target = target; Id = id; }
        }

        private sealed class PendingTransform
        {
            public readonly ObjectSnapshot Before;
            public readonly GameObject Target;
            public PendingTransform(ObjectSnapshot before, GameObject target)
            {
                Before = before;
                Target = target;
            }
        }

        internal static void InvalidateAssetDependencyCache() => assetDependencyCache.Clear();

        [Serializable]
        private sealed class SceneChangePayload
        {
            public int schemaVersion;
            public string objectId;
            public ObjectState before;
            public ObjectState after;
        }

        [Serializable]
        private sealed class ObjectState
        {
            public string name;
            public string parentId;
            public int siblingIndex;
            public bool active;
            public Vector3 localPosition;
            public Quaternion localRotation;
            public Vector3 localScale;
            public string[] componentTypes;
        }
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
