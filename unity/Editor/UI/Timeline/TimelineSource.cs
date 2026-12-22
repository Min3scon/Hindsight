using System;
using System.Collections.Generic;

namespace Hindsight.Editor.Timeline
{
    /// <summary>Whether the history behind the timeline can be read at all.</summary>
    public enum TimelineSourceState
    {
        Ready,
        /// <summary>The native engine didn't load: nothing is recorded until it does.</summary>
        EngineMissing,
        /// <summary>The history exists but reading it failed.</summary>
        Failed
    }

    /// <summary>Which history the timeline shows: the global one (every object in the scene) or one object's.</summary>
    public readonly struct TimelineScope : IEquatable<TimelineScope>
    {
        public readonly bool IsGlobal;
        public readonly string ObjectId;
        public readonly string ObjectName;

        private TimelineScope(bool isGlobal, string objectId, string objectName)
        {
            IsGlobal = isGlobal;
            ObjectId = objectId ?? string.Empty;
            ObjectName = objectName ?? string.Empty;
        }

        public static TimelineScope Global => new TimelineScope(true, null, null);
        public static TimelineScope Object(string objectId, string objectName) => new TimelineScope(false, objectId, objectName);

        public bool Equals(TimelineScope other) => IsGlobal == other.IsGlobal && ObjectId == other.ObjectId;
        public override bool Equals(object obj) => obj is TimelineScope other && Equals(other);
        public override int GetHashCode() => IsGlobal ? 1 : (ObjectId ?? string.Empty).GetHashCode();
        public override string ToString() => IsGlobal ? "global" : "object " + ObjectId;
    }

    /// <summary>Where one history stands: the step the scene shows and how many steps there are.
    /// Position 0 is before the first step; Position == Length is the newest step.</summary>
    public readonly struct TimelineSnapshot
    {
        public readonly int Position;
        public readonly int Length;
        /// <summary>Why the history can't be moved right now (a time-lapse capture, say), or null.</summary>
        public readonly string LockReason;
        /// <summary>Which history this is: two scenes can be at the same step of as many.</summary>
        public readonly string HistoryId;

        public TimelineSnapshot(int position, int length, string lockReason = null, string historyId = null)
        {
            HistoryId = historyId;
            Length = Math.Max(0, length);
            Position = Math.Max(0, Math.Min(Length, position));
            LockReason = string.IsNullOrEmpty(lockReason) ? null : lockReason;
        }

        public bool Locked => LockReason != null;
    }

    /// <summary>The seam between the timeline UI and the history: <see cref="SceneHistorySource"/> over the recorded
    /// steps (#177, #189), and the tests' fake. Every call is made on the
    /// main thread and must be cheap: the UI asks on every redraw and during drags.</summary>
    public interface ITimelineSource
    {
        TimelineSourceState State { get; }

        /// <summary>Why State isn't Ready (the load or read error), or null.</summary>
        string Problem { get; }

        TimelineSnapshot Read(TimelineScope scope);

        /// <summary>A short label for step (1..Length), such as "Moved Cube". Asked only for the rows on screen.</summary>
        string StepLabel(TimelineScope scope, int step);

        /// <summary>Names of things the shown step refers to that are deleted now. Empty when none.</summary>
        IReadOnlyList<string> MissingItems(TimelineScope scope);

        /// <summary>Moves the scene to position. final is false for the live updates of a drag and true once it
        /// settles (release, click, step buttons), so a source may do the cheap part first.</summary>
        void Jump(TimelineScope scope, int position, bool final);

        /// <summary>The scene's branches, oldest first, and the one it is on (#197). Editing after a jump back starts one.</summary>
        IReadOnlyList<string> Branches(out string current);

        /// <summary>Restores the scene to the newest step of another branch.</summary>
        void JumpToBranch(string branch);

        /// <summary>Deletes the scene's steps before the one it is at (#274): the scene as it is becomes the start and
        /// the later steps stay. How many went.</summary>
        int DeleteEarlierSteps();

        /// <summary>Deletes the scene's whole history (#274): the scene as it is becomes the start. How many went.</summary>
        int ClearHistory();

        /// <summary>Raised when the history, its position or State changes.</summary>
        event Action Changed;
    }
}
