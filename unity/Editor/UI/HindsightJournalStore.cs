using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Hindsight.Data;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>The engine journal as the one source of history (#180): the timeline and replay read the steps this
    /// writer holds, so a step is there as soon as it is written. Opening it recovers a torn write (the engine cuts
    /// the broken tail off) and a compaction a crash interrupted, and moves an old baseline journal into it once.
    /// Compaction rewrites it crash-safely (a copy, synced, swapped in), keeping every step and checkpoint.</summary>
    public sealed partial class EngineStepWriter
    {
        /// <summary>Compaction runs when what it drops is at least this share of the journal.</summary>
        public const double CompactShare = 0.25;
        private int checkpointsSeen = -1;
        private static readonly Dictionary<(string, int), Checkpoint> None = new Dictionary<(string, int), Checkpoint>();

        public string JournalPath { get; private set; }

        public int TotalSteps
        {
            get { int n = 0; foreach (SceneHistory h in scenes.Values) n += h.Steps.Count; return n; }
        }

        /// <summary>Step <paramref name="index"/> of a scene, as the timeline reads it.</summary>
        public HistoryRecord RecordAt(string sceneId, int index)
        {
            SceneHistory h = History(sceneId);
            if (index < 0 || index >= h.Metas.Count) throw new ArgumentOutOfRangeException(nameof(index));
            return Meta.ToRecord(h.Metas[index], h.Steps[index]);
        }

        private static string CompactPath(string path) => path + ".compact";

        private void Open(string path, string oldJournal)
        {
            JournalPath = Path.GetFullPath(path);
            // A compaction that crashed before its swap leaves its copy; the journal itself is whole.
            if (File.Exists(CompactPath(JournalPath))) File.Delete(CompactPath(JournalPath));
            Directory.CreateDirectory(Path.GetDirectoryName(JournalPath));
            journal = new EngineJournal(JournalPath);
            scenes.Clear();
            Index(Migrate(journal.Read(), oldJournal));
            MoveIntoFiles();
        }

        /// <summary>Moves the steps of an old baseline journal (history.hnd) that this journal lacks into it, then
        /// deletes the old one. Steps #189 wrote to both are there already (same ID), so a crash part way only
        /// repeats the move.</summary>
        // shortcut: old-only steps go after this journal's own, wrong only if HINDSIGHT_BASELINE_WRITER recorded them
        // before the engine writer did on the same project; interleave by ticks if that ever matters.
        private List<EngineRecord> Migrate(List<EngineRecord> records, string oldJournal)
        {
            if (string.IsNullOrEmpty(oldJournal) || !File.Exists(oldJournal)) return records;
            var have = new HashSet<Guid>(IdsOf(records));
            var moved = new List<Guid>();
            int left = 0;
            try
            {
                using (var old = new HistoryJournal(oldJournal, true))
                {
                    long offset = HistoryJournal.StartOffset;
                    HistoryPage page;
                    do
                    {
                        page = old.ReadPage(offset);
                        foreach (HistoryEntry entry in page.Entries)
                        {
                            HistoryRecord record = entry.Record;
                            if (record.IsAssetDeleted || have.Contains(record.Id)) continue;
                            string meta = JsonUtility.ToJson(Meta.Of(record));
                            if (!RoundTrips(meta, record)) { left++; continue; } // damaged: it would never read back
                            have.Add(record.Id);
                            journal.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes(meta), record.CopyPayload());
                            moved.Add(record.Id);
                        }
                        offset = page.NextOffset;
                    } while (page.HasMore);
                }
            }
            catch (Exception e) when (e is IOException || e is InvalidDataException || e is UnauthorizedAccessException || e is InvalidOperationException)
            {
                Debug.LogWarning("Hindsight could not read the old history journal " + oldJournal + " (" + e.Message + "); it is kept, and its steps not read so far are left out of the timeline.");
                journal.Flush(true);
                return journal.Read();
            }
            journal.Flush(true);
            records = journal.Read();
            var now = new HashSet<Guid>(IdsOf(records));
            foreach (Guid id in moved)
                if (!now.Contains(id)) throw new IOException("Hindsight: a step of the old journal did not reach " + JournalPath + "; the old journal is kept.");
            if (left > 0)
            {
                Debug.LogWarning("Hindsight: " + left + " steps of the old history journal " + oldJournal + " are damaged and were not moved; it is kept.");
                return records;
            }
            File.Delete(oldJournal);
            return records;
        }

        /// <summary>Whether a step's meta JSON reads back as the same step (a damaged old step may not).</summary>
        private static bool RoundTrips(string meta, HistoryRecord record)
        {
            try
            {
                HistoryRecord back = Meta.ToRecord(meta, new byte[0]);
                return back.Id == record.Id && back.SceneId == record.SceneId && back.Kind == record.Kind && back.BranchId == record.BranchId;
            }
            catch (InvalidDataException) { return false; }
        }

        private static IEnumerable<Guid> IdsOf(List<EngineRecord> records)
        {
            foreach (EngineRecord r in records)
            {
                if (r.Type != EngineJournal.StepRecord) continue;
                Guid id;
                try { id = Meta.ToRecord(Encoding.UTF8.GetString(r.Header), r.Payload).Id; }
                catch (InvalidDataException) { continue; }
                yield return id;
            }
        }

        /// <summary>Compacts when the checkpoints it would drop are at least <see cref="CompactShare"/> of the journal
        /// (each capture start adds a checkpoint at the step the last one was at). Cheap when nothing changed.</summary>
        public bool CompactIfWorthwhile()
        {
            int seen = 0;
            foreach (SceneHistory h in scenes.Values) seen += h.Checkpoints.Count;
            if (seen == checkpointsSeen) return false;
            checkpointsSeen = seen;
            long shadowed = 0;
            foreach (KeyValuePair<(string, int), Checkpoint> drop in Shadowed()) shadowed += drop.Value.Blob.Length;
            long size = new FileInfo(JournalPath).Length;
            if (shadowed == 0 || shadowed < CompactShare * size) return false;
            Compact();
            return true;
        }

        /// <summary>Rewrites the journal crash-safely with every step and every checkpoint a jump can use: a checkpoint
        /// with a later, undamaged one of the same scene at the same step is dropped.</summary>
        public void Compact()
        {
            Dictionary<(string, int), Checkpoint> shadowed = Shadowed();
            Rewrite(shadowed, null, null);
            foreach (KeyValuePair<string, SceneHistory> pair in scenes)
                for (int i = pair.Value.Checkpoints.Count - 1; i >= pair.Value.FileCheckpoints; i--)
                    if (shadowed.ContainsKey((pair.Key, i - pair.Value.FileCheckpoints))) pair.Value.Checkpoints.RemoveAt(i);
            checkpointsSeen = -1;
        }

        /// <summary>Removes a scene's steps, all of them or all but the last <paramref name="keepLast"/>; a kept
        /// tail starts from a checkpoint of the state it was recorded from. How many steps went.</summary>
        public int ClearScene(string sceneId, int keepLast = -1)
        {
            if (keepLast < -1) throw new ArgumentOutOfRangeException(nameof(keepLast));
            SceneHistory h = History(sceneId);
            int count = h.Steps.Count;
            int drop = keepLast < 0 ? count : count - keepLast;
            if (drop <= 0 || count == 0) return 0;
            Checkpoint rebase = null;
            if (keepLast > 0 && h.Checkpoints.Count > 0)
            {
                try
                {
                    byte[] raw = StateAt(sceneId, drop, out _).ToBytes();
                    byte[] blob = Codec.Compress(raw);
                    rebase = new Checkpoint { Step = 0, Blob = blob, Crc = HindsightEngine.Crc32(blob), Raw = raw.Length };
                }
                catch (InvalidDataException e)
                {
                    Debug.LogWarning("Hindsight: no checkpoint for the steps kept of " + sceneId + " (" + e.Message + "); jumps in them are not available.");
                }
            }
            // A checkpoint at the first step kept becomes step 0, unless the rebase is there.
            List<Checkpoint> kept = keepLast < 0 ? new List<Checkpoint>() : h.Checkpoints.FindAll(c => c.Step > drop || (c.Step == drop && rebase == null));
            foreach (Checkpoint c in kept) c.Step -= drop;
            h.Steps.RemoveRange(0, drop);
            h.Metas.RemoveRange(0, drop);
            h.Checkpoints.Clear();
            if (rebase != null) h.Checkpoints.Add(rebase);
            h.Checkpoints.AddRange(kept);
            h.Current = h.Cached = h.Decoded = null;
            h.CachedAt = -1;
            h.DecodedFrom = null;
            string file = fileOf(sceneId);
            if (h.Steps.Count == 0 && file != null && File.Exists(file)) DeleteFile(file);
            if (h.Steps.Count == 0 || !SaveFile(sceneId, h)) Rewrite(None, sceneId, h);
            if (keepLast < 0) scenes.Remove(sceneId);
            checkpointsSeen = -1;
            return drop;
        }

        /// <summary>Checkpoints (by scene and their place among its checkpoints) that a later undamaged one at the same step hides.</summary>
        private Dictionary<(string, int), Checkpoint> Shadowed()
        {
            var shadowed = new Dictionary<(string, int), Checkpoint>();
            foreach (KeyValuePair<string, SceneHistory> pair in scenes)
            {
                List<Checkpoint> list = pair.Value.Checkpoints;
                var whole = new HashSet<int>();
                for (int i = list.Count - 1; i >= 0; i--)
                {
                    Checkpoint c = list[i];
                    // Keyed by the journal's own checkpoints: the file's come first and are not in it.
                    if (whole.Contains(c.Step)) { if (i >= pair.Value.FileCheckpoints) shadowed[(pair.Key, i - pair.Value.FileCheckpoints)] = c; }
                    else if (!c.Damaged && HindsightEngine.Crc32(c.Blob) == (uint)c.Crc) whole.Add(c.Step);
                }
            }
            return shadowed;
        }

        /// <summary>Writes the records to keep into a copy, syncs it and swaps it in. A crash before the swap leaves the
        /// journal as it was (opening deletes the copy); after it, the copy is the journal. <paramref name="scene"/>'s
        /// records are left out and <paramref name="append"/>'s steps and checkpoints, when given, go in instead.</summary>
        private void Rewrite(Dictionary<(string, int), Checkpoint> shadowed, string scene, SceneHistory append)
        {
            journal.Flush(true);
            List<EngineRecord> records = journal.Read();
            string copy = CompactPath(JournalPath);
            if (File.Exists(copy)) File.Delete(copy);
            var ordinals = new Dictionary<string, int>(StringComparer.Ordinal);
            using (var output = new EngineJournal(copy))
            {
                foreach (EngineRecord record in records)
                {
                    if (record.Type == EngineJournal.StepRecord)
                    {
                        string of;
                        try { of = Meta.ToRecord(Encoding.UTF8.GetString(record.Header), record.Payload).SceneId ?? string.Empty; }
                        catch (InvalidDataException) { output.Append(record.Type, record.Header, record.Payload); continue; }
                        if (of == scene) continue;
                    }
                    else if (record.Type == MetaRecord && CheckpointOf(record) is CheckpointHeader header)
                    {
                        string of = header.scene ?? string.Empty;
                        ordinals.TryGetValue(of, out int ordinal);
                        ordinals[of] = ordinal + 1;
                        if (of == scene || shadowed.ContainsKey((of, ordinal))) continue;
                    }
                    output.Append(record.Type, record.Header, record.Payload);
                }
                if (append != null)
                {
                    for (int i = 0; i < append.Steps.Count; i++) output.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes(append.Metas[i]), append.Steps[i]);
                    foreach (Checkpoint c in append.Checkpoints) output.Append(MetaRecord, HeaderOf(scene, c.Step, c), c.Blob);
                    append.FileCheckpoints = 0;
                }
                output.Flush(true);
            }
            journal.Dispose();
            try { File.Replace(copy, JournalPath, null); }
            finally { journal = new EngineJournal(JournalPath); }
        }

        private static CheckpointHeader CheckpointOf(EngineRecord record)
        {
            CheckpointHeader header = null;
            try { header = HindsightJson.FromJson<CheckpointHeader>(Encoding.UTF8.GetString(record.Header)); }
            catch (ArgumentException) { }
            return header != null && header.kind == CheckpointKind ? header : null;
        }

        private static byte[] HeaderOf(string scene, int step, Checkpoint c)
            => Encoding.UTF8.GetBytes(JsonUtility.ToJson(new CheckpointHeader { kind = CheckpointKind, scene = scene, step = step, crc = c.Crc, raw = c.Raw }));

        // ---- The scene's .hindsight file (#198): what was saved; the journal holds the steps since.

        /// <summary>Reads a scene's file into its history, before any of its journal steps. A file that can't be read
        /// is reported and never overwritten; a copied scene's twin file (another scene's id) is not this scene's.</summary>
        private void LoadFile(string sceneId, SceneHistory h)
        {
            string path = fileOf(sceneId);
            if (path == null || !File.Exists(path)) return;
            HindsightFileContents contents;
            try { contents = HindsightFile.Read(path); }
            catch (Exception e) when (e is InvalidDataException || e is IOException || e is UnauthorizedAccessException)
            {
                h.FileDamaged = true;
                Debug.LogError("Hindsight could not read the history file " + path + " (" + e.Message + "). It is left as it is; the scene's steps from now on stay in the engine journal.");
                return;
            }
            if (contents.SceneId != sceneId) return;
            if (contents.Damage != null)
            {
                h.FileDamaged = true;
                Debug.LogWarning("Hindsight: the history file " + path + " is damaged: " + contents.Damage + ". It is left as it is; the scene's steps from now on stay in the engine journal.");
            }
            h.Steps.AddRange(contents.Steps);
            h.Metas.AddRange(contents.Metas);
            foreach (HindsightFileCheckpoint c in contents.Checkpoints)
                h.Checkpoints.Add(new Checkpoint { Step = c.Step, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw, Damaged = c.Damaged });
            h.FileCheckpoints = h.Checkpoints.Count;
            h.FileIds = new HashSet<Guid>();
            for (int i = 0; i < h.Steps.Count; i++) h.FileIds.Add(RecordOf(h.Metas[i], h.Steps[i]).Id);
        }

        /// <summary>Writes the scene's whole history into its file (every step, and every checkpoint a jump can use, in
        /// step order), then takes its records out of the journal. A crash between the two leaves both; opening keeps
        /// each step once. False when the scene has no file to write.</summary>
        private bool SaveFile(string sceneId, SceneHistory h)
        {
            string path = fileOf(sceneId);
            if (path == null || h.FileDamaged || h.Steps.Count == 0) return false;
            var keep = new List<Checkpoint>();
            var at = new HashSet<int>();
            for (int i = h.Checkpoints.Count - 1; i >= 0; i--)
            {
                Checkpoint c = h.Checkpoints[i];
                if (!c.Damaged && HindsightEngine.Crc32(c.Blob) == (uint)c.Crc && at.Add(c.Step)) keep.Add(c);
            }
            keep.Sort((a, b) => a.Step.CompareTo(b.Step));
            var contents = new HindsightFileContents { SceneId = sceneId };
            contents.Steps.AddRange(h.Steps);
            contents.Metas.AddRange(h.Metas);
            foreach (Checkpoint c in keep) contents.Checkpoints.Add(new HindsightFileCheckpoint { Step = c.Step, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw });
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            HindsightFile.Write(path, contents);
            Rewrite(None, sceneId, null);
            h.Checkpoints.Clear();
            h.Checkpoints.AddRange(keep);
            h.FileCheckpoints = keep.Count;
            checkpointsSeen = -1;
            string asset = AssetPath(path);
            if (asset != null) AssetDatabase.ImportAsset(asset, ImportAssetOptions.ForceUpdate);
            return true;
        }

        /// <summary>On first open, each saved scene's steps (from the journal and any old baseline journal) go into its file.</summary>
        private void MoveIntoFiles()
        {
            foreach (KeyValuePair<string, SceneHistory> pair in new List<KeyValuePair<string, SceneHistory>>(scenes))
            {
                string path = fileOf(pair.Key);
                if (path == null || File.Exists(path) || pair.Value.Steps.Count == 0) continue;
                try { SaveFile(pair.Key, pair.Value); }
                catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
                {
                    Debug.LogWarning("Hindsight could not move the history of " + pair.Key + " into " + path + " (" + e.Message + "); it stays in the engine journal.");
                }
            }
        }

        /// <summary>The asset-deletion policy for the engine journal and the .hindsight files: a deleted scene's history
        /// goes, and each step that holds a deleted asset (or doesn't say which assets it holds) keeps only its
        /// identity, as an empty <c>asset-deleted</c> step, in the file and the journal. Checkpoints stay (they hold
        /// the scene's values, not the asset).</summary>
        public void PurgeAssets(IEnumerable<string> assets)
        {
            var gone = new HashSet<string>(StringComparer.Ordinal);
            foreach (string asset in assets)
                if (Guid.TryParseExact(asset ?? string.Empty, "N", out Guid guid) && guid != Guid.Empty) gone.Add(guid.ToString("N"));
            if (gone.Count == 0) return;
            foreach (KeyValuePair<string, SceneHistory> pair in new List<KeyValuePair<string, SceneHistory>>(scenes))
            {
                string sceneId = pair.Key;
                SceneHistory h = pair.Value;
                if (gone.Contains(sceneId))
                {
                    Rewrite(None, sceneId, null);
                    scenes.Remove(sceneId);
                    continue;
                }
                bool changed = false;
                for (int i = 0; i < h.Steps.Count; i++)
                {
                    string meta = h.Metas[i];
                    if (!meta.Contains("\"hasAssets\":false") && !ContainsAny(meta, gone)) continue;
                    HistoryRecord r = RecordOf(meta, h.Steps[i]);
                    if (r.IsAssetDeleted) continue;
                    bool holds = !r.HasAssetManifest;
                    foreach (string guid in r.AssetGuids) holds |= gone.Contains(guid);
                    if (!holds) continue;
                    var marker = new HistoryRecord(r.Id, r.UtcTicks, r.SceneId, r.BranchId, "asset-deleted", 1, new byte[0], r.HasAssetManifest ? r.AssetGuids : null);
                    h.Steps[i] = new byte[0];
                    h.Metas[i] = JsonUtility.ToJson(Meta.Of(marker));
                    changed = true;
                }
                if (!changed) continue;
                h.Cached = h.Decoded = null;
                h.CachedAt = -1;
                h.DecodedFrom = null;
                if (!SaveFile(sceneId, h)) Rewrite(None, sceneId, h);
            }
        }

        private static bool ContainsAny(string text, HashSet<string> words)
        {
            foreach (string word in words) if (text.Contains(word)) return true;
            return false;
        }

        private static void DeleteFile(string path)
        {
            string asset = AssetPath(path);
            if (asset == null || !AssetDatabase.DeleteAsset(asset)) File.Delete(path);
        }

        /// <summary>The project path of a file under Assets, or null.</summary>
        private static string AssetPath(string path)
        {
            string full = Path.GetFullPath(path).Replace('\\', '/');
            string assets = Application.dataPath.Replace('\\', '/') + "/";
            return full.StartsWith(assets, StringComparison.OrdinalIgnoreCase) ? "Assets/" + full.Substring(assets.Length) : null;
        }
    }
}
