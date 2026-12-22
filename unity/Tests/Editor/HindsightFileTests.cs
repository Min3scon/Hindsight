using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>Each scene's history in its own .hindsight file next to it (#198): format 5, compact, versioned.</summary>
    public class HindsightFileTests
    {
        // An asset that exists: the baseline policy turns a .hnd step of a missing scene into an asset-deleted marker.
        private static readonly string Scene = AssetDatabase.AssetPathToGUID("Packages/com.hindsight/package.json");
        // A new one for each test: Unity gives a scene made at a deleted one's path the same GUID, and the recycle bin keeps every run's files.
        private string TestFolder;
        private string folder;
        private int savedEvery;

        private string Journal => Path.Combine(folder, "engine.journal");
        private string File5 => Path.Combine(folder, "Level.hindsight");
        private string FileOf(string sceneId) => sceneId == Scene ? File5 : null;
        private EngineStepWriter Open(string oldJournal = null) => new EngineStepWriter(Journal, null, oldJournal, FileOf);
        private EngineStepWriter OpenWithoutFiles() => new EngineStepWriter(Journal, null, null, _ => null);

        [SetUp]
        public void SetUp()
        {
            TestFolder = "Assets/HS198Test" + Guid.NewGuid().ToString("N");
            folder = Path.Combine(Path.GetTempPath(), "hs198-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            Assert.IsNotEmpty(Scene);
            savedEvery = EngineStepWriter.CheckpointEvery;
        }

        [TearDown]
        public void TearDown()
        {
            EngineStepWriter.CheckpointEvery = savedEvery;
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
            if (AssetDatabase.IsValidFolder(TestFolder)) AssetDatabase.DeleteAsset(TestFolder);
        }

        [Test]
        public void ASavedHistoryReloadsAndWalksFromTheFile()
        {
            EngineStepWriter.CheckpointEvery = 100;
            var states = new List<SceneState>();
            List<HistoryRecord> written;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(20));
                for (int i = 1; i <= 250; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 20), i));
                writer.Saved(Scene);
                for (int k = 0; k <= 250; k++) states.Add(writer.StateAt(Scene, k, out _).Clone());
                written = Records(writer, Scene);
            }
            Assert.IsTrue(File.Exists(File5), "saving the scene writes its history next to it");
            using (var journal = new EngineJournal(Journal))
                Assert.AreEqual(0, journal.Read().Count, "the saved steps and checkpoints left the engine journal");
            File.Delete(Journal); // the file alone is the scene's history

            using (EngineStepWriter writer = Open())
            {
                AssertSame(written, Records(writer, Scene));
                CollectionAssert.AreEqual(new[] { 0, 100, 200, 250 }, writer.CheckpointSteps(Scene));
                for (int k = 0; k <= 250; k++) AssertSame(states[k], writer.StateAt(Scene, k, out _), "the state at step " + k);
                for (int i = 251; i <= 260; i++) writer.Write(JournalTests.Move(Scene, "o1", i)); // not saved: journal only
            }
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual(260, writer.StepCount(Scene), "the file's steps, then the journal's since the save");
                writer.Saved(Scene);
            }
            Assert.AreEqual(260, HindsightFile.Read(File5).Steps.Count);
        }

        [Test]
        public void BranchesKeepEveryLineThroughTheFileCompactionAndReopening()
        {
            // #197's branches with #198's file: the file holds the main branch, the journal the rest.
            EngineStepWriter.CheckpointEvery = 10;
            string branch;
            SceneState mainEnd, branchEnd;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(5));
                for (int i = 1; i <= 30; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
                writer.MoveCursor(Scene, writer.BranchOf(Scene), 12);
                for (int i = 31; i <= 35; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                branch = writer.BranchOf(Scene);
                writer.Saved(Scene);
                writer.Compact();
                mainEnd = writer.StateAt(Scene, JournalStepWriter.BranchId, 30, out _).Clone();
                branchEnd = writer.StateAt(Scene, branch, 17, out _).Clone();
            }
            Assert.AreEqual(30, HindsightFile.Read(File5).Steps.Count, "the file holds the main branch");
            using (EngineStepWriter writer = Open())
            {
                CollectionAssert.AreEqual(new[] { JournalStepWriter.BranchId, branch }, writer.BranchesOf(Scene));
                Assert.AreEqual(branch, writer.BranchOf(Scene), "the scene is still on the branch");
                Assert.AreEqual(30, writer.StepCount(Scene, JournalStepWriter.BranchId));
                Assert.AreEqual(17, writer.StepCount(Scene, branch));
                AssertSame(mainEnd, writer.StateAt(Scene, JournalStepWriter.BranchId, 30, out _), "the main branch's end");
                AssertSame(branchEnd, writer.StateAt(Scene, branch, 17, out _), "the branch's end");
                Assert.AreEqual(12, writer.ClearScene(Scene, 5), "the branch's line, all but its last 5");
            }
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual(2, writer.BranchesOf(Scene).Count, "the main branch stays (#311)");
                Assert.AreEqual(18, writer.StepCount(Scene, JournalStepWriter.BranchId), "without the steps it shared with the ones deleted");
                AssertSame(mainEnd, writer.StateAt(Scene, JournalStepWriter.BranchId, 18, out _), "the main branch still ends where it did");
                Assert.AreEqual(5, writer.StepCount(Scene));
                AssertSame(branchEnd, writer.StateAt(Scene, 5, out _), "the kept tail ends where the branch did");
            }
        }

        [Test]
        public void DeletingEarlierStepsKeepsTheOtherBranches([Values(4, 0)] int keepLast)
        {
            string main = JournalStepWriter.BranchId, side;
            SceneState mainEnd, sideEnd;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                for (int i = 1; i <= 10; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                writer.MoveCursor(Scene, main, 3);
                for (int i = 1; i <= 5; i++) writer.Write(JournalTests.Move(Scene, "o2", i));
                side = writer.BranchOf(Scene);
                Assert.AreNotEqual(main, side);
                writer.MoveCursor(Scene, main, 10);
                writer.Saved(Scene);
                mainEnd = writer.StateAt(Scene, main, 10, out _).Clone();
                sideEnd = writer.StateAt(Scene, side, 8, out _).Clone();
                Assert.AreEqual(10 - keepLast, writer.ClearScene(Scene, keepLast));
            }
            using (EngineStepWriter writer = Open())
            {
                CollectionAssert.AreEquivalent(new[] { main, side }, writer.BranchesOf(Scene), "the other branch is still there (#311)");
                Assert.AreEqual(keepLast, writer.StepCount(Scene, main));
                Assert.AreEqual(8, writer.StepCount(Scene, side), "with every step");
                AssertSame(mainEnd, writer.StateAt(Scene, main, keepLast, out _), "the scene's branch ends where it did");
                AssertSame(sideEnd, writer.StateAt(Scene, side, 8, out _), "the other branch ends where it did");
            }
        }

        [Test]
        public void KeepingFewerStepsThanComeAfterTheSceneKeepsWhereItIs()
        {
            string main = JournalStepWriter.BranchId;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                for (int i = 1; i <= 10; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                writer.MoveCursor(Scene, main, 3);
                SceneState now = writer.StateNow(Scene);
                Assert.AreEqual(3, writer.ClearScene(Scene, 2), "only the steps before where the scene is (#314)");
                Assert.AreEqual(7, writer.StepCount(Scene));
                AssertSame(now, writer.StateNow(Scene), "the position is what the scene shows");
            }
        }

        [Test]
        public void ClearingNeverDeletesAHistoryFileThatArrived()
        {
            byte[] theirs;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                writer.Write(JournalTests.Move(Scene, "o1", 1));
                writer.Saved(Scene);
                theirs = File.ReadAllBytes(File5);
                writer.Write(JournalTests.Move(Scene, "o1", 2));
                writer.Saved(Scene);
                File.WriteAllBytes(File5, theirs);
                Assert.Throws<InvalidOperationException>(() => writer.ClearScene(Scene));
                Assert.AreEqual(2, writer.StepCount(Scene), "nothing was cleared");
            }
            CollectionAssert.AreEqual(theirs, File.ReadAllBytes(File5), "the file that arrived is byte for byte as it was");
            using (EngineStepWriter writer = Open()) Assert.AreEqual(1, writer.ClearScene(Scene), "the scene's own file, once read, can go");
            Assert.IsFalse(File.Exists(File5));
        }

        [Test]
        public void StepsNotSavedAtTheLastCloseAreNeverAddedAfterAnotherFilesSteps([Values("a newer version", "a teammate's steps", "the same file")] string which)
        {
            string main = JournalStepWriter.BranchId, other = Path.Combine(folder, "other.journal");
            SceneState mine;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                for (int i = 1; i <= 5; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                writer.Saved(Scene);
            }
            byte[] ours = File.ReadAllBytes(File5), theirs = ours;
            if (which != "the same file")
            {
                if (which == "a teammate's steps") File.Delete(File5);
                using (var writer = new EngineStepWriter(other, null, null, FileOf))
                {
                    if (which == "a teammate's steps") writer.Baseline(Scene, Grid(4));
                    for (int i = 1; i <= 2; i++) writer.Write(JournalTests.Move(Scene, "o2", i));
                    writer.Saved(Scene);
                }
                theirs = File.ReadAllBytes(File5);
                File.WriteAllBytes(File5, ours);
            }
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, writer.StateNow(Scene));
                for (int i = 1; i <= 3; i++) writer.Write(JournalTests.Move(Scene, "o0", i));
                mine = writer.StateNow(Scene);
            }
            File.WriteAllBytes(File5, theirs);
            int inFile = HindsightFile.Read(File5).Steps.Count;
            if (which != "the same file") LogAssert.Expect(LogType.Warning, new Regex("branch of their own"));
            for (int open = 0; open < 2; open++) // the second open reads what the first one kept
                using (EngineStepWriter writer = Open())
                {
                    if (which == "the same file")
                    {
                        Assert.AreEqual(1, writer.BranchesOf(Scene).Count);
                        Assert.AreEqual(8, writer.StepCount(Scene));
                        AssertSame(mine, writer.StateNow(Scene), "the steps go on from the file they came after");
                        continue;
                    }
                    Assert.AreEqual(main, writer.BranchOf(Scene));
                    Assert.AreEqual(inFile, writer.StepCount(Scene), "the file's steps, and none after them");
                    string aside = writer.BranchesOf(Scene).Single(b => b != main);
                    int steps = which == "a newer version" ? 8 : 3;
                    Assert.AreEqual(steps, writer.StepCount(Scene, aside), "this editor's steps are all kept");
                    AssertSame(mine, writer.StateAt(Scene, aside, steps, out _), "and end where they did");
                }
            CollectionAssert.AreEqual(theirs, File.ReadAllBytes(File5));
        }

        [Test]
        [UnityEngine.TestTools.UnityPlatform(RuntimePlatform.WindowsEditor)] // reads the Windows recycle bin
        public void ADeletedScenesHistoryIsInTheRecycleBinAndComesBackWithTheScene()
        {
            CreateTestFolder();
            string scenePath = TestFolder + "/Level.unity", history = TestFolder + "/Level.hindsight", side;
            Assert.IsTrue(EditorSceneManager.SaveScene(EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single), scenePath));
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            string guid = AssetDatabase.AssetPathToGUID(scenePath);
            SceneState end;
            using (var writer = new EngineStepWriter(Journal))
            {
                writer.Baseline(guid, Grid(3));
                for (int i = 1; i <= 5; i++) writer.Write(JournalTests.Move(guid, "o1", i));
                writer.Saved(guid);
                for (int i = 6; i <= 8; i++) writer.Write(JournalTests.Move(guid, "o1", i)); // not in the file yet
                end = writer.StateNow(guid);
                writer.MoveCursor(guid, JournalStepWriter.BranchId, 6);
                writer.Write(JournalTests.Move(guid, "o2", 1));
                side = writer.BranchOf(guid);
            }
            byte[] saved = File.ReadAllBytes(history), scene = File.ReadAllBytes(scenePath), meta = File.ReadAllBytes(scenePath + ".meta");

            Assert.IsTrue(AssetDatabase.DeleteAsset(scenePath));
            Assert.IsFalse(File.Exists(history), "the history goes with its scene");
            using (var writer = new EngineStepWriter(Journal))
            {
                writer.PurgeAssets(new[] { guid });
                writer.Compact();
            }
            Assert.IsFalse(File.Exists(history), "nothing writes a deleted scene's history file again");
            Assert.AreEqual(1, PutBackFromTheRecycleBin(Path.GetFullPath(history)), "the history is in the recycle bin (#310)");
            CollectionAssert.AreEqual(saved, File.ReadAllBytes(history));

            File.WriteAllBytes(scenePath + ".meta", meta);
            File.WriteAllBytes(scenePath, scene);
            AssetDatabase.Refresh();
            Assert.AreEqual(guid, AssetDatabase.AssetPathToGUID(scenePath));
            using (var writer = new EngineStepWriter(Journal))
            {
                CollectionAssert.AreEquivalent(new[] { JournalStepWriter.BranchId, side }, writer.BranchesOf(guid));
                Assert.AreEqual(8, writer.StepCount(guid, JournalStepWriter.BranchId), "the saved steps and the ones after them");
                AssertSame(end, writer.StateAt(guid, JournalStepWriter.BranchId, 8, out _), "the main branch's end");
                Assert.AreEqual(7, writer.StepCount(guid, side));
            }
        }

        /// <summary>A scene in the project with 5 steps in its .hindsight file and 3 after them, deleted while the writer holds it.</summary>
        private string DeletedScene(EngineStepWriter writer, string scenePath, out Action putBack)
        {
            Assert.IsTrue(EditorSceneManager.SaveScene(EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single), scenePath));
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            string guid = AssetDatabase.AssetPathToGUID(scenePath);
            writer.Baseline(guid, Grid(3));
            for (int i = 1; i <= 5; i++) writer.Write(JournalTests.Move(guid, "o1", i));
            writer.Saved(guid);
            for (int i = 6; i <= 8; i++) writer.Write(JournalTests.Move(guid, "o1", i));
            byte[] scene = File.ReadAllBytes(scenePath), meta = File.ReadAllBytes(scenePath + ".meta");
            putBack = () =>
            {
                File.WriteAllBytes(scenePath + ".meta", meta);
                File.WriteAllBytes(scenePath, scene);
                AssetDatabase.Refresh();
                Assert.AreEqual(guid, AssetDatabase.AssetPathToGUID(scenePath));
            };
            Assert.IsTrue(AssetDatabase.DeleteAsset(scenePath));
            writer.PurgeAssets(new[] { guid });
            return guid;
        }

        [Test]
        public void ASceneBackWithoutItsHistoryFileStartsOverAndItsOldStepsAreKeptUntilItIsCleared()
        {
            CreateTestFolder();
            int said = 0;
            void Count(string message, string stack, LogType type) { if (message.Contains("back without its .hindsight file")) said++; }
            Application.logMessageReceived += Count;
            try
            {
                string guid;
                using (var writer = new EngineStepWriter(Journal))
                {
                    guid = DeletedScene(writer, TestFolder + "/Level.unity", out Action putBack);
                    putBack();
                    Assert.AreEqual(0, writer.StepCount(guid), "the scene starts over");
                    writer.Baseline(guid, Grid(3));
                    writer.Write(JournalTests.Move(guid, "o1", 1));
                }
                using (var writer = new EngineStepWriter(Journal))
                {
                    Assert.AreEqual(1, writer.StepCount(guid), "only the new step is the scene's");
                    Assert.AreEqual(3, writer.ReadBack().Count(r => r.SceneId != guid && r.SceneId.StartsWith(guid)), "the steps no file has are kept");
                    writer.Compact();
                    Assert.AreEqual(3, writer.ReadBack().Count(r => r.SceneId != guid && r.SceneId.StartsWith(guid)), "and stay");
                    Assert.AreEqual(1, said, "said once");
                    Assert.AreEqual(4, writer.ClearScene(guid), "clearing the scene takes them too");
                    Assert.IsEmpty(writer.ReadBack());
                }
            }
            finally { Application.logMessageReceived -= Count; }
        }

        /// <summary>Delete a scene, make one in its place, then take the deleted one's history out of the recycle bin over
        /// the new one's: every step of both is still somewhere, and the messages name the places.</summary>
        [Test]
        public void ADeletedScenesHistoryPutBackOverTheNewScenesLosesNeither()
        {
            CreateTestFolder();
            string history = TestFolder + "/Level.hindsight", yours = TestFolder + "/Level (yours).hindsight", guid;
            var said = new List<string>();
            void Hear(string message, string stack, LogType type) => said.Add(message);
            Application.logMessageReceived += Hear;
            try
            {
                using (var writer = new EngineStepWriter(Journal))
                {
                    guid = DeletedScene(writer, TestFolder + "/Level.unity", out Action putBack); // 5 steps in the file, 3 only in the journal
                    putBack(); // a scene at the same path has the same GUID
                    writer.Baseline(guid, Grid(3));
                    writer.Write(JournalTests.Move(guid, "o1", 1));
                    writer.Write(JournalTests.Move(guid, "o1", 2));
                    writer.Saved(guid);
                    File.Delete(history); // "Replace the file in the destination"
                    Assert.AreEqual(1, PutBackFromTheRecycleBin(Path.GetFullPath(history)));
                    byte[] old = File.ReadAllBytes(history);
                    writer.Write(JournalTests.Move(guid, "o1", 3));
                    writer.Saved(guid);
                    CollectionAssert.AreEqual(old, File.ReadAllBytes(history), "the file put back is not overwritten");
                    Assert.IsTrue(File.Exists(yours), "the new scene's history is beside it");
                }
                using (var writer = new EngineStepWriter(Journal))
                {
                    Assert.AreEqual(5, writer.StepCount(guid), "the deleted scene's saved steps are the scene's again");
                    Assert.AreEqual(3, writer.ReadBack().Count(r => r.SceneId.StartsWith(guid + "~")), "its other steps are kept in the journal");
                }
                File.Delete(history);
                File.Move(yours, history); // what the message says to do
                using (var writer = new EngineStepWriter(Journal)) Assert.AreEqual(3, writer.StepCount(guid), "the new scene's steps are all in its file");
                Assert.AreEqual(1, said.Count(m => m.Contains("back without its .hindsight file")), "says where the old steps are");
                Assert.AreEqual(1, said.Count(m => m.Contains("Level (yours).hindsight")), "says where the new steps are");
            }
            finally { Application.logMessageReceived -= Hear; }
        }

        [Test]
        public void ADeletedSceneStillOpenKeepsItsWholeHistoryWhenItIsEditedAndSavedAgain()
        {
            CreateTestFolder();
            string guid;
            SceneState end;
            using (var writer = new EngineStepWriter(Journal))
            {
                guid = DeletedScene(writer, TestFolder + "/Level.unity", out Action putBack);
                writer.Write(JournalTests.Move(guid, "o1", 9));
                putBack(); // Unity saves the open scene to its path again
                writer.Saved(guid);
                Assert.AreEqual(9, writer.StepCount(guid));
                end = writer.StateNow(guid);
            }
            Assert.IsTrue(File.Exists(TestFolder + "/Level.hindsight"), "its history file is written again");
            using (var writer = new EngineStepWriter(Journal))
            {
                Assert.AreEqual(9, writer.StepCount(guid));
                Assert.AreEqual(1, writer.BranchesOf(guid).Count);
                AssertSame(end, writer.StateNow(guid), "its end");
            }
        }

        /// <summary>Puts back only what was deleted from exactly this path (and takes its .meta out); how many files came back.</summary>
        private static int PutBackFromTheRecycleBin(string path)
        {
            int back = 0;
            var infos = new List<string>();
            foreach (string user in Directory.GetDirectories(Path.Combine(Path.GetPathRoot(path), "$Recycle.Bin")))
                try { infos.AddRange(Directory.GetFiles(user, "$I*")); }
                catch (UnauthorizedAccessException) { } // another user's
            foreach (string info in infos)
            {
                string from = System.Text.Encoding.Unicode.GetString(File.ReadAllBytes(info)).TrimEnd('\0'); // its last field is the path
                string data = Path.Combine(Path.GetDirectoryName(info), "$R" + Path.GetFileName(info).Substring(2));
                if (!File.Exists(data)) continue;
                if (from.EndsWith(path + ".meta", StringComparison.OrdinalIgnoreCase)) { File.Delete(data); File.Delete(info); }
                if (!from.EndsWith(path, StringComparison.OrdinalIgnoreCase)) continue;
                File.Move(data, path);
                File.Delete(info);
                back++;
            }
            return back;
        }

        [Test]
        public void OldHistoriesMoveIntoTheSceneFileOnFirstOpenLosslessly()
        {
            EngineStepWriter.CheckpointEvery = 50;
            string old = Path.Combine(folder, "history.hnd");
            var states = new List<SceneState>();
            List<HistoryRecord> before, session;
            using (EngineStepWriter writer = OpenWithoutFiles())
            {
                writer.Baseline(Scene, Grid(10));
                for (int i = 1; i <= 120; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 10), i));
                for (int i = 1; i <= 3; i++) writer.Write(JournalTests.Move("session:x", "p", i));
                for (int k = 0; k <= 120; k++) states.Add(writer.StateAt(Scene, k, out _).Clone());
                before = Records(writer, Scene);
                session = Records(writer, "session:x");
            }
            HistoryRecord onlyOld = JournalStepWriter.ToRecord(JournalTests.Move(Scene, "o1", 121));
            using (var journal = new HistoryJournal(old)) journal.Append(onlyOld);
            before.Add(onlyOld);
            byte[] journalBefore = File.ReadAllBytes(Journal);

            using (EngineStepWriter writer = Open(old))
            {
                Assert.IsFalse(File.Exists(old), "the baseline journal went into the engine journal");
                Assert.IsTrue(File.Exists(File5), "the scene's steps went into its file on first open");
                AssertSame(before, Records(writer, Scene));
                AssertSame(session, Records(writer, "session:x"));
                for (int k = 0; k <= 120; k++) AssertSame(states[k], writer.StateAt(Scene, k, out _), "the state at step " + k);
            }
            AssertSame(before, Records(HindsightFile.Read(File5), Scene));
            using (var journal = new EngineJournal(Journal))
                Assert.AreEqual(3, journal.Read().Count(r => r.Type == EngineJournal.StepRecord), "only the unsaved scene's steps stay in the journal");

            // The editor died after the file was written, before the journal was trimmed: each step is there once.
            File.WriteAllBytes(Journal, journalBefore);
            using (EngineStepWriter writer = Open())
            {
                AssertSame(before, Records(writer, Scene));
                for (int k = 0; k <= 120; k += 7) AssertSame(states[k], writer.StateAt(Scene, k, out _), "the state at step " + k);
            }
        }

        [Test]
        public void ADamagedOrCraftedFileOpensWithAnErrorAndNeverCrashes()
        {
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(5));
                for (int i = 1; i <= 300; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
            }
            byte[] good = File.ReadAllBytes(File5);
            Assert.AreEqual(300, HindsightFile.Read(File5).Steps.Count);

            var cases = new List<(string Name, byte[] Bytes)>
            {
                ("empty", new byte[0]),
                ("magic only", Encoding.ASCII.GetBytes("HSU5")),
                ("a newer file version", With(good, 4, 99)),
                ("cut short", good.Take(good.Length - 7).ToArray()),
                ("one byte more", good.Concat(new byte[] { 0 }).ToArray()),
                ("an index longer than the file", WithInt(good, 5, int.MaxValue - 8)),
                ("a negative index length", WithInt(good, 5, -5)),
                ("random bytes", Random(4096, 7)),
                ("random bytes after the magic", Encoding.ASCII.GetBytes("HSU5").Concat(new byte[] { 1 }).Concat(Random(2048, 8)).ToArray()),
                ("an index claiming a billion steps", Crafted("{\"format\":5,\"file\":1,\"scene\":\"" + Scene + "\",\"steps\":1000000000,\"parts\":[{\"first\":0,\"count\":1000000000,\"len\":4,\"raw\":2000000000,\"crc\":0}],\"checkpoints\":[]}", new byte[4])),
                ("an index that is not JSON", Crafted("{\"format\":5,", new byte[0])),
                ("an index without parts", Crafted("{\"format\":5,\"file\":1,\"scene\":\"" + Scene + "\",\"steps\":3}", new byte[0])),
            };
            for (int at = 0; at < good.Length; at += Math.Max(1, good.Length / 48)) cases.Add(("a byte flipped at " + at, With(good, at, (byte)(good[at] ^ 0x5A))));

            foreach ((string name, byte[] bytes) in cases)
            {
                File.WriteAllBytes(File5, bytes);
                try
                {
                    HindsightFileContents contents = HindsightFile.Read(File5);
                    // A damaged checkpoint is skipped; a damaged step part keeps the steps before it and says so (#182).
                    if (contents.Damage != null) Assert.Less(contents.Steps.Count, 300, name + ": " + contents.Damage);
                    else
                    {
                        Assert.IsTrue(contents.Checkpoints.Any(c => c.Damaged), name + ": read as whole");
                        Assert.AreEqual(300, contents.Steps.Count, name);
                    }
                }
                catch (InvalidDataException) { }
                catch (Exception e) { Assert.Fail(name + ": " + e.GetType().Name + " instead of InvalidDataException: " + e.Message); }
            }

            // The writer reports it, starts the scene afresh in the journal and never overwrites the file it could not read.
            File.WriteAllBytes(File5, cases[3].Bytes);
            LogAssert.Expect(LogType.Error, new Regex("Hindsight could not read the history file"));
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual(0, writer.StepCount(Scene));
                writer.Write(JournalTests.Move(Scene, "o1", 1));
                writer.Saved(Scene);
                Assert.AreEqual(1, writer.StepCount(Scene));
            }
            CollectionAssert.AreEqual(cases[3].Bytes, File.ReadAllBytes(File5), "a file Hindsight could not read is left as it is");

            // The importer shows the error and never throws or rewrites the file.
            CreateTestFolder();
            foreach ((string name, byte[] bytes) in cases.Take(12))
            {
                string path = TestFolder + "/Crafted.hindsight";
                File.WriteAllBytes(path, bytes);
                AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                var asset = AssetDatabase.LoadAssetAtPath<HindsightHistoryAsset>(path);
                Assert.IsNotNull(asset, name + ": imported");
                Assert.IsNotEmpty(asset.error, name + ": the error is shown");
                CollectionAssert.AreEqual(bytes, File.ReadAllBytes(path), name + ": the importer never rewrites the file");
            }
        }

        // ---- Format versions (#181): a save writes only the new steps; a newer file is refused and left alone.

        [Test]
        public void ASaveAfterNewStepsPacksOnlyThoseSteps()
        {
            int total;
            EngineStepWriter.CheckpointEvery = 100;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(5));
                for (int i = 1; i <= 250; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
                int before = writer.StepCount(Scene);
                for (int i = 251; i <= 260; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                HindsightFile.StepsPacked = 0;
                writer.Saved(Scene);
                Assert.AreEqual(writer.StepCount(Scene) - before, HindsightFile.StepsPacked, "a save after N new steps packs N steps");
                Assert.AreEqual(writer.StepCount(Scene), HindsightFile.Read(File5).Steps.Count);
                for (int i = 261; i <= 270; i++) writer.Write(JournalTests.Move(Scene, "o2", i));
                total = writer.StepCount(Scene);
                writer.Saved(Scene);
            }
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual(total, writer.StepCount(Scene), "the file written in three saves holds every step");
                for (int k = 0; k < total; k += 9) Assert.IsNotNull(writer.StateAt(Scene, k, out _), "the state at step " + k);
            }
        }

        [Test]
        public void SavingAfterEveryStepKeepsTheFileSmall()
        {
            const int saves = 300;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(5));
                HindsightFile.StepsPacked = 0;
                for (int i = 1; i <= saves; i++) { writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i)); writer.Saved(Scene); }
            }
            long packed = HindsightFile.StepsPacked;
            string whole = Path.Combine(folder, "Whole.hindsight");
            HindsightFileContents contents = HindsightFile.Read(File5);
            HindsightFile.Write(whole, contents);
            Assert.Less(new FileInfo(File5).Length, new FileInfo(whole).Length * 1.25, "the file saved after every step, against the same history packed at once");
            Assert.Less(packed, saves * 12, "steps packed over " + saves + " saves: the small parts are joined without packing the whole history each time");
        }

        // ---- A file that arrives while the editor is open (a teammate's, git's) is never overwritten (#284).

        [Test]
        public void AFileThatArrivesWhileTheEditorIsOpenIsKeptAndSoIsThisHistory([Values("a newer version", "a teammate's steps")] string which)
        {
            string own = Path.Combine(folder, "Level (yours).hindsight");
            byte[] theirs;
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                writer.Write(JournalTests.Move(Scene, "o1", 1));
                writer.Write(JournalTests.Move(Scene, "o2", 1));
                writer.Saved(Scene);
                theirs = File.ReadAllBytes(File5);
                if (which == "a newer version") theirs[4] = HindsightFile.Version + 1;
                else
                {
                    HindsightFileContents other = HindsightFile.Read(File5);
                    other.Steps.RemoveAt(1);
                    other.Metas.RemoveAt(1);
                    other.Checkpoints.RemoveAll(c => c.Step > 1);
                    theirs = HindsightFile.Build(other);
                }
                File.WriteAllBytes(File5, theirs);

                LogAssert.Expect(LogType.Error, new Regex("changed on disk.*not overwritten.*Level \\(yours\\)\\.hindsight"));
                writer.Write(JournalTests.Move(Scene, "o1", 2));
                writer.Saved(Scene);
                CollectionAssert.AreEqual(theirs, File.ReadAllBytes(File5), "the file that arrived is byte for byte as it was");
                Assert.AreEqual(writer.StepCount(Scene), HindsightFile.Read(own).Steps.Count, "this editor's history is whole in its own file");

                writer.Write(JournalTests.Move(Scene, "o1", 3));
                writer.Saved(Scene); // said once: a second error would fail the test
                CollectionAssert.AreEqual(theirs, File.ReadAllBytes(File5));
                Assert.AreEqual(writer.StepCount(Scene), HindsightFile.Read(own).Steps.Count, "later saves go on in the same own file");

                File.Delete(File5);
                File.Move(own, File5); // the user picks this editor's history
                writer.Write(JournalTests.Move(Scene, "o1", 4));
                writer.Saved(Scene);
                Assert.AreEqual(writer.StepCount(Scene), HindsightFile.Read(File5).Steps.Count, "saves are back in the scene's file");
                Assert.IsFalse(File.Exists(own));
            }
        }

        [Test]
        public void AFileOfASceneThatIsNoLongerThereIsNeverOverwritten()
        {
            string gone = Guid.NewGuid().ToString("N"); // the scene's ID before its .meta file was left behind
            Func<string, string> before = id => id == gone ? File5 : null;
            using (var writer = new EngineStepWriter(Path.Combine(folder, "old.journal"), null, null, before))
            {
                writer.Baseline(gone, Grid(3));
                writer.Write(JournalTests.Move(gone, "o1", 1));
                writer.Write(JournalTests.Move(gone, "o1", 2));
                writer.Saved(gone);
            }
            byte[] old = File.ReadAllBytes(File5);
            var said = new Regex("belongs to a scene with another ID.*\\.meta");
            LogAssert.Expect(LogType.Warning, said);
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                writer.Write(JournalTests.Move(Scene, "o1", 5));
                writer.Saved(Scene);
                CollectionAssert.AreEqual(old, File.ReadAllBytes(File5), "the only copy of the earlier steps is byte for byte as it was");
            }
            LogAssert.Expect(LogType.Warning, said);
            using (EngineStepWriter writer = Open()) Assert.AreEqual(1, writer.StepCount(Scene), "the new steps are in the journal");
            using (var writer = new EngineStepWriter(Path.Combine(folder, "back.journal"), null, null, before))
                Assert.AreEqual(2, writer.StepCount(gone), "with its old .meta file the scene has its history again");
        }

        [Test]
        public void ACopiedScenesTwinFileBecomesItsOwnWhenTheOriginalIsThere()
        {
            string original = Guid.NewGuid().ToString("N"), there = Path.Combine(folder, "Original.hindsight");
            Func<string, string> both = id => id == original ? there : FileOf(id);
            using (var writer = new EngineStepWriter(Journal, null, null, both))
            {
                writer.Baseline(original, Grid(3));
                writer.Write(JournalTests.Move(original, "o1", 1));
                writer.Saved(original);
                File.Copy(there, File5);
                writer.Baseline(Scene, Grid(3));
                writer.Write(JournalTests.Move(Scene, "o1", 5));
                writer.Saved(Scene);
            }
            Assert.AreEqual(Scene, HindsightFile.Read(File5).SceneId, "the copy's file holds the copy's history");
            Assert.AreEqual(original, HindsightFile.Read(there).SceneId);
        }

        [Test]
        public void AfterReopeningTheFileThatArrivedIsTheScenesHistory()
        {
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                writer.Write(JournalTests.Move(Scene, "o2", 1)); // no file is written before the first step
                writer.Saved(Scene);
                byte[] theirs = File.ReadAllBytes(File5);
                for (int i = 1; i <= 5; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                writer.Saved(Scene);
                File.WriteAllBytes(File5, theirs);
                LogAssert.Expect(LogType.Error, new Regex("changed on disk"));
                writer.Write(JournalTests.Move(Scene, "o1", 6));
                writer.Saved(Scene);
            }
            int steps = HindsightFile.Read(File5).Steps.Count;
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual(steps, writer.StepCount(Scene), "the scene's own file is its history again, with none of this editor's steps mixed in");
                Assert.IsNotNull(writer.StateAt(Scene, steps, out _));
            }
        }

        [Test]
        public void AStepChangedSinceTheLastSaveIsNeverTakenFromTheOldFile()
        {
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(5));
                for (int i = 1; i <= 40; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
            }
            HindsightFileContents contents = HindsightFile.Read(File5);
            byte[] changed = (byte[])contents.Steps[3].Clone();
            changed[changed.Length - 1] ^= 0x5A;
            contents.Steps[3] = changed;
            HindsightFile.StepsPacked = 0;
            HindsightFile.Write(File5, contents);
            Assert.AreEqual(contents.Steps.Count, HindsightFile.StepsPacked, "a part whose steps changed is packed again");
            CollectionAssert.AreEqual(changed, HindsightFile.Read(File5).Steps[3], "the file holds the changed step, not the old one");
        }

        [Test]
        public void OnlyThePartsAfterAChangedStepArePackedAgain()
        {
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(5));
                for (int i = 1; i <= 40; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
                for (int i = 41; i <= 50; i++) writer.Write(JournalTests.Move(Scene, "o1", i));
                writer.Saved(Scene); // the file now holds two parts: the first 40 steps, then the next 10
            }
            HindsightFileContents contents = HindsightFile.Read(File5);
            int last = contents.Steps.Count - 1;
            byte[] changed = (byte[])contents.Steps[last].Clone();
            changed[changed.Length - 1] ^= 0x5A;
            contents.Steps[last] = changed;
            HindsightFile.StepsPacked = 0;
            HindsightFile.Write(File5, contents);
            Assert.AreEqual(10, HindsightFile.StepsPacked, "the untouched first part is copied; only the part holding the changed step is packed");
            CollectionAssert.AreEqual(changed, HindsightFile.Read(File5).Steps[last], "the file holds the changed step, not the old one");
        }

        [Test]
        public void ANewerFileVersionOrFormatIsRefusedByNameAndLeftUntouched()
        {
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(5));
                for (int i = 1; i <= 20; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 5), i));
                writer.Saved(Scene);
            }
            byte[] good = File.ReadAllBytes(File5);
            string doc = "{\"format\":6,\"file\":1,\"scene\":\"" + Scene + "\",\"steps\":0,\"codec\":1,\"parts\":[],\"checkpoints\":[]}";
            StringAssert.Contains("newer", Assert.Throws<InvalidDataException>(() => HindsightFile.Read(Crafted(doc, new byte[0]))).Message, "a newer format number");
            StringAssert.Contains("newer", Assert.Throws<InvalidDataException>(() => HindsightFile.Read(With(good, 4, 99))).Message, "a newer file version");

            byte[] newer = With(good, 4, 99);
            File.WriteAllBytes(File5, newer);
            LogAssert.Expect(LogType.Error, new Regex("newer Hindsight"));
            using (EngineStepWriter writer = Open())
            {
                writer.Write(JournalTests.Move(Scene, "o1", 1));
                writer.Saved(Scene);
            }
            CollectionAssert.AreEqual(newer, File.ReadAllBytes(File5), "an older build leaves a newer history file as it is");
        }

        [Test]
        public void MovingRenamingDuplicatingAndDeletingTheSceneTakeItsHistoryAlong()
        {
            CreateTestFolder();
            AssetDatabase.CreateFolder(TestFolder, "Sub");
            string scenePath = TestFolder + "/Level.unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single), scenePath));
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            string guid = AssetDatabase.AssetPathToGUID(scenePath);
            using (var writer = new EngineStepWriter(Journal))
            {
                writer.Baseline(guid, Grid(3));
                for (int i = 1; i <= 5; i++) writer.Write(JournalTests.Move(guid, "o1", i));
                writer.Saved(guid);
            }
            Assert.IsTrue(File.Exists(TestFolder + "/Level.hindsight"), "saving writes the history next to the scene");
            Assert.AreEqual(Path.GetFullPath(TestFolder + "/Level.hindsight"), HindsightFile.PathOfScene(guid));
            var asset = AssetDatabase.LoadAssetAtPath<HindsightHistoryAsset>(TestFolder + "/Level.hindsight");
            Assert.IsNotNull(asset, "the importer shows the file as an asset");
            Assert.IsEmpty(asset.error);
            Assert.AreEqual(guid, asset.sceneId);
            Assert.AreEqual(5, asset.steps);
            Assert.AreEqual(new FileInfo(TestFolder + "/Level.hindsight").Length, asset.bytes);
            Assert.AreEqual(5, asset.preview.Length, "the preview lists the newest steps");

            Assert.IsEmpty(AssetDatabase.MoveAsset(scenePath, TestFolder + "/Sub/Level.unity"));
            Assert.IsTrue(File.Exists(TestFolder + "/Sub/Level.hindsight"), "moving the scene moves its history");
            Assert.IsFalse(File.Exists(TestFolder + "/Level.hindsight"));
            Assert.IsEmpty(AssetDatabase.RenameAsset(TestFolder + "/Sub/Level.unity", "Renamed"));
            Assert.IsTrue(File.Exists(TestFolder + "/Sub/Renamed.hindsight"), "renaming the scene renames its history");
            using (var writer = new EngineStepWriter(Path.Combine(folder, "other.journal")))
                Assert.AreEqual(5, writer.StepCount(guid), "the moved file is still the scene's history");

            Assert.IsTrue(AssetDatabase.CopyAsset(TestFolder + "/Sub/Renamed.unity", TestFolder + "/Twin.unity"));
            string twin = AssetDatabase.AssetPathToGUID(TestFolder + "/Twin.unity");
            File.Copy(TestFolder + "/Sub/Renamed.hindsight", TestFolder + "/Twin.hindsight"); // even with its twin's file beside it
            using (var writer = new EngineStepWriter(Path.Combine(folder, "twin.journal")))
                Assert.AreEqual(0, writer.StepCount(twin), "a copied scene does not share its twin's history");

            Assert.IsTrue(AssetDatabase.DeleteAsset(TestFolder + "/Sub/Renamed.unity"));
            Assert.IsFalse(File.Exists(TestFolder + "/Sub/Renamed.hindsight"), "deleting the scene deletes its history");
        }

        [Test]
        public void DeletingAnAssetRemovesTheStepsThatHoldItFromTheFileAndTheJournal()
        {
            string asset = Guid.NewGuid().ToString("N");
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                writer.Write(JournalTests.Move(Scene, "o1", 1));
                writer.Write(WithAsset(JournalTests.Move(Scene, "o2", 2), asset));
                writer.Saved(Scene);
                writer.Write(WithAsset(JournalTests.Move(Scene, "o2", 3), asset)); // since the save: journal only
                writer.Write(WithAsset(JournalTests.Move("session:y", "p", 1), asset));
                writer.PurgeAssets(new[] { asset });
                Assert.AreEqual(3, writer.StepCount(Scene));
                Assert.AreEqual("asset-deleted", writer.RecordAt(Scene, 1).Kind);
                Assert.AreEqual(0, writer.RecordAt(Scene, 2).CopyPayload().Length);
                Assert.AreEqual("asset-deleted", writer.RecordAt("session:y", 0).Kind);
                Assert.IsNotEmpty(writer.RecordAt(Scene, 0).CopyPayload(), "a step without the asset stays");
                writer.StateAt(Scene, 3, out _); // replay walks over the emptied steps
            }
            Assert.IsFalse(HindsightFile.Read(File5).Steps.Any(s => Encoding.UTF8.GetString(s).Contains("\"after\":\"2\"")), "the file holds no payload of the deleted asset");
            using (var journal = new EngineJournal(Journal))
                foreach (EngineRecord record in journal.Read())
                    if (record.Type == EngineJournal.StepRecord) Assert.AreEqual(0, record.Payload.Length, "the journal holds no payload of the deleted asset");
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual("asset-deleted", writer.RecordAt(Scene, 1).Kind);
                Assert.AreEqual("asset-deleted", writer.RecordAt(Scene, 2).Kind);
            }
        }

        // The review on #173, problem 1 (#219 x #224): the first save after a branch dropped the other branch.
        [Test]
        public void AKeptBranchSurvivesSavingTheScene()
        {
            EngineStepWriter.CheckpointEvery = 2;
            string main, branch;
            var digests = new Dictionary<string, string>();
            using (EngineStepWriter writer = Open())
            {
                writer.Baseline(Scene, Grid(3));
                for (int i = 1; i <= 3; i++) writer.Write(JournalTests.Move(Scene, "o" + i % 3, i));
                main = writer.BranchOf(Scene);
                writer.MoveCursor(Scene, main, 1);
                writer.Write(JournalTests.Move(Scene, "o0", 100)); // editing after a jump back starts a branch
                branch = writer.BranchOf(Scene);
                Assert.AreNotEqual(main, branch);
                writer.MoveCursor(Scene, main, 2);
                writer.Saved(Scene);
                foreach (string b in new[] { main, branch })
                    for (int k = 0; k <= writer.StepCount(Scene, b); k++) digests[b + k] = writer.StateAt(Scene, b, k, out _).Digest();
            }
            using (EngineStepWriter writer = Open())
            {
                CollectionAssert.AreEqual(new[] { main, branch }, writer.BranchesOf(Scene));
                Assert.AreEqual(3, writer.StepCount(Scene, main), "the old future is kept");
                Assert.AreEqual(2, writer.StepCount(Scene, branch));
                Assert.AreEqual(main, writer.BranchOf(Scene), "the position is kept");
                Assert.AreEqual(2, writer.Position(Scene));
                foreach (string b in new[] { main, branch })
                    for (int k = 0; k <= writer.StepCount(Scene, b); k++)
                        Assert.AreEqual(digests[b + k], writer.StateAt(Scene, b, k, out _).Digest(), b + " step " + k);
                writer.MoveCursor(Scene, branch, 2);
                Assert.AreEqual(branch, writer.RecordAt(Scene, 1).BranchId, "a branch's own step keeps its branch");
                writer.Write(JournalTests.Move(Scene, "o1", 200));
                writer.Saved(Scene);
            }
            using (EngineStepWriter writer = Open())
            {
                Assert.AreEqual(3, writer.StepCount(Scene, main), "a second save keeps the other branch too");
                Assert.AreEqual(3, writer.StepCount(Scene, branch));
            }
        }

        [Test]
        public void AKeptBranchSurvivesRewritingTheJournal()
        {
            EngineStepWriter.CheckpointEvery = 2;
            string asset = Guid.NewGuid().ToString("N"), main, branch;
            using (EngineStepWriter writer = OpenWithoutFiles())
            {
                writer.Baseline(Scene, Grid(3));
                for (int i = 1; i <= 3; i++) writer.Write(WithAsset(JournalTests.Move(Scene, "o" + i % 3, i), asset));
                main = writer.BranchOf(Scene);
                writer.MoveCursor(Scene, main, 1);
                writer.Write(JournalTests.Move(Scene, "o0", 100));
                branch = writer.BranchOf(Scene);
                writer.PurgeAssets(new[] { asset }); // no file: the scene's records are rewritten in the journal
                Assert.AreEqual("asset-deleted", writer.RecordAt(Scene, 0).Kind);
                writer.Compact();
            }
            using (EngineStepWriter writer = OpenWithoutFiles())
            {
                CollectionAssert.AreEqual(new[] { main, branch }, writer.BranchesOf(Scene));
                Assert.AreEqual(3, writer.StepCount(Scene, main));
                Assert.AreEqual(2, writer.StepCount(Scene, branch));
                Assert.AreEqual(branch, writer.BranchOf(Scene));
                Assert.AreEqual("asset-deleted", writer.RecordAt(Scene, 0).Kind, "the purge reaches a step the branches share");
                Assert.AreEqual(branch, writer.RecordAt(Scene, 1).BranchId);
                writer.StateAt(Scene, main, 3, out _);
            }
        }

        [Test]
        public void TheFileTakesFarLessThanTheJournalPerThousandSteps()
        {
            EngineStepWriter.CheckpointEvery = 100;
            using (EngineStepWriter writer = OpenWithoutFiles())
            {
                writer.Baseline(Scene, Grid(50));
                for (int i = 1; i <= 1000; i++) writer.Write(JournalTests.Move(Scene, "o" + (i % 50), i));
                writer.Compact();
            }
            long journalBytes = new FileInfo(Journal).Length;
            using (Open()) { } // the first open moves the steps into the file
            long fileBytes = new FileInfo(File5).Length;
            Debug.Log($"#198 size per 1,000 steps: engine journal {journalBytes:N0} B, .hindsight {fileBytes:N0} B ({100.0 * fileBytes / journalBytes:F1}%)");
            Assert.LessOrEqual(fileBytes, journalBytes / 4, "the .hindsight file is at most a quarter of the journal");
            // Measured 65,202 and 65,521 B (unity/README.md, ".hindsight file"); about 3 times that.
            Assert.LessOrEqual(fileBytes, 200000, "bytes per 1,000 steps");
        }

        private static List<HistoryRecord> Records(EngineStepWriter writer, string sceneId)
            => Enumerable.Range(0, writer.StepCount(sceneId)).Select(i => writer.RecordAt(sceneId, i)).ToList();

        private static List<HistoryRecord> Records(HindsightFileContents contents, string sceneId)
            => Enumerable.Range(0, contents.Steps.Count).Select(i => contents.RecordAt(i)).ToList();

        private void CreateTestFolder()
        {
            if (!AssetDatabase.IsValidFolder(TestFolder)) AssetDatabase.CreateFolder("Assets", Path.GetFileName(TestFolder));
        }

        private static SceneStep WithAsset(SceneStep step, string guid)
        {
            step.Objects[0].AssetGuids = new[] { guid };
            return step;
        }

        private static byte[] With(byte[] bytes, int at, byte value)
        {
            byte[] copy = (byte[])bytes.Clone();
            copy[at] = value;
            return copy;
        }

        private static byte[] WithInt(byte[] bytes, int at, int value)
        {
            byte[] copy = (byte[])bytes.Clone();
            BitConverter.GetBytes(value).CopyTo(copy, at);
            return copy;
        }

        private static byte[] Random(int n, int seed)
        {
            var bytes = new byte[n];
            new System.Random(seed).NextBytes(bytes);
            return bytes;
        }

        /// <summary>A file with a well-formed header and index part around <paramref name="doc"/>, then <paramref name="body"/>.</summary>
        private static byte[] Crafted(string doc, byte[] body)
        {
            byte[] index = Format5.BuildIndex(Encoding.UTF8.GetBytes(doc));
            var output = new MemoryStream();
            output.Write(Encoding.ASCII.GetBytes("HSU5"), 0, 4);
            output.WriteByte(1);
            output.Write(BitConverter.GetBytes(index.Length), 0, 4);
            output.Write(index, 0, index.Length);
            output.Write(body, 0, body.Length);
            return output.ToArray();
        }

        internal static SceneState Grid(int n)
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
                CollectionAssert.AreEqual(expected[i].AssetGuids, actual[i].AssetGuids, "assets " + i);
                CollectionAssert.AreEqual(expected[i].CopyPayload(), actual[i].CopyPayload(), "payload " + i);
            }
        }
    }
}
