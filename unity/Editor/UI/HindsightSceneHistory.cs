using System;
using System.Collections.Generic;
using System.IO;
using Hindsight.Data;

namespace Hindsight.Editor
{
    /// <summary>Compact scene timeline index with journal-backed, on-demand record reads.</summary>
    public sealed class HindsightSceneHistory : IDisposable
    {
        private readonly string sceneId;
        private readonly HistoryJournal reader;
        private readonly List<long> sequences = new List<long>();
        public string JournalPath { get; }

        public int Count
        {
            get { Refresh(); return sequences.Count; }
        }

        /// <summary>How many steps the scene is at: Count, or fewer after Unity's undo.</summary>
        public int Cursor
        {
            get { Refresh(); return reader != null ? reader.GetSceneCursor(sceneId) : 0; }
        }

        public HindsightSceneHistory(string journalPath, string sceneId)
        {
            JournalPath = Path.GetFullPath(journalPath);
            this.sceneId = sceneId ?? string.Empty;
            if (File.Exists(journalPath))
            {
                reader = new HistoryJournal(journalPath, true);
                Refresh();
            }
        }

        public HistoryRecord ReadAt(int index)
        {
            Refresh();
            if (reader == null) throw new ArgumentOutOfRangeException(nameof(index));
            return reader.ReadRecord(sequences[index]).Record;
        }

        public void Refresh()
        {
            if (reader == null) return;
            int available = reader.GetSceneSequenceCount(sceneId);
            // A step made after Unity's undo replaces the steps after the cursor, so the last one may differ.
            if (available < sequences.Count
                || (sequences.Count > 0 && reader.GetSceneSequence(sceneId, sequences.Count - 1) != sequences[sequences.Count - 1]))
            {
                sequences.Clear();
                for (int i = 0; i < available; i++) sequences.Add(reader.GetSceneSequence(sceneId, i));
                return;
            }
            for (int i = sequences.Count; i < available; i++)
                sequences.Add(reader.GetSceneSequence(sceneId, i));
        }

        public void Dispose() => reader?.Dispose();
    }
}
