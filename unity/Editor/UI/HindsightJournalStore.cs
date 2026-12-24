using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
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

        /// <summary>The first step's own bytes, or null: other ones when the oldest steps went and the rest got new numbers.</summary>
        internal byte[] FirstStep(string sceneId)
        {
            List<byte[]> steps = History(sceneId).Steps;
            return steps.Count > 0 ? steps[0] : null;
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
                            string meta = Meta.Of(record).ToJson();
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
            Settle();
            int seen = 0;
            foreach (SceneHistory h in scenes.Values) foreach (Branch b in h.Branches.Values) seen += b.Checkpoints.Count;
            if (seen == checkpointsSeen) return false;
            checkpointsSeen = seen;
            long shadowed = 0;
            foreach (Checkpoint drop in Shadowed()) shadowed += drop.Blob.Length;
            long size = new FileInfo(JournalPath).Length;
            if (shadowed == 0 || shadowed < CompactShare * size) return false;
            Compact();
            return true;
        }

        /// <summary>Rewrites the journal crash-safely with every step and every checkpoint a jump can use: a checkpoint
        /// with a later, undamaged one of the same branch at the same step is dropped.</summary>
        public void Compact()
        {
            HashSet<Checkpoint> shadowed = Shadowed();
            foreach (SceneHistory h in scenes.Values)
                foreach (Branch b in h.Branches.Values) b.Checkpoints.RemoveAll(shadowed.Contains);
            Rewrite(new List<string>(scenes.Keys));
            checkpointsSeen = -1;
        }

        /// <summary>Removes a scene's steps, all of them or all but the last <paramref name="keepLast"/> of the branch it
        /// is on; a kept tail starts from a checkpoint of the state it was recorded from. How many steps went.</summary>
        // shortcut: keeping a tail keeps only the active branch, as the main branch; keep the others if anyone asks.
        public int ClearScene(string sceneId, int keepLast = -1)
        {
            if (keepLast < -1) throw new ArgumentOutOfRangeException(nameof(keepLast));
            Settle();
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
            Branch line = h.Active;
            var main = new Branch { Id = MainBranch };
            main.Steps.AddRange(line.Steps.GetRange(drop, count - drop));
            foreach (string meta in line.Metas.GetRange(drop, count - drop))
                main.Metas.Add(line.Id == MainBranch ? meta : Relabel(meta, MainBranch));
            if (rebase != null) main.Checkpoints.Add(rebase);
            // A checkpoint at the first step kept becomes step 0, unless the rebase is there.
            if (keepLast >= 0)
                foreach (Checkpoint c in line.Checkpoints)
                    if (c.Step > drop || (c.Step == drop && rebase == null))
                        main.Checkpoints.Add(new Checkpoint { Step = c.Step - drop, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw, Damaged = c.Damaged });
            h.Cursor = h.Cursor < drop ? -1 : h.Cursor - drop; // shortcut: a cursor in the dropped part goes to the end
            h.Branches.Clear();
            h.Branches[MainBranch] = main;
            h.Active = main;
            h.FileSteps = 0;
            h.FileIds = null;
            h.Current = h.Cached = h.Decoded = null;
            h.CachedAt = -1;
            h.DecodedFrom = null;
            string file = fileOf(sceneId);
            if (main.Steps.Count == 0 && file != null && File.Exists(file)) DeleteFile(file);
            if (keepLast < 0) scenes.Remove(sceneId ?? string.Empty);
            if (main.Steps.Count == 0 || !SaveFile(sceneId, h)) Rewrite(new[] { sceneId ?? string.Empty });
            checkpointsSeen = -1;
            return drop;
        }

        /// <summary>A scene saved under a new ID goes on with its history (#522): every branch, its checkpoints and where the
        /// scene is. The first save moves it (<paramref name="move"/>), Save As copies it. One crash-safe rewrite: a crash
        /// leaves all of it under one ID or the other. A scene that was saved over keeps its own lines, as branches,
        /// but for one that a line saved over it begins with: saved over each other again and again, they don't grow. A copy's
        /// steps and objects get IDs of their own from <paramref name="fresh"/>: both scenes can be open, or be saved over each other.</summary>
        internal void Continue(string from, string to, bool move, FreshIds fresh)
        {
            Settle();
            SceneHistory old = History(from), had = History(to);
            var h = new SceneHistory { Cursor = old.Cursor, FileDamaged = had.FileDamaged, Whole = true };
            var names = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (string id in old.Branches.Keys) names[id] = id;
            CopyBranches(old, h, to, names, move ? null : fresh);
            h.Active = h.Branches[old.Active.Id];
            names.Clear();
            var lines = new List<KeyValuePair<Branch, List<string>>>();
            foreach (Branch b in h.Branches.Values) lines.Add(new KeyValuePair<Branch, List<string>>(b, b.Metas.ConvertAll(Meta.OriginOf)));
            foreach (Branch b in had.Branches.Values)
            {
                List<string> origins = b.Metas.ConvertAll(Meta.OriginOf);
                if (!lines.Exists(line => BeginsWith(line.Key, line.Value, b, origins))) names[b.Id] = Guid.NewGuid().ToString("N");
            }
            CopyBranches(had, h, to, names, null);
            scenes[to] = h;
            if (move) scenes.Remove(from);
            try { Rewrite(move ? new[] { from, to } : new[] { to }); }
            catch { scenes[from] = old; scenes[to] = had; throw; }
            checkpointsSeen = -1;
        }

        /// <summary>Whether <paramref name="line"/> begins with all of <paramref name="b"/>: copies of the same steps in the same
        /// order, none emptied that <paramref name="b"/> still has, and a jump gets as far in it. Opening and closing a scene
        /// changes nothing in it, so those steps may differ, but not the first: it says both start from the same scene. In doubt it doesn't.
        /// Without a step, as after clearing the history, <paramref name="b"/> is the state recorded then: a jump in the line gives the same one.</summary>
        // shortcut: a line that differs only behind a common beginning is kept whole, the beginning twice; sharing it needs that line's object IDs in the rest.
        private static bool BeginsWith(Branch line, List<string> lineOrigins, Branch b, List<string> origins)
        {
            if (b.Steps.Count == 0)
            {
                Checkpoint state = b.Checkpoints.FindLast(Undamaged);
                try
                {
                    return state == null || line.Checkpoints.Exists(c => c.Raw == state.Raw && c == line.Checkpoints.FindLast(o => o.Step == c.Step && Undamaged(o))
                        && FreshIds.Without(Codec.Decompress(c.Blob, c.Raw)) == FreshIds.Without(Codec.Decompress(state.Blob, state.Raw)));
                }
                catch (InvalidDataException) { return false; } // unreadable: kept as it is, and recording goes on
            }
            if (line.Steps.Count == 0 || origins[0] != lineOrigins[0] || AdoptedAfterClosing(b)) return false;
            var places = new int[b.Steps.Count + 1]; // how many steps of the line hold the first i of b
            int at = 0;
            for (int i = 0; i < b.Steps.Count; i++)
            {
                if (!Meta.IsVisit(origins[i]))
                {
                    while (at < line.Steps.Count && Meta.IsVisit(lineOrigins[at])) at++;
                    if (at == line.Steps.Count || origins[i] != lineOrigins[at] || (line.Steps[at].Length == 0 && b.Steps[i].Length > 0)) return false;
                    at++;
                }
                places[i + 1] = at;
            }
            foreach (Checkpoint c in b.Checkpoints)
            {
                if (!Undamaged(c)) continue;
                int place = places[c.Step];
                Checkpoint from = line.Checkpoints.FindLast(o => o.Step <= place && Undamaged(o));
                if (from == null || line.Steps.FindIndex(from.Step, place - from.Step, step => step.Length == 0) >= 0) return false;
            }
            return true;
        }

        /// <summary>A checkpoint right behind a closing can hold what changed while the scene was closed, which no step says.</summary>
        private static bool AdoptedAfterClosing(Branch b) =>
            b.Checkpoints.Exists(c => c.Step > 0 && Meta.OriginOf(b.Metas[c.Step - 1]).StartsWith(HindsightSceneEvents.Closed, StringComparison.Ordinal));

        private static bool Undamaged(Checkpoint c) => !c.Damaged && HindsightEngine.Crc32(c.Blob) == (uint)c.Crc;

        private void CopyBranches(SceneHistory source, SceneHistory into, string scene, Dictionary<string, string> names, FreshIds fresh)
        {
            var copies = new Dictionary<Checkpoint, Checkpoint>(); // branches share their parent's
            var payloads = new Dictionary<byte[], byte[]>();
            foreach (Branch b in source.Branches.Values)
            {
                if (!names.TryGetValue(b.Id, out string id)) continue;
                string parent = null;
                if (b.From != null) names.TryGetValue(b.From, out parent);
                var copy = new Branch { Id = id, From = parent, At = b.At };
                foreach (byte[] step in b.Steps)
                {
                    if (!payloads.TryGetValue(step, out byte[] own)) payloads[step] = own = fresh == null ? step : fresh.Bytes(step);
                    copy.Steps.Add(own);
                }
                foreach (string meta in b.Metas) copy.Metas.Add(Relabel(meta, scene, names, fresh));
                foreach (Checkpoint c in b.Checkpoints)
                {
                    if (!copies.TryGetValue(c, out Checkpoint own))
                        copies[c] = own = Copy(c, fresh);
                    copy.Checkpoints.Add(own);
                }
                into.Branches[id] = copy;
            }
        }

        private Checkpoint Copy(Checkpoint c, FreshIds fresh)
        {
            var copy = new Checkpoint { Step = c.Step, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw, Damaged = c.Damaged };
            if (fresh == null || c.Damaged) return copy;
            try
            {
                if (HindsightEngine.Crc32(c.Blob) != (uint)c.Crc) throw new InvalidDataException("checksum");
                copy.Blob = Codec.Compress(fresh.Bytes(Codec.Decompress(c.Blob, c.Raw)));
                copy.Crc = HindsightEngine.Crc32(copy.Blob);
            }
            catch (InvalidDataException) { copy.Damaged = true; } // jumps start from the one before, as in the original
            return copy;
        }

        /// <summary>The line of a scene's file that was saved over while the file could not be written or read: kept as a
        /// branch, unless the journal has all its steps.</summary>
        private static void KeepReplaced(SceneHistory h)
        {
            Branch old = h.Replaced;
            h.Replaced = null;
            if (old == null) return;
            var held = new HashSet<string>(StringComparer.Ordinal);
            foreach (Branch b in h.Branches.Values) foreach (string meta in b.Metas) held.Add(Meta.OriginOf(meta));
            bool visits = old.Metas.Count > 0 && held.Contains(Meta.OriginOf(old.Metas[0])) && !AdoptedAfterClosing(old);
            if (old.Metas.ConvertAll(Meta.OriginOf).TrueForAll(origin => held.Contains(origin) || (visits && Meta.IsVisit(origin)))) return;
            var branch = new Branch { Id = Guid.NewGuid().ToString("N") };
            branch.Steps.AddRange(old.Steps);
            foreach (string meta in old.Metas) branch.Metas.Add(Relabel(meta, branch.Id));
            foreach (Checkpoint c in old.Checkpoints) { c.InFile = false; branch.Checkpoints.Add(c); }
            h.Branches[branch.Id] = branch;
        }

        /// <summary>A step's meta JSON under another scene, its branch renamed as <paramref name="names"/> says.</summary>
        private static string Relabel(string meta, string scene, Dictionary<string, string> names, FreshIds fresh)
        {
            Meta m = HindsightJson.FromJson<Meta>(meta);
            m.scene = scene;
            if (fresh != null)
            {
                if (string.IsNullOrEmpty(m.origin)) m.origin = m.id;
                m.id = fresh.Of(m.id);
            }
            if (names.TryGetValue(string.IsNullOrEmpty(m.branch) ? MainBranch : m.branch, out string renamed)) m.branch = renamed;
            return m.ToJson();
        }

        /// <summary>A step's meta JSON with its branch changed.</summary>
        private static string Relabel(string meta, string branch)
        {
            Meta m = HindsightJson.FromJson<Meta>(meta);
            m.branch = branch;
            return m.ToJson();
        }

        /// <summary>The journal's checkpoints that a later undamaged one at the same step hides, on every branch that holds them.</summary>
        private HashSet<Checkpoint> Shadowed()
        {
            var shadowed = new HashSet<Checkpoint>();
            var needed = new HashSet<Checkpoint>();
            foreach (SceneHistory h in scenes.Values)
                foreach (Branch b in h.Branches.Values)
                {
                    var whole = new HashSet<int>();
                    for (int i = b.Checkpoints.Count - 1; i >= 0; i--)
                    {
                        Checkpoint c = b.Checkpoints[i];
                        if (whole.Contains(c.Step)) { if (!c.InFile) shadowed.Add(c); continue; }
                        needed.Add(c);
                        if (Undamaged(c)) whole.Add(c.Step);
                    }
                }
            shadowed.ExceptWith(needed); // a branch that shares it still needs it
            return shadowed;
        }

        /// <summary>Writes the journal again into a copy, syncs it and swaps it in: the records of <paramref name="replace"/>'s
        /// scenes are dropped and what is held of them now (outside their .hindsight files) goes in instead. A crash
        /// before the swap leaves the journal as it was (opening deletes the copy); after it, the copy is the journal.</summary>
        private void Rewrite(ICollection<string> replace)
        {
            Settle();
            journal.Flush(true);
            List<EngineRecord> records = journal.Read();
            string copy = CompactPath(JournalPath);
            if (File.Exists(copy)) File.Delete(copy);
            using (var output = new EngineJournal(copy))
            {
                foreach (EngineRecord record in records)
                {
                    string of = SceneOf(record);
                    if (of == null || !replace.Contains(of)) output.Append(record.Type, record.Header, record.Payload);
                }
                foreach (string scene in replace)
                    if (scenes.TryGetValue(scene, out SceneHistory h)) Append(output, scene, h);
                output.Flush(true);
            }
            journal.Dispose();
            try { File.Replace(copy, JournalPath, null); }
            finally { journal = new EngineJournal(JournalPath); }
        }

        /// <summary>The scene a step, checkpoint, branch, cursor, saved-position or whole record belongs to; null for any other record or one that can't be read.</summary>
        private static string SceneOf(EngineRecord record)
        {
            if (record.Type == EngineJournal.StepRecord)
            {
                try { return Meta.ToRecord(Encoding.UTF8.GetString(record.Header), record.Payload).SceneId ?? string.Empty; }
                catch (InvalidDataException) { return null; }
            }
            if (record.Type != MetaRecord) return null;
            CheckpointHeader header = null;
            try { header = HindsightJson.FromJson<CheckpointHeader>(Encoding.UTF8.GetString(record.Header)); }
            catch (ArgumentException) { }
            return header != null && (header.kind == CheckpointKind || header.kind == BranchKind || header.kind == CursorKind || header.kind == SavedKind || header.kind == WholeKind) ? header.scene ?? string.Empty : null;
        }

        /// <summary>A scene's history outside its file, as records <see cref="Index"/> reads back the same: each branch
        /// (parents first) from where it left its parent, then where the scene is.</summary>
        private static void Append(EngineJournal output, string scene, SceneHistory h)
        {
            if (h.Whole) output.Append(MetaRecord, Header(new CheckpointHeader { kind = WholeKind, scene = scene }), new byte[0]);
            foreach (Branch b in h.Branches.Values)
            {
                int first = b.From != null ? b.At : b.Id == MainBranch ? h.FileSteps : 0;
                var inherited = b.From != null && h.Branches.TryGetValue(b.From, out Branch parent) ? new HashSet<Checkpoint>(parent.Checkpoints) : null;
                if (b.From != null) output.Append(MetaRecord, Header(new CheckpointHeader { kind = BranchKind, scene = scene, branch = b.Id, from = b.From, step = b.At }), new byte[0]);
                for (int i = first; i < b.Steps.Count; i++) output.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes(b.Metas[i]), b.Steps[i]);
                foreach (Checkpoint c in b.Checkpoints)
                    if (!c.InFile && (inherited == null || !inherited.Contains(c)))
                        output.Append(MetaRecord, Header(new CheckpointHeader { kind = CheckpointKind, scene = scene, branch = b.Id, step = c.Step, crc = c.Crc, raw = c.Raw }), c.Blob);
            }
            if (h.Cursor >= 0 || h.Branches.Count > 1)
                output.Append(MetaRecord, Header(new CheckpointHeader { kind = CursorKind, scene = scene, branch = h.Active.Id, step = h.Position }), new byte[0]);
            // Where the scene was saved (#225), unless it is the end of the main branch its file holds (opening assumes that).
            // A kept fingerprint of the scene file (U032) is written either way.
            if (h.SavedStep >= 0 && (h.SavedFile != null || !(h.FileSteps > 0 && h.SavedBranch == MainBranch && h.SavedStep == h.FileSteps)))
                output.Append(MetaRecord, Header(new CheckpointHeader { kind = SavedKind, scene = scene, branch = h.SavedBranch, step = h.SavedStep, file = h.SavedFile }), new byte[0]);
        }

        private static byte[] Header(CheckpointHeader header) => Encoding.UTF8.GetBytes(JsonUtility.ToJson(header));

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
            foreach (KeyValuePair<string, string> alias in contents.Aliases)
                if (alias.Key.Contains(sceneId) && !aliases.ContainsKey(alias.Key)) aliases[alias.Key] = alias.Value;
            if (contents.Damage != null)
            {
                h.FileDamaged = true;
                Debug.LogWarning("Hindsight: the history file " + path + " is damaged: " + contents.Damage + ". It is left as it is; the scene's steps from now on stay in the engine journal.");
            }
            h.Steps.AddRange(contents.Steps);
            h.Metas.AddRange(contents.Metas);
            foreach (HindsightFileCheckpoint c in contents.Checkpoints)
                h.Checkpoints.Add(new Checkpoint { Step = c.Step, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw, Damaged = c.Damaged, InFile = true });
            h.FileSteps = h.Steps.Count;
            if (h.FileSteps > 0) { h.SavedBranch = MainBranch; h.SavedStep = h.FileSteps; } // the journal says so when not
            h.FileIds = new HashSet<Guid>();
            for (int i = 0; i < h.Steps.Count; i++) h.FileIds.Add(RecordOf(h.Metas[i], h.Steps[i]).Id);
        }

        /// <summary>Writes the scene's main branch into its file (every step, and every checkpoint a jump can use, in
        /// step order), then takes its records out of the journal. A crash between the two leaves both; opening keeps
        /// each step once. False when the scene has no file to write.</summary>
        // shortcut: other branches (#197) stay in the engine journal; the file holds the main branch only until format 5 has branches.
        private bool SaveFile(string sceneId, SceneHistory h)
        {
            Settle();
            string path = fileOf(sceneId);
            Branch main = BranchNamed(h, MainBranch);
            if (path == null || h.FileDamaged || main.Steps.Count == 0) return false;
            var keep = new List<Checkpoint>();
            var at = new HashSet<int>();
            for (int i = main.Checkpoints.Count - 1; i >= 0; i--)
            {
                Checkpoint c = main.Checkpoints[i];
                if (Undamaged(c) && at.Add(c.Step)) keep.Add(c);
            }
            keep.Sort((a, b) => a.Step.CompareTo(b.Step));
            var contents = new HindsightFileContents { SceneId = sceneId };
            contents.Steps.AddRange(main.Steps);
            contents.Metas.AddRange(main.Metas);
            // The recorded names of this scene's objects travel with it: on another PC there is no journal (#522).
            foreach (KeyValuePair<string, string> alias in aliases) if (alias.Key.Contains(sceneId)) contents.Aliases[alias.Key] = alias.Value;
            foreach (Checkpoint c in keep) contents.Checkpoints.Add(new HindsightFileCheckpoint { Step = c.Step, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw });
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            HindsightFile.Write(path, contents);
            h.Whole = false;
            main.Checkpoints.Clear();
            main.Checkpoints.AddRange(keep);
            foreach (Checkpoint c in keep) c.InFile = true;
            h.FileSteps = main.Steps.Count;
            Rewrite(new[] { sceneId ?? string.Empty });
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
            Settle();
            foreach (KeyValuePair<string, SceneHistory> pair in new List<KeyValuePair<string, SceneHistory>>(scenes))
            {
                string sceneId = pair.Key;
                SceneHistory h = pair.Value;
                if (gone.Contains(sceneId))
                {
                    scenes.Remove(sceneId);
                    Rewrite(new[] { sceneId });
                    continue;
                }
                bool changed = false;
                // A branch shares its parent's payloads; each one's marker is shared the same way.
                var markers = new Dictionary<byte[], KeyValuePair<byte[], string>>();
                foreach (Branch b in h.Branches.Values)
                    for (int i = 0; i < b.Steps.Count; i++)
                    {
                        if (markers.TryGetValue(b.Steps[i], out KeyValuePair<byte[], string> made)) { b.Steps[i] = made.Key; b.Metas[i] = made.Value; continue; }
                        string meta = b.Metas[i];
                        if (!meta.Contains("\"hasAssets\":false") && !ContainsAny(meta, gone)) continue;
                        HistoryRecord r = RecordOf(meta, b.Steps[i]);
                        if (r.IsAssetDeleted) continue;
                        bool holds = !r.HasAssetManifest;
                        foreach (string guid in r.AssetGuids) holds |= gone.Contains(guid);
                        if (!holds) continue;
                        var marker = new HistoryRecord(r.Id, r.UtcTicks, r.SceneId, r.BranchId, "asset-deleted", 1, new byte[0], r.HasAssetManifest ? r.AssetGuids : null);
                        Meta kept = Meta.Of(marker);
                        kept.origin = HindsightJson.FromJson<Meta>(meta).origin;
                        markers[b.Steps[i]] = made = new KeyValuePair<byte[], string>(new byte[0], kept.ToJson());
                        b.Steps[i] = made.Key;
                        b.Metas[i] = made.Value;
                        changed = true;
                    }
                if (!changed) continue;
                h.Cached = h.Decoded = null;
                h.CachedAt = -1;
                h.DecodedFrom = null;
                if (!SaveFile(sceneId, h)) Rewrite(new[] { sceneId });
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

    /// <summary>New IDs for the copy of a history that Save As makes (#522): the same one for the same old ID, as long as
    /// the old one, so a payload keeps its layout. The scene's own objects get the IDs Unity gives them in the new file.</summary>
    internal sealed class FreshIds
    {
        private static readonly Regex ObjectId = new Regex("(GlobalObjectId_V1-2-|session-object:)([0-9a-f]{32})", RegexOptions.CultureInvariant);
        private static readonly Encoding OneToOne = Encoding.GetEncoding("ISO-8859-1");
        private readonly Dictionary<string, string> ids = new Dictionary<string, string>(StringComparer.Ordinal);

        public FreshIds(string from, string to) => ids[from] = to;

        public string Of(string id)
        {
            if (!ids.TryGetValue(id, out string own)) ids[id] = own = Guid.NewGuid().ToString("N");
            return own;
        }

        public string Text(string text) => ObjectId.Replace(text, m => m.Groups[1].Value + Of(m.Groups[2].Value));

        public byte[] Bytes(byte[] bytes) => OneToOne.GetBytes(Text(OneToOne.GetString(bytes)));

        /// <summary>The payload with its IDs numbered in the order they come in: the same for a copy and what it is a copy of.</summary>
        public static string Without(byte[] bytes)
        {
            var seen = new Dictionary<string, string>(StringComparer.Ordinal);
            return ObjectId.Replace(OneToOne.GetString(bytes), m =>
            {
                if (!seen.TryGetValue(m.Groups[2].Value, out string number)) seen[m.Groups[2].Value] = number = seen.Count.ToString("x32");
                return m.Groups[1].Value + number;
            });
        }
    }
}
