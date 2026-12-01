using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;

namespace Hindsight.Data
{
    // Durable deletion intent is committed before rewriting payloads. It contains GUIDs only, each with the time its
    // asset was made again ("guid ticks"): Unity gives an asset made again at a recently deleted path the same GUID,
    // and only the records up to that time belong to the deleted asset. A bare GUID covers every record.
    internal sealed class AssetDeletionPolicy
    {
        private const string Header = "HINDSIGHT-DELETED-ASSETS-1";
        private const long Always = long.MaxValue;
        private readonly string path;
        private readonly SortedDictionary<string, long> guids = new SortedDictionary<string, long>(StringComparer.Ordinal);
        internal bool RemoveUntracked { get; private set; }
        internal bool HasRules => RemoveUntracked || guids.Count != 0;

        internal AssetDeletionPolicy(string journalPath)
        {
            path = journalPath + ".deleted-assets";
            if (!File.Exists(path)) return;
            string[] lines = File.ReadAllLines(path, HistoryCodec.Utf8);
            if (lines.Length < 2 || lines[0] != Header || (lines[1] != "0" && lines[1] != "1"))
                throw new InvalidDataException("Damaged asset-deletion policy; refusing to expose history.");
            RemoveUntracked = lines[1] == "1";
            for (int i = 2; i < lines.Length; i++)
            {
                string[] parts = lines[i].Split(' ');
                long until = Always;
                if (parts.Length > 2 || (parts.Length == 2 && !long.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out until)))
                    throw new InvalidDataException("Damaged asset-deletion policy; refusing to expose history.");
                guids[HistoryRecord.NormalizeAssetGuid(parts[0])] = until;
            }
        }

        internal bool Add(IEnumerable<string> assets, bool removeUntracked)
        {
            // Validate the entire request before changing the policy.
            var additions = new SortedSet<string>(StringComparer.Ordinal);
            foreach (string guid in assets) additions.Add(HistoryRecord.NormalizeAssetGuid(guid));
            bool changed = removeUntracked && !RemoveUntracked;
            foreach (string guid in additions) changed |= !guids.TryGetValue(guid, out long until) || until != Always;
            if (!changed) return false;
            RemoveUntracked |= removeUntracked;
            foreach (string guid in additions) guids[guid] = Always;
            Save();
            return true;
        }

        /// <summary>Deleted GUIDs whose asset exists again: records written after utcTicks are the new asset's.
        /// The deleted asset's own records were redacted when its GUID was added, so none of them come back.</summary>
        internal bool Restore(IEnumerable<string> assets, long utcTicks)
        {
            bool changed = false;
            foreach (string asset in assets)
            {
                string guid = HistoryRecord.NormalizeAssetGuid(asset);
                if (!guids.TryGetValue(guid, out long until) || until != Always) continue;
                guids[guid] = utcTicks;
                changed = true;
            }
            if (changed) Save();
            return changed;
        }

        private void Save()
        {
            string temporary = path + ".tmp";
            using (var file = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None))
            using (var writer = new StreamWriter(file, HistoryCodec.Utf8, 1024, true))
            {
                writer.WriteLine(Header);
                writer.WriteLine(RemoveUntracked ? "1" : "0");
                foreach (KeyValuePair<string, long> guid in guids)
                    writer.WriteLine(guid.Value == Always ? guid.Key : guid.Key + " " + guid.Value.ToString(CultureInfo.InvariantCulture));
                writer.Flush();
                file.Flush(true);
            }
            if (File.Exists(path)) File.Replace(temporary, path, null);
            else File.Move(temporary, path);
        }

        internal HistoryRecord Apply(HistoryRecord record)
        {
            bool removed = !record.HasAssetManifest && RemoveUntracked;
            foreach (string guid in record.AssetGuids) removed |= Covers(guid, record);
            if (Guid.TryParseExact(record.SceneId, "N", out var scene)) removed |= Covers(scene.ToString("N"), record);
            return removed ? record.WithoutAssetData() : record;
        }

        private bool Covers(string guid, HistoryRecord record)
            => guids.TryGetValue(guid, out long until) && record.UtcTicks <= until;
    }
}
