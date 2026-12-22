using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UIElements;

namespace Hindsight.Editor.Timeline
{
    /// <summary>The timeline window's content, bound to a <see cref="TimelineViewModel"/>: the Global history toggle,
    /// step buttons and counter, the messages, the slider, the step line and the step list (Blender's sidebar panel
    /// and on-screen slider in one). It holds no logic of its own; it copies the view model onto a fixed set of
    /// elements whenever the view model changes.</summary>
    public sealed class TimelineView : VisualElement, IDisposable
    {
        public const string CurrentRowClass = "hindsight-current-step";
        public const int RowsAround = 12;

        private readonly TimelineViewModel vm;
        private readonly Button back;
        private readonly Button forward;
        private readonly VisualElement stepsSection;
        private readonly List<Button> rows = new List<Button>(2 * RowsAround + 1);
        private readonly List<TimelineMessage> shownMessages = new List<TimelineMessage>();
        private (int pos, int len, TimelineScope scope, bool shown, string history) rowsKey;
        private bool rowsKeySet;

        public Toggle GlobalToggle { get; }
        public Label Counter { get; }
        public VisualElement Messages { get; }
        public TimelineScrubber Scrubber { get; }
        public Label StepLine { get; }
        public IReadOnlyList<Button> StepRows => rows;
        public VisualElement GoToRow { get; }
        public IntegerField GoTo { get; }

        /// <summary>A message's button was pressed; the window carries it out.</summary>
        public event Action<TimelineMessageAction> ActionRequested;

        public TimelineView(TimelineViewModel viewModel, HindsightColours colours = null)
        {
            vm = viewModel ?? throw new ArgumentNullException(nameof(viewModel));
            name = "hindsight-timeline";
            style.flexGrow = 1;
            style.flexShrink = 0;
            style.paddingLeft = style.paddingRight = 6;
            style.paddingTop = style.paddingBottom = 4;

            var bar = new VisualElement { name = "bar" };
            bar.style.flexDirection = FlexDirection.Row;
            bar.style.alignItems = Align.Center;
            bar.style.flexShrink = 0;
            bar.style.flexWrap = Wrap.Wrap;     // narrow: the step buttons go under the tick box (#434)
            GlobalToggle = new NotifyingToggle(TimelineTexts.GlobalToggle, v => vm.UseGlobal = v) { tooltip = TimelineTexts.GlobalTooltip };
            GlobalToggle.style.flexGrow = 1;
            GlobalToggle.style.flexShrink = 0;
            GlobalToggle.labelElement.style.minWidth = 0;
            bar.Add(GlobalToggle);
            back = new Button(vm.StepBack) { text = "◀", tooltip = TimelineTexts.StepBack };
            forward = new Button(vm.StepForward) { text = "▶", tooltip = TimelineTexts.StepForward };
            Counter = new Label { name = "counter" };
            Counter.style.minWidth = 72;
            Counter.style.unityTextAlign = TextAnchor.MiddleCenter;
            var buttons = new VisualElement { name = "step-buttons" };
            buttons.style.flexDirection = FlexDirection.Row;
            buttons.style.alignItems = Align.Center;
            buttons.style.flexShrink = 0;
            buttons.Add(back);
            buttons.Add(Counter);
            buttons.Add(forward);
            bar.Add(buttons);
            Add(bar);

            // Go to step (#274): shown by the History Menu, Enter jumps, Escape closes.
            GoTo = new IntegerField(TimelineTexts.GoToStep.TrimEnd('.')) { name = "go-to-step", tooltip = TimelineTexts.GoToStepTooltip };
            GoTo.RegisterCallback<KeyDownEvent>(e =>
            {
                if (e.keyCode == KeyCode.Return || e.keyCode == KeyCode.KeypadEnter) SubmitGoTo();
                else if (e.keyCode == KeyCode.Escape) HideGoTo();
                else return;
                e.StopPropagation();
            }, TrickleDown.TrickleDown);
            GoToRow = new VisualElement { name = "go-to-step-row" };
            GoToRow.style.flexShrink = 0;
            GoToRow.style.display = DisplayStyle.None;
            GoToRow.Add(GoTo);
            Add(GoToRow);

            Messages = new VisualElement { name = "messages" };
            Messages.style.flexShrink = 0;
            Add(Messages);

            Scrubber = new TimelineScrubber(vm, colours);
            Add(Scrubber);

            StepLine = new Label { name = "step-line" };
            StepLine.style.flexShrink = 0;
            StepLine.style.opacity = 0.8f;
            Add(StepLine);

            stepsSection = new ScrollView(ScrollViewMode.Vertical) { name = "steps" };
            stepsSection.style.flexGrow = 1;
            stepsSection.style.flexBasis = 0;
            stepsSection.style.minHeight = 40;  // two rows; a lower window scrolls
            stepsSection.style.marginTop = 4;
            for (int i = 0; i < 2 * RowsAround + 1; i++)
            {
                var row = new Button { focusable = false };
                row.clicked += () => ClickRow(row);
                row.style.unityTextAlign = TextAnchor.MiddleLeft;
                row.style.marginTop = row.style.marginBottom = 0;
                row.style.borderTopWidth = row.style.borderBottomWidth = row.style.borderLeftWidth = row.style.borderRightWidth = 0;
                row.style.backgroundColor = Color.clear;
                row.style.display = DisplayStyle.None;
                rows.Add(row);
                stepsSection.Add(row);
            }
            Add(stepsSection);

            var notice = HindsightNotice.Create();
            notice.style.marginTop = 4;
            Add(notice);

            vm.Changed += Refresh;
            Refresh();
        }

        /// <summary>Copies the view model onto the elements, touching only what changed.</summary>
        public void Refresh()
        {
            GlobalToggle.SetValueWithoutNotify(vm.UseGlobal);
            SetText(Counter, vm.CounterText);
            SetEnabled(back, vm.CanStepBack);
            SetEnabled(forward, vm.CanStepForward);
            RefreshMessages();
            SetDisplay(Scrubber, vm.ShowTrack);
            SetDisplay(StepLine, vm.ShowTrack);
            SetDisplay(stepsSection, vm.ShowTrack);
            if (vm.ShowTrack)
            {
                Scrubber.Refresh();
                SetText(StepLine, vm.StepLine);
                RefreshRows();
            }
        }

        public void ClickRow(Button row)
        {
            if (row.userData is int step) vm.Goto(step);
        }

        /// <summary>Shows the Go to step field at the step shown, with the keyboard on it.</summary>
        public void ShowGoTo()
        {
            GoTo.SetValueWithoutNotify(vm.DisplayPosition);
            GoToRow.style.display = DisplayStyle.Flex;
            GoTo.Focus();
        }

        /// <summary>Enter: jumps to the typed step of the view shown (clamped to the history), then closes.</summary>
        public void SubmitGoTo()
        {
            HideGoTo();
            vm.Goto(GoTo.value);
        }

        public void HideGoTo() => GoToRow.style.display = DisplayStyle.None;

        public void RunAction(Button button)
        {
            if (button.userData is TimelineMessageAction action) ActionRequested?.Invoke(action);
        }

        public void Dispose()
        {
            vm.Changed -= Refresh;
            ActionRequested = null;
        }

        private void RefreshRows()
        {
            var key = (vm.DisplayPosition, vm.Length, vm.Scope, vm.ShowTrack, vm.Snapshot.HistoryId);
            if (rowsKeySet && key.Equals(rowsKey)) return;
            rowsKey = key;
            rowsKeySet = true;
            var list = vm.StepRows(RowsAround);
            for (int i = 0; i < rows.Count; i++)
            {
                var row = rows[i];
                if (i >= list.Count)
                {
                    SetDisplay(row, false);
                    continue;
                }
                var r = list[i];
                SetText(row, r.Text);
                row.userData = r.Step;
                row.EnableInClassList(CurrentRowClass, r.Current);
                row.style.unityFontStyleAndWeight = r.Current ? FontStyle.Bold : FontStyle.Normal;
                SetDisplay(row, true);
            }
        }

        private void RefreshMessages()
        {
            var msgs = vm.Messages;
            if (SameMessages(msgs)) return;
            shownMessages.Clear();
            shownMessages.AddRange(msgs);
            Messages.Clear();
            foreach (var m in msgs) Messages.Add(MessageBox(m));
        }

        private bool SameMessages(IReadOnlyList<TimelineMessage> msgs)
        {
            if (msgs.Count != shownMessages.Count) return false;
            for (int i = 0; i < msgs.Count; i++)
            {
                TimelineMessage a = msgs[i], b = shownMessages[i];
                if (a.Kind != b.Kind || a.Action != b.Action || a.Text != b.Text || a.Detail != b.Detail) return false;
            }
            return true;
        }

        /// <summary>A Toggle that reports user changes even outside a panel, where UI Toolkit sends no ChangeEvent;
        /// SetValueWithoutNotify stays silent.</summary>
        private sealed class NotifyingToggle : Toggle
        {
            private readonly Action<bool> onSet;

            public NotifyingToggle(string label, Action<bool> onSet) : base(label) => this.onSet = onSet;

            public override bool value
            {
                get => base.value;
                set
                {
                    bool old = base.value;
                    base.value = value;
                    if (old != value) onSet(value);
                }
            }
        }

        private VisualElement MessageBox(TimelineMessage m)
        {
            var box = new VisualElement();
            box.style.marginTop = box.style.marginBottom = 2;
            var type = m.Kind == TimelineMessageKind.Error ? HelpBoxMessageType.Error
                : m.Kind == TimelineMessageKind.Warning ? HelpBoxMessageType.Warning : HelpBoxMessageType.Info;
            box.Add(new HelpBox(m.Text, type));
            if (m.Detail != null)
            {
                var detail = new Label(m.Detail);
                detail.style.whiteSpace = WhiteSpace.Normal;
                detail.style.opacity = 0.8f;
                detail.style.marginLeft = 24;
                box.Add(detail);
            }
            string action = TimelineTexts.ActionText(m.Action);
            if (action != null)
            {
                var button = new Button { text = action, userData = m.Action };
                button.clicked += () => RunAction(button);
                button.style.alignSelf = Align.FlexStart;
                button.style.marginLeft = 24;
                box.Add(button);
            }
            return box;
        }

        private static void SetText(TextElement e, string text)
        {
            if (e.text != text) e.text = text;
        }

        private static void SetEnabled(VisualElement e, bool enabled)
        {
            if (e.enabledSelf != enabled) e.SetEnabled(enabled);
        }

        private static void SetDisplay(VisualElement e, bool shown)
        {
            var d = shown ? DisplayStyle.Flex : DisplayStyle.None;
            if (e.style.display.value != d || e.style.display.keyword != StyleKeyword.Undefined) e.style.display = d;
        }
    }
}
