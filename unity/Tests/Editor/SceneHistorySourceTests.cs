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
using UnityEngine.UIElements;
using Debug = UnityEngine.Debug;
using Object = UnityEngine.Object;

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
        private static IHistoryJumps Jumps => HindsightRestore.Instance;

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
        }

        [Test]
        [TestCase("scene-created", "Created the scene")]
        [TestCase("scene-opened", "Opened the scene")]
        [TestCase("scene-closed", "Closed the scene")]
        [TestCase("scene-saved", "Saved the scene")]
        [TestCase("scene-renamed", "Renamed the scene")]
        [TestCase("asset-changed", "Changed assets")]
        [TestCase("asset-deleted", "Removed with its asset")]
        [TestCase("kind-of-a-newer-version", "Changed the scene")]
        public void Label_NeverShowsAnInternalName(string kind, string label)   // #433
            => Assert.AreEqual(label, SceneHistorySource.Label(new HistoryRecord(Guid.NewGuid(), 1, "s", "main", kind, 1, Encoding.UTF8.GetBytes("{}"), null)));

        [UnityTest]
        public IEnumerator TheOtherOpenSceneAndBack_ShowsAndMovesThisScene([Values(false, true)] bool click)   // #432
        {
            const string a = "Assets/HS_BackA.unity", b = "Assets/HS_BackB.unity";
            var active = new SceneHistorySource();
            var vm = new TimelineViewModel(active) { UseGlobal = true };
            try
            {
                using (var view = new TimelineView(vm))
                {
                    Assert.IsTrue(EditorSceneManager.SaveScene(scene, a));
                    sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
                    yield return Frames();
                    int start = Jumps.Length(sceneId);
                    yield return MadeAndMoved(_ => { }, start);
                    Assert.IsTrue(EditorSceneManager.SaveScene(scene));
                    yield return Frames();
                    Scene other = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
                    Assert.IsTrue(EditorSceneManager.SaveScene(other, b));
                    SceneManager.SetActiveScene(other);
                    string otherId = HindsightSceneCapture.GetSceneIdForHistory(other);
                    yield return Frames();
                    Assert.AreEqual(Jumps.Length(otherId), vm.Length, "the counter is the active scene's");
                    SceneManager.SetActiveScene(scene);     // records nothing, so only the scene itself tells
                    yield return Frames();
                    int length = Jumps.Length(sceneId), otherLength = Jumps.Length(otherId), shown = vm.Length;
                    Debug.Log("HS432 A has " + length + " steps, B " + otherLength + ", the view shows " + vm.CounterText);
                    if (!click)
                    {
                        Assert.AreEqual(length, shown, "the counter is this scene's");
                        foreach (Button row in view.StepRows)
                            if (row.userData is int step && step > 0 && row.style.display.value == DisplayStyle.Flex)
                                StringAssert.EndsWith("  " + active.StepLabel(TimelineScope.Global, step), row.text);
                        yield break;
                    }
                    vm.Goto(start + 1);     // the object is made, not yet moved
                    yield return Frames();
                    Debug.Log("HS432 after the click A is at " + Jumps.Position(sceneId) + " of " + Jumps.Length(sceneId) + ", B has " + Jumps.Length(otherId));
                    Assert.AreEqual(otherLength, Jumps.Length(otherId), "the other scene's history is left alone");
                    Assert.AreEqual(length, Jumps.Length(sceneId), "no step is lost");
                    Assert.AreEqual(start + 1, Jumps.Position(sceneId), "the click goes to the step it names");
                    Assert.AreEqual(Vector3.zero, GameObject.Find("HS_TlRestore").transform.localPosition);
                    Jumps.JumpTo(sceneId, length);
                    Assert.AreEqual(new Vector3(3, 0, 0), GameObject.Find("HS_TlRestore").transform.localPosition, "and the later work comes back");
                }
            }
            finally
            {
                vm.Dispose();
                active.Dispose();
                scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);    // the two files go: nothing of theirs to clear
                AssetDatabase.DeleteAsset(a);
                AssetDatabase.DeleteAsset(b);
            }
        }

        [UnityTest]
        public IEnumerator AFailedReadIsOverWhenTheHistoryCanBeReadAgain()
        {
            bool locked = true;
            var flaky = new SceneHistorySource(() => locked ? throw new System.IO.IOException("the journal is locked") : scene);
            var vm = new TimelineViewModel(flaky) { UseGlobal = true };
            try
            {
                vm.Refresh();
                locked = false;
                yield return WaitUntil(() => flaky.State == TimelineSourceState.Ready, "the timeline to read again by itself");
                foreach (TimelineMessage message in vm.Messages) Assert.AreNotEqual(TimelineMessageKind.Error, message.Kind, message.Text);
                locked = true;
                vm.Refresh();
                Assert.AreEqual("the journal is locked", vm.Messages[0].Detail, "a failure shows at once, not as an empty history");
                locked = false;
            }
            finally
            {
                vm.Dispose();
                flaky.Dispose();
            }
        }

        private static IEnumerator Frames()
        {
            for (int i = 0; i < 20; i++) yield return null;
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
            source.Jump(TimelineScope.Global, start + 1, false);
            Assert.IsTrue(HindsightTimelineReplay.IsPreviewing, "a drag back opens the preview");
            Assert.Greater(changed, 0);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle");
            Assert.AreEqual(start + 1, source.Read(TimelineScope.Global).Position);

            source.Jump(TimelineScope.Global, start + 3, false);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle at the newest step");
            Assert.AreEqual(start + 3, source.Read(TimelineScope.Global).Position);
        }

        [UnityTest]
        public IEnumerator AFinalJumpRestoresTheSceneThroughIHistoryJumps()
        {
            // Review of #173, problem 6: the timeline restores the scene (#219), it does not only preview it.
            int start = Jumps.Length(sceneId);
            GameObject go = null;
            yield return MadeAndMoved(g => go = g, start);

            source.Jump(TimelineScope.Global, start + 1, true);
            Assert.IsFalse(HindsightTimelineReplay.IsPreviewing, "a final jump restores the scene; it is no preview");
            Assert.AreEqual(Vector3.zero, go.transform.localPosition, "the scene is at the step");
            Assert.AreEqual(start + 1, Jumps.Position(sceneId));
            Assert.AreEqual(start + 1, source.Read(TimelineScope.Global).Position);
            Assert.AreEqual(start + 2, source.Read(TimelineScope.Global).Length, "the later step stays ahead");

            source.Jump(TimelineScope.Global, start + 2, false);
            Assert.IsTrue(HindsightTimelineReplay.IsPreviewing, "a drag's live jumps move the preview first");
            source.Jump(TimelineScope.Global, start + 2, true);
            Assert.IsFalse(HindsightTimelineReplay.IsPreviewing);
            Assert.AreEqual(3, go.transform.localPosition.x, "released: the scene is restored to the newest step");
            Assert.AreEqual(start + 2, Jumps.Position(sceneId));
        }

        [UnityTest]
        public IEnumerator RemovingTheScenesLastObjectKeepsRecording()
        {
            int start = source.Read(TimelineScope.Global).Length;
            var go = new GameObject("HS_Last");
            yield return WaitUntil(() => source.Read(TimelineScope.Global).Length > start, "the new object's step");
            int made = source.Read(TimelineScope.Global).Length;
            UnityEngine.Object.DestroyImmediate(go);
            yield return WaitUntil(() => HindsightSceneCapture.LastError != null || source.Read(TimelineScope.Global).Length > made, "the removal's step");
            Assert.IsNull(HindsightSceneCapture.LastError, "a scene without objects must not stop the recorder (Unity 6000.7)");
        }

        [UnityTest]
        public IEnumerator BranchesAreListedAndAnotherOneCanBeRestored()
        {
            int start = Jumps.Length(sceneId);
            GameObject go = null;
            yield return MadeAndMoved(g => go = g, start);
            source.Jump(TimelineScope.Global, start + 1, true);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(go.transform, "Lift HS_TlRestore");
            go.transform.localPosition = new Vector3(0, 5, 0);
            yield return WaitUntil(() => source.Branches(out _).Count == 2, "editing after a jump back to start a branch");

            string old = source.Branches(out string current).First(b => b != current);
            source.JumpToBranch(old);
            Assert.AreEqual(new Vector3(3, 0, 0), go.transform.localPosition, "the old branch's newest step");
            source.Branches(out current);
            Assert.AreEqual(old, current);
            Assert.AreEqual(start + 2, source.Read(TimelineScope.Global).Position);
        }

        [UnityTest]
        public IEnumerator AfterSwitchingBranch_TheRowsNameThatBranchsSteps()
        {
            int start = Jumps.Length(sceneId);
            GameObject go = null;
            yield return MadeAndMoved(g => go = g, start);
            using (var vm = new TimelineViewModel(source) { UseGlobal = true })
            using (var view = new TimelineView(vm))
            {
                string Row() => view.StepRows.First(r => r.userData is int step && step == start + 2).text;
                StringAssert.EndsWith("Moved HS_TlRestore", Row());
                source.Jump(TimelineScope.Global, start + 1, true);
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(go, "Rename HS_TlRestore");
                go.name = "HS_OtherBranch";     // both branches: the same step of as many
                yield return WaitUntil(() => source.Branches(out _).Count == 2, "editing after a jump back to start a branch");
                yield return Frames();
                Assert.AreEqual(start + 2, vm.Length);
                StringAssert.EndsWith("Changed HS_OtherBranch", Row(), "editing from the past");

                string old = source.Branches(out string current).First(b => b != current);
                source.JumpToBranch(old);
                yield return Frames();
                Assert.AreEqual(start + 2, vm.Length);
                StringAssert.EndsWith("Moved HS_TlRestore", Row(), "back on the old branch");
            }
        }

        [Test]
        public void TheTimelineWindowMenuListsTheBranches()
        {
            var stub = StubTimelineSource.Demo(3);
            stub.BranchList.AddRange(new[] { "main", "0123456789ab" });
            ITimelineSource was = TimelineSources.Current;
            TimelineSources.Use(stub);
            var window = ScriptableObject.CreateInstance<HindsightTimelineWindow>();
            try
            {
                var menu = new GenericMenu();
                window.AddItemsToMenu(menu);
                Assert.AreEqual(3, menu.GetItemCount(), "the preferences and one item per branch");
            }
            finally
            {
                Object.DestroyImmediate(window);
                TimelineSources.Use(was is SceneHistorySource ? null : was);
            }
        }

        [UnityTest]
        public IEnumerator DeleteEarlierSteps_KeepsTheLaterOnesAndClearHistory_KeepsNone()
        {
            // #274: the History Menu's Delete earlier steps and Clear history. The scene stays as it is.
            int start = Jumps.Length(sceneId);
            GameObject go = null;
            yield return MadeAndMoved(g => go = g, start);
            source.Jump(TimelineScope.Global, start + 1, true);
            Assert.AreEqual(start + 1, source.DeleteEarlierSteps());
            var s = source.Read(TimelineScope.Global);
            Assert.AreEqual((0, 1), (s.Position, s.Length), "the scene's step is the new start; the later step stays");
            Assert.AreEqual(Vector3.zero, go.transform.localPosition, "the scene is not changed");

            source.Jump(TimelineScope.Global, 1, true);
            Assert.AreEqual(3, go.transform.localPosition.x, "the later step still restores");
            Assert.AreEqual(1, source.ClearHistory());
            Assert.AreEqual(0, source.Read(TimelineScope.Global).Length);
            Assert.AreEqual(3, go.transform.localPosition.x, "the scene is not changed");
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

            source.Jump(a, 2, false);     // a's second step is global step start + 3
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle");
            Assert.AreEqual(start + 3, source.Read(TimelineScope.Global).Position);
            Assert.AreEqual(2, source.Read(a).Position);

            source.Jump(a, 0, false);     // before a's first step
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
                Assert.IsTrue(HindsightTimelineReplay.IsPreviewing, "a drag moves the preview");
                var settle = Stopwatch.StartNew();
                yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to catch up");
                double settleMs = settle.Elapsed.TotalMilliseconds;
                view.Scrubber.HandlePointerUp(width);
                Assert.IsFalse(HindsightTimelineReplay.IsPreviewing, "released at the newest step: the scene is there, so the preview closes");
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

        /// <summary>A new object (a step), then a move of it to x 3 (a second step).</summary>
        private IEnumerator MadeAndMoved(Action<GameObject> made, int start)
        {
            Undo.IncrementCurrentGroup();
            var go = new GameObject("HS_TlRestore");
            Undo.RegisterCreatedObjectUndo(go, "Create HS_TlRestore");
            made(go);
            yield return WaitUntil(() => Jumps.Length(sceneId) == start + 1, "the creation step");
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(go.transform, "Move HS_TlRestore");
            go.transform.localPosition = new Vector3(3, 0, 0);
            yield return WaitUntil(() => Jumps.Length(sceneId) == start + 2, "the move step");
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
