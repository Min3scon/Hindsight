using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>Two open scenes that hold the same object IDs (#367), a cancelled Play (#370), a case-only rename (#368),
    /// an old journal with a damaged end (#369) and copies of a history file.</summary>
    public class OpenSceneIdTests
    {
        private const string A = "Assets/HsIdA.unity", B = "Assets/HsIdB.unity", Mat = "Assets/HsIdM.mat", Copy = "Assets/HsIdA (yours).hindsight";
        private const string PlayKey = "Hindsight.PlayModeChange";
        private static EngineStepWriter Writer => HindsightSceneCapture.DefaultWriter as EngineStepWriter;

        private static IEnumerator Settle() { for (int i = 0; i < 3; i++) yield return null; HindsightSceneCapture.CommitNow(); }
        private static string Id(Scene scene) => HindsightSceneCapture.GetSceneIdForHistory(scene);
        private static int Count(Scene scene, string name) => scene.GetRootGameObjects().Sum(r => r.GetComponentsInChildren<Transform>(true).Count(t => t.name == name));

        private static Scene Fresh()
        {
            Assert.IsNotNull(Writer, "setup: capture is not recording");
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, A), "setup: save");
            return scene;
        }

        private static GameObject Make(string name)
        {
            var g = new GameObject(name);
            Undo.RegisterCreatedObjectUndo(g, "make " + name);
            Undo.IncrementCurrentGroup();
            return g;
        }

        private static void MoveTo(GameObject g, float x)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(g.transform, "move");
            g.transform.localPosition = new Vector3(x, 0, 0);
        }

        [TearDown]
        public void TearDown()
        {
            if (EditorApplication.isPlaying) return;
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            foreach (string asset in new[] { A, B, Mat, Copy, "Assets/HsIdCase.unity", "Assets/HsIdCase.hindsight" }) AssetDatabase.DeleteAsset(asset);
        }

        [UnityTest]
        public IEnumerator AfterAJumpAndSaveAsAJumpInOneSceneLeavesTheOtherAlone()
        {
            Scene scene = Fresh();
            GameObject a = Make("a");
            yield return Settle();
            int first = Writer.Position(Id(scene));
            MoveTo(a, 1);
            yield return Settle();
            Assert.Greater(Writer.Position(Id(scene)), first, "setup: move not recorded");
            HindsightRestore.Instance.JumpTo(Id(scene), first);
            EditorSceneManager.SaveScene(scene, A);
            EditorSceneManager.SaveScene(scene, B); // Save As: the open scene is B now
            Scene original = EditorSceneManager.OpenScene(A, OpenSceneMode.Additive);
            GameObject other = original.GetRootGameObjects().Single(g => g.name == "a");
            Assert.AreNotSame(a, other, "setup");
            var seen = new List<string>();
            foreach (GameObject g in new[] { a, other })
            {
                MoveTo(g, 2);
                yield return Settle();
                int two = Writer.Position(Id(g.scene));
                MoveTo(g, 3);
                yield return Settle();
                HindsightRestore.Instance.JumpTo(Id(g.scene), two);
                seen.Add("B " + a.transform.localPosition.x + " A " + other.transform.localPosition.x);
            }
            Undo.PerformUndo();
            yield return Settle();
            seen.Add("B " + a.transform.localPosition.x + " A " + other.transform.localPosition.x);
            Assert.AreEqual("B 2 A 0 | B 2 A 2 | B 2 A 3", string.Join(" | ", seen), "after the jump in B, the jump in A, and its Undo");
            // The other scene's object was recorded last, so a table without scenes finds that one.
            MoveTo(a, 4);
            yield return Settle();
            int four = Writer.Position(Id(scene));
            MoveTo(a, 5);
            yield return Settle();
            MoveTo(other, 6);
            yield return Settle();
            HindsightRestore.Instance.JumpTo(Id(scene), four);
            Assert.AreEqual("B 4 A 6", "B " + a.transform.localPosition.x + " A " + other.transform.localPosition.x, "after a jump in B, when A was edited last");
            Assert.AreNotEqual(HindsightSceneCapture.GetObjectIdForHistory(other), HindsightSceneCapture.GetObjectIdForHistory(a));
        }

        [UnityTest]
        public IEnumerator GoingBackAfterAMoveToAnotherSceneNeverLeavesTwoCopiesOrNone([Values("A", "B")] string back, [Values] bool otherClosed)
        {
            Scene from = Fresh();
            GameObject a = Make("a");
            var child = new GameObject("child");
            child.transform.SetParent(a.transform);
            Undo.RegisterCreatedObjectUndo(child, "make child");
            MoveTo(child, 7);
            yield return Settle();
            Scene to = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
            EditorSceneManager.SaveScene(to, B);
            SceneManager.SetActiveScene(to);
            GameObject other = Make("other"); // B has a step to go back to
            yield return Settle();
            string idA = Id(from), idB = Id(to);
            int beforeA = Writer.Position(idA), beforeB = Writer.Position(idB);
            Undo.MoveGameObjectToScene(a, to, "move to B");
            yield return Settle();
            int afterA = Writer.Position(idA), afterB = Writer.Position(idB);
            Assert.AreEqual("0 0 1 1", Count(from, "a") + " " + Count(from, "child") + " " + Count(to, "a") + " " + Count(to, "child"), "setup");
            Assert.AreNotEqual(HindsightSceneCapture.GetObjectIdForHistory(other), HindsightSceneCapture.GetObjectIdForHistory(a), "two objects of B with one ID");
            Assert.Greater(afterA, beforeA, "the move is a step in the scene it left");
            Assert.Greater(afterB, beforeB, "the move is a step in the scene it came to");
            EditorSceneManager.SaveOpenScenes();
            Scene here = back == "A" ? from : to, there = back == "A" ? to : from;
            string id = back == "A" ? idA : idB, closed = there.path;
            int before = back == "A" ? beforeA : beforeB, after = back == "A" ? afterA : afterB;
            if (otherClosed) { SceneManager.SetActiveScene(here); EditorSceneManager.CloseScene(there, true); }
            string Look() => string.Join("; ", new[] { a, child }.Select(g => g == null ? "destroyed" : g.name + " " + g.GetInstanceID() + " in " + g.scene.name + " id "
                + HindsightSceneCapture.GetObjectIdForHistory(g) + " live " + (HindsightSceneCapture.FindLive(g.scene, HindsightSceneCapture.GetObjectIdForHistory(g)) == g)));
            string branch = Writer.BranchOf(id), facts = "\nwas " + Look() + "\nbetween " + string.Join(",", Writer.ObjectsBetween(id, branch, Writer.Position(id), branch, before))
                + "\ntarget " + string.Join(",", Writer.StateAt(id, branch, before, out _).Objects.Keys);
            HindsightRestore.Instance.JumpTo(id, before);
            facts += "\nafter the jump " + Look();
            yield return Settle();
            facts += "\nsettled " + Look();
            string gone = otherClosed ? Count(here, "a") + " " + Count(here, "child") : Count(from, "a") + Count(to, "a") + " " + (Count(from, "child") + Count(to, "child"));
            HindsightRestore.Instance.JumpTo(id, after);
            yield return Settle();
            if (otherClosed) there = EditorSceneManager.OpenScene(closed, OpenSceneMode.Additive);
            else
            {
                Assert.AreEqual(7f, child.transform.localPosition.x, "the same child, with its values" + facts);
                Assert.AreEqual(after, Writer.Position(id), "going forward made a step in the scene jumped in");
                Undo.PerformUndo(); // of the jump forward: the object is where the jump back put it
                yield return Settle();
                Assert.AreEqual("1 1", Count(from, "a") + Count(to, "a") + " " + (Count(from, "child") + Count(to, "child")), "after Undo" + facts);
                Assert.AreEqual(from, a.scene, "after Undo, the object's scene" + facts);
                Undo.PerformRedo();
                yield return Settle();
                Assert.AreEqual(to, a.scene, "after Redo, the object's scene" + facts);
            }
            if (!otherClosed || back == "B") Assert.AreEqual("other", other != null ? other.name : "destroyed", "B's own object" + facts);
            string again = Count(here, "a") + Count(there, "a") + " " + (Count(here, "child") + Count(there, "child"));
            // Decided: a closed scene can't be changed, so each scene follows its own history. Back in A brings the object back
            // while B's file holds it too; back in B leaves none open, as it wasn't there yet.
            Assert.AreEqual((otherClosed && back == "B" ? "0 0" : "1 1") + ", then 1 1", gone + ", then " + again, facts);
        }

        [UnityTest]
        public IEnumerator AnObjectMovedIntoACopyOfItsSceneIsNotTakenForItsTwin([Values("A", "B")] string back)
        {
            Scene from = Fresh();
            GameObject a = Make("a");
            MoveTo(a, 1);
            yield return Settle();
            EditorSceneManager.SaveScene(from, A);
            Assert.IsTrue(EditorSceneManager.SaveScene(from, B, true), "setup: save a copy");
            Assert.AreEqual(A, from.path, "setup: the open scene stays A");
            Scene to = EditorSceneManager.OpenScene(B, OpenSceneMode.Additive);
            GameObject twin = to.GetRootGameObjects().Single();
            Assert.AreEqual(GlobalObjectId.GetGlobalObjectIdSlow(a).targetObjectId, GlobalObjectId.GetGlobalObjectIdSlow(twin).targetObjectId, "setup: the copy's object has the same local ID");
            MoveTo(twin, 2);
            yield return Settle();
            string Look() => "A " + string.Join(",", from.GetRootGameObjects().Select(g => g.transform.localPosition.x).OrderBy(x => x))
                + " B " + string.Join(",", to.GetRootGameObjects().Select(g => g.transform.localPosition.x).OrderBy(x => x));
            string id = back == "A" ? Id(from) : Id(to);
            int before = Writer.Position(id);
            Undo.MoveGameObjectToScene(a, to, "move to the copy");
            yield return Settle();
            int after = Writer.Position(id);
            Assert.Greater(after, before, "the move is a step");
            Assert.AreEqual("A  B 1,2", Look(), "setup: moved");
            string idA = HindsightSceneCapture.GetObjectIdForHistory(a), idTwin = HindsightSceneCapture.GetObjectIdForHistory(twin);
            Assert.AreNotEqual(idTwin, idA, "two objects of B with one ID");
            HindsightRestore.Instance.JumpTo(id, before);
            yield return Settle();
            Assert.AreEqual("A 1 B 2", Look(), "back before the move");
            HindsightRestore.Instance.JumpTo(id, after);
            yield return Settle();
            Assert.AreEqual("A  B 1,2", Look(), "forward again");
            // Saving gives one of the two a new local ID; each keeps its own history when B is opened again.
            EditorSceneManager.SaveOpenScenes();
            EditorSceneManager.CloseScene(to, true);
            to = EditorSceneManager.OpenScene(B, OpenSceneMode.Additive);
            string Reopened(float x) => HindsightSceneCapture.GetObjectIdForHistory(to.GetRootGameObjects().Single(g => g.transform.localPosition.x == x));
            Assert.AreEqual(idA + " " + idTwin, Reopened(1) + " " + Reopened(2), "the moved object's and its twin's history IDs after B was reopened");
        }

        [UnityTest]
        public IEnumerator UndoOfAnEditFromBeforeSaveAsLeavesTheOldScenesPosition()
        {
            Scene scene = Fresh();
            GameObject a = Make("a");
            yield return Settle();
            MoveTo(a, 1);
            yield return Settle();
            string old = Id(scene);
            EditorSceneManager.SaveScene(scene, A);
            int position = Writer.Position(old);
            EditorSceneManager.SaveScene(scene, B);
            yield return Settle();
            Undo.PerformUndo();
            yield return Settle();
            Assert.AreEqual(0f, a.transform.localPosition.x, "setup: nothing was undone");
            Assert.AreEqual(position, Writer.Position(old), "the position of the scene that is no longer open");
        }

        private static readonly List<PlayModeStateChange> changes = new List<PlayModeStateChange>();
        private static void Cancel(PlayModeStateChange change)
        {
            changes.Add(change);
            if (change == PlayModeStateChange.ExitingEditMode) EditorApplication.isPlaying = false;
        }

        [UnityTest]
        public IEnumerator ACancelledPlayLeavesNoPlayModeFlag()
        {
            Assert.IsFalse(SessionState.GetBool(PlayKey, false), "setup");
            changes.Clear();
            EditorApplication.playModeStateChanged += Cancel;
            EditorApplication.isPlaying = true;
            for (int i = 0; i < 10; i++) yield return null;
            EditorApplication.playModeStateChanged -= Cancel;
            bool playing = EditorApplication.isPlayingOrWillChangePlaymode, stuck = SessionState.GetBool(PlayKey, false);
            SessionState.SetBool(PlayKey, false);
            Assert.IsFalse(playing, "setup: Play was not cancelled");
            Assert.IsFalse(stuck, "the flag stays set, so scene steps are dropped until the next Play; Unity sent " + string.Join(", ", changes));
        }

        [UnityTest]
        public IEnumerator ACaseOnlyRenameTakesTheHistoryAlong()
        {
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.SaveScene(scene, "Assets/hsidcase.unity");
            Make("a");
            yield return Settle();
            EditorSceneManager.SaveScene(scene);
            Assert.IsTrue(File.Exists("Assets/hsidcase.hindsight"), "setup: no history file");
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.Refresh();
            Assert.That(AssetDatabase.RenameAsset("Assets/hsidcase.unity", "HsIdCase"), Is.Empty, "setup");
            string[] names = Directory.GetFiles("Assets").Select(Path.GetFileName).ToArray();
            Assert.That(names, Does.Contain("HsIdCase.unity"), "setup: the scene was not renamed on disk");
            Assert.That(names, Does.Contain("HsIdCase.hindsight"), "the history kept the old name; a case-sensitive disk does not find it");
        }

        // What NTFS leaves when the power goes between growing a file and writing it: zeros, or part of a record and zeros.
        [TestCase(0)] [TestCase(12)] [TestCase(40)]
        public void AnOldJournalThatEndsInZerosKeepsEveryRecordBeforeThem(int written)
        {
            string dir = Path.Combine(Path.GetTempPath(), "hs-ids-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(dir);
            var warnings = new List<string>();
            void Log(string text, string stack, LogType type) { if (type == LogType.Warning) warnings.Add(text); }
            Application.logMessageReceived += Log;
            try
            {
                string old = Path.Combine(dir, "history.hnd"), journal = Path.Combine(dir, "engine.journal");
                long three = 0;
                using (var j = new HistoryJournal(old))
                    for (int i = 0; i < 4; i++)
                    {
                        if (i == 3) three = j.ReadPage().NextOffset;
                        j.Append(new HistoryRecord(Guid.NewGuid(), DateTime.UtcNow.Ticks, "probe", "main", "object-state-changed", 1, Encoding.UTF8.GetBytes("{}"), new string[0]));
                    }
                byte[] bytes = File.ReadAllBytes(old);
                Array.Clear(bytes, (int)three + written, bytes.Length - (int)three - written);
                File.WriteAllBytes(old, bytes);
                for (int open = 0; open < 2; open++)
                    using (var w = new EngineStepWriter(journal, null, old, _ => null))
                        Assert.AreEqual(3, w.TotalSteps, "steps after opening it " + (open + 1) + " times");
                Assert.AreEqual(1, warnings.Count, string.Join("\n", warnings));
                CollectionAssert.AreEqual(bytes, File.ReadAllBytes(old + ".damaged"), "the damaged journal is kept");
            }
            finally { Application.logMessageReceived -= Log; Directory.Delete(dir, true); }
        }

        [UnityTest]
        public IEnumerator ADeletedAssetIsRemovedFromACopyOfTheHistoryFileToo()
        {
            Scene scene = Fresh();
            AssetDatabase.CreateAsset(new Material(Shader.Find("Hidden/InternalErrorShader")), Mat);
            Undo.AddComponent<MeshRenderer>(Make("a")).sharedMaterial = AssetDatabase.LoadAssetAtPath<Material>(Mat);
            yield return Settle();
            EditorSceneManager.SaveScene(scene, A);
            string file = Path.ChangeExtension(A, ".hindsight");
            File.Copy(file, Copy, true);
            string guid = AssetDatabase.AssetPathToGUID(Mat);
            int steps = HindsightFile.Read(Copy).Steps.Count;
            Assert.IsTrue(Holds(Copy, guid), "setup: the copy holds the asset");
            HindsightSceneCapture.PurgeAssets(new[] { guid });
            Assert.IsFalse(Holds(file, guid), "the scene's own file");
            Assert.IsFalse(Holds(Copy, guid), "the copy");
            Assert.AreEqual(steps, HindsightFile.Read(Copy).Steps.Count, "the copy keeps its steps");
        }

        private static bool Holds(string file, string guid) => HindsightFile.Read(file).Steps.Any(s => Encoding.UTF8.GetString(s).Contains(guid));
    }
}
