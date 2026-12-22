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
            KeepAsides();
            MoveIntoFiles();
        }

        /// <summary>Moves the steps of an old baseline journal (history.hnd) that this journal lacks into it, then
        /// deletes the old one. Steps #189 wrote to both are there already (same ID), so a crash part way only
        /// repeats the move.</summary>
        // shortcut: old-only steps go after this journal's own, wrong only if HINDSIGHT_BASELINE_WRITER recorded them
        // before the engine writer did on the same project; interleave by ticks if that ever matters.
        /// <summary>The old history file, when it is still in place though every step it can give is in the journal.</summary>
        internal string OldFileRead { get; private set; }

        private List<EngineRecord> Migrate(List<EngineRecord> records, string oldJournal)
        {
            if (string.IsNullOrEmpty(oldJournal) || !File.Exists(oldJournal)) return records;
            var have = new HashSet<Guid>(IdsOf(records));
            var moved = new List<Guid>();
            int left = 0;
            long unread = 0;
            string damage;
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
                    damage = old.Damage;
                    unread = old.IncompleteTailBytes;
                }
            }
            catch (Exception e) when (e is IOException || e is InvalidDataException || e is UnauthorizedAccessException || e is InvalidOperationException)
            {
                Debug.LogWarning("Hindsight could not read the old history file " + oldJournal + " (" + e.Message + "); the file is kept, but the steps it could not read are missing from the history.");
                journal.Flush(true);
                return journal.Read();
            }
            journal.Flush(true);
            records = journal.Read();
            var now = new HashSet<Guid>(IdsOf(records));
            foreach (Guid id in moved)
                if (!now.Contains(id)) throw new IOException("Hindsight: a step of the old history file did not reach " + JournalPath + "; the old file is kept.");
            if (damage != null)
            {
                // Out of the way, so it is neither read nor reported at every start (#369).
                string aside = oldJournal + ".damaged";
                if (File.Exists(aside)) aside = OldFileRead = oldJournal; else File.Move(oldJournal, aside);
                Debug.LogWarning("Hindsight: the last " + unread + " bytes of the old history file are damaged (" + damage + ") and could not be read"
                    + (left > 0 ? "; " + left + " steps before them are damaged too" : "") + ". The other steps were moved; the old file is kept as " + aside + ".");
                return records;
            }
            if (left > 0)
            {
                OldFileRead = oldJournal;
                Debug.LogWarning("Hindsight: " + left + " steps of the old history file " + oldJournal + " are damaged and were left out; the file is kept.");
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
            var here = new List<string>();
            foreach (KeyValuePair<string, SceneHistory> pair in scenes) if (!pair.Value.Away) here.Add(pair.Key);
            Rewrite(here);
            checkpointsSeen = -1;
        }

        /// <summary>Removes a scene's history: all of it, every branch, or (<paramref name="keepLast"/> from 0) only the steps
        /// before the last ones of the branch it is on. The other branches stay then (#311), and so does every step from
        /// where the scene is on (#314). Nothing goes when the scene's file is not the one <paramref name="seen"/>
        /// (<see cref="FileSeen"/>) names, or can't be read. How many steps went.</summary>
        public int ClearScene(string sceneId, int keepLast = -1, long? seen = null, List<byte[]> dropped = null)
        {
            if (keepLast < -1) throw new ArgumentOutOfRangeException(nameof(keepLast));
            Settle();
            SceneHistory h = History(sceneId);
            string file = fileOf(sceneId);
            if (seen.HasValue && seen != (h.Made ? 0 : FileSeen(sceneId)))
                throw new InvalidOperationException("The history file " + file + " changed on disk since Hindsight read it (a teammate's version, or git's). Nothing was cleared. The timeline shows that file's steps from now on; clear again if they should go.");
            if (keepLast >= 0)
            {
                if (h.FileDamaged) throw new InvalidOperationException("The history file " + file + " is damaged, so its earlier steps can't be taken out. Nothing was cleared.");
                return TrimOldest(sceneId, h.Steps.Count - keepLast, dropped, null, true);
            }
            if (file != null && File.Exists(file) && !IsOurs(h, file))
                throw new InvalidOperationException("The history file " + file + " is not one Hindsight has read, so it is not deleted. Nothing was cleared. Delete the file yourself if it should go.");
            int count = 0;
            var gone = new List<string> { sceneId ?? string.Empty };
            foreach (string id in scenes.Keys) if (id.StartsWith(gone[0] + KeptMark, StringComparison.Ordinal)) gone.Add(id);
            foreach (string id in gone)
                foreach (Branch b in scenes[id].Branches.Values) count += b.Steps.Count - (b.From != null ? b.At : 0);
            if (count == 0) return 0;
            if (dropped != null)
                foreach (string id in gone)
                    foreach (Branch b in scenes[id].Branches.Values) dropped.AddRange(b.Steps);
            if (file != null)
            {
                foreach (string other in HindsightFile.OthersOf(sceneId, file)) DeleteFile(other);
                if (File.Exists(file)) DeleteFile(file);
            }
            foreach (string id in gone) scenes.Remove(id);
            Rewrite(gone);
            checkpointsSeen = -1;
            return count;
        }

        /// <summary>Which .hindsight file a scene's history was last read from or written to; 0 for none.</summary>
        public long FileSeen(string sceneId) => History(sceneId).FileMark ?? 0;

        private static bool IsOurs(SceneHistory h, string file) => h.FileMark == HindsightFile.MarkOf(File.ReadAllBytes(file));

        /// <summary>Notes in the journal which file the scene's next records come after, once per file: another file may
        /// be in its place at the next open (<see cref="Line"/>).</summary>
        private void NoteFile(string sceneId)
        {
            if (!scenes.TryGetValue(sceneId ?? string.Empty, out SceneHistory h) || h.Follows == Base(h) || fileOf(sceneId) == null) return;
            AppendBase(journal, sceneId, h);
        }

        private static long Base(SceneHistory h) => h.FileSteps > 0 ? h.FileMark ?? 0 : 0;

        private static void AppendBase(EngineJournal output, string scene, SceneHistory h)
        {
            h.Follows = Base(h);
            Branch main = BranchNamed(h, MainBranch);
            string last = h.FileSteps > 0 ? RecordOf(main.Metas[h.FileSteps - 1], main.Steps[h.FileSteps - 1]).Id.ToString("N") : null;
            output.Append(MetaRecord, Header(new CheckpointHeader { kind = FollowsKind, scene = scene, step = h.FileSteps, crc = Base(h), id = last }), new byte[0]);
        }

        /// <summary>The branch a journal record is on. The main branch's records that came after another file than the one
        /// there now go on a branch of their own: from the step they followed when this file has it, else from nothing.</summary>
        private static Branch Line(SceneHistory h, string id, bool step)
        {
            Branch main = BranchNamed(h, MainBranch);
            if (h.Other == null || !(string.IsNullOrEmpty(id) || id == MainBranch)) return BranchNamed(h, id);
            if (h.Aside != null) return h.Aside;
            int at = h.Other.step;
            bool same = at > 0 && at <= h.FileSteps && RecordOf(main.Metas[at - 1], main.Steps[at - 1]).Id.ToString("N") == h.Other.id;
            if (same && !step) return main;
            h.Aside = BranchNamed(h, Guid.NewGuid().ToString("N").Substring(0, 12));
            if (same) Fork(main, h.Aside, at);
            else h.Aside.Shift = at;
            return h.Aside;
        }

        /// <summary>After indexing: writes the branches <see cref="Line"/> made into the journal and puts the scene at the end
        /// of its file. A deleted scene (no path) is left as the journal has it until it is back.</summary>
        private void KeepAsides()
        {
            var moved = new List<string>();
            foreach (KeyValuePair<string, SceneHistory> pair in scenes)
            {
                SceneHistory h = pair.Value;
                if (h.Other == null) continue;
                string file = fileOf(pair.Key);
                if (file == null) { h.Away = true; continue; }
                h.Other = null;
                Branch aside = h.Aside;
                h.Aside = null;
                if (aside == null) continue;
                bool used = aside.Steps.Count > (aside.From != null ? aside.At : 0);
                foreach (Branch b in h.Branches.Values) { b.Shift = 0; used |= b.From == aside.Id; }
                Switch(h, BranchNamed(h, MainBranch));
                h.Cursor = -1;
                h.SavedBranch = h.FileSteps > 0 ? MainBranch : null;
                h.SavedStep = h.FileSteps > 0 ? h.FileSteps : -1;
                h.SavedFile = null;
                if (!used) { h.Branches.Remove(aside.Id); continue; } // a crash after a save: the file has these steps
                moved.Add(pair.Key);
                Debug.LogWarning("Hindsight: another history file is in the place of " + file + ". The steps recorded here since the last save are kept on a branch of their own.");
            }
            if (moved.Count > 0) Rewrite(moved);
        }

        /// <summary>Between a scene's ID and the rest of the ID its steps are kept under once the scene started over.</summary>
        private const string KeptMark = "~";

        /// <summary>A scene is back without its .hindsight file: it starts over, and the journal's steps of the deleted one
        /// stay there under an ID of their own, which no scene has, until the scene's history is cleared.</summary>
        private void KeepUnderOldId(string sceneId, string file)
        {
            string kept = sceneId + KeptMark + Guid.NewGuid().ToString("N").Substring(0, 12);
            Rewrite(new[] { sceneId }, kept);
            List<EngineRecord> records = journal.Read().FindAll(r => SceneOf(r) == kept);
            Index(records);
            KeepAsides();
            int steps = records.FindAll(r => r.Type == EngineJournal.StepRecord).Count;
            if (steps > 0) Debug.LogWarning("Hindsight: a scene is back without its .hindsight file " + file + ", so its history starts over. " + steps + " earlier steps that only the journal had are kept there until you clear this scene's history; the deleted file, if there was one, is in the recycle bin.");
        }

        /// <summary>A record with its scene changed.</summary>
        private static byte[] Renamed(EngineRecord record, string scene)
        {
            string json = Encoding.UTF8.GetString(record.Header);
            if (record.Type != EngineJournal.StepRecord)
            {
                CheckpointHeader header = HindsightJson.FromJson<CheckpointHeader>(json);
                header.scene = scene;
                return Header(header);
            }
            Meta m = HindsightJson.FromJson<Meta>(json);
            m.scene = scene;
            return Encoding.UTF8.GetBytes(JsonUtility.ToJson(m));
        }

        /// <summary>A step's meta JSON with its branch changed.</summary>
        private static string Relabel(string meta, string branch)
        {
            Meta m = HindsightJson.FromJson<Meta>(meta);
            m.branch = branch;
            return JsonUtility.ToJson(m);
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
                        if (!c.Damaged && HindsightEngine.Crc32(c.Blob) == (uint)c.Crc) whole.Add(c.Step);
                    }
                }
            shadowed.ExceptWith(needed); // a branch that shares it still needs it
            return shadowed;
        }

        /// <summary>Writes the journal again into a copy, syncs it and swaps it in: the records of <paramref name="replace"/>'s
        /// scenes are dropped (or stay under the ID <paramref name="keptAs"/>) and what is held of them now (outside their .hindsight files) goes in instead. A crash
        /// before the swap leaves the journal as it was (opening deletes the copy); after it, the copy is the journal.</summary>
        private void Rewrite(ICollection<string> replace, string keptAs = null)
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
                    else if (keptAs != null) output.Append(record.Type, Renamed(record, keptAs), record.Payload);
                }
                foreach (string scene in replace)
                    if (scenes.TryGetValue(scene, out SceneHistory h))
                    {
                        h.Follows = null; // said before the first record only: a scene that is all in its file leaves nothing here
                        foreach (EngineRecord record in Outside(scene, h))
                        {
                            if (h.Follows == null && (fileOf(scene) != null || h.FileSteps > 0)) AppendBase(output, scene, h);
                            output.Append(record.Type, record.Header, record.Payload);
                        }
                    }
                output.Flush(true);
            }
            journal.Dispose();
            try { File.Replace(copy, JournalPath, null); }
            finally { journal = new EngineJournal(JournalPath); }
        }

        /// <summary>The scene a step, checkpoint, branch, cursor or saved-position record belongs to; null for any other record or one that can't be read.</summary>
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
            return header != null && (header.kind == CheckpointKind || header.kind == BranchKind || header.kind == CursorKind || header.kind == SavedKind || header.kind == FollowsKind) ? header.scene ?? string.Empty : null;
        }

        /// <summary>A scene's history outside its file, as records <see cref="Index"/> reads back the same: each branch
        /// (parents first) from where it left its parent, then where the scene is.</summary>
        private static IEnumerable<EngineRecord> Outside(string scene, SceneHistory h)
        {
            foreach (Branch b in h.Branches.Values)
            {
                int first = b.From != null ? b.At : b.Id == MainBranch ? h.FileSteps : 0;
                var inherited = b.From != null && h.Branches.TryGetValue(b.From, out Branch parent) ? new HashSet<Checkpoint>(parent.Checkpoints) : null;
                if (b.From != null) yield return new EngineRecord(MetaRecord, Header(new CheckpointHeader { kind = BranchKind, scene = scene, branch = b.Id, from = b.From, step = b.At }), new byte[0]);
                for (int i = first; i < b.Steps.Count; i++) yield return new EngineRecord(EngineJournal.StepRecord, Encoding.UTF8.GetBytes(b.Metas[i]), b.Steps[i]);
                foreach (Checkpoint c in b.Checkpoints)
                    if (!c.InFile && (inherited == null || !inherited.Contains(c)))
                        yield return new EngineRecord(MetaRecord, Header(new CheckpointHeader { kind = CheckpointKind, scene = scene, branch = b.Id, step = c.Step, crc = c.Crc, raw = c.Raw }), c.Blob);
            }
            if (h.Cursor >= 0 || h.Branches.Count > 1)
                yield return new EngineRecord(MetaRecord, Header(new CheckpointHeader { kind = CursorKind, scene = scene, branch = h.Active.Id, step = h.Position }), new byte[0]);
            // Where the scene was saved (#225), unless it is the end of the main branch its file holds (opening assumes that).
            // A kept fingerprint of the scene file (U032) is written either way.
            if (h.SavedStep >= 0 && (h.SavedFile != null || !(h.FileSteps > 0 && h.SavedBranch == MainBranch && h.SavedStep == h.FileSteps)))
                yield return new EngineRecord(MetaRecord, Header(new CheckpointHeader { kind = SavedKind, scene = scene, branch = h.SavedBranch, step = h.SavedStep, file = h.SavedFile }), new byte[0]);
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
                Debug.LogError("Hindsight could not read the history file " + path + " (" + e.Message + "). It is left as it is, and new steps in this scene are kept only in the project's .hindsight folder.");
                return;
            }
            h.FileMark = contents.Mark;
            if (contents.SceneId != sceneId) return;
            if (contents.Damage != null)
            {
                h.FileDamaged = true;
                Debug.LogWarning("Hindsight: the history file " + path + " is damaged: " + contents.Damage + ". It is left as it is, and new steps in this scene are kept only in the project's .hindsight folder.");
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
                if (!c.Damaged && HindsightEngine.Crc32(c.Blob) == (uint)c.Crc && at.Add(c.Step)) keep.Add(c);
            }
            keep.Sort((a, b) => a.Step.CompareTo(b.Step));
            var contents = new HindsightFileContents { SceneId = sceneId, Mark = h.FileMark };
            contents.Steps.AddRange(main.Steps);
            contents.Metas.AddRange(main.Metas);
            foreach (Checkpoint c in keep) contents.Checkpoints.Add(new HindsightFileCheckpoint { Step = c.Step, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw });
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            try { HindsightFile.Write(path, contents); }
            catch (HistoryFileChangedException)
            {
                string theirs = path;
                path = h.OwnFile ?? HindsightFile.OwnPathBeside(theirs);
                HindsightFile.Write(path, contents);
                if (h.OwnFile == null)
                    Debug.LogError("Hindsight: the history file " + theirs + " changed on disk while the scene was open (a teammate's version, or git's). It was not overwritten. This editor's history is saved whole beside it, in "
                        + Path.GetFileName(path) + ". The scene's file is the one read next time you open the project: to go on with this editor's history instead, delete " + Path.GetFileName(theirs) + " and give this one its name.");
                h.OwnFile = path;
            }
            h.FileMark = contents.Mark;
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
                try { pair.Value.Made = SaveFile(pair.Key, pair.Value); }
                catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
                {
                    Debug.LogWarning("Hindsight could not move the history of " + pair.Key + " into " + path + " (" + e.Message + "); it stays in the project's .hindsight folder.");
                }
            }
        }

        /// <summary>The asset-deletion policy for the engine journal and the .hindsight files. A deleted scene's own
        /// history stays in the journal, for when the scene and its file come back (#310); each step that holds a deleted asset (or doesn't say which assets it holds) keeps only its
        /// identity, as an empty <c>asset-deleted</c> step, in the file and the journal. Checkpoints stay (they hold
        /// the scene's values, not the asset).</summary>
        public void PurgeAssets(IEnumerable<string> assets, List<byte[]> dropped = null)
        {
            HashSet<string> gone = GuidsOf(assets);
            if (gone.Count == 0) return;
            Settle();
            foreach (KeyValuePair<string, SceneHistory> pair in new List<KeyValuePair<string, SceneHistory>>(scenes))
            {
                string sceneId = pair.Key;
                SceneHistory h = pair.Value;
                if (gone.Contains(sceneId)) h.Away |= fileOf(sceneId) == null;
                if (gone.Contains(sceneId) || h.Away) continue; // shortcut: a deleted scene's own steps keep other deleted assets' values; purge them when it comes back if that matters
                bool changed = false;
                // A branch shares its parent's payloads; each one's marker is shared the same way.
                var markers = new Dictionary<byte[], KeyValuePair<byte[], string>>();
                foreach (Branch b in h.Branches.Values) changed |= Purge(b.Steps, b.Metas, gone, markers);
                dropped?.AddRange(markers.Keys);
                if (!changed) continue;
                h.Cached = h.Decoded = null;
                h.CachedAt = -1;
                h.DecodedFrom = null;
                if (!SaveFile(sceneId, h)) Rewrite(new[] { sceneId });
            }
        }

        /// <summary>The same for a .hindsight file that no scene reads, such as a copy beside a scene's own file.</summary>
        internal static void PurgeCopy(string path, IEnumerable<string> assets, List<byte[]> dropped = null)
        {
            HashSet<string> gone = GuidsOf(assets);
            HindsightFileContents contents = HindsightFile.Read(path);
            if (contents.Damage != null) throw new InvalidDataException(contents.Damage);
            var markers = new Dictionary<byte[], KeyValuePair<byte[], string>>();
            if (!Purge(contents.Steps, contents.Metas, gone, markers)) return;
            HindsightFile.Write(path, contents);
            dropped?.AddRange(markers.Keys);
            string asset = AssetPath(path);
            if (asset != null) AssetDatabase.ImportAsset(asset, ImportAssetOptions.ForceUpdate);
        }

        private static HashSet<string> GuidsOf(IEnumerable<string> assets)
        {
            var guids = new HashSet<string>(StringComparer.Ordinal);
            foreach (string asset in assets)
                if (Guid.TryParseExact(asset ?? string.Empty, "N", out Guid guid) && guid != Guid.Empty) guids.Add(guid.ToString("N"));
            return guids;
        }

        private static bool Purge(List<byte[]> steps, List<string> metas, HashSet<string> gone, Dictionary<byte[], KeyValuePair<byte[], string>> markers)
        {
            bool changed = false;
            for (int i = 0; i < steps.Count; i++)
            {
                if (markers.TryGetValue(steps[i], out KeyValuePair<byte[], string> made)) { steps[i] = made.Key; metas[i] = made.Value; continue; }
                string meta = metas[i];
                if (!meta.Contains("\"hasAssets\":false") && !ContainsAny(meta, gone)) continue;
                HistoryRecord r = RecordOf(meta, steps[i]);
                if (r.IsAssetDeleted) continue;
                bool holds = !r.HasAssetManifest;
                foreach (string guid in r.AssetGuids) holds |= gone.Contains(guid);
                if (!holds) continue;
                var marker = new HistoryRecord(r.Id, r.UtcTicks, r.SceneId, r.BranchId, "asset-deleted", 1, new byte[0], r.HasAssetManifest ? r.AssetGuids : null);
                markers[steps[i]] = made = new KeyValuePair<byte[], string>(new byte[0], JsonUtility.ToJson(Meta.Of(marker)));
                steps[i] = made.Key;
                metas[i] = made.Value;
                changed = true;
            }
            return changed;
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

        /// <summary>Moves a history file to the recycle bin; a .tmp copy, which Unity doesn't know, is deleted.</summary>
        internal static bool Trash(string path)
        {
            if (!path.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase)) return AssetDatabase.MoveAssetToTrash(AssetPath(path));
            try { File.Delete(path); return true; }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { return false; }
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
