using System.Diagnostics;

namespace Hindsight.Editor
{
    /// <summary>Wait: the editor between its updates. Drain: the encoder's last frames, and a second pass when there is
    /// one. Close: the manifest, the asset import and leaving the preview.</summary>
    internal enum ExportStage { Open, Wait, Progress, Replay, Plan, Draw, ReadBack, Compare, Encode, Drain, Close, Other }

    /// <summary>Where a time-lapse export's wall clock goes, for the bench: a lap charges the time since the last lap to
    /// its stage, so the stages add up to the whole export.</summary>
    internal static class HindsightExportClock
    {
        internal static readonly long[] Ticks = new long[(int)ExportStage.Other + 1];
        internal static long Started { get; private set; }
        internal static long Last { get; private set; }

        internal static void Reset()
        {
            System.Array.Clear(Ticks, 0, Ticks.Length);
            Started = Last = Stopwatch.GetTimestamp();
        }

        internal static void Lap(ExportStage stage)
        {
            long now = Stopwatch.GetTimestamp();
            Ticks[(int)stage] += now - Last;
            Last = now;
        }
    }
}
