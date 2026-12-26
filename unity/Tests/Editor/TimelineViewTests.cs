using System.Collections;
using System.Diagnostics;
using System.Linq;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using UnityEngine.TestTools;
using UnityEngine.UIElements;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>The UI Toolkit timeline bound to a view model, built without a window or a panel.</summary>
    public class TimelineViewTests
    {
        private double now;
        private StubTimelineSource source;
        private TimelineViewModel vm;
        private TimelineView view;

        [SetUp]
        public void SetUp()
        {
            now = 0;
            source = new StubTimelineSource();
            for (int i = 1; i <= 10; i++) source.AddStep("a", "Cube", "Moved Cube " + i);
            vm = new TimelineViewModel(source, () => now);
            vm.SelectObject("a", "Cube");
            view = new TimelineView(vm);
            view.Scrubber.TrackWidth = 500;
            view.Refresh();
        }

        [TearDown]
        public void TearDown()
        {
            view.Dispose();
            vm.Dispose();
        }

        [Test]
        public void Shows_TheCounterStepLineFillAndHandle()
        {
            Assert.AreEqual("10 / 10", view.Counter.text);
            Assert.AreEqual("Step 10 of 10, this object", view.StepLine.text);
            Assert.AreEqual(new Length(100, LengthUnit.Percent), view.Scrubber.Fill.style.width.value);
            Assert.AreEqual(new Length(100, LengthUnit.Percent), view.Scrubber.Handle.style.left.value);
            Assert.AreEqual(DisplayStyle.Flex, view.Scrubber.style.display.value);
            Assert.AreEqual(0, view.Messages.childCount);
        }

        [Test]
        public void Shows_StepLabelsOnTheRulerAndInTheStepList()
        {
            var ruler = view.Scrubber.RulerLabels.Where(l => l.style.display.value == DisplayStyle.Flex).Select(l => l.text);
            CollectionAssert.AreEqual(new[] { "0", "2", "4", "6", "8", "10" }, ruler);
            var rows = view.StepRows.Where(r => r.style.display.value == DisplayStyle.Flex).ToList();
            Assert.AreEqual("10  Moved Cube 10", rows[0].text);
            Assert.IsTrue(rows[0].ClassListContains(TimelineView.CurrentRowClass));
            Assert.IsFalse(rows[1].ClassListContains(TimelineView.CurrentRowClass));
        }

        [Test]
        public void PointerOnTheTrack_JumpsAndRedraws()
        {
            view.Scrubber.HandlePointerDown(150);
            Assert.AreEqual("3 / 10", view.Counter.text, "the handle follows the pointer at once");
            Assert.AreEqual(new Length(30, LengthUnit.Percent), view.Scrubber.Fill.style.width.value);
            view.Scrubber.HandlePointerUp(150);
            Assert.AreEqual((3, true), (source.Jumps.Last().position, source.Jumps.Last().final));
        }

        [UnityTest]
        public IEnumerator TheWholeKnobCanBeGrabbedAtBothEnds()   // #651: real mouse events, so what takes the mouse counts
        {
            var window = ScriptableObject.CreateInstance<EditorWindow>();
            try
            {
                window.ShowPopup();     // no tab, so the window's own coordinates
                window.position = new Rect(50, 50, 420, 300);
                window.rootVisualElement.Add(view);
                Rect track = default;
                for (int i = 0; i < 60 && !(track.width > 100); i++)
                {
                    yield return null;
                    track = view.Scrubber.Track.worldBound;
                }
                Assert.AreEqual(track.width, view.Scrubber.TrackWidth, 0.01f, "positions are counted on the track itself");
                void Send(EventType type, float x) =>
                    window.SendEvent(new Event { type = type, mousePosition = new Vector2(x, track.center.y), button = 0, clickCount = 1 });
                foreach (int step in new[] { 10, 0 })
                {
                    vm.Goto(step);
                    yield return null;
                    Rect knob = view.Scrubber.Handle.worldBound;
                    float edge = step == 0 ? knob.xMin + 0.5f : knob.xMax - 0.5f, turn = track.x + track.width / 4;   // from step 2 to 3
                    source.Jumps.Clear();
                    Send(EventType.MouseDown, edge);
                    Assert.IsTrue(vm.Dragging, "a press on the outermost pixel of the knob at step " + step + " starts a drag");
                    Send(EventType.MouseUp, edge);
                    Assert.IsTrue(source.Jumps.All(j => j.position == step) && vm.DisplayPosition == step, "a press without moving keeps step " + step);

                    Send(EventType.MouseDown, edge);
                    Send(EventType.MouseDrag, turn - 2);
                    Assert.AreEqual(2, vm.DisplayPosition, "the step under the pointer, as before");
                    Send(EventType.MouseDrag, turn + 2);
                    Assert.AreEqual(3, vm.DisplayPosition, "the step under the pointer, as before");
                    Send(EventType.MouseUp, turn - 2);
                    Assert.AreEqual((2, true), (source.Jumps.Last().position, source.Jumps.Last().final));
                    Send(EventType.MouseDown, turn + 2);
                    Assert.AreEqual(3, vm.DisplayPosition, "a press on the track, as before");
                    Send(EventType.MouseUp, turn + 2);
                }
            }
            finally
            {
                view.RemoveFromHierarchy();
                window.Close();
            }
        }

        [UnityTest]
        public IEnumerator EveryPixelOfTheTrackIsTheStepDrawnThere()   // #651: pressed, moved to and released
        {
            var window = ScriptableObject.CreateInstance<EditorWindow>();
            try
            {
                window.ShowPopup();
                window.rootVisualElement.Add(view);
                foreach (float width in new[] { 240f, 420f, 900f })
                {
                    window.position = new Rect(20, 50, width, 300);
                    for (int i = 0; i < 300 && Mathf.Abs(view.worldBound.width - width) > 1; i++) yield return null;
                    yield return null;
                    Rect track = view.Scrubber.Track.worldBound, ruler = view.Q("ruler").worldBound;
                    Assert.AreEqual(width, view.worldBound.width, 1f, "the window has its size");
                    Assert.AreEqual(ruler.x, track.x, 0.01f, "step 0 is drawn under its label");
                    Assert.AreEqual(ruler.xMax, track.xMax, 0.01f, "the last step is drawn under its label");
                    void Send(EventType type, float x, string what)
                    {
                        window.SendEvent(new Event { type = type, mousePosition = new Vector2(x, track.center.y), button = 0, clickCount = 1 });
                        float knob = track.x + track.width * view.Scrubber.Handle.style.left.value.value / 100;
                        Assert.AreEqual(Mathf.Clamp(x, track.x, track.xMax), knob, track.width / 20 + 0.01f, what + " at " + x + ", window " + width);
                    }
                    for (float x = track.x - 8.5f; x < track.xMax + 9; x++)
                    {
                        Send(EventType.MouseDown, x, "pressed");
                        Assert.IsTrue(vm.Dragging, "pressed at " + x + ", window " + width);
                        Send(EventType.MouseDrag, track.x + track.xMax - x, "moved");
                        Send(EventType.MouseUp, x, "released");
                        source.Jumps.Clear();
                    }
                }
            }
            finally
            {
                view.RemoveFromHierarchy();
                window.Close();
            }
        }

        [Test]
        public void StepRowClick_JumpsThere()
        {
            var row = view.StepRows.First(r => r.text.StartsWith("7  "));
            view.ClickRow(row);
            Assert.AreEqual((7, true), (source.Jumps.Last().position, source.Jumps.Last().final));
            Assert.AreEqual("7 / 10", view.Counter.text);
        }

        [Test]
        public void GoToStep_ShowsANumberFieldThatJumpsOnEnterAndClosesOnEscape()
        {
            // #274: Blender's Go to Step.
            Assert.AreEqual(DisplayStyle.None, view.GoToRow.style.display.value);
            view.ShowGoTo();
            Assert.AreEqual(DisplayStyle.Flex, view.GoToRow.style.display.value);
            Assert.AreEqual(10, view.GoTo.value, "it starts at the step shown");
            view.GoTo.value = 4;
            view.SubmitGoTo();
            Assert.AreEqual((4, true), (source.Jumps.Last().position, source.Jumps.Last().final));
            Assert.AreEqual("4 / 10", view.Counter.text);
            Assert.AreEqual(DisplayStyle.None, view.GoToRow.style.display.value, "Enter closes it");

            view.ShowGoTo();
            view.GoTo.value = 99;
            view.SubmitGoTo();
            Assert.AreEqual(10, source.Jumps.Last().position, "past the end is the newest step");
            view.ShowGoTo();
            view.GoTo.value = 2;
            view.HideGoTo();
            Assert.AreEqual(10, source.Jumps.Last().position, "Escape: no jump");
            Assert.AreEqual(DisplayStyle.None, view.GoToRow.style.display.value);
        }

        [Test]
        public void GlobalToggle_SwitchesTheView()
        {
            source.AddStep("b", "Lamp", "Rotated Lamp");
            source.RaiseChanged();
            Assert.AreEqual(TimelineTexts.GlobalToggle, view.GlobalToggle.label);
            view.GlobalToggle.value = true;
            Assert.IsTrue(vm.UseGlobal);
            Assert.AreEqual("11 / 11", view.Counter.text);
        }

        [Test]
        public void Messages_ReplaceTheTrackWhenTheEngineIsMissing()
        {
            source.SetState(TimelineSourceState.EngineMissing, "DllNotFoundException");
            Assert.AreEqual(DisplayStyle.None, view.Scrubber.style.display.value);
            Assert.AreEqual(1, view.Messages.childCount);
            var box = view.Messages[0];
            var texts = box.Query<Label>().ToList().Select(l => l.text).ToList();
            Assert.Contains(TimelineTexts.EngineMissing, texts);
            Assert.Contains("DllNotFoundException", texts);
            Assert.AreEqual(TimelineTexts.CopyDiagnostics, box.Q<Button>().text);
            TimelineMessageAction asked = TimelineMessageAction.None;
            view.ActionRequested += a => asked = a;
            view.RunAction(box.Q<Button>());
            Assert.AreEqual(TimelineMessageAction.CopyDiagnostics, asked);
        }

        [Test]
        public void Notice_AndReportABug_AreShown()
        {
            var texts = view.Query<Label>().ToList().Select(l => l.text).ToList();
            Assert.Contains(HindsightNotice.Note, texts);
            Assert.IsTrue(view.Query<Button>().ToList().Any(b => b.text == HindsightNotice.ReportButton));
        }

        [Test]
        public void ElementCount_DoesNotGrowWithTheHistory()
        {
            int small = CountElements(view);
            var big = StubTimelineSource.Demo(10_000);
            using (var bigVm = new TimelineViewModel(big, () => now) { UseGlobal = true })
            using (var bigView = new TimelineView(bigVm))
            {
                bigView.Scrubber.TrackWidth = 500;
                bigView.Refresh();
                Assert.AreEqual(small, CountElements(bigView));
            }
        }

        /// <summary>The redraw cost the timeline owns (view model and element updates) while dragging across a
        /// 10,000-step history: it must leave almost all of a 60 fps frame (16.7 ms) to Unity.</summary>
        [Test]
        public void Drag_Across10000Steps_StaysSmooth()
        {
            var big = StubTimelineSource.Demo(10_000);
            using (var bigVm = new TimelineViewModel(big, () => now) { UseGlobal = true })
            using (var bigView = new TimelineView(bigVm))
            {
                const float width = 1000;
                bigView.Scrubber.TrackWidth = width;
                bigView.Refresh();
                for (int i = 0; i < 200; i++) bigView.Scrubber.HandlePointerMove(i);   // warm up the JIT
                const int moves = 2000;
                var times = new double[moves];
                var sw = new Stopwatch();
                bigView.Scrubber.HandlePointerDown(0);
                for (int i = 0; i < moves; i++)
                {
                    now += 1.0 / 120.0;     // pointer events at 120 Hz
                    float x = width * (i + 1) / moves;
                    sw.Restart();
                    bigView.Scrubber.HandlePointerMove(x);
                    times[i] = sw.Elapsed.TotalMilliseconds;
                }
                bigView.Scrubber.HandlePointerUp(width);
                Assert.AreEqual("10,000 / 10,000", bigView.Counter.text);
                var sorted = times.OrderBy(t => t).ToArray();
                double median = sorted[moves / 2], p95 = sorted[moves * 95 / 100], max = sorted[moves - 1];
                Debug.Log($"[Hindsight perf] drag over 10,000 steps, {moves} moves: median {median:F3} ms, " +
                          $"p95 {p95:F3} ms, max {max:F3} ms, mean {times.Average():F3} ms, " +
                          $"source reads {big.ReadCount}, labels {big.LabelCount}");
                Assert.Less(median, 0.5, "median per move");
                Assert.Less(p95, 2.0, "95th percentile per move");
            }
        }

        private static int CountElements(VisualElement e)
        {
            int n = 1;
            foreach (var c in e.Children()) n += CountElements(c);
            return n;
        }
    }
}
