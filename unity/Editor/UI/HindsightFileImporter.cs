using System;
using System.Collections.Generic;
using System.IO;
using Hindsight.Data;
using UnityEditor;
using UnityEditor.AssetImporters;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>Shows a scene's .hindsight file in the Project: its size, steps, checkpoints and newest steps (#198). It
    /// only reads the file, never rewrites it; a damaged file imports with its error shown.</summary>
    [ScriptedImporter(1, HindsightFile.Extension)]
    public sealed class HindsightFileImporter : ScriptedImporter
    {
        public const int PreviewSteps = 10;

        public override void OnImportAsset(AssetImportContext ctx)
        {
            var asset = ScriptableObject.CreateInstance<HindsightHistoryAsset>();
            try
            {
                asset.bytes = new FileInfo(ctx.assetPath).Length;
                HindsightFileContents contents = HindsightFile.Read(ctx.assetPath);
                asset.sceneId = contents.SceneId ?? string.Empty;
                asset.steps = contents.Steps.Count;
                asset.checkpoints = contents.Checkpoints.Count;
                var preview = new List<string>();
                for (int i = contents.Steps.Count - 1; i >= 0 && preview.Count < PreviewSteps; i--)
                {
                    HistoryRecord record = contents.RecordAt(i);
                    preview.Add("#" + (i + 1) + "  " + new DateTime(record.UtcTicks, DateTimeKind.Utc).ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss") + "  " + Timeline.SceneHistorySource.Label(record));
                }
                asset.preview = preview.ToArray();
                if (contents.Damage != null)
                {
                    asset.error = contents.Damage;
                    ctx.LogImportWarning("Hindsight: the history file " + ctx.assetPath + " is damaged: " + contents.Damage);
                }
            }
            catch (Exception e) when (e is InvalidDataException || e is IOException || e is UnauthorizedAccessException || e is ArgumentException)
            {
                asset.error = e.Message;
                asset.preview = new string[0];
                ctx.LogImportWarning("Hindsight could not read the history file " + ctx.assetPath + ": " + e.Message);
            }
            ctx.AddObjectToAsset("history", asset);
            ctx.SetMainObject(asset);
        }
    }

    [CustomEditor(typeof(HindsightHistoryAsset))]
    internal sealed class HindsightHistoryAssetEditor : UnityEditor.Editor
    {
        public override void OnInspectorGUI()
        {
            var asset = (HindsightHistoryAsset)target;
            if (!string.IsNullOrEmpty(asset.error)) EditorGUILayout.HelpBox("Hindsight could not read all of this history file: " + asset.error, MessageType.Error);
            string scene = AssetDatabase.GUIDToAssetPath(asset.sceneId);
            EditorGUILayout.LabelField("Scene", string.IsNullOrEmpty(scene) ? asset.sceneId : scene);
            EditorGUILayout.LabelField("Size", EditorUtility.FormatBytes(asset.bytes));
            EditorGUILayout.LabelField("Steps", asset.steps.ToString("N0"));
            EditorGUILayout.LabelField("Full scene copies", asset.checkpoints.ToString("N0"));
            EditorGUILayout.HelpBox(HindsightData.ShareNote, MessageType.Info);
            if (asset.preview.Length == 0) return;
            EditorGUILayout.LabelField("Newest steps", EditorStyles.boldLabel);
            foreach (string line in asset.preview) EditorGUILayout.LabelField(line);
        }
    }

    /// <summary>A scene's history goes where the scene goes: moving or renaming it moves its .hindsight file, deleting
    /// it moves the file to the recycle bin (#310), and the asset-deletion policy reaches the engine journal and the files.</summary>
    internal sealed class HindsightFilePostprocessor : AssetPostprocessor
    {
        private static void OnPostprocessAllAssets(string[] importedAssets, string[] deletedAssets, string[] movedAssets, string[] movedFromAssetPaths)
        {
            for (int i = 0; i < movedAssets.Length; i++)
            {
                if (!IsScene(movedAssets[i])) continue;
                string from = HindsightFile.SiblingOf(movedFromAssetPaths[i]), to = HindsightFile.SiblingOf(movedAssets[i]);
                if (!Named(from) || Named(to)) continue; // it moved with the scene, or something else is in the way
                string error = AssetDatabase.MoveAsset(from, to);
                if (!string.IsNullOrEmpty(error)) Debug.LogError("Hindsight could not move the history " + from + " with its scene: " + error);
            }
            if (Array.Exists(importedAssets, a => a.EndsWith("." + HindsightFile.Extension, StringComparison.OrdinalIgnoreCase))) HindsightSceneCapture.FileImported();
            var gone = new List<string>();
            foreach (string path in deletedAssets)
            {
                if (path.EndsWith("." + HindsightFile.Extension, StringComparison.OrdinalIgnoreCase)) continue;
                string guid = AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.IncludeRecentlyDeletedAssets);
                // A delete #226 keeps walkable is a step, not the end of the asset's history (the review on #173, problem 2).
                if (!AssetHistoryCleanup.Walkable(guid)) gone.Add(guid);
                if (!IsScene(path)) continue;
                string history = HindsightFile.SiblingOf(path);
                List<string> files = HindsightFile.OthersOf(guid, history);
                if (File.Exists(history)) files.Add(history);
                foreach (string file in files)
                    if (!EngineStepWriter.Trash(file))
                        Debug.LogWarning("Hindsight could not move the history " + file + " to the recycle bin with its scene; it is left where it is.");
            }
            if (gone.Count > 0) HindsightSceneCapture.PurgeAssets(gone);
        }

        /// <summary>A file with exactly this name, also on a disk that takes "level" and "Level" for one file (#368).</summary>
        private static bool Named(string path)
            => File.Exists(path) && Array.Exists(Directory.GetFiles(Path.GetDirectoryName(path)), f => Path.GetFileName(f) == Path.GetFileName(path));

        private static bool IsScene(string path) => path.EndsWith(".unity", StringComparison.OrdinalIgnoreCase);
    }
}
