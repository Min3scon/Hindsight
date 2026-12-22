using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Data
{
    /// <summary>Source-asset lifetime only. Never observes GameObject or hierarchy deletion. An asset whose delete is
    /// a step in the history (#184) keeps its history.</summary>
    [InitializeOnLoad]
    public static class AssetHistoryCleanup
    {
        private static readonly HashSet<string> pendingGuids = new HashSet<string>(StringComparer.Ordinal);
        private static bool hasDeletion;
        private static bool scheduled;
        private static bool running;
        private static double retryAt;
        private static string lastError;
        // Assets whose delete is a step in the history (#184): walking back past it makes them again, so they are not
        // missing dependencies. On disk, so a journal opened later doesn't purge them; lost or unreadable, they are purged.
        private static HashSet<string> walkable;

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
            foreach (string path in paths)
            {
                string guid = AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.IncludeRecentlyDeletedAssets);
                if (Walkable(guid)) continue;
                hasDeletion = true;
                if (Guid.TryParseExact(guid, "N", out var parsed) && parsed != Guid.Empty && !AssetExists(guid))
                    pendingGuids.Add(parsed.ToString("N"));
            }
            // Postprocess runs after deletion. Purge open journals before handing control back.
            Run();
        }

        /// <summary>Complete the persisted deletion check before capture seeds new records.</summary>
        public static void ValidatePendingDeletions()
        {
            if (EditorApplication.isCompiling || EditorApplication.isUpdating)
                throw new InvalidOperationException("Hindsight is waiting for Unity to finish importing assets.");
            Run();
            if (retryAt > 0 || lastError != null)
                throw new IOException(lastError ?? "Hindsight could not finish removing the history of deleted assets.");
        }

        /// <summary>The asset's delete is a step in the history (#184): its history is kept, not purged. A GUID the
        /// deletion policy already holds stays purged.</summary>
        public static void KeepHistoryOf(string guid)
        {
            if (!Guid.TryParseExact(guid, "N", out var parsed) || Walkable(guid)) return;
            string normalized = parsed.ToString("N");
            walkable.Add(normalized);
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(WalkablePath));
                File.AppendAllText(WalkablePath, normalized + "\n");
            }
            catch (Exception exception) when (exception is IOException || exception is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight could not note that a deleted asset's history should be kept, so that history is removed the next time Hindsight opens it: " + exception.Message);
            }
        }

        private static string WalkablePath => Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight", "walkable-deletes.txt");

        /// <summary>True when the asset's delete is a step a walk can pass (#184), not the end of its history.</summary>
        /// <summary>Forgets the walkable deletes read, after Remove Hindsight data deleted their file.</summary>
        public static void Reset() => walkable = null;

        public static bool Walkable(string guid)
        {
            if (walkable == null)
            {
                walkable = new HashSet<string>(StringComparer.Ordinal);
                try
                {
                    foreach (string line in File.ReadAllLines(WalkablePath))
                        if (Guid.TryParseExact(line, "N", out var kept)) walkable.Add(kept.ToString("N"));
                }
                catch (Exception exception) when (exception is IOException || exception is UnauthorizedAccessException) { }
            }
            return Guid.TryParseExact(guid, "N", out var parsed) && walkable.Contains(parsed.ToString("N"));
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
                if (!AssetExists(guid) && !Walkable(guid)) removed.Add(guid);
            if (Guid.TryParseExact(record.SceneId, "N", out var scene) && !AssetExists(scene.ToString("N")))
                removed.Add(scene.ToString("N"));
            if (removed.Count != 0) journal.PurgeAssets(removed);
        }

        private static void Clean(HistoryJournal journal)
        {
            var removed = new HashSet<string>(pendingGuids, StringComparer.Ordinal);
            foreach (string guid in journal.GetReferencedAssetGuids())
                if (!AssetExists(guid) && !Walkable(guid)) removed.Add(guid);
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
            string message = "Hindsight could not remove the history of deleted assets: " + exception.Message
                + " It tries again by itself. If this keeps coming back, check that the project's .hindsight folder can be written to.";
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
        }
    }
}
