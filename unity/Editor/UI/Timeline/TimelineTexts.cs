using System.Collections.Generic;
using System.Globalization;

namespace Hindsight.Editor.Timeline
{
    public enum TimelineMessageKind { Info, Warning, Error }

    /// <summary>The button a message carries, or a History Menu item (#274): <see cref="TimelineViewModel.Run"/> or the
    /// window carries it out.</summary>
    public enum TimelineMessageAction
    {
        None, CopyDiagnostics, TurnOnRecording,
        UseGlobal, GoToStep, DeleteEarlierSteps, ClearHistory, PauseRecording, RemoveData, RunSelfCheck
    }

    /// <summary>A History Menu item: what it does, whether it can be used now, and whether it is ticked.</summary>
    public readonly struct TimelineMenuItem
    {
        public readonly TimelineMessageAction Action;
        public readonly bool Enabled;
        public readonly bool On;

        public TimelineMenuItem(TimelineMessageAction action, bool enabled, bool on = false)
        {
            Action = action;
            Enabled = enabled;
            On = on;
        }

        public string Text => TimelineTexts.ActionText(Action);
    }

    public readonly struct TimelineMessage
    {
        public readonly TimelineMessageKind Kind;
        public readonly string Text;
        /// <summary>A second line, such as the error behind the message, or null.</summary>
        public readonly string Detail;
        public readonly TimelineMessageAction Action;

        public TimelineMessage(TimelineMessageKind kind, string text, string detail = null,
            TimelineMessageAction action = TimelineMessageAction.None)
        {
            Kind = kind;
            Text = text;
            Detail = string.IsNullOrEmpty(detail) ? null : detail;
            Action = action;
        }

        public override string ToString() => Kind + ": " + Text + (Detail != null ? " (" + Detail + ")" : "");
    }

    /// <summary>A row of the step list: a step and its label.</summary>
    public readonly struct StepRow
    {
        public readonly int Step;
        public readonly string Text;
        public readonly bool Current;

        public StepRow(int step, string text, bool current)
        {
            Step = step;
            Text = text;
            Current = current;
        }
    }

    /// <summary>A labelled mark on the track; Fraction is 0 at the left end and 1 at the right.</summary>
    public readonly struct RulerTick
    {
        public readonly int Step;
        public readonly float Fraction;
        public readonly string Text;

        public RulerTick(int step, float fraction, string text)
        {
            Step = step;
            Fraction = fraction;
            Text = text;
        }
    }

    /// <summary>Every text the timeline shows, in the Blender add-on's wording where it has one.</summary>
    public static class TimelineTexts
    {
        /// <summary>A branch in the timeline window's menu: "Branches/1 main", "Branches/2 0123456789ab".</summary>
        public static string BranchItem(int index, string branch) => "Branches/" + (index + 1) + " " + branch;

        public const string WindowTitle = "Hindsight";
        public const string EngineMissing = "Hindsight's engine didn't load, so nothing is recorded. Reinstall the package.";
        public const string Unavailable = "History unavailable.";
        public const string SelectObject = "Select an object to see its history.";
        public const string RecordingOff = "Recording is off.";
        public const string NoHistoryObject = "Hindsight is on. Changes to this object are recorded from here on.";
        public const string NoHistoryGlobal = "Hindsight is on. Changes to this scene are recorded from here on.";
        public const string NoSteps = "No steps yet.";
        public const string StartRow = "Start";
        public const string GlobalToggle = "Global history (all objects)";
        public const string GlobalTooltip = "Show the history of every object in the scene instead of the selected object's.";
        public const string CopyDiagnostics = "Copy diagnostics";
        public const string TurnOnRecording = "Turn on recording";
        public const string StepBack = "Step back";
        public const string StepForward = "Step forward";
        public const string TrackTooltip = "Click or drag to move through the history. Escape while dragging goes back.";

        // The History Menu and Help (#274), in Blender's wording.
        public const string GoToStep = "Go to step...";
        public const string GoToStepTooltip = "Type a step and press Enter to jump there. Escape closes it.";
        public const string DeleteEarlierSteps = "Delete earlier steps";
        public const string ClearHistory = "Clear history";
        public const string PauseRecording = "Pause recording";
        public const string RunSelfCheck = "Run self-check";
        public const string SelfCheckTitle = "Hindsight self-check";
        public const string DiagnosticsCopied = "Diagnostics copied";

        public static string DeleteEarlierQuestion(int steps) =>
            "Delete the " + Number(steps) + (steps == 1 ? " step" : " steps") + " before the current one to free space? "
            + "The scene as it is now becomes the start. Later steps on this branch stay, and so do the other branches. This can't be undone.";

        public const string ClearQuestion =
            "Delete this scene's whole history, with every branch? The scene as it is now becomes the start. This can't be undone.";

        public static string ActionText(TimelineMessageAction action)
        {
            switch (action)
            {
                case TimelineMessageAction.CopyDiagnostics: return CopyDiagnostics;
                case TimelineMessageAction.TurnOnRecording: return TurnOnRecording;
                case TimelineMessageAction.UseGlobal: return GlobalToggle;
                case TimelineMessageAction.GoToStep: return GoToStep;
                case TimelineMessageAction.DeleteEarlierSteps: return DeleteEarlierSteps;
                case TimelineMessageAction.ClearHistory: return ClearHistory;
                case TimelineMessageAction.PauseRecording: return PauseRecording;
                case TimelineMessageAction.RemoveData: return HindsightData.ButtonText;
                case TimelineMessageAction.RunSelfCheck: return RunSelfCheck;
                default: return null;
            }
        }

        /// <summary>A count with thousands separators, the same on every machine ("12,345").</summary>
        public static string Number(int n) => n.ToString("N0", CultureInfo.InvariantCulture);

        public static string Locked(string reason) => "Locked while " + reason + ".";

        public static string StepLine(int position, int length, bool global) =>
            "Step " + TimelineTexts.Number(position) + " of " + TimelineTexts.Number(length) + ", " + (global ? "global history" : "this object");

        public static string Counter(int position, int length) => TimelineTexts.Number(position) + " / " + TimelineTexts.Number(length);

        /// <summary>The step refers to things that are deleted now.</summary>
        public static string Missing(IReadOnlyList<string> names, bool global)
        {
            bool one = names.Count == 1;
            string text = "This step refers to " + JoinNames(names) + (one ? ", which is deleted now." : ", which are deleted now.");
            if (!global)
                text += " This object's own history can't bring " + (one ? "it" : "them") + " back; the global history can.";
            return text;
        }

        private static string JoinNames(IReadOnlyList<string> names)
        {
            if (names.Count == 0) return string.Empty;
            if (names.Count == 1) return names[0];
            var head = new string[names.Count - 1];
            for (int i = 0; i < head.Length; i++) head[i] = names[i];
            return string.Join(", ", head) + " and " + names[names.Count - 1];
        }
    }
}
