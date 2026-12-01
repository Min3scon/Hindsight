using System;
using System.Collections;
using System.Diagnostics;
using System.Linq;
using System.Text;
using Hindsight.Data;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>The timeline over the real history: steps written by the recorder's step writer (#177, #189) and
    /// read back through the replay's journal, moved with the Scene View preview.</summary>
    public class SceneHistorySourceTests
    {
        private const double TimeoutSeconds = 300;
        private Scene scene;
        private string sceneId;
        private SceneHistorySource source;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            source = new SceneHistorySource(() => scene);
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            source.Dispose();
            if (HindsightTimelineReplay.IsPreviewing)
            {
                HindsightTimelineReplay.EndPreview();
                yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            }
            HindsightSceneCapture.ClearSceneHistory(sceneId);
        }

        [Test]
        public void Label_NamesTheVerbAndTheObject()
        {
            Assert.AreEqual("Moved HS_A", SceneHistorySource.Label(Record(Step(("a", "HS_A", ObjectChangeType.Changed)))));
            Assert.AreEqual("Added HS_A", SceneHistorySource.Label(Record(Step(("a", "HS_A", ObjectChangeType.Created)))));
            Assert.AreEqual("Deleted HS_A", SceneHistorySource.Label(Record(Step(("a", "HS_A", ObjectChangeType.Deleted)))));
            Assert.AreEqual("Moved HS_A and 2 more", SceneHistorySource.Label(Record(Step(
                ("a", "HS_A", ObjectChangeType.Changed), ("b", "HS_B", ObjectChangeType.Changed), ("c", "HS_C", ObjectChangeType.Changed)))));
            var renamed = Step(("a", "HS_A", ObjectChangeType.Changed));
            renamed.Objects[0].After.name = "HS_Renamed";
            Assert.AreEqual("Changed HS_Renamed", SceneHistorySource.Label(Record(renamed)), "a rename is not a move");
            var other = new HistoryRecord(Guid.NewGuid(), 1, "s", "main", "scene-saved", 1, Encoding.UTF8.GetBytes("{}"), null);
            Assert.AreEqual("scene-saved", SceneHistorySource.Label(other), "kinds it has no verb for show as they are");
        }

        [UnityTest]
        public IEnumerator Global_ReadsTheScenesStepsAndJumpsMoveThePreview()
        {
            int start = source.Read(TimelineScope.Global).Length;
            for (int i = 0; i < 3; i++) Write(Step(("hs-tl-a", "HS_A", ObjectChangeType.Changed)), i);
            yield return WaitUntil(() => source.Read(TimelineScope.Global).Length >= start + 3, "three steps in the history");

            TimelineSnapshot live = source.Read(TimelineScope.Global);
            Assert.AreEqual(TimelineSourceState.Ready, source.State, source.Problem);
            Assert.AreEqual(start + 3, live.Length);
            Assert.AreEqual(live.Length, live.Position, "without a preview the scene shows the newest step");
            Assert.IsFalse(live.Locked);
            Assert.AreEqual("Moved HS_A", source.StepLabel(TimelineScope.Global, start + 1));
            Assert.AreEqual(string.Empty, source.StepLabel(TimelineScope.Global, start + 4), "past the end");

            int changed = 0;
            source.Changed += () => changed++;
            source.Jump(TimelineScope.Global, start + 1, true);
            Assert.IsTrue(HindsightTimelineReplay.IsPreviewing, "a jump back opens the preview");
            Assert.Greater(changed, 0);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle");
            Assert.AreEqual(start + 1, source.Read(TimelineScope.Global).Position);

            source.Jump(TimelineScope.Global, start + 3, true);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle at the newest step");
            Assert.AreEqual(start + 3, source.Read(TimelineScope.Global).Position);
        }

        [UnityTest]
        public IEnumerator ObjectScope_ListsTheStepsThatNameTheObject()
        {
            int start = source.Read(TimelineScope.Global).Length;
            string[] order = { "a", "b", "a", "a", "b" };
            for (int i = 0; i < order.Length; i++)
                Write(Step(("hs-tl-" + order[i], "HS_" + order[i].ToUpperInvariant(), ObjectChangeType.Changed)), i);
            yield return WaitUntil(() => source.Read(TimelineScope.Global).Length >= start + 5, "five steps in the history");

            var a = TimelineScope.Object("hs-tl-a", "HS_A");
            Assert.AreEqual(3, source.Read(a).Length);
            Assert.AreEqual(3, source.Read(a).Position, "live: the object's newest step");
            Assert.AreEqual(2, source.Read(TimelineScope.Object("hs-tl-b", "HS_B")).Length);
            Assert.AreEqual(0, source.Read(TimelineScope.Object("hs-tl-none", "None")).Length);
            Assert.AreEqual("Moved HS_A", source.StepLabel(a, 2));

            source.Jump(a, 2, true);     // a's second step is global step start + 3
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle");
            Assert.AreEqual(start + 3, source.Read(TimelineScope.Global).Position);
            Assert.AreEqual(2, source.Read(a).Position);

            source.Jump(a, 0, true);     // before a's first step
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle before a");
            Assert.AreEqual(start, source.Read(TimelineScope.Global).Position);
            Assert.AreEqual(0, source.Read(a).Position);

            // A step written later is indexed too.
            Write(Step(("hs-tl-a", "HS_A", ObjectChangeType.Changed)), 9);
            yield return WaitUntil(() => source.Read(a).Length == 4, "a's fourth step");
        }

        /// <summary>The 10,000-step drag over the real history: the per-move cost the timeline adds (view model,
        /// elements, journal reads, preview jumps), the cold per-object index, and the replay's catch-up.</summary>
        [UnityTest, Timeout(1_200_000)]
        public IEnumerator Drag_Across10000RealSteps_RecordsTheCost()
        {
            const int steps = 10_000;
            int start = source.Read(TimelineScope.Global).Length;
            var write = Stopwatch.StartNew();
            for (int i = 0; i < steps; i++) Write(Step(("hs-tl-drag", "HS_Drag", ObjectChangeType.Changed)), i);
            double writeMs = write.Elapsed.TotalMilliseconds;
            Debug.Log($"[Hindsight perf] wrote {steps:N0} steps through the step writer in {writeMs:F0} ms");
            yield return WaitUntil(() => source.Read(TimelineScope.Global).Length >= start + steps, "10,000 steps in the journal");
            double journalMs = write.Elapsed.TotalMilliseconds;
            Debug.Log($"[Hindsight perf] {steps:N0} steps in the journal after {journalMs:F0} ms");

            var index = Stopwatch.StartNew();
            Assert.AreEqual(steps, source.Read(TimelineScope.Object("hs-tl-drag", "HS_Drag")).Length);
            double indexMs = index.Elapsed.TotalMilliseconds;

            double now = 0;
            using (var vm = new TimelineViewModel(source, () => now) { UseGlobal = true })
            using (var view = new TimelineView(vm))
            {
                const float width = 1000;
                const int moves = 2000;
                view.Scrubber.TrackWidth = width;
                view.Refresh();
                var times = new double[moves];
                var sw = new Stopwatch();
                var drag = Stopwatch.StartNew();
                view.Scrubber.HandlePointerDown(0);
                for (int i = 0; i < moves; i++)
                {
                    now += 1.0 / 120.0;     // pointer events at 120 Hz; the view model jumps at most 60 times a second
                    sw.Restart();
                    view.Scrubber.HandlePointerMove(width * (i + 1) / moves);
                    times[i] = sw.Elapsed.TotalMilliseconds;
                    yield return null;      // an editor frame: the preview replays its batch, as during a real drag
                }
                double dragMs = drag.Elapsed.TotalMilliseconds;
                view.Scrubber.HandlePointerUp(width);
                Assert.IsTrue(HindsightTimelineReplay.IsPreviewing);
                var settle = Stopwatch.StartNew();
                yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to catch up");
                double settleMs = settle.Elapsed.TotalMilliseconds;
                Assert.AreEqual(source.Read(TimelineScope.Global).Length, source.Read(TimelineScope.Global).Position);

                var sorted = times.OrderBy(t => t).ToArray();
                double median = sorted[moves / 2], p95 = sorted[moves * 95 / 100], max = sorted[moves - 1];
                Debug.Log($"[Hindsight perf] real history drag over {steps:N0} steps, {moves} moves at 120 Hz: per move median {median:F3} ms, " +
                          $"p95 {p95:F3} ms, max {max:F3} ms (the first jump opens the preview), mean {times.Average():F3} ms; " +
                          $"the whole drag {dragMs:F0} ms over {moves} editor frames; " +
                          $"writing {steps:N0} steps {writeMs:F0} ms, in the journal after {journalMs:F0} ms; cold object index {indexMs:F0} ms; " +
                          $"preview catch-up after release {settleMs:F0} ms");
                Assert.Less(median, 2.0, "median per move");
                Assert.Less(p95, 16.7, "95th percentile per move: inside one 60 fps frame");
            }
        }

        private static SceneStep Step(params (string id, string name, ObjectChangeType type)[] objects)
        {
            var step = new SceneStep { SceneId = "s" };
            foreach (var (id, name, type) in objects)
            {
                var change = new ObjectChange { ObjectId = id, Type = type, AssetGuids = new string[0] };
                if (type != ObjectChangeType.Created) change.Before = State(name, 0);
                if (type != ObjectChangeType.Deleted) change.After = State(name, 1);
                step.Objects.Add(change);
            }
            return step;
        }

        private static SceneObjectState State(string name, float x) => new SceneObjectState
        {
            name = name, parentId = string.Empty, active = true, localPosition = new Vector3(x, 0, 0),
            localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform" }
        };

        private static HistoryRecord Record(SceneStep step) => JournalStepWriter.ToRecord(step);

        private void Write(SceneStep step, int i)
        {
            step.SceneId = sceneId;
            foreach (ObjectChange change in step.Objects)
                if (change.After != null) change.After.localPosition = new Vector3(i + 1, 0, 0);
            HindsightSceneCapture.DefaultWriter.Write(step);
        }

        private static IEnumerator WaitUntil(Func<bool> condition, string what)
        {
            double end = EditorApplication.timeSinceStartup + TimeoutSeconds;
            while (!condition())
            {
                if (EditorApplication.timeSinceStartup > end) Assert.Fail("Timed out waiting for " + what);
                yield return null;
            }
        }
    }
}
