using System;
using System.Collections.Generic;
using System.IO;

namespace Hindsight.Data
{
    /// <summary>Single-owner journal. Use on one thread; all paths are supplied by the caller.</summary>
    public sealed class HistoryJournal : IDisposable
    {
        public const long StartOffset = 8;
        /// <summary>Record kinds that move a scene's cursor instead of adding a step.</summary>
        public const string UndoKind = "undo", RedoKind = "redo";
        private FileStream stream;
        private readonly FileStream writerLock;
        private readonly string fullPath;
        private readonly AssetDeletionPolicy deletionPolicy;
        private readonly bool readOnly;
        private static readonly HashSet<HistoryJournal> active = new HashSet<HistoryJournal>();
        public static IReadOnlyList<HistoryJournal> ActiveJournals => new List<HistoryJournal>(active).AsReadOnly();
        public static event Action<HistoryJournal> Opened;
        public static event Action<HistoryJournal, HistoryRecord> BeforeAppend;
        public static event Action<string> Rewritten;
        public string FilePath => fullPath;
        public long Revision { get; private set; }
        private readonly Dictionary<Guid, long> offsets = new Dictionary<Guid, long>();
        private readonly Dictionary<string, List<long>> sceneSequences = new Dictionary<string, List<long>>(StringComparer.Ordinal);
        // Scenes whose cursor is behind their last step (Unity's undo moved it back); absent means at the end.
        private readonly Dictionary<string, int> sceneCursors = new Dictionary<string, int>(StringComparer.Ordinal);
        // Sequence numbers are dense and stable, so this compact index supports constant-time
        // replay reads without retaining every decoded payload in the editor heap.
        private readonly List<long> sequenceOffsets = new List<long>();
        private bool faulted;
        private bool disposed;
        public long Count { get; private set; }
        public long IncompleteTailBytes { get; private set; }

        public HistoryJournal(string path, bool readOnly = false)
        {
            if (string.IsNullOrWhiteSpace(path)) throw new ArgumentException("Journal path is required.", nameof(path));
            fullPath = Path.GetFullPath(path);
            this.readOnly = readOnly;
            if (!readOnly) Directory.CreateDirectory(Path.GetDirectoryName(fullPath));
            // The writer lock protects replacements. Readers share the journal without taking it.
            if (!readOnly) writerLock = new FileStream(fullPath + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            try
            {
                deletionPolicy = new AssetDeletionPolicy(fullPath);
                stream = new FileStream(fullPath, readOnly ? FileMode.Open : FileMode.OpenOrCreate,
                    readOnly ? FileAccess.Read : FileAccess.ReadWrite,
                    readOnly ? FileShare.ReadWrite | FileShare.Delete : FileShare.Read);
                if (!readOnly && stream.Length == 0)
                {
                    stream.Write(HistoryCodec.FileHeader, 0, HistoryCodec.FileHeader.Length);
                    stream.Flush(true);
                }
                Reindex();
                // Complete interrupted purges before any reader can see the journal.
                if (!readOnly && deletionPolicy.HasRules) Redact();
                if (!readOnly)
                {
                    Opened?.Invoke(this);
                    active.Add(this);
                }
            }
            catch { stream?.Dispose(); writerLock?.Dispose(); throw; }
        }

        private void Reindex()
        {
                Count = 0;
                IncompleteTailBytes = 0;
                offsets.Clear();
                sceneSequences.Clear();
                sceneCursors.Clear();
                sequenceOffsets.Clear();
                var seenIds = readOnly ? new HashSet<Guid>() : null;
                using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
                {
                    stream.Position = 0;
                    byte[] header = HistoryCodec.ReadExact(reader, 8);
                    for (int i = 0; i < header.Length; i++)
                        if (header[i] != HistoryCodec.FileHeader[i] && !(i == 4 && header[i] == 1))
                            throw new InvalidDataException("Unsupported or damaged Hindsight journal header.");
                    while (stream.Position < stream.Length)
                    {
                        long offset = stream.Position;
                        var entry = ReadFrame(reader, out bool incomplete);
                        if (incomplete) { IncompleteTailBytes = stream.Length - offset; indexedLength = offset; break; }
                        bool uniqueId = readOnly ? seenIds.Add(entry.Record.Id) : !offsets.ContainsKey(entry.Record.Id);
                        if (entry.Sequence != Count + 1 || !uniqueId)
                            throw new InvalidDataException("Nonsequential or duplicate journal record.");
                        if (!readOnly) offsets.Add(entry.Record.Id, offset);
                        sequenceOffsets.Add(offset);
                        HistoryRecord indexedRecord = readOnly ? deletionPolicy.Apply(entry.Record) : entry.Record;
                        IndexRecord(indexedRecord.SceneId, indexedRecord.Kind, entry.Sequence);
                        Count++;
                    }
                    indexedLength = IncompleteTailBytes > 0
                        ? stream.Length - IncompleteTailBytes : stream.Position;
                }
        }

        /// <summary>Durable append. Retrying an identical ID/body is idempotent; conflicting reuse fails.</summary>
        public void Append(HistoryRecord record)
        {
            EnsureUsable();
            if (readOnly) throw new InvalidOperationException("This Hindsight journal is open for reading only.");
            if (record == null) throw new ArgumentNullException(nameof(record));
            BeforeAppend?.Invoke(this, record);
            record = deletionPolicy.Apply(record);
            if (offsets.TryGetValue(record.Id, out long existingOffset))
            {
                stream.Position = existingOffset;
                using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
                {
                    var existing = ReadFrame(reader, out _);
                    byte[] before = HistoryCodec.Encode(existing.Sequence, existing.Record);
                    byte[] after = HistoryCodec.Encode(existing.Sequence, record);
                    if (before.Length != after.Length) throw new InvalidOperationException("Record ID already contains different data.");
                    for (int i = 0; i < before.Length; i++)
                        if (before[i] != after[i]) throw new InvalidOperationException("Record ID already contains different data.");
                }
                return;
            }

            byte[] body = HistoryCodec.Encode(checked(Count + 1), record);
            long start = stream.Length - IncompleteTailBytes;
            try
            {
                // Version 2 readers accept old bodies; old readers must reject new manifests.
                stream.Position = 0;
                stream.Write(HistoryCodec.FileHeader, 0, HistoryCodec.FileHeader.Length);
                // Preserve an interrupted tail until a new append is explicitly requested.
                if (IncompleteTailBytes != 0) stream.SetLength(start);
                stream.Position = start;
                using (var writer = new BinaryWriter(stream, HistoryCodec.Utf8, true))
                {
                    writer.Write(body.Length);
                    writer.Write(~body.Length);
                    writer.Write(HistoryCodec.Checksum(body));
                    writer.Write(body);
                    writer.Flush();
                }
                stream.Flush(true);
                IncompleteTailBytes = 0;
                offsets.Add(record.Id, start);
                sequenceOffsets.Add(start);
                IndexRecord(record.SceneId, record.Kind, Count + 1);
                Count++;
            }
            catch
            {
                // A failed disk write requires close/reopen and validation before further appends.
                faulted = true;
                throw;
            }
        }

        /// <summary>Cursor is StartOffset or a previous page's NextOffset from this journal.</summary>
        public HistoryPage ReadPage(long offset = StartOffset, int maxRecords = 64, int maxBytes = 8 * 1024 * 1024, long? expectedRevision = null)
        {
            EnsureUsable();
            if (readOnly) RefreshReadIndex();
            if (expectedRevision.HasValue && expectedRevision.Value != Revision)
                throw new InvalidOperationException("Asset deletion changed history. Discard cached pages and restart from StartOffset.");
            if (maxRecords < 1 || maxRecords > 1024) throw new ArgumentOutOfRangeException(nameof(maxRecords));
            if (maxBytes < HistoryCodec.MaxFrameBytes || maxBytes > 64 * 1024 * 1024) throw new ArgumentOutOfRangeException(nameof(maxBytes));
            long end = stream.Length - IncompleteTailBytes;
            if (offset < StartOffset || offset > end) throw new ArgumentOutOfRangeException(nameof(offset));
            stream.Position = offset;
            var entries = new List<HistoryEntry>();
            using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
            {
                while (stream.Position < end && entries.Count < maxRecords)
                {
                    long frameStart = stream.Position;
                    var entry = ReadFrame(reader, out bool incomplete);
                    if (incomplete) throw new InvalidDataException("Journal changed while reading.");
                    if (stream.Position - offset > maxBytes && entries.Count != 0) { stream.Position = frameStart; break; }
                    entries.Add(readOnly
                        ? new HistoryEntry(entry.Sequence, deletionPolicy.Apply(entry.Record))
                        : entry);
                }
            }
            return new HistoryPage(entries, stream.Position, stream.Position < end, Revision);
        }

        /// <summary>Read one committed record by its one-based sequence number.</summary>
        public HistoryEntry ReadRecord(long sequence, long? expectedRevision = null)
        {
            EnsureUsable();
            if (readOnly) RefreshReadIndex();
            if (expectedRevision.HasValue && expectedRevision.Value != Revision)
                throw new InvalidOperationException("Asset deletion changed history. Discard cached pages and restart from StartOffset.");
            if (sequence < 1 || sequence > Count) throw new ArgumentOutOfRangeException(nameof(sequence));
            long offset = sequenceOffsets[checked((int)(sequence - 1))];
            stream.Position = offset;
            using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
            {
                var entry = ReadFrame(reader, out _);
                return readOnly ? new HistoryEntry(entry.Sequence, deletionPolicy.Apply(entry.Record)) : entry;
            }
        }

        public IReadOnlyList<long> GetSequencesForScene(string sceneId)
        {
            EnsureUsable();
            if (readOnly) RefreshReadIndex();
            if (string.IsNullOrEmpty(sceneId) || !sceneSequences.TryGetValue(sceneId, out List<long> sequences))
                return Array.Empty<long>();
            return new List<long>(sequences).AsReadOnly();
        }

        public int GetSceneSequenceCount(string sceneId)
        {
            EnsureUsable();
            if (readOnly) RefreshReadIndex();
            return !string.IsNullOrEmpty(sceneId) && sceneSequences.TryGetValue(sceneId, out List<long> sequences)
                ? sequences.Count : 0;
        }

        public long GetSceneSequence(string sceneId, int index)
        {
            EnsureUsable();
            if (readOnly) RefreshReadIndex();
            if (string.IsNullOrEmpty(sceneId) || !sceneSequences.TryGetValue(sceneId, out List<long> sequences))
                throw new ArgumentOutOfRangeException(nameof(index));
            return sequences[index];
        }

        private void AddSceneSequence(string sceneId, string kind, long sequence)
        {
            if (kind != "object-created" && kind != "object-deleted"
                && kind != "transform-changed" && kind != "object-state-changed") return;
            if (!sceneSequences.TryGetValue(sceneId, out List<long> sequences))
            {
                sequences = new List<long>();
                sceneSequences.Add(sceneId, sequences);
            }
            // A step made after undo drops the steps after the cursor (Blender's History.push).
            if (sceneCursors.TryGetValue(sceneId, out int cursor)) sequences.RemoveRange(cursor, sequences.Count - cursor);
            sceneCursors.Remove(sceneId);
            sequences.Add(sequence);
        }

        /// <summary>Unity's undo and redo of a step move the scene's cursor instead of adding a step.</summary>
        private void IndexRecord(string sceneId, string kind, long sequence)
        {
            bool undo = kind == UndoKind;
            if (!undo && kind != RedoKind) { AddSceneSequence(sceneId, kind, sequence); return; }
            int count = sceneSequences.TryGetValue(sceneId, out List<long> sequences) ? sequences.Count : 0;
            int cursor = sceneCursors.TryGetValue(sceneId, out int known) ? known : count;
            cursor = undo ? Math.Max(0, cursor - 1) : Math.Min(count, cursor + 1);
            if (cursor == count) sceneCursors.Remove(sceneId);
            else sceneCursors[sceneId] = cursor;
        }

        /// <summary>How many of the scene's steps are applied: its step count unless Unity's undo went back.</summary>
        public int GetSceneCursor(string sceneId)
        {
            EnsureUsable();
            if (readOnly) RefreshReadIndex();
            if (string.IsNullOrEmpty(sceneId)) return 0;
            if (sceneCursors.TryGetValue(sceneId, out int cursor)) return cursor;
            return sceneSequences.TryGetValue(sceneId, out List<long> sequences) ? sequences.Count : 0;
        }

        /// <summary>Deleted assets that exist again under the same GUID keep the history recorded from now on.</summary>
        public void RestoreAssets(IEnumerable<string> guids)
        {
            EnsureUsable();
            if (readOnly) throw new InvalidOperationException("This Hindsight journal is open for reading only.");
            if (guids == null) throw new ArgumentNullException(nameof(guids));
            if (!deletionPolicy.Restore(guids, DateTime.UtcNow.Ticks)) return;
            // Readers built their own copy of the policy; they open the journal again.
            try { Rewritten?.Invoke(fullPath); }
            catch { /* Cache invalidation must not undo a completed policy change. */ }
        }

        private long indexedLength;

        private void RefreshReadIndex()
        {
            long length = stream.Length;
            if (length <= indexedLength) return;
            if (IncompleteTailBytes > 0) IncompleteTailBytes = 0;
            stream.Position = indexedLength;
            using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
            {
                while (stream.Position < length)
                {
                    long offset = stream.Position;
                    var entry = ReadFrame(reader, out bool incomplete);
                    if (incomplete) { IncompleteTailBytes = length - offset; indexedLength = offset; break; }
                    if (entry.Sequence != sequenceOffsets.Count + 1)
                        throw new InvalidDataException("Nonsequential journal record while refreshing the reader index.");
                    sequenceOffsets.Add(offset);
                    HistoryRecord indexedRecord = deletionPolicy.Apply(entry.Record);
                    IndexRecord(indexedRecord.SceneId, indexedRecord.Kind, entry.Sequence);
                }
                if (IncompleteTailBytes == 0) indexedLength = stream.Position;
            }
            Count = sequenceOffsets.Count;
        }

        public IReadOnlyCollection<string> GetReferencedAssetGuids()
        {
            EnsureUsable();
            var result = new HashSet<string>(StringComparer.Ordinal);
            long offset = StartOffset;
            do
            {
                var page = ReadPage(offset);
                foreach (var entry in page.Entries)
                {
                    if (entry.Record.IsAssetDeleted) continue;
                    result.UnionWith(entry.Record.AssetGuids);
                    if (Guid.TryParseExact(entry.Record.SceneId, "N", out var scene)) result.Add(scene.ToString("N"));
                }
                offset = page.NextOffset;
                if (!page.HasMore) break;
            } while (true);
            return result;
        }

        /// <summary>Permanently remove dependent payloads, keeping empty timeline markers and IDs.</summary>
        public int PurgeAssets(IEnumerable<string> guids, bool removeUntracked = true)
        {
            EnsureUsable();
            if (readOnly) throw new InvalidOperationException("This Hindsight journal is open for reading only.");
            if (guids == null) throw new ArgumentNullException(nameof(guids));
            try
            {
                if (!deletionPolicy.Add(guids, removeUntracked)) return 0;
                return Redact();
            }
            catch { faulted = true; throw; }
        }

        /// <summary>Remove every record belonging to one scene while keeping other scene histories.</summary>
        public int RemoveSceneRecords(string sceneId, int keepLastSteps = -1)
        {
            EnsureUsable();
            if (readOnly) throw new InvalidOperationException("This Hindsight journal is open for reading only.");
            if (string.IsNullOrWhiteSpace(sceneId)) throw new ArgumentException("Scene ID is required.", nameof(sceneId));
            if (keepLastSteps < -1) throw new ArgumentOutOfRangeException(nameof(keepLastSteps));

            long firstKeptSequence = Count + 1;
            if (keepLastSteps > 0)
            {
                IReadOnlyList<long> sceneSteps = GetSequencesForScene(sceneId);
                if (keepLastSteps >= sceneSteps.Count) return 0;
                firstKeptSequence = sceneSteps[sceneSteps.Count - keepLastSteps];
            }

            string temporary = fullPath + ".redacting";
            int removed = 0;
            try
            {
                // Write a complete sanitized replacement before swapping it into place. No history
                // backup is kept, and the existing asset-deletion policy remains in force.
                using (var output = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None))
                using (var writer = new BinaryWriter(output, HistoryCodec.Utf8, true))
                using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
                {
                    writer.Write(HistoryCodec.FileHeader);
                    stream.Position = StartOffset;
                    long end = stream.Length - IncompleteTailBytes;
                    long nextSequence = 0;
                    while (stream.Position < end)
                    {
                        var entry = ReadFrame(reader, out bool incomplete);
                        if (incomplete) throw new InvalidDataException("Unexpected incomplete record while clearing scene history.");
                        HistoryRecord record = deletionPolicy.Apply(entry.Record);
                        if (string.Equals(record.SceneId, sceneId, StringComparison.Ordinal)
                            && entry.Sequence < firstKeptSequence)
                        {
                            removed++;
                            continue;
                        }

                        byte[] body = HistoryCodec.Encode(++nextSequence, record);
                        writer.Write(body.Length);
                        writer.Write(~body.Length);
                        writer.Write(HistoryCodec.Checksum(body));
                        writer.Write(body);
                    }
                    writer.Flush();
                    output.Flush(true);
                }

                if (removed == 0)
                {
                    File.Delete(temporary);
                    return 0;
                }

                stream.Dispose();
                File.Replace(temporary, fullPath, null);
                stream = new FileStream(fullPath, FileMode.Open, FileAccess.ReadWrite, FileShare.Read);
                Reindex();
                Revision++;
                try { Rewritten?.Invoke(fullPath); }
                catch { /* Cache invalidation must not undo a completed rewrite. */ }
                return removed;
            }
            catch
            {
                faulted = true;
                throw;
            }
        }

        private int Redact()
        {
            string temporary = fullPath + ".redacting";
            int removed = 0;
            bool needsRewrite = IncompleteTailBytes != 0;
            using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
            {
                stream.Position = StartOffset;
                while (!needsRewrite && stream.Position < stream.Length)
                {
                    var entry = ReadFrame(reader, out bool incomplete);
                    if (incomplete) { needsRewrite = true; break; }
                    var clean = deletionPolicy.Apply(entry.Record);
                    needsRewrite = !ReferenceEquals(clean, entry.Record) && (!entry.Record.IsAssetDeleted || entry.Record.PayloadLength != 0);
                }
            }
            if (!needsRewrite)
            {
                if (File.Exists(temporary)) File.Delete(temporary);
                return 0;
            }
            // The temporary file only receives sanitized records. No old-payload backup is made.
            using (var output = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None))
            using (var writer = new BinaryWriter(output, HistoryCodec.Utf8, true))
            using (var reader = new BinaryReader(stream, HistoryCodec.Utf8, true))
            {
                writer.Write(HistoryCodec.FileHeader);
                stream.Position = StartOffset;
                long end = stream.Length - IncompleteTailBytes;
                while (stream.Position < end)
                {
                    var entry = ReadFrame(reader, out bool incomplete);
                    if (incomplete) throw new InvalidDataException("Unexpected incomplete record during deletion.");
                    var clean = deletionPolicy.Apply(entry.Record);
                    if (!ReferenceEquals(clean, entry.Record) && (!entry.Record.IsAssetDeleted || entry.Record.PayloadLength != 0)) removed++;
                    byte[] body = HistoryCodec.Encode(entry.Sequence, clean);
                    writer.Write(body.Length);
                    writer.Write(~body.Length);
                    writer.Write(HistoryCodec.Checksum(body));
                    writer.Write(body);
                }
                writer.Flush();
                output.Flush(true);
            }
            if (removed == 0 && IncompleteTailBytes == 0) { File.Delete(temporary); return 0; }
            stream.Dispose();
            try
            {
                File.Replace(temporary, fullPath, null);
                stream = new FileStream(fullPath, FileMode.Open, FileAccess.ReadWrite, FileShare.Read);
                Reindex();
                Revision++;
                try { Rewritten?.Invoke(fullPath); }
                catch { /* Cache invalidation must not undo a completed sanitized rewrite. */ }
            }
            catch { faulted = true; throw; }
            return removed;
        }

        private HistoryEntry ReadFrame(BinaryReader reader, out bool incomplete)
        {
            incomplete = stream.Length - stream.Position < 12;
            if (incomplete) return null;
            int length = reader.ReadInt32();
            int complement = reader.ReadInt32();
            uint checksum = reader.ReadUInt32();
            if (length < 1 || length > HistoryCodec.MaxFrameBytes || complement != ~length)
                throw new InvalidDataException("Damaged frame header.");
            incomplete = stream.Length - stream.Position < length;
            if (incomplete) return null;
            byte[] body = HistoryCodec.ReadExact(reader, length);
            if (HistoryCodec.Checksum(body) != checksum) throw new InvalidDataException("History checksum mismatch. Journal has not been modified.");
            return HistoryCodec.Decode(body);
        }

        private void EnsureUsable()
        {
            if (disposed) throw new ObjectDisposedException(nameof(HistoryJournal));
            if (faulted) throw new IOException("Journal write failed. Close and reopen to recover before continuing.");
        }

        public void Dispose()
        {
            if (disposed) return;
            disposed = true;
            active.Remove(this);
            stream.Dispose();
            writerLock?.Dispose();
        }
    }
}
