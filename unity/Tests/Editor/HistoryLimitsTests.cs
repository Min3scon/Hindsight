using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#273: taking a scene's oldest steps away for the user's own clearing leaves every branch and position that
    /// is kept restorable from a re-based checkpoint; the readout is the files' sizes. Nothing drops by itself: NeverDropTests.</summary>
    public class HistoryLimitsTests
    {
        private const string Scene = "hs273-level";
        private string root;
        private int savedEvery;

        private string Journal => Path.Combine(root, ".hindsight", "engine.journal");
        private string Assets => Path.Combine(root, ".hindsight", "assets");
        private string File5 => Path.Combine(root, "Assets", "Level.hindsight");
        private EngineStepWriter Open() => new EngineStepWriter(Journal, null, null, id => id == Scene ? File5 : null);
        private static string Main => JournalStepWriter.BranchId;

        [SetUp]
        public void SetUp()
        {
            root = Path.Combine(Path.GetTempPath(), "hs273-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(Path.Combine(root, "Assets"));
            savedEvery = EngineStepWriter.CheckpointEvery;
            EngineStepWriter.CheckpointEvery = 10;
        }

        [TearDown]
        public void TearDown()
        {
            EngineStepWriter.CheckpointEvery = savedEvery;
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }

        [Test]
        public void TheCapKeepsTheNewestStepsAndEveryPositionStillRestores()
        {
            var states = new List<SceneState>();
            List<Guid> ids;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, HindsightFileTests.Grid(5));
                for (int i = 1; i <= 47; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
                for (int k = 0; k <= 47; k++) states.Add(writer.StateAt(Scene, k, out _).Clone());
                ids = Enumerable.Range(0, 47).Select(i => writer.RecordAt(Scene, i).Id).ToList();

                // 30 is a checkpoint (re-based as it is); 7 of the 17 left is not (one is made from the state there).
                var dropped = new List<byte[]>();
                Assert.AreEqual(30, writer.TrimOldest(Scene, 30, dropped));
                Assert.AreEqual(30, dropped.Count, "the payloads of the steps that went");
                Assert.AreEqual(17, writer.StepCount(Scene));
                Assert.AreEqual(7, writer.TrimOldest(Scene, 7));
                Assert.AreEqual(0, writer.TrimOldest(Scene, 0), "nothing asked, nothing gone");
                Assert.AreEqual(10, writer.StepCount(Scene));
                CollectionAssert.AreEqual(ids.Skip(37), Enumerable.Range(0, 10).Select(i => writer.RecordAt(Scene, i).Id), "the newest 10 are kept");
                for (int k = 0; k <= 10; k++) AssertSame(states[37 + k], writer.StateAt(Scene, k, out _), "kept position " + k);
            }
            Assert.AreEqual(10, HindsightFile.Read(File5).Steps.Count, "the scene's file holds the steps kept");
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual(10, writer.StepCount(Scene));
                for (int k = 10; k >= 0; k--) AssertSame(states[37 + k], writer.StateAt(Scene, k, out _), "reopened, position " + k);
            }
        }

        [Test]
        public void TheCapKeepsEveryBranchRestorable()
        {
            var main = new List<SceneState>();
            var early = new List<SceneState>();
            var late = new List<SceneState>();
            string a, b;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, HindsightFileTests.Grid(5));
                for (int i = 1; i <= 40; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                for (int k = 0; k <= 40; k++) main.Add(writer.StateAt(Scene, k, out _).Clone());
                writer.MoveCursor(Scene, Main, 5);
                for (int i = 41; i <= 43; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                a = writer.BranchOf(Scene);
                for (int k = 0; k <= 8; k++) early.Add(writer.StateAt(Scene, k, out _).Clone());
                writer.MoveCursor(Scene, Main, 35);
                for (int i = 44; i <= 47; i++) writer.Write(JournalTests.Move(Scene, "o2", i));
                b = writer.BranchOf(Scene);
                writer.Saved(Scene);
                for (int k = 0; k <= 39; k++) late.Add(writer.StateAt(Scene, k, out _).Clone());

                // The scene is on b (39 steps): 19 go from every branch; a left main at 5, so it keeps its newest state.
                Assert.AreEqual(19, writer.TrimOldest(Scene, 19));
                AssertBranches(writer, a, b, main, early, late);
            }
            using (EngineStepWriter writer = Open()) AssertBranches(writer, a, b, main, early, late);
        }

        private static void AssertBranches(EngineStepWriter writer, string a, string b, List<SceneState> main, List<SceneState> early, List<SceneState> late)
        {
            CollectionAssert.AreEqual(new[] { Main, a, b }, writer.BranchesOf(Scene), "no branch is lost");
            Assert.AreEqual(b, writer.BranchOf(Scene));
            Assert.AreEqual(20, writer.StepCount(Scene, b));
            Assert.AreEqual(21, writer.StepCount(Scene, Main));
            Assert.AreEqual(0, writer.StepCount(Scene, a));
            for (int k = 0; k <= 20; k++) AssertSame(late[19 + k], writer.StateAt(Scene, b, k, out _), "b at " + k);
            for (int k = 0; k <= 21; k++) AssertSame(main[19 + k], writer.StateAt(Scene, Main, k, out _), "main at " + k);
            AssertSame(early[8], writer.StateAt(Scene, a, 0, out _), "a's newest step");
            CollectionAssert.AreEquivalent(new[] { "o2" }, writer.ObjectsBetween(Scene, Main, 16, b, 20), "b still shares main's steps up to where it left");
        }

        [Test]
        public void TheCapNeverDropsAtOrPastWhereTheSceneIs()
        {
            var states = new List<SceneState>();
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, HindsightFileTests.Grid(5));
                for (int i = 1; i <= 30; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                for (int k = 0; k <= 30; k++) states.Add(writer.StateAt(Scene, k, out _).Clone());
                writer.MoveCursor(Scene, Main, 4);
                Assert.AreEqual(4, writer.TrimOldest(Scene, writer.StepCount(Scene) - 10), "only the steps before the position");
                Assert.AreEqual(0, writer.Position(Scene));
                Assert.AreEqual(26, writer.StepCount(Scene));
                for (int k = 0; k <= 26; k++) AssertSame(states[4 + k], writer.StateAt(Scene, k, out _), "position " + k);
            }
        }

        // A checkpoint still packing (#199, U031) when the oldest steps go moves with the steps (it kept its old number:
        // past the last step the save failed, before it that position came back as another one's state).
        [TestCase(30, 10)]
        [TestCase(15, 14)]
        public void ACheckpointStillPackingMovesWithTheStepsTheCapKeeps(int steps, int cap)
        {
            ICheckpointCodec saved = EngineStepWriter.Codec;
            EngineStepWriter.Codec = new CheckpointTests.SlowCodec();
            try
            {
                using (EngineStepWriter writer = Open())
                {
                    SceneState state = HindsightFileTests.Grid(5);
                    writer.Baseline(Scene, state.Clone());
                    var states = new List<SceneState> { state.Clone() };
                    for (int i = 1; i <= steps; i++)
                    {
                        SceneStep step = JournalTests.Move(Scene, "o" + (i % 5), i);
                        writer.Write(step);
                        state.Apply(step);
                        states.Add(state.Clone());
                    }
                    Assert.AreEqual(steps - cap, writer.TrimOldest(Scene, steps - cap));
                    for (int k = 0; k <= cap; k++) AssertSame(states[steps - cap + k], writer.StateAt(Scene, k, out _), "position " + k);
                }
            }
            finally { EngineStepWriter.Codec = saved; }
        }

        [Test]
        public void TheReadoutIsTheFilesSizes()
        {
            var store = new AssetBlobStore(Assets);
            var bytes = new byte[5000];
            new System.Random(1).NextBytes(bytes);
            store.Put(bytes);
            bytes[0] ^= 1;
            store.Put(bytes);
            store.Flush();
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, HindsightFileTests.Grid(5));
                for (int i = 1; i <= 12; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
                for (int i = 13; i <= 15; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                writer.Write(JournalTests.Move("other", "p", 1));

                HindsightHistoryLimits.HistorySize size = HindsightHistoryLimits.Measure(root);
                long assets = Directory.GetFiles(Assets, "*", SearchOption.AllDirectories).Sum(f => new FileInfo(f).Length);
                Assert.AreEqual(new FileInfo(Journal).Length, size.Journal, "the journal");
                Assert.AreEqual(new FileInfo(File5).Length, size.Files, "the scene files");
                Assert.AreEqual(assets, size.Assets, "the stored asset versions");
                Assert.AreEqual(2, size.AssetVersions);
                Assert.AreEqual(size.Journal + size.Files + size.Assets, size.Total);
                StringAssert.Contains(EditorUtility.FormatBytes(size.Total), HindsightHistoryLimits.Readout(size, 1L << 30));
                StringAssert.Contains(EditorUtility.FormatBytes(1L << 30), HindsightHistoryLimits.Readout(size, 1L << 30));

                Assert.IsNull(HindsightHistoryLimits.Warning(size, size.Total * 2), "far under the budget");
                StringAssert.Contains("%", HindsightHistoryLimits.Warning(size, size.Total + size.Total / 20), "near it");

                Assert.AreEqual(15, writer.StepCount(Scene));
                long payloads = Enumerable.Range(0, 15).Sum(i => (long)writer.RecordAt(Scene, i).CopyPayload().Length);
                Assert.Greater(writer.BytesHeld(Scene), payloads, "the steps and checkpoints held");
                StringAssert.Contains("15 steps", HindsightHistoryLimits.SceneReadout(writer, Scene));
            }
        }

        [Test]
        public void TheSizeWarningSaysThatEveryStepIsKept()
        {
            string warning = HindsightHistoryLimits.Warning(new HindsightHistoryLimits.HistorySize { Journal = 100 }, 100);
            StringAssert.Contains("100%", warning);
            StringAssert.Contains("every step is kept", warning);
        }

        private static void AssertSame(SceneState expected, SceneState actual, string what)
        {
            List<string> differences = expected.Differences(actual, 12);
            Assert.IsEmpty(differences, what + " differs:\n" + string.Join("\n", differences));
        }
    }
}
