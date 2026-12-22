using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>Remove Hindsight data (Blender's "Remove Hindsight data from this file"): lists what goes, asks, then
    /// deletes Hindsight's own files and nothing else: in the project's .hindsight folder the journals and the files
    /// beside them, the stored asset copies (#218) and the walkable deletes (#226); under Assets each saved scene's
    /// .hindsight history file and its .meta (#224). The preferences and time-lapse exports are kept.</summary>
    public static class HindsightData
    {
        public const string Title = "Remove Hindsight data";
        public const string ButtonText = "Remove Hindsight data...";
        public const string MenuPath = "Window/Hindsight/Remove Hindsight Data...";
        public const string Folder = ".hindsight";
        private const string AssetCopies = "assets";
        internal const string ShareNote = "The history also holds what was deleted since: names, texts and values. To share the scene without it, leave this file out. "
            + "To share a project without it, copy the project and choose Window > Hindsight > Remove Hindsight Data in the copy.";

        [MenuItem(MenuPath, false, 100)]
        private static void RemoveFromMenu() => Remove();

        /// <summary>Hindsight's files under <paramref name="projectRoot"/>.</summary>
        public static List<string> Files(string projectRoot)
        {
            var files = new List<string>();
            string folder = Path.Combine(projectRoot, Folder);
            if (Directory.Exists(folder))
                foreach (string file in Directory.GetFiles(folder, "*", SearchOption.AllDirectories))
                {
                    string name = Path.GetFileName(file);
                    if (name.EndsWith(".hnd", StringComparison.OrdinalIgnoreCase) || name.IndexOf(".hnd.", StringComparison.OrdinalIgnoreCase) >= 0
                        || name.StartsWith("engine.journal", StringComparison.OrdinalIgnoreCase)
                        || name.Equals("walkable-deletes.txt", StringComparison.OrdinalIgnoreCase)
                        || IsAssetCopy(folder, file)) files.Add(file);
                }
            string assets = Path.Combine(projectRoot, "Assets");
            if (Directory.Exists(assets))
                foreach (string file in Directory.GetFiles(assets, "*." + HindsightFile.Extension + "*", SearchOption.AllDirectories))
                    if (IsSceneFile(file)) files.Add(file);
            return files;
        }

        private static bool IsAssetCopy(string folder, string file)
            => file.Length > folder.Length + AssetCopies.Length + 1
               && string.Compare(file, folder.Length + 1, AssetCopies, 0, AssetCopies.Length, StringComparison.OrdinalIgnoreCase) == 0
               && (file[folder.Length + 1 + AssetCopies.Length] == '/' || file[folder.Length + 1 + AssetCopies.Length] == '\\');

        /// <summary>A saved scene's history file next to it (#224), or that file's .meta.</summary>
        private static bool IsSceneFile(string file)
            => file.EndsWith("." + HindsightFile.Extension, StringComparison.OrdinalIgnoreCase)
               || file.EndsWith("." + HindsightFile.Extension + ".meta", StringComparison.OrdinalIgnoreCase)
               || file.EndsWith("." + HindsightFile.Extension + ".tmp", StringComparison.OrdinalIgnoreCase); // a crash left it

        /// <summary>Deletes <see cref="Files"/>, then the folders that leaves empty; returns how many files went.</summary>
        public static int Delete(string projectRoot)
        {
            List<string> files = Files(projectRoot);
            foreach (string file in files) File.Delete(file);
            string folder = Path.Combine(projectRoot, Folder);
            if (Directory.Exists(folder)) DeleteEmpty(folder);
            return files.Count;
        }

        /// <summary>Asks <paramref name="confirm"/> (title, message; a dialog when null), then removes the data with
        /// the capture stopped. Recording goes on afterwards, into a new history, when Record Everything is on.</summary>
        public static bool Remove(Func<string, string, bool> confirm = null)
        {
            string projectRoot = Path.GetDirectoryName(Application.dataPath);
            List<string> files = Files(projectRoot);
            long bytes = 0;
            int sceneFiles = 0, copies = 0;
            string folder = Path.Combine(projectRoot, Folder);
            foreach (string file in files)
            {
                bytes += new FileInfo(file).Length;
                if (IsSceneFile(file) && !file.EndsWith(".meta", StringComparison.OrdinalIgnoreCase)) sceneFiles++;
                else if (IsAssetCopy(folder, file)) copies++;
            }
            string message = files.Count == 0
                ? "This project has no Hindsight data."
                : "This deletes the recorded history of every scene in this project: " + files.Count + (files.Count == 1 ? " file" : " files")
                  + " (" + EditorUtility.FormatBytes(bytes) + "): the steps in " + Folder + ", " + sceneFiles + " scene history "
                  + (sceneFiles == 1 ? "file" : "files") + " (." + HindsightFile.Extension + ") next to the scenes, and " + copies
                  + " stored asset " + (copies == 1 ? "copy" : "copies") + ". This can't be undone.\n\n"
                  + "Your scenes, assets, Hindsight settings and time lapses are kept. If recording is on, a new history starts.\n\n"
                  + "To share this project without its history and keep the history yourself, do this in a copy of the project.";
            confirm = confirm ?? ((t, m) => EditorUtility.DisplayDialog(t, m, files.Count == 0 ? "OK" : "Remove", files.Count == 0 ? "" : "Cancel"));
            if (!confirm(Title, message) || files.Count == 0) return false;

            int removed = HindsightSceneCapture.WhileStopped(() =>
            {
                int n = Delete(projectRoot);
                Hindsight.Data.AssetHistoryCleanup.Reset();
                // The scenes' history files were assets: Unity forgets them before recording starts again.
                AssetDatabase.Refresh();
                return n;
            });
            Debug.Log("Hindsight data removed: " + removed + (removed == 1 ? " file." : " files."));
            return true;
        }

        private static void DeleteEmpty(string folder)
        {
            foreach (string sub in Directory.GetDirectories(folder)) DeleteEmpty(sub);
            if (Directory.GetFileSystemEntries(folder).Length == 0) Directory.Delete(folder);
        }
    }
}
