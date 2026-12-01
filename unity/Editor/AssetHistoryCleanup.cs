using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Data
{
    /// <summary>Source-asset lifetime only. Never observes GameObject or hierarchy deletion.</summary>
    [InitializeOnLoad]
    public static class AssetHistoryCleanup
    {
        private static readonly HashSet<string> pendingGuids = new HashSet<string>(StringComparer.Ordinal);
        private static bool hasDeletion;
        private static bool scheduled;
        private static bool running;
        private static double retryAt;
        private static string lastError;

        static AssetHistoryCleanup()
        {
            HistoryJournal.Opened += CheckOpenedJournal;
            HistoryJournal.BeforeAppend += CheckIncomingRecord;
            EditorApplication.update += Retry;
            Schedule(); // Includes assets deleted while Unity was closed.
        }

        internal static void AssetsDeleted(string[] paths)
        {
            if (paths.Length == 0) return;
            hasDeletion = true;
            foreach (string path in paths)
            {
                string guid = AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.IncludeRecentlyDeletedAssets);
                if (Guid.TryParseExact(guid, "N", out var parsed) && parsed != Guid.Empty && !AssetExists(guid))
                    pendingGuids.Add(parsed.ToString("N"));
            }
            // Postprocess runs after deletion. Purge open journals before handing control back.
            Run();
        }

        /// <summary>An asset made again at a recently deleted path gets the deleted asset's GUID back. The deleted
        /// asset's records are already gone; the new asset's records, from now on, are kept.</summary>
        internal static void AssetsImported(string[] paths)
        {
            var guids = new List<string>();
            foreach (string path in paths)
            {
                string guid = AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets);
                if (Guid.TryParseExact(guid, "N", out var parsed) && parsed != Guid.Empty) guids.Add(parsed.ToString("N"));
            }
            if (guids.Count == 0) return;
            try
            {
                var openPaths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var journal in HistoryJournal.ActiveJournals)
                {
                    openPaths.Add(journal.FilePath);
                    journal.RestoreAssets(guids);
                }
                string root = Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight");
                if (!Directory.Exists(root)) return;
                long now = DateTime.UtcNow.Ticks;
                foreach (string file in Directory.GetFiles(root, "*.hnd", SearchOption.AllDirectories))
                    if (!openPaths.Contains(Path.GetFullPath(file)) && File.Exists(file + ".deleted-assets"))
                        new AssetDeletionPolicy(file).Restore(guids, now);
            }
            catch (Exception exception) { Report(exception); }
        }

        /// <summary>Complete the persisted deletion check before capture seeds new records.</summary>
        public static void ValidatePendingDeletions()
        {
            if (EditorApplication.isCompiling || EditorApplication.isUpdating)
                throw new InvalidOperationException("Hindsight asset cleanup is waiting for the Asset Database refresh to finish.");
            Run();
            if (retryAt > 0 || lastError != null)
                throw new IOException(lastError ?? "Hindsight asset cleanup could not finish.");
        }

        private static bool AssetExists(string guid)
        {
            string path = AssetDatabase.GUIDToAssetPath(guid);
            if (string.IsNullOrEmpty(path)) return false;
            return string.Equals(AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets), guid, StringComparison.OrdinalIgnoreCase);
        }

        private static void CheckOpenedJournal(HistoryJournal journal)
        {
            // Opening is also a gate: history cannot be read before missing dependencies are removed.
            Clean(journal);
        }

        private static void CheckIncomingRecord(HistoryJournal journal, HistoryRecord record)
        {
            var removed = new HashSet<string>(StringComparer.Ordinal);
            foreach (string guid in record.AssetGuids)
                if (!AssetExists(guid)) removed.Add(guid);
            if (Guid.TryParseExact(record.SceneId, "N", out var scene) && !AssetExists(scene.ToString("N")))
                removed.Add(scene.ToString("N"));
            if (removed.Count != 0) journal.PurgeAssets(removed);
        }

        private static void Clean(HistoryJournal journal)
        {
            var removed = new HashSet<string>(pendingGuids, StringComparer.Ordinal);
            foreach (string guid in journal.GetReferencedAssetGuids())
                if (!AssetExists(guid)) removed.Add(guid);
            if (removed.Count != 0 || hasDeletion) journal.PurgeAssets(removed);
        }

        private static void Schedule()
        {
            if (scheduled) return;
            scheduled = true;
            EditorApplication.delayCall += Run;
        }

        private static void Run()
        {
            scheduled = false;
            if (running) return;
            if (EditorApplication.isCompiling) { retryAt = EditorApplication.timeSinceStartup + 2; return; }
            running = true;
            bool failed = false;
            try
            {
                var openPaths = new HashSet<string>(Application.platform == RuntimePlatform.WindowsEditor ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
                foreach (var journal in HistoryJournal.ActiveJournals)
                {
                    openPaths.Add(journal.FilePath);
                    try { Clean(journal); }
                    catch (Exception exception) { failed = true; Report(exception); }
                }

                string root = Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight");
                if (Directory.Exists(root))
                    foreach (string file in Directory.GetFiles(root, "*.hnd", SearchOption.AllDirectories))
                    {
                        if (openPaths.Contains(Path.GetFullPath(file))) continue;
                        try
                        {
                            // Opened callback validates and purges each closed journal before exposure.
                            using (var journal = new HistoryJournal(file)) { }
                        }
                        catch (Exception exception) { failed = true; Report(exception); }
                    }
            }
            catch (Exception exception) { failed = true; Report(exception); }
            finally { running = false; }

            if (failed) retryAt = EditorApplication.timeSinceStartup + 5;
            else
            {
                pendingGuids.Clear();
                hasDeletion = false;
                retryAt = 0;
                lastError = null;
            }
        }

        private static void Retry()
        {
            if (retryAt > 0 && EditorApplication.timeSinceStartup >= retryAt) { retryAt = 0; Schedule(); }
        }

        private static void Report(Exception exception)
        {
            string message = "Hindsight could not remove deleted-asset data: " + exception.Message
                + " Close/reopen a faulted journal after fixing file access. Cleanup will retry.";
            if (message == lastError) return;
            lastError = message;
            Debug.LogError(message);
        }
    }

    internal sealed class HindsightAssetPostprocessor : AssetPostprocessor
    {
        private static void OnPostprocessAllAssets(string[] importedAssets, string[] deletedAssets,
            string[] movedAssets, string[] movedFromAssetPaths)
        {
            AssetHistoryCleanup.AssetsDeleted(deletedAssets);
            AssetHistoryCleanup.AssetsImported(importedAssets);
        }
    }
}
