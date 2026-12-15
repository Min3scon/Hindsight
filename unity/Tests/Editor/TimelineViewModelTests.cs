using System.Collections.Generic;
using System.Linq;
using Hindsight.Editor.Timeline;
using NUnit.Framework;

namespace Hindsight.Editor.Tests
{
    /// <summary>The timeline's logic without a window: what it says, where the handle is, and which jumps it asks for.</summary>
    public class TimelineViewModelTests
    {
        private double now;
        private StubTimelineSource source;
        private TimelineViewModel vm;

        [SetUp]
        public void SetUp()
        {
            now = 0;
            source = new StubTimelineSource();
            for (int i = 1; i <= 10; i++) source.AddStep("a", "Cube", "Moved Cube " + i);
            for (int i = 1; i <= 3; i++) source.AddStep("b", "Lamp", "Rotated Lamp " + i);
            vm = new TimelineViewModel(source, () => now);
            vm.SelectObject("a", "Cube");
        }

        [TearDown]
        public void TearDown() => vm.Dispose();

        [Test]
        public void PosFromX_RoundsToTheNearestStepAndClamps()
        {
            Assert.AreEqual(0, TimelineViewModel.PosFromX(-50, 100, 10));
            Assert.AreEqual(0, TimelineViewModel.PosFromX(4.9f, 100, 10));
            Assert.AreEqual(1, TimelineViewModel.PosFromX(5.1f, 100, 10));
            Assert.AreEqual(10, TimelineViewModel.PosFromX(100, 100, 10));
            Assert.AreEqual(10, TimelineViewModel.PosFromX(500, 100, 10));
            Assert.AreEqual(0, TimelineViewModel.PosFromX(50, 100, 0), "an empty history has only position 0");
            Assert.AreEqual(0, TimelineViewModel.PosFromX(50, 0, 10), "a track with no width yet");
            for (int p = 0; p <= 10_000; p += 37)
                Assert.AreEqual(p, TimelineViewModel.PosFromX(TimelineViewModel.XFromPos(p, 800, 10_000), 800, 10_000));
        }

        [Test]
        public void ObjectView_ShowsTheSelectedObjectsHistory()
        {
            Assert.IsFalse(vm.UseGlobal, "the object view is the default, as in Blender");
            Assert.IsTrue(vm.ShowTrack);
            Assert.AreEqual("10 / 10", vm.CounterText);
            Assert.AreEqual("Step 10 of 10, this object", vm.StepLine);
            Assert.AreEqual(1f, vm.Fraction);
            vm.SelectObject("b", "Lamp");
            Assert.AreEqual("3 / 3", vm.CounterText);
            CollectionAssert.IsEmpty(vm.Messages);
        }

        [Test]
        public void GlobalView_ShowsEveryStepWhateverIsSelected()
        {
            vm.UseGlobal = true;
            Assert.AreEqual("13 / 13", vm.CounterText);
            Assert.AreEqual("Step 13 of 13, global history", vm.StepLine);
            vm.SelectObject(null, null);
            Assert.IsTrue(vm.ShowTrack);
            Assert.AreEqual(TimelineScope.Global, vm.Scope);
        }

        [Test]
        public void Counter_UsesThousandsSeparators()
        {
            var big = StubTimelineSource.Demo(12_345);
            using (var m = new TimelineViewModel(big, () => now) { UseGlobal = true })
                Assert.AreEqual("12,345 / 12,345", m.CounterText);
        }

        [Test]
        public void NothingSelected_AsksForASelection()
        {
            vm.SelectObject(null, null);
            Assert.IsFalse(vm.ShowTrack);
            AssertOnly(TimelineMessageKind.Info, TimelineTexts.SelectObject);
        }

        [Test]
        public void EngineMissing_SaysSoWithTheReasonAndOffersDiagnostics()
        {
            source.SetState(TimelineSourceState.EngineMissing, "DllNotFoundException: hindsight_native");
            Assert.IsFalse(vm.ShowTrack);
            var m = AssertOnly(TimelineMessageKind.Error, TimelineTexts.EngineMissing);
            Assert.AreEqual("DllNotFoundException: hindsight_native", m.Detail);
            Assert.AreEqual(TimelineMessageAction.CopyDiagnostics, m.Action);
            Assert.AreEqual("Hindsight can't record: its engine didn't load. Nothing is recorded until it does.", m.Text,
                "the Blender wording");
            StringAssert.Contains("DllNotFoundException: hindsight_native", vm.Diagnostics());
        }

        [Test]
        public void ReadFailure_SaysHistoryUnavailable()
        {
            source.SetState(TimelineSourceState.Failed, "journal is locked");
            Assert.IsFalse(vm.ShowTrack);
            var m = AssertOnly(TimelineMessageKind.Error, TimelineTexts.Unavailable);
            Assert.AreEqual("journal is locked", m.Detail);
            Assert.AreEqual(TimelineMessageAction.CopyDiagnostics, m.Action);
        }

        [Test]
        public void EmptyHistory_SaysRecordingStartsFromHere()
        {
            vm.SelectObject("new", "Sphere");
            Assert.IsFalse(vm.ShowTrack);
            AssertOnly(TimelineMessageKind.Info, TimelineTexts.NoHistoryObject);
            Assert.AreEqual("Hindsight is on. Changes to this object are recorded from here on.", TimelineTexts.NoHistoryObject);
            var empty = new StubTimelineSource();
            using (var m = new TimelineViewModel(empty, () => now) { UseGlobal = true })
                Assert.AreEqual(TimelineTexts.NoHistoryGlobal, m.Messages.Single().Text);
        }

        [Test]
        public void RecordingOff_IsShownWithATurnOnButtonAndTheHistoryStays()
        {
            vm.RecordingEnabled = false;
            Assert.IsTrue(vm.ShowTrack, "the history recorded so far can still be scrubbed");
            var m = AssertOnly(TimelineMessageKind.Warning, TimelineTexts.RecordingOff);
            Assert.AreEqual(TimelineMessageAction.TurnOnRecording, m.Action);
            vm.SelectObject("new", "Sphere");
            Assert.AreEqual(1, vm.Messages.Count, "no 'recorded from here on' while recording is off");
        }

        [Test]
        public void MissingItems_AreNamed()
        {
            source.SetMissing(TimelineScope.Object("a", "Cube"), "Red Material", "Rock Mesh");
            var m = AssertOnly(TimelineMessageKind.Warning, TimelineTexts.Missing(new[] { "Red Material", "Rock Mesh" }, false));
            StringAssert.Contains("Red Material and Rock Mesh", m.Text);
            StringAssert.Contains("deleted now", m.Text);
        }

        [Test]
        public void Locked_SaysWhyAndIgnoresInput()
        {
            source.SetLock("a time-lapse is being captured");
            AssertOnly(TimelineMessageKind.Info, "Locked while a time-lapse is being captured.");
            vm.PointerDown(0, 100);
            vm.PointerUp(0, 100);
            vm.StepBack();
            CollectionAssert.IsEmpty(source.Jumps);
            Assert.IsFalse(vm.CanStepBack);
        }

        [Test]
        public void Click_JumpsOnceFinalToTheClickedStep()
        {
            vm.PointerDown(31, 100);
            vm.PointerUp(31, 100);
            var finals = source.Jumps.Where(j => j.final).ToList();
            Assert.AreEqual(1, finals.Count);
            Assert.AreEqual(3, finals[0].position);
            Assert.AreEqual(TimelineScope.Object("a", "Cube"), finals[0].scope);
            Assert.AreEqual("3 / 10", vm.CounterText);
            Assert.IsFalse(vm.Dragging);
        }

        [Test]
        public void Drag_FollowsThePointerAtOnceAndThrottlesLiveJumps()
        {
            vm.PointerDown(0, 100);
            Assert.IsTrue(vm.Dragging);
            int jumpsAfterDown = source.Jumps.Count;
            vm.PointerMove(10, 100);           // same instant: the handle moves, the scene waits
            Assert.AreEqual("1 / 10", vm.CounterText);
            Assert.AreEqual(jumpsAfterDown, source.Jumps.Count);
            now += 1.0 / 60.0;
            vm.PointerMove(20, 100);
            Assert.AreEqual(jumpsAfterDown + 1, source.Jumps.Count);
            Assert.AreEqual((2, false), (source.Jumps.Last().position, source.Jumps.Last().final));
            now += 1.0;
            vm.PointerMove(20.4f, 100);        // the same step: no new jump
            Assert.AreEqual(jumpsAfterDown + 1, source.Jumps.Count);
            vm.PointerUp(70, 100);
            Assert.AreEqual((7, true), (source.Jumps.Last().position, source.Jumps.Last().final));
            Assert.AreEqual(1, source.Jumps.Count(j => j.final));
        }

        [Test]
        public void CancelledDrag_GoesBackToWhereItStarted()
        {
            vm.PointerDown(20, 100);
            now += 1;
            vm.PointerMove(50, 100);
            vm.CancelDrag();
            Assert.IsFalse(vm.Dragging);
            Assert.AreEqual((10, true), (source.Jumps.Last().position, source.Jumps.Last().final));
            Assert.AreEqual("10 / 10", vm.CounterText);
        }

        [Test]
        public void StepButtons_MoveOneStepAndStopAtTheEnds()
        {
            Assert.IsFalse(vm.CanStepForward);
            Assert.IsTrue(vm.CanStepBack);
            vm.StepBack();
            Assert.AreEqual((9, true), (source.Jumps.Last().position, source.Jumps.Last().final));
            vm.Goto(0);
            Assert.IsFalse(vm.CanStepBack);
            vm.StepBack();
            Assert.AreEqual(0, source.Jumps.Last().position);
            vm.StepForward();
            Assert.AreEqual(1, source.Jumps.Last().position);
        }

        [Test]
        public void StepRows_AreTheStepsAroundTheCursorNewestFirst()
        {
            vm.Goto(5);
            var rows = vm.StepRows(2);
            CollectionAssert.AreEqual(new[] { 7, 6, 5, 4, 3 }, rows.Select(r => r.Step));
            Assert.AreEqual("5  Moved Cube 5", rows[2].Text);
            CollectionAssert.AreEqual(new[] { false, false, true, false, false }, rows.Select(r => r.Current));
            vm.Goto(10);
            CollectionAssert.AreEqual(new[] { 10, 9, 8 }, vm.StepRows(2).Select(r => r.Step));
            vm.Goto(0);
            var start = vm.StepRows(2);
            CollectionAssert.AreEqual(new[] { 2, 1, 0 }, start.Select(r => r.Step));
            Assert.AreEqual("0  " + TimelineTexts.StartRow, start[2].Text);
        }

        [Test]
        public void StepRows_AskOnlyForTheVisibleLabels()
        {
            var big = StubTimelineSource.Demo(10_000);
            using (var m = new TimelineViewModel(big, () => now) { UseGlobal = true })
            {
                m.Goto(5_000);      // mid-history: 12 rows either side of the handle and its own
                int before = big.LabelCount;
                Assert.AreEqual(25, m.StepRows(12).Count);
                Assert.LessOrEqual(big.LabelCount - before, 25);
            }
        }

        [Test]
        public void HoverText_NamesTheStepUnderThePointer()
        {
            Assert.AreEqual("Step 3: Moved Cube 3", vm.HoverText(30, 100));
            Assert.AreEqual("Start", vm.HoverText(0, 100));
        }

        [Test]
        public void Ruler_UsesRoundStepsSpacedApart()
        {
            var big = StubTimelineSource.Demo(10_000);
            using (var m = new TimelineViewModel(big, () => now) { UseGlobal = true })
            {
                var ticks = m.Ruler(600, 64);
                Assert.LessOrEqual(ticks.Count, 600 / 64 + 1);
                Assert.GreaterOrEqual(ticks.Count, 3);
                Assert.AreEqual(0, ticks[0].Step);
                int interval = ticks[1].Step - ticks[0].Step;
                Assert.Contains(interval, new[] { 1000, 2000, 5000 });
                Assert.GreaterOrEqual(interval / 10_000f * 600, 64);
                Assert.AreEqual("2,000", ticks.First(t => t.Step == 2000).Text);
                Assert.That(ticks.All(t => t.Step % interval == 0));
            }
            CollectionAssert.AreEqual(Enumerable.Range(0, 11), vm.Ruler(1000, 64).Select(t => t.Step),
                "a short history labels every step");
            CollectionAssert.IsEmpty(vm.Ruler(0, 64));
        }

        [Test]
        public void SourceChanges_RaiseChangedUntilDisposed()
        {
            int changed = 0;
            vm.Changed += () => changed++;
            source.AddStep("a", "Cube", "Moved Cube 11");
            source.RaiseChanged();
            Assert.Greater(changed, 0);
            Assert.AreEqual("11 / 11", vm.CounterText);
            vm.Dispose();
            changed = 0;
            source.RaiseChanged();
            Assert.AreEqual(0, changed);
        }

        [Test]
        public void ScopeChange_DuringADragCancelsIt()
        {
            vm.PointerDown(30, 100);
            vm.UseGlobal = true;
            Assert.IsFalse(vm.Dragging);
            Assert.AreEqual(TimelineScope.Object("a", "Cube"), source.Jumps.Last().scope);
            Assert.AreEqual(10, source.Jumps.Last().position, "the object goes back to where it was");
        }

        // #274: the History Menu (Blender's), in the timeline window's menu and Tools > Hindsight.

        [Test]
        public void HistoryMenu_HasBlendersItemsInOrder()
        {
            CollectionAssert.AreEqual(new[] { "Global history (all objects)", "Go to step...", "Delete earlier steps",
                    "Clear history", "Pause recording", "Remove Hindsight data...", "Copy diagnostics", "Run self-check" },
                vm.MenuItems().Select(i => i.Text));
            Assert.IsTrue(vm.MenuItems().All(i => i.Enabled), "at the newest step every item can be used");
        }

        [Test]
        public void HistoryMenu_GlobalHistorySwitchesTheViewAndIsTicked()
        {
            Assert.IsFalse(Item(TimelineMessageAction.UseGlobal).On);
            Assert.IsTrue(vm.Run(TimelineMessageAction.UseGlobal));
            Assert.IsTrue(vm.UseGlobal);
            Assert.AreEqual(13, vm.Length);
            Assert.IsTrue(Item(TimelineMessageAction.UseGlobal).On);
            vm.Run(TimelineMessageAction.UseGlobal);
            Assert.IsFalse(vm.UseGlobal);
        }

        [Test]
        public void HistoryMenu_GoToStepIsTheWindowsAndOffWhileLocked()
        {
            Assert.IsFalse(vm.Run(TimelineMessageAction.GoToStep), "the window shows the number field");
            source.SetLock("a time-lapse is captured");
            Assert.IsFalse(Item(TimelineMessageAction.GoToStep).Enabled);
        }

        [Test]
        public void HistoryMenu_DeleteEarlierStepsAsksThenDeletesTheScenesStepsBeforeTheCurrentOne()
        {
            var asked = new List<string>();
            bool answer = false;
            vm.Confirm = (title, question) =>
            {
                asked.Add(title + ": " + question);
                return answer;
            };
            vm.UseGlobal = true;
            vm.Goto(6);
            vm.Run(TimelineMessageAction.DeleteEarlierSteps);
            Assert.AreEqual(1, asked.Count);
            StringAssert.Contains("6 steps", asked[0]);
            Assert.AreEqual(13, vm.Length, "declined: nothing deleted");

            answer = true;
            vm.Run(TimelineMessageAction.DeleteEarlierSteps);
            Assert.AreEqual((0, 7), (vm.Snapshot.Position, vm.Length), "the scene's step is the new start; the later steps stay");
            Assert.IsFalse(Item(TimelineMessageAction.DeleteEarlierSteps).Enabled, "nothing is before the start");
        }

        [Test]
        public void HistoryMenu_ClearHistoryAsksThenDeletesTheScenesWholeHistory()
        {
            int asked = 0;
            vm.Confirm = (title, question) => ++asked > 0;
            vm.Run(TimelineMessageAction.ClearHistory);
            Assert.AreEqual(1, asked);
            Assert.AreEqual(0, vm.Length, "the object's steps went with the scene's");
            vm.UseGlobal = true;
            Assert.AreEqual(0, vm.Length);
            Assert.IsFalse(Item(TimelineMessageAction.ClearHistory).Enabled);
            Assert.IsFalse(Item(TimelineMessageAction.DeleteEarlierSteps).Enabled);
        }

        [Test]
        public void HistoryMenu_DeletingIsOffWhileLockedOrUnreadableAndHelpIsAlwaysOn()
        {
            vm.Confirm = (title, question) => true;
            source.SetLock("a time-lapse is captured");
            Assert.IsFalse(Item(TimelineMessageAction.DeleteEarlierSteps).Enabled);
            Assert.IsFalse(Item(TimelineMessageAction.ClearHistory).Enabled);
            vm.Run(TimelineMessageAction.ClearHistory);
            vm.Run(TimelineMessageAction.DeleteEarlierSteps);
            source.SetLock(null);
            vm.UseGlobal = true;
            Assert.AreEqual((13, 13), (vm.Snapshot.Position, vm.Length), "locked: nothing deleted");

            source.SetState(TimelineSourceState.EngineMissing, "no plugin");
            Assert.IsFalse(Item(TimelineMessageAction.ClearHistory).Enabled);
            Assert.IsFalse(Item(TimelineMessageAction.GoToStep).Enabled);
            foreach (var help in new[] { TimelineMessageAction.CopyDiagnostics, TimelineMessageAction.RunSelfCheck,
                         TimelineMessageAction.RemoveData, TimelineMessageAction.PauseRecording })
                Assert.IsTrue(Item(help).Enabled, help + " works at any time");
        }

        [Test]
        public void HistoryMenu_PauseRecordingIsTheWindowsAndBecomesTurnOnWhilePaused()
        {
            Assert.IsFalse(vm.Run(TimelineMessageAction.PauseRecording), "the window writes the setting");
            vm.RecordingEnabled = false;
            var texts = vm.MenuItems().Select(i => i.Text).ToList();
            CollectionAssert.Contains(texts, TimelineTexts.TurnOnRecording);
            CollectionAssert.DoesNotContain(texts, TimelineTexts.PauseRecording);
        }

        [Test]
        public void Diagnostics_HoldVersionsSettingsAndHistoryButNoPathOrUserName()
        {
            string project = System.IO.Path.GetDirectoryName(UnityEngine.Application.dataPath);
            string home = System.Environment.GetFolderPath(System.Environment.SpecialFolder.UserProfile);
            source.SetState(TimelineSourceState.Failed, "IOException: " + project + "/.hindsight/engine.journal is locked ("
                + home.Replace('/', '\\') + "\\Logs\\Editor.log)");
            string text = vm.Diagnostics();
            foreach (string part in new[] { "Hindsight diagnostics", "Hindsight 0.", "Unity 6", "Settings:", "History:", "is locked" })
                StringAssert.Contains(part, text);
            var secrets = new List<string> { project, project.Replace('/', '\\'), home, home.Replace('\\', '/') };
            if (System.Environment.UserName.Length >= 3) secrets.Add(System.Environment.UserName);
            foreach (string secret in secrets)
                Assert.IsFalse(text.IndexOf(secret, System.StringComparison.OrdinalIgnoreCase) >= 0, "'" + secret + "' is in:\n" + text);
        }

        private TimelineMenuItem Item(TimelineMessageAction action) => vm.MenuItems().Single(i => i.Action == action);

        private TimelineMessage AssertOnly(TimelineMessageKind kind, string text)
        {
            Assert.AreEqual(1, vm.Messages.Count, string.Join(" | ", vm.Messages.Select(x => x.Text)));
            var m = vm.Messages[0];
            Assert.AreEqual(kind, m.Kind);
            Assert.AreEqual(text, m.Text);
            return m;
        }
    }
}
