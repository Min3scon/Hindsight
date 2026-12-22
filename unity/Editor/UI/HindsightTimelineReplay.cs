using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using Hindsight.Data;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Stopwatch = System.Diagnostics.Stopwatch;
namespace Hindsight.Editor
{
    /// <summary>Read-only scene stage used to preview recorded object and Transform history.</summary>
    public sealed class HindsightTimelineReplay : PreviewSceneStage
    {
        private static HindsightTimelineReplay activePreview;
        private static readonly Dictionary<string, HindsightSceneHistory> historyCache = new Dictionary<string, HindsightSceneHistory>(StringComparer.Ordinal);
        private Scene sourceScene;
        private string sourceSceneId;
        private HindsightSceneHistory records;
        private readonly Dictionary<string, GameObject> objects = new Dictionary<string, GameObject>(StringComparer.Ordinal);
        private int currentStep;
        private int targetStep;
        private GameObject[] sourceRoots;
        private int nextRoot;
        private bool sceneCloneComplete;
        private List<SceneViewCameraState> sceneViewCameraStates;

        public static bool IsPreviewing => activePreview != null;
        public static int SelectedStep => activePreview != null ? activePreview.currentStep : 0;
        public static int RecordCount => activePreview != null ? activePreview.records.Count : 0;
        public static string PreviewSceneId => activePreview != null ? activePreview.sourceSceneId : null;
        public static bool IsSettled => activePreview != null && activePreview.sceneCloneComplete
            && activePreview.currentStep == activePreview.targetStep;
        internal static bool IsCopied => activePreview != null && activePreview.sceneCloneComplete;
        internal static Scene PreviewScene => activePreview != null ? activePreview.scene : default;
        internal static Scene SourceScene => activePreview != null ? activePreview.sourceScene : default;

        /// <summary>Goes up with every replayed step that can change the picture: the same number, the same scene.</summary>
        internal static int PictureVersion => activePreview != null ? activePreview.pictureVersion : 0;
        private int pictureVersion;

        internal static bool TryGetPreviewObject(string objectId, out GameObject previewObject)
        {
            previewObject = null;
            return activePreview != null && !string.IsNullOrEmpty(objectId)
                && activePreview.objects.TryGetValue(objectId, out previewObject) && previewObject != null;
        }

        /// <summary>#200: the world bounds of what records from..to-1 changed, as the preview shows them now: each active
        /// changed object's enabled renderers (its children's too), or its position when it has none. Null when none of
        /// it is visible (deleted, inactive or scene settings only).</summary>
        internal static Bounds? ChangedBounds(int from, int to)
        {
            Bounds? shot = null;
            if (activePreview == null) return null;
            for (int i = Mathf.Max(0, from); i < to && i < activePreview.records.Count; i++)
            {
                SceneChangePayload payload = ReadPayload(activePreview.records.ReadAt(i));
                if (payload == null) continue;
                if (payload.objects == null || payload.objects.Length == 0) activePreview.AddToShot(ref shot, payload.objectId);
                else foreach (ObjectEntry entry in payload.objects)
                        if (!IsSceneSettings(entry)) activePreview.AddToShot(ref shot, entry.objectId);
            }
            return shot;
        }

        private void AddToShot(ref Bounds? shot, string objectId)
        {
            if (objectId == null || !objects.TryGetValue(objectId, out GameObject gameObject) || gameObject == null
                || !gameObject.activeInHierarchy) return;
            bool rendered = false;
            foreach (Renderer renderer in gameObject.GetComponentsInChildren<Renderer>())
                if (renderer.enabled) { HindsightCamrig.Encapsulate(ref shot, renderer.bounds); rendered = true; }
            if (!rendered) HindsightCamrig.Encapsulate(ref shot, new Bounds(gameObject.transform.position, Vector3.zero));
        }

        public override string assetPath => string.Empty;
        protected override GUIContent CreateHeaderContent() => new GUIContent("Hindsight Preview");

        static HindsightTimelineReplay()
        {
            HindsightSceneCapture.CaptureSessionChanged += ClearHistoryCache;
            HistoryJournal.Rewritten += OnJournalRewritten;
        }

        private static void OnJournalRewritten(string path)
        {
            if (activePreview != null && string.Equals(activePreview.records.JournalPath, path, StringComparison.OrdinalIgnoreCase))
                EndPreview();
            if (historyCache.Count == 0) return;
            var stale = new List<string>();
            foreach (KeyValuePair<string, HindsightSceneHistory> pair in historyCache)
                if (string.Equals(pair.Value.JournalPath, path, StringComparison.OrdinalIgnoreCase)) stale.Add(pair.Key);
            foreach (string key in stale)
            {
                historyCache[key].Dispose();
                historyCache.Remove(key);
            }
        }

        /// <summary>Closes the histories kept open for the timeline, so their files can be removed.</summary>
        internal static void ClearHistoryCache()
        {
            foreach (HindsightSceneHistory history in historyCache.Values)
                if (activePreview == null || !ReferenceEquals(history, activePreview.records)) history.Dispose();
            historyCache.Clear();
        }

        public static bool BeginPreview(Scene scene, int step)
        {
            if (activePreview != null)
            {
                activePreview.SetStep(step);
                return true;
            }
            if (!scene.IsValid() || !scene.isLoaded || EditorSceneManager.IsPreviewScene(scene)) return false;

            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            HindsightSceneHistory history = GetOrCreateHistory(sceneId);
            if (history.Count == 0) return false;

            var preview = CreateInstance<HindsightTimelineReplay>();
            preview.name = "Hindsight Preview";
            preview.sourceScene = scene;
            preview.sourceSceneId = sceneId;
            preview.records = history;
            // The clone is the live scene, which is at its position (behind the last step after a jump or Unity's undo).
            preview.currentStep = Position(sceneId, history.Count);
            preview.targetStep = preview.currentStep;
            preview.sceneViewCameraStates = CaptureSceneViewCameraStates();
            activePreview = preview;
            StageUtility.GoToStage(preview, true);
            preview.RestoreSceneViewCameraStates();
            EditorApplication.delayCall += preview.RestoreSceneViewCameraStates;
            preview.SetStep(step);
            return true;
        }

        /// <summary>The step the live scene is at (#178, #179): the recorder's position, or the last of <paramref name="count"/>
        /// steps while nothing records.</summary>
        internal static int Position(string sceneId, int count)
            => (HindsightSceneCapture.StepWriter ?? HindsightSceneCapture.DefaultWriter) is EngineStepWriter writer
                ? Math.Min(count, writer.Position(sceneId)) : count;

        public static void SetSelectedStep(int step)
        {
            if (activePreview != null) activePreview.SetStep(step);
        }

        public static void EndPreview()
        {
            if (activePreview != null) StageUtility.GoToMainStage();
        }

        protected override bool OnOpenStage()
        {
            if (!base.OnOpenStage()) return false;
            try
            {
                sourceRoots = sourceScene.GetRootGameObjects();
                EditorApplication.update += CloneSceneChunk;
                return true;
            }
            catch (Exception exception)
            {
                Debug.LogError("Hindsight could not create a scene preview: " + exception.Message);
                objects.Clear();
                if (activePreview == this) activePreview = null;
                base.OnCloseStage();
                return false;
            }
        }

        protected override void OnFirstTimeOpenStageInSceneView(SceneView sceneView)
        {
            base.OnFirstTimeOpenStageInSceneView(sceneView);
            RestoreSceneViewCameraState(sceneView);
        }

        private static List<SceneViewCameraState> CaptureSceneViewCameraStates()
        {
            var states = new List<SceneViewCameraState>();
            ArrayList sceneViews = SceneView.sceneViews;
            if (sceneViews != null)
            {
                foreach (object candidate in sceneViews)
                    if (candidate is SceneView sceneView && sceneView != null)
                        states.Add(new SceneViewCameraState(sceneView));
            }

            SceneView activeSceneView = SceneView.lastActiveSceneView;
            bool activeViewCaptured = false;
            foreach (SceneViewCameraState state in states)
                if (state.Matches(activeSceneView)) { activeViewCaptured = true; break; }
            if (!activeViewCaptured && activeSceneView != null)
                states.Add(new SceneViewCameraState(activeSceneView));
            return states;
        }

        private void RestoreSceneViewCameraStates()
        {
            if (activePreview != this || sceneViewCameraStates == null) return;
            foreach (SceneViewCameraState state in sceneViewCameraStates)
                state.Restore();
        }

        private void RestoreSceneViewCameraState(SceneView sceneView)
        {
            if (sceneView == null || sceneViewCameraStates == null) return;
            foreach (SceneViewCameraState state in sceneViewCameraStates)
                if (state.Matches(sceneView)) { state.Restore(); return; }
        }

        private void MapTree(Transform sourceTransform, Transform cloneTransform)
        {
            var pending = new Stack<TransformPair>();
            pending.Push(new TransformPair(sourceTransform, cloneTransform));
            while (pending.Count > 0)
            {
                TransformPair pair = pending.Pop();
                GameObject sourceObject = pair.Source.gameObject;
                GameObject clone = pair.Clone.gameObject;
                clone.name = sourceObject.name;
                clone.hideFlags = HideFlags.NotEditable;
                string objectId = HindsightSceneCapture.GetObjectIdForHistory(sourceObject);
                objects[objectId] = clone;

                if (clone.TryGetComponent(out SkinnedMeshRenderer skinned)) skinned.forceMatrixRecalculationPerRender = true;   // an export draws several steps in one editor update
                foreach (MonoBehaviour behaviour in clone.GetComponents<MonoBehaviour>())
                    if (behaviour != null) behaviour.enabled = false;

                int count = Mathf.Min(pair.Source.childCount, pair.Clone.childCount);
                for (int i = count - 1; i >= 0; i--)
                    pending.Push(new TransformPair(pair.Source.GetChild(i), pair.Clone.GetChild(i)));
            }
        }

        private void CloneSceneChunk()
        {
            if (activePreview != this || sourceRoots == null)
            {
                EditorApplication.update -= CloneSceneChunk;
                return;
            }

            int rootsPerUpdate = HindsightSettings.Preferences != null
                ? Mathf.Clamp(HindsightSettings.Preferences.previewRootsPerUpdate, 1, 128) : 8;
            try
            {
                int cloned = 0;
                while (nextRoot < sourceRoots.Length && cloned < rootsPerUpdate)
                {
                    GameObject root = sourceRoots[nextRoot++];
                    if (root == null || (root.hideFlags & HideFlags.HideInHierarchy) != 0) continue;
                    GameObject clone = Instantiate(root);
                    clone.hideFlags = HideFlags.HideAndDontSave;
                    EditorSceneManager.MoveGameObjectToScene(clone, scene);
                    MapTree(root.transform, clone.transform);
                    cloned++;
                }

                if (nextRoot >= sourceRoots.Length)
                {
                    sourceRoots = null;
                    sceneCloneComplete = true;
                    EditorApplication.update -= CloneSceneChunk;
                    if (currentStep != targetStep) EditorApplication.update += ProcessStepChunk;
                }
                SceneView.RepaintAll();
            }
            catch (Exception exception)
            {
                EditorApplication.update -= CloneSceneChunk;
                Debug.LogError("Hindsight could not finish creating the scene preview: " + exception.Message);
                EndPreview();
            }
        }

        public static HindsightSceneHistory GetHistory(Scene scene, out string sceneId)
        {
            if (activePreview != null)
            {
                sceneId = activePreview.sourceSceneId;
                return activePreview.records;
            }

            sceneId = scene.IsValid() ? HindsightSceneCapture.GetSceneIdForHistory(scene) : string.Empty;
            return GetOrCreateHistory(sceneId);
        }

        private static HindsightSceneHistory GetOrCreateHistory(string sceneId)
        {
            if (!historyCache.TryGetValue(sceneId, out HindsightSceneHistory history))
            {
                history = HindsightSceneCapture.GetSceneHistory(sceneId);
                historyCache.Add(sceneId, history);
            }
            return history;
        }

        protected override void OnCloseStage()
        {
            if (activePreview == this) activePreview = null;
            // The assets walked to go back to their live versions (#195).
            try { HindsightAssetHistory.ShowLive(); }
            catch (Exception exception) { Debug.LogError("Hindsight could not put back the live versions of the assets the preview showed: " + exception.Message); }
            EditorApplication.update -= ProcessStepChunk;
            EditorApplication.update -= CloneSceneChunk;
            sourceRoots = null;
            objects.Clear();
            sceneViewCameraStates = null;
            if (records != null && !historyCache.ContainsValue(records)) records.Dispose();
            base.OnCloseStage();
        }

        private void SetStep(int step)
        {
            if (records == null) return;
            targetStep = Mathf.Clamp(step, 0, records.Count);
            if (currentStep == targetStep)
            {
                EditorApplication.update -= ProcessStepChunk;
                SceneView.RepaintAll();
            }
            else
            {
                EditorApplication.update -= ProcessStepChunk;
                if (sceneCloneComplete) EditorApplication.update += ProcessStepChunk;
            }
        }

        private void ProcessStepChunk()
        {
            if (records == null || activePreview != this || !sceneCloneComplete)
            {
                EditorApplication.update -= ProcessStepChunk;
                return;
            }
            int batchSize = HindsightSettings.Preferences != null
                ? Mathf.Clamp(HindsightSettings.Preferences.previewOperationsPerUpdate, 16, 4096) : 256;
            try { Walk(batchSize, long.MaxValue); }
            catch (Exception exception)
            {
                EditorApplication.update -= ProcessStepChunk;
                Debug.LogError("Hindsight stopped preview replay: " + exception.Message);
                return;
            }

            if (currentStep == targetStep) EditorApplication.update -= ProcessStepChunk;
            SceneView.RepaintAll();
        }

        private void Walk(int batchSize, long deadline)
        {
            for (int applied = 0; currentStep != targetStep && applied < batchSize
                 && (applied == 0 || Stopwatch.GetTimestamp() < deadline); applied++)
            {
                if (currentStep > targetStep)
                {
                    ApplyReverse(records.ReadAt(currentStep - 1));
                    currentStep--;
                }
                else
                {
                    ApplyForward(records.ReadAt(currentStep));
                    currentStep++;
                }
            }
            HindsightAssetHistory.ShowWalked(currentStep == records.Count);
        }

        /// <summary>Walks to the selected step now, not one chunk per editor update, until <paramref name="deadline"/>
        /// (Stopwatch ticks). False while it is not there yet or the scene is still being copied; throws when a step
        /// cannot be replayed, so an export fails instead of waiting for ever.</summary>
        internal static bool Settle(long deadline)
        {
            HindsightTimelineReplay preview = activePreview;
            if (preview == null || !preview.sceneCloneComplete) return false;
            EditorApplication.update -= preview.ProcessStepChunk;
            if (preview.currentStep == preview.targetStep) return true;
            preview.Walk(int.MaxValue, deadline);
            SceneView.RepaintAll();
            HindsightExportClock.Lap(ExportStage.Replay);
            return preview.currentStep == preview.targetStep;
        }
        private void ApplyReverse(HistoryRecord record)
        {
            if (HindsightSceneEvents.IsSceneEvent(record.Kind)) return;   // a scene step changes no object
            SceneChangePayload payload = ReadPayload(record);
            if (payload == null) return;
            if (ChangesPicture(payload)) pictureVersion++;
            HindsightAssetHistory.Walk(payload.assets, false, currentStep - 1);
            if (payload.objects != null && payload.objects.Length > 0)
            {
                // Schema 2: one step can hold several objects; undo them last first.
                for (int i = payload.objects.Length - 1; i >= 0; i--)
                {
                    ObjectEntry entry = payload.objects[i];
                    if (IsSceneSettings(entry)) continue;
                    if (entry.change == "created") SetInactive(entry.objectId);
                    else if (entry.before != null)
                    {
                        ApplyState(entry.objectId, entry.before);
                        ApplyProperties(entry, false);
                    }
                }
                ApplySiblingOrder(payload, false);
                return;
            }
            if (record.Kind == "object-created")
            {
                SetInactive(payload.objectId);
                return;
            }
            if (payload.before != null) ApplyState(payload.objectId, payload.before);
        }

        private void ApplyForward(HistoryRecord record)
        {
            if (HindsightSceneEvents.IsSceneEvent(record.Kind)) return;
            SceneChangePayload payload = ReadPayload(record);
            if (payload == null) return;
            if (ChangesPicture(payload)) pictureVersion++;
            HindsightAssetHistory.Walk(payload.assets, true, currentStep);
            if (payload.objects != null && payload.objects.Length > 0)
            {
                foreach (ObjectEntry entry in payload.objects)
                {
                    if (IsSceneSettings(entry)) continue;
                    if (entry.change == "deleted") SetInactive(entry.objectId);
                    else if (entry.after != null)
                    {
                        ApplyState(entry.objectId, entry.after);
                        ApplyProperties(entry, true);
                    }
                }
                ApplySiblingOrder(payload, true);
                return;
            }
            if (record.Kind == "object-deleted")
            {
                SetInactive(payload.objectId);
                return;
            }
            if (payload.after != null) ApplyState(payload.objectId, payload.after);
        }

        private static SceneChangePayload ReadPayload(HistoryRecord record)
        {
            try { return HindsightJson.FromJson<SceneChangePayload>(System.Text.Encoding.UTF8.GetString(record.CopyPayload())); }
            catch { return null; }
        }

        private static bool ChangesPicture(SceneChangePayload payload)
            => payload.assets != null && payload.assets.Length > 0 || payload.objects == null || payload.objects.Length == 0
               || Array.Exists(payload.objects, entry => !IsSceneSettings(entry));

        // Scene lighting and render settings are recorded, never replayed: the user's lighting stays untouched.
        private static bool IsSceneSettings(ObjectEntry entry)
            => string.Equals(entry.objectId, HindsightSceneCapture.SceneSettingsId, StringComparison.Ordinal);

        /// <summary>Sets a step's recorded field values on the preview object's components, through SerializedObject
        /// writes, one component at a time in the recorded order (an array's size before its elements).</summary>
        private void ApplyProperties(ObjectEntry entry, bool forward)
        {
            if (entry.properties == null || entry.properties.Length == 0) return;
            if (!objects.TryGetValue(entry.objectId, out GameObject gameObject) || gameObject == null) return;
            SerializedObject serialized = null;
            string key = null;
            try
            {
                foreach (PropertyEntry property in entry.properties)
                {
                    if (property.component != key)
                    {
                        if (serialized != null) { serialized.ApplyModifiedPropertiesWithoutUndo(); serialized.Dispose(); }
                        key = property.component;
                        UnityEngine.Object target = FindTarget(gameObject, key);
                        serialized = target != null ? new SerializedObject(target) : null;
                    }
                    if (serialized == null || Skipped(serialized.targetObject, property.path)) continue;
                    if (HindsightPropertyValues.TryWrite(serialized, property.path, forward ? property.after : property.before, PreviewObject, out bool structural)
                        && structural)
                    {
                        serialized.ApplyModifiedPropertiesWithoutUndo();
                        serialized.Update();
                    }
                }
            }
            finally
            {
                if (serialized != null) { serialized.ApplyModifiedPropertiesWithoutUndo(); serialized.Dispose(); }
            }
        }

        private GameObject PreviewObject(string objectId)
            => objects.TryGetValue(objectId, out GameObject gameObject) ? gameObject : null;

        // Scripts stay disabled in the preview (see MapTree), and a component keeps its script.
        private static bool Skipped(UnityEngine.Object target, string path)
            => path == "m_Script" || (path == "m_Enabled" && target is MonoBehaviour);

        /// <summary>The object itself for "UnityEngine.GameObject", otherwise the component named "Type#index".</summary>
        private static UnityEngine.Object FindTarget(GameObject gameObject, string key)
        {
            if (key == HindsightPropertyValues.GameObjectKey) return gameObject;
            int hash = key.LastIndexOf('#');
            if (hash < 0 || !int.TryParse(key.Substring(hash + 1), out int index)) return null;
            string typeName = key.Substring(0, hash);
            foreach (Component component in gameObject.GetComponents<Component>())
                if (component != null && component.GetType().FullName == typeName && index-- == 0) return component;
            return null;
        }

        /// <summary>A reorder records every sibling it moved; placing them in ascending order gives the recorded order
        /// whichever order the entries came in.</summary>
        private void ApplySiblingOrder(SceneChangePayload payload, bool forward)
        {
            var placed = new List<KeyValuePair<int, Transform>>();
            foreach (ObjectEntry entry in payload.objects)
            {
                ObjectState state = forward ? entry.after : entry.before;
                if (IsSceneSettings(entry) || state == null || entry.change == (forward ? "deleted" : "created")) continue;
                if (objects.TryGetValue(entry.objectId, out GameObject gameObject) && gameObject != null)
                    placed.Add(new KeyValuePair<int, Transform>(Mathf.Max(0, state.siblingIndex), gameObject.transform));
            }
            if (placed.Count < 2) return;
            placed.Sort((a, b) => a.Key.CompareTo(b.Key));
            foreach (KeyValuePair<int, Transform> pair in placed) pair.Value.SetSiblingIndex(pair.Key);
        }

        private void SetInactive(string objectId)
        {
            if (objects.TryGetValue(objectId, out GameObject gameObject) && gameObject != null)
                gameObject.SetActive(false);
        }

        private void ApplyState(string objectId, ObjectState state)
        {
            if (!objects.TryGetValue(objectId, out GameObject gameObject) || gameObject == null)
                gameObject = CreatePlaceholder(objectId, state);

            SyncComponents(gameObject, state.componentTypes);
            gameObject.name = state.name;
            gameObject.transform.localPosition = state.localPosition;
            gameObject.transform.localRotation = state.localRotation;
            gameObject.transform.localScale = state.localScale;
            if (!string.IsNullOrEmpty(state.parentId) && objects.TryGetValue(state.parentId, out GameObject parent) && parent != null)
                gameObject.transform.SetParent(parent.transform, false);
            else
                gameObject.transform.SetParent(null, false);
            gameObject.transform.SetSiblingIndex(Mathf.Max(0, state.siblingIndex));
            gameObject.SetActive(state.active);
        }

        private GameObject CreatePlaceholder(string objectId, ObjectState state)
        {
            var gameObject = new GameObject(state.name);
            gameObject.SetActive(false);
            gameObject.hideFlags = HideFlags.NotEditable;
            EditorSceneManager.MoveGameObjectToScene(gameObject, scene);
            objects[objectId] = gameObject;
            return gameObject;
        }

        private static void SyncComponents(GameObject gameObject, string[] typeNames)
        {
            if (typeNames == null) return;
            var wanted = new HashSet<string>(typeNames, StringComparer.Ordinal);
            foreach (Component component in gameObject.GetComponents<Component>())
            {
                if (component == null || component is Transform || wanted.Contains(component.GetType().FullName)) continue;
                DestroyImmediate(component);
            }

            foreach (string typeName in typeNames)
            {
                if (string.IsNullOrEmpty(typeName) || typeName == typeof(Transform).FullName) continue;
                bool exists = false;
                foreach (Component component in gameObject.GetComponents<Component>())
                    if (component != null && component.GetType().FullName == typeName) { exists = true; break; }
                if (exists) continue;

                Type type = ResolveComponentType(typeName);
                if (type == null || type.IsAbstract) continue;
                try
                {
                    Component added = gameObject.AddComponent(type);
                    if (added is MonoBehaviour behaviour) behaviour.enabled = false;
                    if (added is SkinnedMeshRenderer skinned) skinned.forceMatrixRecalculationPerRender = true;
                }
                catch { }
            }
        }

        private static Type ResolveComponentType(string typeName)
        {
            foreach (Assembly assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type type = assembly.GetType(typeName, false);
                if (type != null && typeof(Component).IsAssignableFrom(type)) return type;
            }
            return null;
        }

        private sealed class SceneViewCameraState
        {
            private readonly SceneView sceneView;
            private readonly Vector3 pivot;
            private readonly Quaternion rotation;
            private readonly Quaternion lastSceneViewRotation;
            private readonly float size;
            private readonly float fieldOfView;
            private readonly bool orthographic;
            private readonly bool in2DMode;

            public SceneViewCameraState(SceneView sceneView)
            {
                this.sceneView = sceneView;
                pivot = sceneView.pivot;
                rotation = sceneView.rotation;
                lastSceneViewRotation = sceneView.lastSceneViewRotation;
                size = sceneView.size;
                fieldOfView = sceneView.cameraSettings.fieldOfView;
                orthographic = sceneView.orthographic;
                in2DMode = sceneView.in2DMode;
            }

            public bool Matches(SceneView candidate) => ReferenceEquals(sceneView, candidate);

            public void Restore()
            {
                if (sceneView == null) return;
                SceneView.CameraSettings cameraSettings = sceneView.cameraSettings;
                cameraSettings.fieldOfView = fieldOfView;
                sceneView.cameraSettings = cameraSettings;
                sceneView.in2DMode = in2DMode;
                sceneView.LookAtDirect(pivot, rotation, size);
                sceneView.orthographic = orthographic;
                sceneView.lastSceneViewRotation = lastSceneViewRotation;
                sceneView.Repaint();
            }
        }

        private readonly struct TransformPair
        {
            public readonly Transform Source;
            public readonly Transform Clone;
            public TransformPair(Transform source, Transform clone) { Source = source; Clone = clone; }
        }

        [Serializable]
        private sealed class SceneChangePayload
        {
            public int schemaVersion;
            public string objectId;
            public ObjectState before;
            public ObjectState after;
            public ObjectEntry[] objects;
            public AssetChange[] assets;
        }

        [Serializable]
        private sealed class ObjectEntry
        {
            public string objectId;
            public string change;
            public ObjectState before;
            public ObjectState after;
            public PropertyEntry[] properties;
        }

        [Serializable]
        private sealed class PropertyEntry
        {
            public string component;
            public string path;
            public string before;
            public string after;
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
}
