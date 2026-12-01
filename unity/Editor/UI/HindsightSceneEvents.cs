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
    /// <summary>Scene-level steps, each a record in that scene's own timeline: a scene made, opened or loaded,
    /// closed (unloaded or removed), saved under a new path, or renamed or moved in the Project. They change
    /// no object, so the preview passes over them. A scene deleted in the Project takes its history with it
    /// (the asset-deletion policy), so that is a boundary, not a step.</summary>
    [InitializeOnLoad]
    public static class HindsightSceneEvents
    {
        public const string Created = "scene-created";
        public const string Opened = "scene-opened";
        public const string Closed = "scene-closed";
        public const string Saved = "scene-saved";
        public const string Renamed = "scene-renamed";

        /// <summary>The Editor state Hindsight never records, for the UI to show.</summary>
        public const string NeverRecorded =
            "Never recorded: the window layout (windows, docked tabs, the Scene View camera), the selection, "
            + "and the Hierarchy's folding, visibility and picking.";

        private const string BranchId = "main";
        private static readonly Dictionary<int, SavingScene> saving = new Dictionary<int, SavingScene>();
        private static Action flushPending;
        private static Action<HistoryRecord> enqueue;

        static HindsightSceneEvents()
        {
            EditorSceneManager.newSceneCreated += OnNewSceneCreated;
            EditorSceneManager.sceneOpened += OnSceneOpened;
            EditorSceneManager.sceneClosing += OnSceneClosing;
            EditorSceneManager.sceneSaving += OnSceneSaving;
            EditorSceneManager.sceneSaved += OnSceneSaved;
        }

        public static bool IsSceneEvent(string kind) => kind != null && kind.StartsWith("scene-", StringComparison.Ordinal);

        /// <summary>Called by the capture when it starts. <paramref name="flush"/> records pending object
        /// changes; <paramref name="sink"/> queues a record in the capture's own source, so scene steps keep
        /// their order with object steps. Nothing is recorded while the capture is stopped.</summary>
        internal static void Attach(Action flush, Action<HistoryRecord> sink)
        {
            flushPending = flush;
            enqueue = sink;
            saving.Clear();
        }

        private static bool IsRecording => enqueue != null && HindsightSceneCapture.IsRecording
            && !EditorApplication.isPlayingOrWillChangePlaymode;

        private static bool ShouldRecord(Scene scene)
            => IsRecording && scene.IsValid() && !EditorSceneManager.IsPreviewScene(scene);

        private static void OnNewSceneCreated(Scene scene, NewSceneSetup setup, NewSceneMode mode)
            => Record(Created, scene, mode == NewSceneMode.Single ? "single" : "additive");

        private static void OnSceneOpened(Scene scene, OpenSceneMode mode)
            => Record(Opened, scene, ModeName(mode));

        private static void OnSceneClosing(Scene scene, bool removingScene)
        {
            if (!ShouldRecord(scene)) return;
            // The closing scene is still loaded: its changes not yet recorded go first.
            flushPending?.Invoke();
            Record(Closed, scene, string.Empty, removingScene, scene.isDirty);
        }

        private static void OnSceneSaving(Scene scene, string path)
        {
            if (!ShouldRecord(scene)) return;
            saving[scene.handle] = new SavingScene(HindsightSceneCapture.GetSceneIdForHistory(scene), scene.name, scene.path);
        }

        private static void OnSceneSaved(Scene scene)
        {
            if (!saving.TryGetValue(scene.handle, out SavingScene before)) return;
            saving.Remove(scene.handle);
            if (!ShouldRecord(scene)) return;
            // A plain save changes nothing in the scene. Saving under a new path gives the scene a new ID, so
            // its timeline starts here, naming the one it came from.
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            if (string.Equals(sceneId, before.SceneId, StringComparison.Ordinal)) return;
            Enqueue(Saved, new SceneEventPayload
            {
                sceneId = sceneId, name = scene.name, path = scene.path,
                previousSceneId = before.SceneId, previousName = before.Name, previousPath = before.Path
            });
        }

        internal static void OnSceneAssetMoved(string path, string previousPath)
        {
            if (!IsRecording) return;
            string guid = AssetDatabase.AssetPathToGUID(path);
            if (!Guid.TryParseExact(guid, "N", out Guid parsed) || parsed == Guid.Empty) return;
            Enqueue(Renamed, new SceneEventPayload
            {
                sceneId = parsed.ToString("N"), name = Path.GetFileNameWithoutExtension(path), path = path,
                previousName = Path.GetFileNameWithoutExtension(previousPath), previousPath = previousPath
            });
        }

        private static void Record(string kind, Scene scene, string mode, bool removed = false, bool discardedChanges = false)
        {
            if (!ShouldRecord(scene)) return;
            Enqueue(kind, new SceneEventPayload
            {
                sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene), name = scene.name, path = scene.path,
                mode = mode, removed = removed, discardedChanges = discardedChanges
            });
        }

        private static void Enqueue(string kind, SceneEventPayload payload)
        {
            if (!IsRecording) return;
            try
            {
                byte[] bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(payload));
                // A step names no asset but its own scene, and a saved scene's GUID is already a dependency of
                // every record in its timeline.
                enqueue(new HistoryRecord(Guid.NewGuid(), DateTime.UtcNow.Ticks, payload.sceneId, BranchId, kind,
                    1, bytes, Array.Empty<string>()));
            }
            catch (Exception exception)
            {
                // These run inside Unity's own scene operations, which must not fail because of Hindsight.
                Debug.LogError("Hindsight could not record a " + kind + " step: " + exception.Message);
            }
        }

        private static string ModeName(OpenSceneMode mode)
        {
            switch (mode)
            {
                case OpenSceneMode.Single: return "single";
                case OpenSceneMode.Additive: return "additive";
                default: return "additive-without-loading";
            }
        }

        private readonly struct SavingScene
        {
            public readonly string SceneId, Name, Path;
            public SavingScene(string sceneId, string name, string path) { SceneId = sceneId; Name = name; Path = path; }
        }

        [Serializable]
        private sealed class SceneEventPayload
        {
            public int schemaVersion = 1;
            public string sceneId;
            public string name;
            public string path;
            public string previousSceneId;
            public string previousName;
            public string previousPath;
            public string mode;
            public bool removed;
            public bool discardedChanges;
        }
    }

    internal sealed class HindsightSceneAssetPostprocessor : AssetPostprocessor
    {
        private static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
        {
            for (int i = 0; i < moved.Length; i++)
                if (moved[i].EndsWith(".unity", StringComparison.OrdinalIgnoreCase))
                    HindsightSceneEvents.OnSceneAssetMoved(moved[i], movedFrom[i]);
        }
    }
}
