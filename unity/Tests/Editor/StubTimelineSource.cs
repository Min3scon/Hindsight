using System;
using System.Collections.Generic;

namespace Hindsight.Editor.Timeline
{
    /// <summary>An in-memory <see cref="ITimelineSource"/>, the timeline tests' fake. Steps are labels; the global history
    /// lists every step.</summary>
    public sealed class StubTimelineSource : ITimelineSource
    {
        private sealed class History
        {
            public readonly List<string> Labels = new List<string>();
            public int Position;
        }

        private readonly History global = new History();
        private readonly Dictionary<string, History> objects = new Dictionary<string, History>();
        private readonly Dictionary<string, List<string>> missing = new Dictionary<string, List<string>>();
        private TimelineSourceState state = TimelineSourceState.Ready;
        private string problem;
        private string lockReason;

        public TimelineSourceState State => state;
        public string Problem => problem;
        public event Action Changed;

        /// <summary>Every Jump made, in order.</summary>
        public readonly List<(TimelineScope scope, int position, bool final)> Jumps = new List<(TimelineScope, int, bool)>();
        public int ReadCount { get; private set; }
        public int LabelCount { get; private set; }

        /// <summary>A demo history: steps spread over a few objects, the scene at the newest step.</summary>
        public static StubTimelineSource Demo(int steps)
        {
            var s = new StubTimelineSource();
            string[] verbs = { "Moved", "Rotated", "Scaled", "Renamed", "Added", "Changed material of" };
            for (int i = 0; i < steps; i++)
            {
                int obj = i % 7;
                s.AddStep("obj" + obj, "Cube " + obj, verbs[i % verbs.Length] + " Cube " + obj);
            }
            return s;
        }

        /// <summary>Adds a step to the object's history and the global one, and moves both to their newest step.</summary>
        public StubTimelineSource AddStep(string objectId, string objectName, string label)
        {
            global.Labels.Add(label);
            global.Position = global.Labels.Count;
            if (!string.IsNullOrEmpty(objectId))
            {
                if (!objects.TryGetValue(objectId, out var h)) objects[objectId] = h = new History();
                h.Labels.Add(label);
                h.Position = h.Labels.Count;
            }
            return this;
        }

        public void SetState(TimelineSourceState newState, string why)
        {
            state = newState;
            problem = string.IsNullOrEmpty(why) ? null : why;
            Changed?.Invoke();
        }

        public void SetLock(string reason)
        {
            lockReason = reason;
            Changed?.Invoke();
        }

        public void SetMissing(TimelineScope scope, params string[] names)
        {
            missing[Key(scope)] = new List<string>(names);
            Changed?.Invoke();
        }

        public void RaiseChanged() => Changed?.Invoke();

        public TimelineSnapshot Read(TimelineScope scope)
        {
            ReadCount++;
            var h = Find(scope);
            return h == null ? new TimelineSnapshot(0, 0, lockReason) : new TimelineSnapshot(h.Position, h.Labels.Count, lockReason);
        }

        public string StepLabel(TimelineScope scope, int step)
        {
            LabelCount++;
            var h = Find(scope);
            if (h == null || step < 1 || step > h.Labels.Count) return string.Empty;
            return h.Labels[step - 1];
        }

        public IReadOnlyList<string> MissingItems(TimelineScope scope) =>
            missing.TryGetValue(Key(scope), out var names) ? names : (IReadOnlyList<string>)Array.Empty<string>();

        public readonly List<string> BranchList = new List<string>();
        public string CurrentBranch;

        public IReadOnlyList<string> Branches(out string current)
        {
            current = CurrentBranch ?? (BranchList.Count > 0 ? BranchList[0] : null);
            return BranchList;
        }

        public void JumpToBranch(string branch) => CurrentBranch = branch;

        /// <summary>Drops the global history's steps before its position (the objects' histories stay, a fake's shortcut).</summary>
        public int DeleteEarlierSteps()
        {
            int n = global.Position;
            global.Labels.RemoveRange(0, n);
            global.Position = 0;
            Changed?.Invoke();
            return n;
        }

        public int ClearHistory()
        {
            int n = global.Labels.Count;
            global.Labels.Clear();
            global.Position = 0;
            objects.Clear();
            Changed?.Invoke();
            return n;
        }

        public void Jump(TimelineScope scope, int position, bool final)
        {
            Jumps.Add((scope, position, final));
            var h = Find(scope);
            if (h == null) return;
            h.Position = Math.Max(0, Math.Min(h.Labels.Count, position));
            Changed?.Invoke();
        }

        private History Find(TimelineScope scope)
        {
            if (scope.IsGlobal) return global;
            return objects.TryGetValue(scope.ObjectId, out var h) ? h : null;
        }

        private static string Key(TimelineScope scope) => scope.IsGlobal ? "\u0001global" : scope.ObjectId;
    }
}
