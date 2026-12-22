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
    /// <summary>#273: a step cap per scene and a disk budget (Blender's Steps per object and Memory limit). Past them the
    /// oldest steps go from a re-based checkpoint, every branch and position kept still restores, and the asset store
    /// loses only the versions the dropped steps alone used. The readout is the files' sizes.</summary>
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
                Assert.AreEqual(30, writer.EnforceCap(17, dropped));
                Assert.AreEqual(30, dropped.Count, "the payloads of the steps that went");
                Assert.AreEqual(17, writer.StepCount(Scene));
                Assert.AreEqual(7, writer.EnforceCap(10));
                Assert.AreEqual(0, writer.EnforceCap(10), "nothing past the cap is left");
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
                Assert.AreEqual(19, writer.EnforceCap(20));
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
                Assert.AreEqual(4, writer.EnforceCap(10), "only the steps before the position");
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
                    Assert.AreEqual(steps - cap, writer.EnforceCap(cap));
                    for (int k = 0; k <= cap; k++) AssertSame(states[steps - cap + k], writer.StateAt(Scene, k, out _), "position " + k);
                }
            }
            finally { EngineStepWriter.Codec = saved; }
        }

        [Test]
        public void TheLimitsDropOnlyTheAssetVersionsOldStepsAloneUsed()
        {
            var store = new AssetBlobStore(Assets);
            var random = new System.Random(273);
            var versions = new string[31];
            for (int v = 0; v <= 30; v++)
            {
                var bytes = new byte[8192];
                random.NextBytes(bytes);
                if (v != 28) versions[v] = store.Put(bytes);
            }
            store.Flush();
            // Step i changes the asset from the version before to version i; step 28 reverts it to version 3.
            Func<int, string> after = i => versions[i == 28 ? 3 : i];
            var states = new List<SceneState>();
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, HindsightFileTests.Grid(5));
                for (int i = 1; i <= 30; i++)
                {
                    SceneStep step = JournalTests.Move(Scene, "o" + (i % 5), i);
                    step.Assets.Add(new AssetChange { guid = "0123456789abcdef0123456789abcdef", path = "Assets/A.asset", before = after(i - 1), after = after(i), metaBefore = "", metaAfter = "" });
                    writer.Write(step);
                }
                writer.Saved(Scene);
                for (int k = 0; k <= 30; k++) states.Add(writer.StateAt(Scene, k, out _).Clone());

                // The cap: steps 1 to 5 go, and of their versions those no step kept names (0, 1, 2 and 4; 5 is step 6's before).
                Assert.AreEqual(5, HindsightHistoryLimits.Enforce(writer, store, root, 25, long.MaxValue));
                foreach (int v in new[] { 0, 1, 2, 4 }) Assert.Throws<FileNotFoundException>(() => store.Get(versions[v]), "version " + v);
                foreach (int v in new[] { 3, 5, 6, 30 }) Assert.DoesNotThrow(() => store.Get(versions[v]), "version " + v);

                // The budget: the oldest steps go until the history is under it, and version 3 stays for step 28.
                HindsightHistoryLimits.HistorySize before = HindsightHistoryLimits.Measure(root);
                long budget = before.Total - 8 * 8192;
                int gone = HindsightHistoryLimits.Enforce(writer, store, root, 25, budget);
                Assert.Greater(gone, 0);
                Assert.LessOrEqual(HindsightHistoryLimits.Measure(root).Total, budget, "under the budget");
                Assert.AreEqual(25 - gone, writer.StepCount(Scene));
                Assert.DoesNotThrow(() => store.Get(versions[3]), "a version a kept step names stays");
                for (int s = 0; s < writer.StepCount(Scene); s++)
                {
                    int i = 5 + gone + s + 1;
                    Assert.DoesNotThrow(() => store.Get(after(i)), "step " + i + "'s version");
                    Assert.DoesNotThrow(() => store.Get(after(i - 1)), "step " + i + "'s version before");
                }
                Assert.Throws<FileNotFoundException>(() => store.Get(versions[5 + gone - 1]), "a version only dropped steps named");
                for (int k = 0; k <= writer.StepCount(Scene); k++) AssertSame(states[5 + gone + k], writer.StateAt(Scene, k, out _), "position " + k);
            }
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

                Assert.IsNull(HindsightHistoryLimits.Warning(size, size.Total * 2, true), "far under the budget");
                StringAssert.Contains("%", HindsightHistoryLimits.Warning(size, size.Total + size.Total / 20, true), "near it");

                Assert.AreEqual(15, writer.StepCount(Scene));
                long payloads = Enumerable.Range(0, 15).Sum(i => (long)writer.RecordAt(Scene, i).CopyPayload().Length);
                Assert.Greater(writer.BytesHeld(Scene), payloads, "the steps and checkpoints held");
                StringAssert.Contains("15 steps", HindsightHistoryLimits.SceneReadout(writer, Scene));
            }
        }

        // ---- Recording: the preference trims the scene once changes settle.

        [UnityTest]
        public IEnumerator RecordingKeepsAScenePastTheCapAtTheCap()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            int savedCap = prefs.maxStepsPerScene;
            bool savedLimit = prefs.limitHistory;
            prefs.limitHistory = true;   // #283 decision 40: the limits are opt-in
            prefs.maxStepsPerScene = 3;
            GameObject cube = null;
            try
            {
                Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                yield return CheckpointTests.WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
                var writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
                string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
                cube = new GameObject("HS273");
                Undo.RegisterCreatedObjectUndo(cube, "Create");
                for (int i = 1; i <= 6; i++)
                {
                    int before = writer.StepCount(sceneId);
                    Undo.IncrementCurrentGroup();
                    Undo.RecordObject(cube.transform, "Move");
                    cube.transform.localPosition = new Vector3(i, 0, 0);
                    yield return CheckpointTests.WaitUntil(() => writer.StepCount(sceneId) > before || writer.StepCount(sceneId) == 3, "a step after move " + i);
                }
                double end = EditorApplication.timeSinceStartup + 20;
                while (writer.StepCount(sceneId) != 3 && EditorApplication.timeSinceStartup < end) yield return null;
                Assert.AreEqual(3, writer.StepCount(sceneId), "the scene keeps its newest 3 steps");
                Assert.AreEqual(3, writer.Position(sceneId));
                AssertSame(CheckpointTests.Live(scene), writer.StateAt(sceneId, 3, out _), "the newest step");
                Assert.IsNotEmpty(writer.StateAt(sceneId, 0, out _).Differences(CheckpointTests.Live(scene), 1), "the first step kept is an older state");
            }
            finally
            {
                prefs.maxStepsPerScene = savedCap;
                prefs.limitHistory = savedLimit;
                HindsightSettings.Save();   // a save during the test kept the cap of 3 for the next run
                if (cube != null) Object.DestroyImmediate(cube);
            }
        }

        // #283 decision 40: the limits are off by default and history is never dropped; only the size warning stays.
        [UnityTest]
        public IEnumerator ByDefaultNoStepIsEverDropped()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            int savedCap = prefs.maxStepsPerScene;
            prefs.maxStepsPerScene = 3;   // a cap that is set but not switched on
            GameObject cube = null;
            try
            {
                Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                yield return CheckpointTests.WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
                var writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
                string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
                cube = new GameObject("HS283");
                Undo.RegisterCreatedObjectUndo(cube, "Create");
                for (int i = 1; i <= 6; i++)
                {
                    int before = writer.StepCount(sceneId);
                    Undo.IncrementCurrentGroup();
                    Undo.RecordObject(cube.transform, "Move");
                    cube.transform.localPosition = new Vector3(i, 0, 0);
                    yield return CheckpointTests.WaitUntil(() => writer.StepCount(sceneId) > before, "a step after move " + i);
                }
                int reached = writer.StepCount(sceneId);
                Assert.Greater(reached, 3);
                double end = EditorApplication.timeSinceStartup + 6;   // long enough for the recorder's settle pass
                while (EditorApplication.timeSinceStartup < end) yield return null;
                Assert.AreEqual(reached, writer.StepCount(sceneId), "no step went: the limits are off");
            }
            finally
            {
                prefs.maxStepsPerScene = savedCap;
                HindsightSettings.Save();
                if (cube != null) Object.DestroyImmediate(cube);
            }
        }

        [Test]
        public void TheSizeWarningOfAnUnlimitedHistoryDoesNotPromiseDrops()
        {
            var size = new HindsightHistoryLimits.HistorySize { Journal = 100 };
            string warning = HindsightHistoryLimits.Warning(size, 100, limited: false);
            StringAssert.Contains("100%", warning);
            StringAssert.DoesNotContain("are deleted", warning, "nothing is dropped, so it does not say steps go");
            StringAssert.Contains("the oldest steps are deleted", HindsightHistoryLimits.Warning(size, 100, limited: true), "with the limits on, the oldest steps go");
        }

        [Test]
        public void TurningTheLimitsOnAppliesThemWithoutWaitingForAStep()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            bool on = prefs.limitHistory;
            int cap = prefs.maxStepsPerScene;
            string journal = Path.Combine(Path.GetTempPath(), "hs287-" + Guid.NewGuid().ToString("N") + ".journal");
            try
            {
                using (var writer = new EngineStepWriter(journal, null, null, _ => null))
                {
                    writer.Baseline("s", CheckpointTests.Grid(5));
                    for (int i = 1; i <= 400; i++) writer.Write(JournalTests.Move("s", "o" + i % 5, i));
                    int all = writer.StepCount("s");
                    prefs.maxStepsPerScene = 200;
                    prefs.limitHistory = false;
                    Assert.AreEqual(0, HindsightHistoryLimits.Apply(writer));
                    Assert.AreEqual(all, writer.StepCount("s"), "with the limits off nothing is dropped");
                    prefs.limitHistory = true;
                    HindsightHistoryLimits.Apply(writer);
                    Assert.AreEqual(200, writer.StepCount("s"), "turned on, the cap applies at the next pass, with no new step");
                }
            }
            finally
            {
                prefs.limitHistory = on;
                prefs.maxStepsPerScene = cap;
                if (File.Exists(journal)) File.Delete(journal);
            }
        }

        private static void AssertSame(SceneState expected, SceneState actual, string what)
        {
            List<string> differences = expected.Differences(actual, 12);
            Assert.IsEmpty(differences, what + " differs:\n" + string.Join("\n", differences));
        }
    }
}
