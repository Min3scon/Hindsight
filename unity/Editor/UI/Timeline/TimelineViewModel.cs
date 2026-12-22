using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text;

namespace Hindsight.Editor.Timeline
{
    /// <summary>Everything the timeline window shows and does, without the window: the messages, the handle's
    /// position, the counter, the step list and ruler, and the jumps a click, drag or step button asks the source
    /// for. The UI Toolkit view (<see cref="TimelineView"/>) only copies these onto elements.
    /// <para>Cost: every answer is O(1) in the history's length, except <see cref="StepRows"/> and
    /// <see cref="Ruler"/>, which are O(rows) and O(ticks on screen); labels are asked only for rows on screen.</para></summary>
    public sealed class TimelineViewModel : IDisposable
    {
        /// <summary>Most live jumps per second during a drag (Blender's THROTTLE): the handle follows the pointer on
        /// every move, the scene catches up at this rate, and the release always lands exactly.</summary>
        public const double LiveJumpsPerSecond = 60.0;

        private readonly ITimelineSource source;
        private readonly Func<double> clock;
        private readonly List<TimelineMessage> messages = new List<TimelineMessage>();
        private readonly List<StepRow> rows = new List<StepRow>();
        private readonly List<RulerTick> ticks = new List<RulerTick>();
        private readonly List<TimelineMenuItem> menu = new List<TimelineMenuItem>();
        private bool useGlobal;
        private string objectId;
        private string objectName;
        private bool recordingEnabled = true;
        private TimelineSnapshot snapshot;
        private bool showTrack;
        private bool disposed;

        private bool dragging;
        private int dragStart;          // the position the drag started from, for Escape
        private int dragPos;            // where the handle is during a drag
        private int lastJumped;         // the position of the last live jump of this drag
        private bool jumpedLive;
        private double lastJumpTime;
        private TimelineScope dragScope;

        public TimelineViewModel(ITimelineSource source, Func<double> clock = null)
        {
            this.source = source ?? throw new ArgumentNullException(nameof(source));
            this.clock = clock ?? DefaultClock;
            source.Changed += OnSourceChanged;
            Refresh();
        }

        public ITimelineSource Source => source;

        /// <summary>Raised after anything shown changed.</summary>
        public event Action Changed;

        /// <summary>Global history (every object) instead of the selected object's.</summary>
        public bool UseGlobal
        {
            get => useGlobal;
            set
            {
                if (useGlobal == value) return;
                CancelDrag();
                useGlobal = value;
                Refresh();
            }
        }

        /// <summary>Recording is switched on in the preferences (read through the settings API by the window).</summary>
        public bool RecordingEnabled
        {
            get => recordingEnabled;
            set
            {
                if (recordingEnabled == value) return;
                recordingEnabled = value;
                Refresh();
            }
        }

        /// <summary>The selected object, whose history the object view shows; a null id means nothing is selected.</summary>
        public void SelectObject(string id, string name)
        {
            id = string.IsNullOrEmpty(id) ? null : id;
            if (id == objectId && name == objectName) return;
            if (!useGlobal) CancelDrag();
            objectId = id;
            objectName = name;
            Refresh();
        }

        public bool HasScope => useGlobal || objectId != null;

        public TimelineScope Scope => useGlobal ? TimelineScope.Global : TimelineScope.Object(objectId, objectName);

        public TimelineSnapshot Snapshot => snapshot;

        /// <summary>The slider is shown: the source works, there is a history to show and it isn't empty.</summary>
        public bool ShowTrack => showTrack;

        public IReadOnlyList<TimelineMessage> Messages => messages;

        public bool Dragging => dragging;

        /// <summary>Where the handle is: the pointer's step during a drag, else the scene's.</summary>
        public int DisplayPosition => dragging ? dragPos : snapshot.Position;

        public int Length => snapshot.Length;

        /// <summary>The handle's place on the track, 0 to 1.</summary>
        public float Fraction => snapshot.Length > 0 ? (float)DisplayPosition / snapshot.Length : 0f;

        /// <summary>The handle's place on the track in percent, exact for whole percentages.</summary>
        public float Percent => snapshot.Length > 0 ? 100f * DisplayPosition / snapshot.Length : 0f;

        public string CounterText => showTrack ? TimelineTexts.Counter(DisplayPosition, snapshot.Length) : string.Empty;

        public string StepLine => showTrack ? TimelineTexts.StepLine(DisplayPosition, snapshot.Length, useGlobal) : string.Empty;

        public bool Interactive => showTrack && !snapshot.Locked;
        public bool CanStepBack => Interactive && DisplayPosition > 0;
        public bool CanStepForward => Interactive && DisplayPosition < snapshot.Length;

        // ---------------------------------------------------------------------------------------------
        // Track geometry (Blender's pos_from_x and x_from_pos)

        /// <summary>Track x (0 at its left end) to a history position: clamped to 0..length, rounded to the nearest step.</summary>
        public static int PosFromX(float x, float width, int length)
        {
            if (length <= 0 || !(width > 0)) return 0;
            double t = Math.Min(1.0, Math.Max(0.0, x / (double)width));
            return (int)Math.Floor(t * length + 0.5);
        }

        public static float XFromPos(int position, float width, int length)
        {
            if (length <= 0) return 0f;
            double t = Math.Min(1.0, Math.Max(0.0, position / (double)length));
            return (float)(width * t);
        }

        // ---------------------------------------------------------------------------------------------
        // Input

        public void PointerDown(float x, float width)
        {
            if (!Interactive || dragging) return;
            dragging = true;
            dragScope = Scope;
            dragStart = snapshot.Position;
            dragPos = PosFromX(x, width, snapshot.Length);
            lastJumped = dragStart;
            jumpedLive = false;
            if (dragPos != dragStart) JumpLive(dragPos);
            RaiseChanged();
        }

        public void PointerMove(float x, float width)
        {
            if (!dragging) return;
            int pos = PosFromX(x, width, snapshot.Length);
            if (pos == dragPos && pos == lastJumped) return;
            bool moved = pos != dragPos;
            dragPos = pos;
            if (pos != lastJumped && clock() - lastJumpTime >= 1.0 / LiveJumpsPerSecond - 1e-9) JumpLive(pos);
            if (moved) RaiseChanged();
        }

        /// <summary>Called on a timer during a drag: a pointer that stopped between throttled jumps still brings the
        /// scene to the handle.</summary>
        public void FlushDrag()
        {
            if (dragging && dragPos != lastJumped && clock() - lastJumpTime >= 1.0 / LiveJumpsPerSecond - 1e-9)
                JumpLive(dragPos);
        }

        public void PointerUp(float x, float width)
        {
            if (!dragging) return;
            int pos = PosFromX(x, width, snapshot.Length);
            dragging = false;
            source.Jump(dragScope, pos, true);
            Refresh();
        }

        /// <summary>Escape, a lost pointer or a change of view: the scene goes back to where the drag started.</summary>
        public void CancelDrag()
        {
            if (!dragging) return;
            dragging = false;
            if (jumpedLive) source.Jump(dragScope, dragStart, true);
            Refresh();
        }

        public void StepBack()
        {
            if (CanStepBack) Goto(snapshot.Position - 1);
        }

        public void StepForward()
        {
            if (CanStepForward) Goto(snapshot.Position + 1);
        }

        /// <summary>Jumps to a step (a step-list row, the step buttons).</summary>
        public void Goto(int position)
        {
            if (!Interactive || dragging) return;
            position = Math.Max(0, Math.Min(snapshot.Length, position));
            source.Jump(Scope, position, true);
            Refresh();
        }

        /// <summary>The step under the pointer.</summary>
        public int HoverStep(float x, float width) => PosFromX(x, width, snapshot.Length);

        /// <summary>The tooltip for the step under the pointer: "Step 3: Moved Cube", or "Start".</summary>
        public string HoverText(float x, float width)
        {
            if (!showTrack) return string.Empty;
            int step = HoverStep(x, width);
            if (step == 0) return TimelineTexts.StartRow;
            return "Step " + TimelineTexts.Number(step) + ": " + source.StepLabel(Scope, step);
        }

        // ---------------------------------------------------------------------------------------------
        // Labels

        /// <summary>The steps within <paramref name="around"/> of the handle, newest first (Blender's Steps panel).
        /// Step 0 is the start, before the first step. The list is reused: copy it to keep it.</summary>
        public IReadOnlyList<StepRow> StepRows(int around)
        {
            rows.Clear();
            if (!showTrack) return rows;
            int pos = DisplayPosition, scopeLen = snapshot.Length;
            var scope = Scope;
            int hi = Math.Min(scopeLen, pos + around), lo = Math.Max(0, pos - around);
            for (int step = hi; step >= lo; step--)
            {
                string label = step == 0 ? TimelineTexts.StartRow : source.StepLabel(scope, step);
                rows.Add(new StepRow(step, TimelineTexts.Number(step) + "  " + label, step == pos));
            }
            return rows;
        }

        /// <summary>Labelled marks on a track <paramref name="width"/> pixels wide, at round steps (1, 2 or 5 times a
        /// power of ten) at least <paramref name="minSpacing"/> pixels apart. The list is reused.</summary>
        public IReadOnlyList<RulerTick> Ruler(float width, float minSpacing = 64f)
        {
            ticks.Clear();
            int len = snapshot.Length;
            if (!showTrack || !(width > 0) || len <= 0) return ticks;
            int interval = RulerInterval(len, width, minSpacing);
            for (long step = 0; step <= len; step += interval)
                ticks.Add(new RulerTick((int)step, (float)step / len, TimelineTexts.Number((int)step)));
            return ticks;
        }

        /// <summary>The smallest round interval whose marks are at least minSpacing pixels apart.</summary>
        public static int RulerInterval(int length, float width, float minSpacing)
        {
            double perStep = width / (double)length;
            long scale = 1;
            while (true)
            {
                foreach (int m in new[] { 1, 2, 5 })
                {
                    long interval = m * scale;
                    if (interval * perStep >= minSpacing || interval >= length) return (int)Math.Min(interval, int.MaxValue);
                }
                scale *= 10;
            }
        }

        // ---------------------------------------------------------------------------------------------
        // The History Menu (#274)

        /// <summary>Asks (title, question) before a menu item deletes steps: a dialog in the window. Null asks nobody.</summary>
        public Func<string, string, bool> Confirm { get; set; }

        /// <summary>Blender's History Menu and Help, in order: the timeline window's menu and Tools > Hindsight. Deleting
        /// acts on the scene's history whichever view is shown; Help works at any time. The list is reused.</summary>
        public IReadOnlyList<TimelineMenuItem> MenuItems()
        {
            menu.Clear();
            TimelineSnapshot scene = source.State == TimelineSourceState.Ready ? source.Read(TimelineScope.Global) : default;
            bool canDelete = source.State == TimelineSourceState.Ready && !scene.Locked && !dragging;
            menu.Add(new TimelineMenuItem(TimelineMessageAction.UseGlobal, true, useGlobal));
            menu.Add(new TimelineMenuItem(TimelineMessageAction.GoToStep, Interactive && !dragging));
            menu.Add(new TimelineMenuItem(TimelineMessageAction.DeleteEarlierSteps, canDelete && scene.Position > 0));
            menu.Add(new TimelineMenuItem(TimelineMessageAction.ClearHistory, canDelete && scene.Length > 0));
            menu.Add(new TimelineMenuItem(recordingEnabled ? TimelineMessageAction.PauseRecording : TimelineMessageAction.TurnOnRecording, true));
            menu.Add(new TimelineMenuItem(TimelineMessageAction.RemoveData, true));
            menu.Add(new TimelineMenuItem(TimelineMessageAction.CopyDiagnostics, true));
            menu.Add(new TimelineMenuItem(TimelineMessageAction.RunSelfCheck, true));
            return menu;
        }

        /// <summary>Carries out the menu items the view model owns (Global history, Delete earlier steps and Clear
        /// history, asking first), when they can be used; false for the ones the window carries out.</summary>
        public bool Run(TimelineMessageAction action)
        {
            switch (action)
            {
                case TimelineMessageAction.UseGlobal:
                    UseGlobal = !useGlobal;
                    return true;
                case TimelineMessageAction.DeleteEarlierSteps:
                case TimelineMessageAction.ClearHistory:
                    TimelineMenuItem item = default;
                    foreach (TimelineMenuItem i in MenuItems()) if (i.Action == action) item = i;
                    if (!item.Enabled) return true;
                    bool delete = action == TimelineMessageAction.DeleteEarlierSteps;
                    string question = delete ? TimelineTexts.DeleteEarlierQuestion(source.Read(TimelineScope.Global).Position) : TimelineTexts.ClearQuestion;
                    if (Confirm != null && !Confirm(item.Text, question)) return true;
                    if (delete) source.DeleteEarlierSteps();
                    else source.ClearHistory();
                    Refresh();
                    return true;
                default:
                    return false;
            }
        }

        /// <summary>What "Copy diagnostics" puts on the clipboard: Help's (versions, settings, history, errors, the
        /// last self-check) and the timeline's state, with paths and the user's name removed.</summary>
        public string Diagnostics()
        {
            var sb = new StringBuilder();
            sb.AppendLine("Timeline:");
            sb.AppendLine("Source: " + source.GetType().FullName);
            sb.AppendLine("State: " + source.State);
            if (source.Problem != null) sb.AppendLine("Problem: " + source.Problem);
            sb.AppendLine("Recording: " + (recordingEnabled ? "on" : "off"));
            sb.AppendLine("View: " + (HasScope ? Scope.ToString() : "nothing selected"));
            sb.AppendLine("Position: " + snapshot.Position + " / " + snapshot.Length);
            if (snapshot.Locked) sb.AppendLine("Locked: " + snapshot.LockReason);
            foreach (var m in messages) sb.AppendLine("Message: " + m);
            return HindsightHelp.Diagnostics(sb.ToString());
        }

        // ---------------------------------------------------------------------------------------------
        // State

        /// <summary>Reads the source again and works out the messages (Blender's draw_main order).</summary>
        public void Refresh()
        {
            if (disposed) return;
            messages.Clear();
            snapshot = default;
            showTrack = false;
            // Read first: only a read shows a failure, or that the last one is over.
            TimelineSnapshot read = source.State == TimelineSourceState.EngineMissing ? default : source.Read(HasScope ? Scope : TimelineScope.Global);
            switch (source.State)
            {
                case TimelineSourceState.EngineMissing:
                    messages.Add(new TimelineMessage(TimelineMessageKind.Error, TimelineTexts.EngineMissing, source.Problem,
                        TimelineMessageAction.CopyDiagnostics));
                    RaiseChanged();
                    return;
                case TimelineSourceState.Failed:
                    messages.Add(new TimelineMessage(TimelineMessageKind.Error, TimelineTexts.Unavailable, source.Problem,
                        TimelineMessageAction.CopyDiagnostics));
                    RaiseChanged();
                    return;
            }
            if (!recordingEnabled)
                messages.Add(new TimelineMessage(TimelineMessageKind.Warning, TimelineTexts.RecordingOff, null,
                    TimelineMessageAction.TurnOnRecording));
            if (!HasScope)
            {
                messages.Add(new TimelineMessage(TimelineMessageKind.Info, TimelineTexts.SelectObject));
                RaiseChanged();
                return;
            }
            var scope = Scope;
            snapshot = read;
            if (snapshot.Length == 0)
            {
                if (recordingEnabled)
                    messages.Add(new TimelineMessage(TimelineMessageKind.Info,
                        useGlobal ? TimelineTexts.NoHistoryGlobal : TimelineTexts.NoHistoryObject));
                RaiseChanged();
                return;
            }
            showTrack = true;
            if (snapshot.Locked)
                messages.Add(new TimelineMessage(TimelineMessageKind.Info, TimelineTexts.Locked(snapshot.LockReason)));
            var missing = source.MissingItems(scope);
            if (missing != null && missing.Count > 0)
                messages.Add(new TimelineMessage(TimelineMessageKind.Warning, TimelineTexts.Missing(missing, useGlobal)));
            RaiseChanged();
        }

        public void Dispose()
        {
            if (disposed) return;
            disposed = true;
            source.Changed -= OnSourceChanged;
            Changed = null;
        }

        private void JumpLive(int pos)
        {
            lastJumped = pos;
            jumpedLive = true;
            lastJumpTime = clock();
            source.Jump(dragScope, pos, false);
        }

        private void OnSourceChanged()
        {
            if (!dragging)
            {
                Refresh();
                return;
            }
            // During a drag the source reports the live jumps back: only the length and lock can matter.
            var s = source.State == TimelineSourceState.Ready ? source.Read(dragScope) : default;
            if (source.State != TimelineSourceState.Ready || s.Locked || s.Length != snapshot.Length)
            {
                CancelDrag();
                Refresh();
                return;
            }
            snapshot = s;
        }

        private void RaiseChanged() => Changed?.Invoke();

        private static readonly Stopwatch Watch = Stopwatch.StartNew();
        private static double DefaultClock() => Watch.Elapsed.TotalSeconds;
    }
}
