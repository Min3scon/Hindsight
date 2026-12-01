using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Hindsight.Data;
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
        private readonly Dictionary<string, List<string>> metas = new Dictionary<string, List<string>>(StringComparer.Ordinal);
        private int checkpointsSeen = -1;

        public string JournalPath { get; private set; }

        public int TotalSteps
        {
            get { int n = 0; foreach (SceneHistory h in scenes.Values) n += h.Steps.Count; return n; }
        }

        /// <summary>Step <paramref name="index"/> of a scene, as the timeline reads it.</summary>
        public HistoryRecord RecordAt(string sceneId, int index)
        {
            if (!metas.TryGetValue(sceneId ?? string.Empty, out List<string> list) || index < 0 || index >= list.Count)
                throw new ArgumentOutOfRangeException(nameof(index));
            return Meta.ToRecord(list[index], scenes[sceneId ?? string.Empty].Steps[index]);
        }

        private static string CompactPath(string path) => path + ".compact";

        private void Open(string path, string oldJournal)
        {
            JournalPath = Path.GetFullPath(path);
            // A compaction that crashed before its swap leaves its copy; the journal itself is whole.
            if (File.Exists(CompactPath(JournalPath))) File.Delete(CompactPath(JournalPath));
            journal = new EngineJournal(JournalPath);
            IndexAll(Migrate(journal.Read(), oldJournal));
        }

        private void IndexAll(List<EngineRecord> records)
        {
            scenes.Clear();
            metas.Clear();
            Index(records);
            foreach (EngineRecord record in records)
            {
                if (record.Type != EngineJournal.StepRecord) continue;
                string json = Encoding.UTF8.GetString(record.Header);
                // The same steps Index keeps: one whose metadata is damaged names no scene.
                try { MetasOf(Meta.ToRecord(json, record.Payload).SceneId).Add(json); }
                catch (InvalidDataException) { }
            }
        }

        private List<string> MetasOf(string sceneId)
        {
            if (!metas.TryGetValue(sceneId ?? string.Empty, out List<string> list)) metas[sceneId ?? string.Empty] = list = new List<string>();
            return list;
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
                            if (record.IsAssetDeleted || !have.Add(record.Id)) continue;
                            journal.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes(JsonUtility.ToJson(Meta.Of(record))), record.CopyPayload());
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
            File.Delete(oldJournal);
            return records;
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
            Rewrite(shadowed, null, 0, null);
            foreach (KeyValuePair<string, SceneHistory> pair in scenes)
                for (int i = pair.Value.Checkpoints.Count - 1; i >= 0; i--)
                    if (shadowed.ContainsKey((pair.Key, i))) pair.Value.Checkpoints.RemoveAt(i);
            checkpointsSeen = -1;
        }

        /// <summary>Removes a scene's steps, all of them or all but the last <paramref name="keepLast"/>; a kept
        /// tail starts from a checkpoint of the state it was recorded from. How many steps went.</summary>
        public int ClearScene(string sceneId, int keepLast = -1)
        {
            if (keepLast < -1) throw new ArgumentOutOfRangeException(nameof(keepLast));
            int count = StepCount(sceneId);
            int drop = keepLast < 0 ? count : count - keepLast;
            if (drop <= 0 || count == 0) return 0;
            Checkpoint rebase = null;
            if (keepLast > 0 && scenes[sceneId].Checkpoints.Count > 0)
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
            Rewrite(Shadowed(), sceneId, keepLast < 0 ? int.MaxValue : drop, rebase);
            IndexAll(journal.Read());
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
                    if (whole.Contains(c.Step)) shadowed[(pair.Key, i)] = c;
                    else if (!c.Damaged && HindsightEngine.Crc32(c.Blob) == (uint)c.Crc) whole.Add(c.Step);
                }
            }
            return shadowed;
        }

        /// <summary>Writes the records to keep into a copy, syncs it and swaps it in. A crash before the swap leaves the
        /// journal as it was (opening deletes the copy); after it, the copy is the journal.</summary>
        private void Rewrite(Dictionary<(string, int), Checkpoint> shadowed, string clearScene, int drop, Checkpoint rebase)
        {
            journal.Flush(true);
            List<EngineRecord> records = journal.Read();
            string copy = CompactPath(JournalPath);
            if (File.Exists(copy)) File.Delete(copy);
            var steps = new Dictionary<string, int>(StringComparer.Ordinal);
            var ordinals = new Dictionary<string, int>(StringComparer.Ordinal);
            using (var output = new EngineJournal(copy))
            {
                if (rebase != null) output.Append(MetaRecord, HeaderOf(clearScene, rebase.Step, rebase), rebase.Blob);
                foreach (EngineRecord record in records)
                {
                    if (record.Type == EngineJournal.StepRecord)
                    {
                        string scene;
                        try { scene = Meta.ToRecord(Encoding.UTF8.GetString(record.Header), record.Payload).SceneId ?? string.Empty; }
                        catch (InvalidDataException) { output.Append(record.Type, record.Header, record.Payload); continue; }
                        steps.TryGetValue(scene, out int n);
                        steps[scene] = n + 1;
                        if (scene == clearScene && n < drop) continue;
                    }
                    else if (record.Type == MetaRecord && CheckpointOf(record) is CheckpointHeader header)
                    {
                        string scene = header.scene ?? string.Empty;
                        ordinals.TryGetValue(scene, out int ordinal);
                        ordinals[scene] = ordinal + 1;
                        if (shadowed.ContainsKey((scene, ordinal))) continue;
                        if (scene == clearScene)
                        {
                            steps.TryGetValue(scene, out int at);
                            int step = Math.Min(header.step, at);
                            if (step < drop || (step == drop && rebase != null)) continue;
                            output.Append(record.Type, HeaderOf(scene, step - drop, header), record.Payload);
                            continue;
                        }
                    }
                    output.Append(record.Type, record.Header, record.Payload);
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
            try { header = JsonUtility.FromJson<CheckpointHeader>(Encoding.UTF8.GetString(record.Header)); }
            catch (ArgumentException) { }
            return header != null && header.kind == CheckpointKind ? header : null;
        }

        private static byte[] HeaderOf(string scene, int step, Checkpoint c)
            => Encoding.UTF8.GetBytes(JsonUtility.ToJson(new CheckpointHeader { kind = CheckpointKind, scene = scene, step = step, crc = c.Crc, raw = c.Raw }));

        private static byte[] HeaderOf(string scene, int step, CheckpointHeader h)
            => Encoding.UTF8.GetBytes(JsonUtility.ToJson(new CheckpointHeader { kind = CheckpointKind, scene = scene, step = step, crc = h.crc, raw = h.raw }));
    }
}
