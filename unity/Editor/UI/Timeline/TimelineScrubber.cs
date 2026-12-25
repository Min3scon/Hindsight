using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UIElements;

namespace Hindsight.Editor.Timeline
{
    /// <summary>The history slider in UI Toolkit: a track, the elapsed fill, a round handle and round-step labels
    /// above it. Click to jump, drag to scrub (the scene follows at up to 60 jumps a second and lands exactly on
    /// release), Escape during a drag goes back, hovering names the step under the pointer.
    /// <para>A redraw sets two percentages and, only when the width or length changes, the labels: it costs the
    /// same for 10 steps or 10 million, and the element count is fixed.</para></summary>
    public sealed class TimelineScrubber : VisualElement
    {
        public const int MaxRulerLabels = 24;
        public const float MinRulerSpacing = 64f;
        private const float TrackHeight = 6f;
        private const float HandleSize = 14f;
        private const float HitHeight = 24f;     // the grab area is taller than the track (Blender's HIT_PAD)
        private const float HitPad = HandleSize / 2 + 2;     // and wider: the knob stands half outside at either end (#651)

        private readonly TimelineViewModel vm;
        private readonly VisualElement hit;
        private readonly VisualElement ruler;
        private readonly Label hover;
        private readonly List<Label> rulerLabels = new List<Label>(MaxRulerLabels);
        private readonly IVisualElementScheduledItem flush;
        private float trackWidth;
        private float lastPercent = -1f;
        private (float width, int length, bool shown) rulerKey = (-1f, -1, false);
        private bool lastInteractive = true;

        public VisualElement Track { get; }
        public VisualElement Fill { get; }
        public VisualElement Handle { get; }
        public IReadOnlyList<Label> RulerLabels => rulerLabels;

        /// <summary>The track's width in pixels; set from layout, or by hand when there is no panel (tests).</summary>
        public float TrackWidth
        {
            get => trackWidth;
            set
            {
                if (Mathf.Approximately(trackWidth, value)) return;
                trackWidth = value;
                Refresh();
            }
        }

        public TimelineScrubber(TimelineViewModel viewModel, HindsightColours colours = null)
        {
            vm = viewModel;
            name = "hindsight-scrubber";
            focusable = true;
            style.flexShrink = 0;
            style.marginLeft = style.marginRight = HitPad;
            style.marginTop = 2;

            Color elapsed = colours != null ? colours.elapsed : new Color(1f, 0.53f, 0f, 1f);
            Color remaining = colours != null ? colours.remaining : new Color(0.36f, 0.30f, 0.28f, 1f);
            Color playhead = colours != null ? colours.playhead : new Color(1f, 0.85f, 0.65f, 1f);

            ruler = new VisualElement { name = "ruler", pickingMode = PickingMode.Ignore };
            ruler.style.height = 14;
            ruler.style.flexShrink = 0;
            Add(ruler);
            for (int i = 0; i < MaxRulerLabels; i++)
            {
                var l = new Label { pickingMode = PickingMode.Ignore };
                l.style.position = Position.Absolute;
                l.style.translate = new Translate(Length.Percent(-50), 0);
                l.style.fontSize = 9;
                l.style.paddingLeft = l.style.paddingRight = 0;
                l.style.marginLeft = l.style.marginRight = 0;
                l.style.unityTextAlign = TextAnchor.MiddleCenter;
                l.style.opacity = 0.7f;
                l.style.display = DisplayStyle.None;
                rulerLabels.Add(l);
                ruler.Add(l);
            }

            hit = new VisualElement { name = "hit", tooltip = TimelineTexts.TrackTooltip };
            hit.style.height = HitHeight;
            hit.style.marginLeft = hit.style.marginRight = -HitPad;
            hit.style.paddingLeft = hit.style.paddingRight = HitPad;
            hit.style.justifyContent = Justify.Center;
            hit.style.flexShrink = 0;
            Add(hit);

            Track = new VisualElement { name = "track", pickingMode = PickingMode.Ignore };
            Track.style.height = TrackHeight;
            Track.style.backgroundColor = remaining;
            SetRadius(Track, TrackHeight / 2);
            hit.Add(Track);

            Fill = new VisualElement { name = "fill", pickingMode = PickingMode.Ignore };
            Fill.style.position = Position.Absolute;
            Fill.style.left = 0;
            Fill.style.top = 0;
            Fill.style.bottom = 0;
            Fill.style.width = Length.Percent(0);
            Fill.style.backgroundColor = elapsed;
            SetRadius(Fill, TrackHeight / 2);
            Track.Add(Fill);

            Handle = new VisualElement { name = "handle", pickingMode = PickingMode.Ignore };
            Handle.style.position = Position.Absolute;
            Handle.style.width = Handle.style.height = HandleSize;
            Handle.style.top = (TrackHeight - HandleSize) / 2;
            Handle.style.left = Length.Percent(0);
            Handle.style.translate = new Translate(Length.Percent(-50), 0);
            Handle.style.backgroundColor = playhead;
            SetRadius(Handle, HandleSize / 2);
            Handle.style.borderTopWidth = Handle.style.borderBottomWidth = Handle.style.borderLeftWidth = Handle.style.borderRightWidth = 1;
            Handle.style.borderTopColor = Handle.style.borderBottomColor = Handle.style.borderLeftColor = Handle.style.borderRightColor = elapsed;
            Track.Add(Handle);

            hover = new Label { name = "hover", pickingMode = PickingMode.Ignore };
            hover.style.position = Position.Absolute;
            hover.style.top = -2;
            hover.style.fontSize = 10;
            hover.style.translate = new Translate(Length.Percent(-50), 0);
            hover.style.backgroundColor = new Color(0.1f, 0.1f, 0.1f, 0.9f);
            hover.style.color = Color.white;
            hover.style.paddingLeft = hover.style.paddingRight = 4;
            SetRadius(hover, 3);
            hover.style.display = DisplayStyle.None;
            Add(hover);

            Track.RegisterCallback<GeometryChangedEvent>(e => TrackWidth = e.newRect.width);
            hit.RegisterCallback<PointerDownEvent>(OnPointerDown);
            hit.RegisterCallback<PointerMoveEvent>(OnPointerMove);
            hit.RegisterCallback<PointerUpEvent>(OnPointerUp);
            hit.RegisterCallback<PointerCaptureOutEvent>(_ => vm.CancelDrag());
            hit.RegisterCallback<PointerLeaveEvent>(_ => HideHover());
            RegisterCallback<KeyDownEvent>(OnKeyDown);
            flush = schedule.Execute(() => vm.FlushDrag()).Every(16);
            flush.Pause();
        }

        /// <summary>Copies the view model's handle position (and, when the width or length changed, the labels).</summary>
        public void Refresh()
        {
            float pct = vm.Percent;
            if (pct != lastPercent)
            {
                lastPercent = pct;
                Fill.style.width = Length.Percent(pct);
                Handle.style.left = Length.Percent(pct);
            }
            bool interactive = vm.Interactive;
            if (interactive != lastInteractive)
            {
                lastInteractive = interactive;
                hit.SetEnabled(interactive);
            }
            var key = (trackWidth, vm.Length, vm.ShowTrack);
            if (key != rulerKey)
            {
                rulerKey = key;
                float spacing = Mathf.Max(MinRulerSpacing, trackWidth / (MaxRulerLabels - 1));
                var ticks = vm.Ruler(trackWidth, spacing);
                for (int i = 0; i < rulerLabels.Count; i++)
                {
                    var l = rulerLabels[i];
                    if (i < ticks.Count)
                    {
                        l.text = ticks[i].Text;
                        l.style.left = Length.Percent(ticks[i].Fraction * 100f);
                        l.style.display = DisplayStyle.Flex;
                    }
                    else l.style.display = DisplayStyle.None;
                }
            }
        }

        // Input, also called directly by tests (x is in track pixels, 0 at its left end).

        public void HandlePointerDown(float x)
        {
            HideHover();
            vm.PointerDown(x, trackWidth);
            if (vm.Dragging) flush.Resume();
        }

        public void HandlePointerMove(float x)
        {
            if (vm.Dragging) vm.PointerMove(x, trackWidth);
            else ShowHover(x);
        }

        public void HandlePointerUp(float x)
        {
            flush.Pause();
            vm.PointerUp(x, trackWidth);
        }

        private void OnPointerDown(PointerDownEvent e)
        {
            if (e.button != 0) return;
            hit.CapturePointer(e.pointerId);
            Focus();
            HandlePointerDown(e.localPosition.x - HitPad);
            e.StopPropagation();
        }

        private void OnPointerMove(PointerMoveEvent e) => HandlePointerMove(e.localPosition.x - HitPad);

        private void OnPointerUp(PointerUpEvent e)
        {
            if (!hit.HasPointerCapture(e.pointerId)) return;
            HandlePointerUp(e.localPosition.x - HitPad);
            hit.ReleasePointer(e.pointerId);
            e.StopPropagation();
        }

        private void OnKeyDown(KeyDownEvent e)
        {
            if (e.keyCode != KeyCode.Escape || !vm.Dragging) return;
            flush.Pause();
            vm.CancelDrag();
            if (hit.HasPointerCapture(PointerId.mousePointerId)) hit.ReleasePointer(PointerId.mousePointerId);
            e.StopPropagation();
        }

        private void ShowHover(float x)
        {
            if (!vm.Interactive || !(trackWidth > 0)) { HideHover(); return; }
            hover.text = vm.HoverText(x, trackWidth);
            hover.style.left = TimelineViewModel.XFromPos(vm.HoverStep(x, trackWidth), trackWidth, vm.Length);
            hover.style.display = DisplayStyle.Flex;
        }

        private void HideHover() => hover.style.display = DisplayStyle.None;

        private static void SetRadius(VisualElement e, float r)
        {
            e.style.borderTopLeftRadius = e.style.borderTopRightRadius = r;
            e.style.borderBottomLeftRadius = e.style.borderBottomRightRadius = r;
        }
    }
}
