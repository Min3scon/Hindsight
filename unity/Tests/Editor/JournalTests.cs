using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>The engine journal as the one source of history (#180): intake, torn writes, compaction, migration.</summary>
    public class JournalTests
    {
        private string folder;
        private int savedEvery;

        [SetUp]
        public void SetUp()
        {
            folder = Path.Combine(Path.GetTempPath(), "hs180-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            savedEvery = EngineStepWriter.CheckpointEvery;
        }

        [TearDown]
        public void TearDown()
        {
            EngineStepWriter.CheckpointEvery = savedEvery;
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
        }

        /// <summary>#186 measured 10,000 steps written in 1.2 s but on the timeline only after about 288 s.</summary>
        [UnityTest]
        public IEnumerator TenThousandStepsAreOnTheTimelineAtOnce()
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            string sceneId = "session:intake-" + Guid.NewGuid().ToString("N");
            ISceneStepWriter writer = HindsightSceneCapture.DefaultWriter;
            var clock = Stopwatch.StartNew();
            for (int i = 1; i <= 10000; i++) writer.Write(Move(sceneId, "o" + (i % 7), i));
            double writeMs = clock.Elapsed.TotalMilliseconds;
            int visible;
            string last;
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
            {
                visible = history.Count;
                last = visible > 0 ? Encoding.UTF8.GetString(history.ReadAt(visible - 1).CopyPayload()) : "";
            }
            clock.Stop();
            Debug.Log($"#180 intake: 10,000 steps written in {writeMs:F0} ms, {visible} on the timeline after {clock.Elapsed.TotalMilliseconds:F0} ms");
            try
            {
                Assert.AreEqual(10000, visible, "every step is on the timeline in the tick that wrote it");
                StringAssert.Contains("\"after\":\"10000\"", last, "the last step is the last one written");
                Assert.Less(clock.Elapsed.TotalSeconds, 2.0, "10,000 steps written and on the timeline");
            }
            finally
            {
                HindsightSceneCapture.ClearSceneHistory(sceneId);
            }
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start again");
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                Assert.AreEqual(0, history.Count, "clearing the scene's history took its steps out of the engine journal");
        }

        [Test]
        public void ATornWriteIsCutOffAndRecordingGoesOn()
        {
            string path = Path.Combine(folder, "engine.journal");
            using (var writer = new EngineStepWriter(path))
                for (int i = 1; i <= 3; i++) writer.Write(Move("s", "o", i));
            long whole = new FileInfo(path).Length;
            using (var writer = new EngineStepWriter(path)) writer.Write(Move("s", "o", 4));
            long full = new FileInfo(path).Length;
            // The editor died part way through writing step 4: half its record reached the disk.
            using (var file = new FileStream(path, FileMode.Open)) file.SetLength(whole + (full - whole) / 2);

            using (var writer = new EngineStepWriter(path))
            {
                var history = new HindsightSceneHistory(writer, "s");
                CollectionAssert.AreEqual(new[] { 1, 2, 3 }, Xs(history), "the whole steps are back, the torn one is gone");
                writer.Write(Move("s", "o", 5));
                CollectionAssert.AreEqual(new[] { 1, 2, 3, 5 }, Xs(history), "a step written after the recovery is on the timeline");
            }
            using (var reopened = new EngineStepWriter(path))
                CollectionAssert.AreEqual(new[] { 1, 2, 3, 5 }, Xs(new HindsightSceneHistory(reopened, "s")), "nothing torn hides step 5");
        }

        [Test]
        public void CompactionKeepsEveryStepAndCheckpoint()
        {
            EngineStepWriter.CheckpointEvery = 10;
            string path = Path.Combine(folder, "engine.journal");
            var states = new List<SceneState>();
            List<HistoryRecord> steps;
            using (var writer = new EngineStepWriter(path))
            {
                writer.Baseline("s", Grid(2000)); // a checkpoint about 12 KB, four hidden ones about 30% of the journal
                for (int i = 1; i <= 25; i++) writer.Write(Move("s", "o" + (i % 3), i));
                // Five capture starts (domain reloads) at step 25: each adopts the scene again and hides the one before.
                for (int i = 0; i < 5; i++) writer.Baseline("s", writer.StateAt("s", 25, out _).Clone());
                for (int i = 26; i <= 32; i++) writer.Write(Move("s", "o" + (i % 3), i));
                CollectionAssert.AreEqual(new[] { 0, 10, 20, 25, 25, 25, 25, 25, 30 }, writer.CheckpointSteps("s"));
                steps = writer.ReadBack();
                for (int k = 0; k <= 32; k++) states.Add(writer.StateAt("s", k, out _).Clone());
                long before = new FileInfo(path).Length;

                Assert.IsTrue(writer.CompactIfWorthwhile(), "the hidden checkpoints are more than a quarter of the journal");
                CollectionAssert.AreEqual(new[] { 0, 10, 20, 25, 30 }, writer.CheckpointSteps("s"), "every checkpoint a jump can use");
                AssertSame(steps, writer.ReadBack());
                Assert.Less(new FileInfo(path).Length, before, "the journal is smaller");
                Assert.IsFalse(writer.CompactIfWorthwhile(), "nothing more to gain");
                Assert.IsFalse(File.Exists(path + ".compact"), "the copy was swapped in");
                writer.Write(Move("s", "o0", 33));
                steps = writer.ReadBack();
            }
            using (var reopened = new EngineStepWriter(path))
            {
                CollectionAssert.AreEqual(new[] { 0, 10, 20, 25, 30 }, reopened.CheckpointSteps("s"));
                AssertSame(steps, reopened.ReadBack());
                for (int k = 32; k >= 0; k--) AssertSame(states[k], reopened.StateAt("s", k, out _), "step " + k);
            }
        }

        [Test]
        public void ACompactionCutShortLeavesTheJournalWhole()
        {
            EngineStepWriter.CheckpointEvery = 10;
            string path = Path.Combine(folder, "engine.journal");
            using (var writer = new EngineStepWriter(path))
            {
                writer.Baseline("s", Grid(3));
                for (int i = 1; i <= 12; i++) writer.Write(Move("s", "o" + (i % 3), i));
            }
            byte[] journal = File.ReadAllBytes(path);
            // The editor died while compacting, before the copy was swapped in: the copy is half written.
            File.WriteAllBytes(path + ".compact", journal.Take(journal.Length / 2).ToArray());
            using (var writer = new EngineStepWriter(path))
            {
                Assert.AreEqual(12, writer.StepCount("s"));
                CollectionAssert.AreEqual(new[] { 0, 10 }, writer.CheckpointSteps("s"));
                Assert.IsFalse(File.Exists(path + ".compact"), "the half-written copy is gone");
            }
            CollectionAssert.AreEqual(journal, File.ReadAllBytes(path), "the journal is as it was");
        }

        [Test]
        public void ClearingAScenesHistoryKeepsTheLastStepsFromTheirCheckpoint()
        {
            EngineStepWriter.CheckpointEvery = 10;
            string path = Path.Combine(folder, "engine.journal");
            using (var writer = new EngineStepWriter(path))
            {
                writer.Baseline("s", Grid(3));
                writer.Baseline("t", Grid(2));
                for (int i = 1; i <= 25; i++)
                {
                    writer.Write(Move("s", "o" + (i % 3), i));
                    if (i % 5 == 0) writer.Write(Move("t", "o1", i));
                }
                List<HistoryRecord> s = writer.ReadBack().Where(r => r.SceneId == "s").ToList();
                List<HistoryRecord> t = writer.ReadBack().Where(r => r.SceneId == "t").ToList();
                var states = new List<SceneState>();
                for (int k = 0; k <= 25; k++) states.Add(writer.StateAt("s", k, out _).Clone());

                Assert.AreEqual(18, writer.ClearScene("s", 7));
                AssertSame(s.Skip(18).ToList(), writer.ReadBack().Where(r => r.SceneId == "s").ToList());
                AssertSame(t, writer.ReadBack().Where(r => r.SceneId == "t").ToList());
                CollectionAssert.AreEqual(new[] { 0, 2 }, writer.CheckpointSteps("s"), "a checkpoint of step 18 starts the steps kept");
                for (int k = 0; k <= 7; k++) AssertSame(states[18 + k], writer.StateAt("s", k, out _), "kept step " + k);
                Assert.AreEqual(0, writer.ClearScene("s", 7), "nothing more to clear");

                Assert.AreEqual(7, writer.ClearScene("s"));
                Assert.AreEqual(0, writer.StepCount("s"));
                CollectionAssert.IsEmpty(writer.CheckpointSteps("s"));
            }
            using (var reopened = new EngineStepWriter(path))
            {
                Assert.AreEqual(0, reopened.StepCount("s"));
                Assert.AreEqual(5, reopened.StepCount("t"));
                CollectionAssert.AreEqual(new[] { 0 }, reopened.CheckpointSteps("t"));
            }
        }

        [Test]
        public void AnOldJournalMovesIntoTheEngineJournalOnce()
        {
            string enginePath = Path.Combine(folder, "engine.journal"), oldPath = Path.Combine(folder, "history.hnd");
            var expected = new List<HistoryRecord>();
            using (var old = new HistoryJournal(oldPath))
            {
                // #189's double write: each step went into both journals.
                using (var writer = new EngineStepWriter(enginePath, r => { expected.Add(r); old.Append(r); }))
                    for (int i = 1; i <= 3; i++) writer.Write(Move("s", "o", i));
                // Steps only the old journal has: from before #189, or HINDSIGHT_BASELINE_WRITER.
                foreach (SceneStep step in new[] { Move("s", "o", 4), Move("s", "o", 5), Move("t", "p", 1) })
                {
                    HistoryRecord record = JournalStepWriter.ToRecord(step);
                    expected.Add(record);
                    old.Append(record);
                }
                old.Append(new HistoryRecord(Guid.NewGuid(), DateTime.UtcNow.Ticks, "s", "main", "asset-deleted", 1, new byte[0], new string[0]));
            }
            byte[] oldBytes = File.ReadAllBytes(oldPath);

            using (var writer = new EngineStepWriter(enginePath, null, oldPath))
            {
                AssertSame(expected, writer.ReadBack());
                Assert.IsFalse(File.Exists(oldPath), "the old journal goes once its steps are in");
                CollectionAssert.AreEqual(new[] { 1, 2, 3, 4, 5 }, Xs(new HindsightSceneHistory(writer, "s")));
            }
            // The editor died after the move, before the old journal was deleted: the move runs again and adds nothing.
            File.WriteAllBytes(oldPath, oldBytes);
            using (var writer = new EngineStepWriter(enginePath, null, oldPath))
            {
                AssertSame(expected, writer.ReadBack());
                Assert.IsFalse(File.Exists(oldPath));
            }
        }

        internal static SceneStep Move(string sceneId, string id, int x)
        {
            var step = new SceneStep { SceneId = sceneId };
            var state = new SceneObjectState { name = id, localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform" } };
            var change = new ObjectChange { ObjectId = id, Type = ObjectChangeType.Changed, AssetGuids = new string[0], Before = state, After = state };
            change.Properties.Add(new PropertyChange { Component = "UnityEngine.Transform#0", Path = "m_LocalPosition.x", Before = (x - 1).ToString(), After = x.ToString() });
            step.Objects.Add(change);
            return step;
        }

        private static SceneState Grid(int n)
        {
            var state = new SceneState();
            for (int i = 0; i < n; i++)
            {
                var step = new SceneStep { SceneId = "s" };
                var change = new ObjectChange
                {
                    ObjectId = "o" + i, Type = ObjectChangeType.Created, AssetGuids = new string[0],
                    After = new SceneObjectState { name = "o" + i, localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform" } }
                };
                change.Properties.Add(new PropertyChange { Component = "UnityEngine.Transform#0", Path = "m_LocalPosition.x", Before = "", After = "0" });
                step.Objects.Add(change);
                state.Apply(step);
            }
            return state;
        }

        /// <summary>The x each step of a history moved to.</summary>
        private static int[] Xs(HindsightSceneHistory history)
            => Enumerable.Range(0, history.Count)
                .Select(i => int.Parse(Regex.Match(Encoding.UTF8.GetString(history.ReadAt(i).CopyPayload()), "\"after\":\"(\\d+)\"").Groups[1].Value))
                .ToArray();

        private static void AssertSame(SceneState expected, SceneState actual, string what)
        {
            List<string> differences = expected.Differences(actual, 12);
            Assert.IsEmpty(differences, what + " differs:\n" + string.Join("\n", differences));
        }

        private static void AssertSame(IList<HistoryRecord> expected, IList<HistoryRecord> actual)
        {
            Assert.AreEqual(expected.Count, actual.Count, "steps");
            for (int i = 0; i < expected.Count; i++)
            {
                Assert.AreEqual(expected[i].Id, actual[i].Id, "id " + i);
                Assert.AreEqual(expected[i].SceneId, actual[i].SceneId, "scene " + i);
                Assert.AreEqual(expected[i].Kind, actual[i].Kind, "kind " + i);
                Assert.AreEqual(expected[i].UtcTicks, actual[i].UtcTicks, "ticks " + i);
                CollectionAssert.AreEqual(expected[i].CopyPayload(), actual[i].CopyPayload(), "payload " + i);
            }
        }

        private static IEnumerator WaitUntil(Func<bool> condition, string what)
        {
            double end = EditorApplication.timeSinceStartup + 10;
            while (!condition())
            {
                if (EditorApplication.timeSinceStartup > end) Assert.Fail("Timed out waiting for " + what);
                yield return null;
            }
        }
    }
}
