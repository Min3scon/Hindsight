using System;
using System.Collections.Generic;
using System.Diagnostics;

namespace Hindsight.Data
{
    /// <summary>Sources retain a stable record until acknowledged after a durable append.</summary>
    public interface IHistorySource
    {
        bool TryPeek(out HistoryRecord record);
        void Acknowledge(Guid recordId);
    }

    /// <summary>Bounded, round-robin polling into one ordered journal. Call on the owning thread.</summary>
    public sealed class HistoryDataLayer
    {
        private readonly HistoryJournal journal;
        private readonly List<IHistorySource> sources = new List<IHistorySource>();
        private int nextSource;
        private bool polling;
        public bool Enabled { get; set; } = true;
        public Exception LastError { get; private set; }
        public event Action<Exception> PollFailed;
        public event Action<HistoryRecord> RecordCommitted;

        public HistoryDataLayer(HistoryJournal journal) { this.journal = journal ?? throw new ArgumentNullException(nameof(journal)); }

        public void AddSource(IHistorySource source)
        {
            if (source == null) throw new ArgumentNullException(nameof(source));
            if (polling) throw new InvalidOperationException("Cannot register a source during polling.");
            if (!sources.Contains(source)) sources.Add(source);
        }

        public void RemoveSource(IHistorySource source)
        {
            if (polling) throw new InvalidOperationException("Cannot unregister a source during polling.");
            sources.Remove(source);
            nextSource = 0;
        }

        public void ClearError() { LastError = null; }

        public int Poll(int maxRecords = 32, double budgetMilliseconds = 4)
        {
            if (maxRecords < 1 || maxRecords > 1024) throw new ArgumentOutOfRangeException(nameof(maxRecords));
            if (double.IsNaN(budgetMilliseconds) || double.IsInfinity(budgetMilliseconds) || budgetMilliseconds <= 0)
                throw new ArgumentOutOfRangeException(nameof(budgetMilliseconds));
            if (!Enabled || LastError != null || sources.Count == 0 || polling) return 0;
            var clock = Stopwatch.StartNew();
            int count = 0, empty = 0;
            polling = true;
            try
            {
                while (count < maxRecords && empty < sources.Count && clock.Elapsed.TotalMilliseconds < budgetMilliseconds)
                {
                    var source = sources[nextSource];
                    nextSource = (nextSource + 1) % sources.Count;
                    if (!source.TryPeek(out var record)) { empty++; continue; }
                    if (record == null) throw new InvalidOperationException("Source returned an empty record.");
                    journal.Append(record);
                    source.Acknowledge(record.Id);
                    RecordCommitted?.Invoke(record);
                    empty = 0;
                    count++;
                }
            }
            catch (Exception exception)
            {
                LastError = exception;
                PollFailed?.Invoke(exception);
            }
            finally { polling = false; }
            return count;
        }

        public HistoryPage ReadPage(long offset = HistoryJournal.StartOffset, int maxRecords = 64, long? expectedRevision = null)
            => journal.ReadPage(offset, maxRecords, expectedRevision: expectedRevision);
    }
}
