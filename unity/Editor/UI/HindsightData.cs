using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>Remove Hindsight data (Blender's "Remove Hindsight data from this file"): lists what goes, asks, then
    /// deletes Hindsight's own files in the project's .hindsight folder (the history journal and the files beside it,
    /// the engine journal) and nothing else. The preferences and time-lapse exports are kept.</summary>
    public static class HindsightData
    {
        public const string Title = "Remove Hindsight data";
        public const string ButtonText = "Remove Hindsight data…";
        public const string MenuPath = "Window/Hindsight/Remove Hindsight Data…";
        public const string Folder = ".hindsight";

        [MenuItem(MenuPath, false, 100)]
        private static void RemoveFromMenu() => Remove();

        /// <summary>Hindsight's files under <paramref name="projectRoot"/>.</summary>
        public static List<string> Files(string projectRoot)
        {
            var files = new List<string>();
            string folder = Path.Combine(projectRoot, Folder);
            if (!Directory.Exists(folder)) return files;
            foreach (string file in Directory.GetFiles(folder, "*", SearchOption.AllDirectories))
            {
                string name = Path.GetFileName(file);
                if (name.EndsWith(".hnd", StringComparison.OrdinalIgnoreCase) || name.IndexOf(".hnd.", StringComparison.OrdinalIgnoreCase) >= 0
                    || name.StartsWith("engine.journal", StringComparison.OrdinalIgnoreCase)) files.Add(file);
            }
            return files;
        }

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
            foreach (string file in files) bytes += new FileInfo(file).Length;
            string message = files.Count == 0
                ? "This project has no Hindsight data."
                : "This deletes the recorded history of every Scene in this project: " + files.Count + (files.Count == 1 ? " file" : " files")
                  + " in " + Folder + " (" + EditorUtility.FormatBytes(bytes) + "). It can't be undone.\n\n"
                  + "Your Hindsight preferences and time-lapse exports are kept.";
            confirm = confirm ?? ((t, m) => EditorUtility.DisplayDialog(t, m, files.Count == 0 ? "OK" : "Remove", files.Count == 0 ? "" : "Cancel"));
            if (!confirm(Title, message) || files.Count == 0) return false;

            int removed = HindsightSceneCapture.WhileStopped(() => Delete(projectRoot));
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
