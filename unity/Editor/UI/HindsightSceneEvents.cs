using System;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor
{
    /// <summary>Scene-level steps (#183), each a step in that scene's own timeline written through the capture's step
    /// writer: a scene made, opened or loaded, closed (unloaded or removed), saved under a new path, or renamed or moved
    /// in the Project. They change no object, so the preview and a jump pass over them. A scene deleted in the Project
    /// takes its history with it (#224's postprocessor), so that is a boundary, not a step.</summary>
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

        public static bool IsSceneEvent(string kind) => kind != null && kind.StartsWith("scene-", StringComparison.Ordinal);

        internal static SceneStep Step(string kind, string sceneId, Scene scene, string mode = null, bool removed = false, bool discardedChanges = false)
            => Step(kind, sceneId, scene.name, scene.path, mode, removed, discardedChanges);

        internal static SceneStep Step(string kind, string sceneId, string name, string path, string mode = null, bool removed = false, bool discardedChanges = false)
            => new SceneStep
            {
                SceneId = sceneId,
                Scene = new SceneEvent
                {
                    kind = kind, sceneId = sceneId, name = name ?? string.Empty, path = path ?? string.Empty,
                    mode = mode ?? string.Empty, removed = removed, discardedChanges = discardedChanges
                }
            };

        internal static string ModeName(OpenSceneMode mode)
        {
            switch (mode)
            {
                case OpenSceneMode.Single: return "single";
                case OpenSceneMode.Additive: return "additive";
                default: return "additive-without-loading";
            }
        }
    }

    /// <summary>What happened to a whole scene; field names are the history format's (a step payload's <c>scene</c>).</summary>
    [Serializable]
    public sealed class SceneEvent
    {
        public string kind;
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

    internal sealed class HindsightSceneAssetPostprocessor : AssetPostprocessor
    {
        private static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
        {
            for (int i = 0; i < moved.Length; i++)
                if (moved[i].EndsWith(".unity", StringComparison.OrdinalIgnoreCase))
                {
                    string guid = AssetDatabase.AssetPathToGUID(moved[i]);
                    if (!Guid.TryParseExact(guid, "N", out Guid parsed) || parsed == Guid.Empty) continue;
                    SceneStep step = HindsightSceneEvents.Step(HindsightSceneEvents.Renamed, parsed.ToString("N"),
                        Path.GetFileNameWithoutExtension(moved[i]), moved[i]);
                    step.Scene.previousName = Path.GetFileNameWithoutExtension(movedFrom[i]);
                    step.Scene.previousPath = movedFrom[i];
                    HindsightSceneCapture.WriteSceneStep(step);
                }
        }
    }
}
