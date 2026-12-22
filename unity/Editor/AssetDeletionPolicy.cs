using System;
using System.Collections.Generic;
using System.IO;

namespace Hindsight.Data
{
    // Durable deletion intent is committed before rewriting payloads. It contains GUIDs only.
    internal sealed class AssetDeletionPolicy
    {
        private const string Header = "HINDSIGHT-DELETED-ASSETS-1";
        private readonly string path;
        private readonly SortedSet<string> guids = new SortedSet<string>(StringComparer.Ordinal);
        internal bool RemoveUntracked { get; private set; }
        internal bool HasRules => RemoveUntracked || guids.Count != 0;

        internal AssetDeletionPolicy(string journalPath)
        {
            path = journalPath + ".deleted-assets";
            if (!File.Exists(path)) return;
            try
            {
                string[] lines = File.ReadAllLines(path, HistoryCodec.Utf8);
                if (lines.Length < 2 || lines[0] != Header || (lines[1] != "0" && lines[1] != "1")) throw new ArgumentException("no header");
                RemoveUntracked = lines[1] == "1";
                for (int i = 2; i < lines.Length; i++) guids.Add(HistoryRecord.NormalizeAssetGuid(lines[i]));
            }
            catch (ArgumentException e) // not UTF-8, no header, or a line that is not an asset GUID
            {
                throw new InvalidDataException("Hindsight's list of deleted assets is damaged, so the history stays closed.", e);
            }
        }

        internal bool Add(IEnumerable<string> assets, bool removeUntracked)
        {
            // Validate the entire request before changing the policy.
            var additions = new SortedSet<string>(StringComparer.Ordinal);
            foreach (string guid in assets) additions.Add(HistoryRecord.NormalizeAssetGuid(guid));
            bool changed = removeUntracked && !RemoveUntracked;
            foreach (string guid in additions) changed |= !guids.Contains(guid);
            if (!changed) return false;
            RemoveUntracked |= removeUntracked;
            guids.UnionWith(additions);
            string temporary = path + ".tmp";
            using (var file = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None))
            using (var writer = new StreamWriter(file, HistoryCodec.Utf8, 1024, true))
            {
                writer.WriteLine(Header);
                writer.WriteLine(RemoveUntracked ? "1" : "0");
                foreach (string guid in guids) writer.WriteLine(guid);
                writer.Flush();
                file.Flush(true);
            }
            if (File.Exists(path)) File.Replace(temporary, path, null);
            else File.Move(temporary, path);
            return true;
        }

        internal HistoryRecord Apply(HistoryRecord record)
        {
            bool removed = !record.HasAssetManifest && RemoveUntracked;
            foreach (string guid in record.AssetGuids) removed |= guids.Contains(guid);
            if (Guid.TryParseExact(record.SceneId, "N", out var scene)) removed |= guids.Contains(scene.ToString("N"));
            return removed ? record.WithoutAssetData() : record;
        }
    }
}
