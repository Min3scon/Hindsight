using System;
using System.Collections;
using System.Collections.Generic;
using System.Text;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEditor.SceneTemplate;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>#178 on the engine journal and #219's branches: one step per Unity Undo group, named after it; Unity's
    /// undo and redo move the scene's position (IHistoryJumps) and never record a step; a step after undo starts a
    /// branch and keeps the undone one. Also two recorder bugs found by #183: untitled scenes sharing one ID, and a
    /// scene made again at a deleted scene's path losing its history.</summary>
    public class UndoRedoTests
    {
        private const double TimeoutSeconds = 20;
        private const double QuietSeconds = 1.0;
        private const string Folder = "Assets/HS_UndoRedoTests";
        private static readonly string[] StepKinds = { "object-created", "object-deleted", "transform-changed", "object-state-changed" };
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;
        private int start;      // the scene's steps before the test's own (its scene-created step, #183)
        private static IHistoryJumps Jumps => HindsightRestore.Instance;

        [Serializable] private class Payload { public string name; }

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            bool closed = false; // the recorder takes a change for a part of the last Undo until two delayCalls later; the test before may have ended there
            EditorApplication.delayCall += () => EditorApplication.delayCall += () => closed = true;
            yield return WaitUntil(() => closed, "the last Undo to be over");
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            start = Jumps.Length(HindsightSceneCapture.GetSceneIdForHistory(scene));
            captured.Clear();
            HindsightSceneCapture.RecordCaptured += OnCaptured;
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            HindsightSceneCapture.RecordCaptured -= OnCaptured;
            if (AssetDatabase.IsValidFolder(Folder))
            {
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                AssetDatabase.DeleteAsset(Folder);
            }
            yield return null;
        }

        [UnityTest]
        public IEnumerator StepIsNamedAfterItsUndoGroup()
        {
            var go = new GameObject("HS_Named");
            yield return Quiet();
            captured.Clear();
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName("Nudge HS_Named");
            Undo.RecordObject(go.transform, "Nudge");
            go.transform.localPosition = new Vector3(1, 0, 0);
            yield return Quiet();
            Assert.AreEqual(1, Steps().Count, Kinds());
            Assert.AreEqual("Nudge HS_Named", NameOf(Steps()[0]));
        }

        [UnityTest]
        public IEnumerator UndoAndRedoMoveTheCursorWithoutSteps()
        {
            GameObject go = null;
            yield return OneEdit("HS_Cursor", g => go = g, 2);
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            AssertAt(sceneId, 2, 2);
            captured.Clear();

            Undo.PerformUndo();
            Assert.AreEqual(0, go.transform.localPosition.x);
            yield return Quiet();
            Assert.AreEqual(0, Steps().Count, "undo records no step: " + Kinds());
            AssertAt(sceneId, 2, 1);

            Undo.PerformRedo();
            Assert.AreEqual(2, go.transform.localPosition.x);
            yield return Quiet();
            Assert.AreEqual(0, Steps().Count, "redo records no step: " + Kinds());
            AssertAt(sceneId, 2, 2);
        }

        [UnityTest]
        public IEnumerator UndoThenCreateThenUndoAndRedoTheCreation()
        {
            Undo.IncrementCurrentGroup();
            var go = new GameObject("HS_Made");
            Undo.RegisterCreatedObjectUndo(go, "Create HS_Made");
            yield return Quiet();
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            AssertAt(sceneId, 1, 1);
            Undo.PerformUndo();
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Made"));
            AssertAt(sceneId, 1, 0);
            Undo.PerformRedo();
            yield return Quiet();
            Assert.IsNotNull(GameObject.Find("HS_Made"));
            AssertAt(sceneId, 1, 1);
            Assert.AreEqual(1, Steps().Count, "only the creation: " + Kinds());
        }

        [UnityTest]
        public IEnumerator AStepAfterUndoStartsABranchAndKeepsTheUndoneOne()
        {
            GameObject go = null;
            yield return OneEdit("HS_Branch", g => go = g, 2);
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Undo.PerformUndo();
            yield return Quiet();
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName("Lift");
            Undo.RecordObject(go.transform, "Lift");
            go.transform.localPosition = new Vector3(0, 5, 0);
            yield return Quiet();
            AssertAt(sceneId, 2, 2);
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                Assert.AreEqual("Lift", NameOf(history.ReadAt(start + 1)), "the created step, then the new one");
            // #219: the undone move is not dropped; it stays on the branch the new step left.
            IReadOnlyList<string> branches = Jumps.Branches(sceneId);
            Assert.AreEqual(2, branches.Count, "the step after undo starts a branch");
            string old = branches[0] == Jumps.Branch(sceneId) ? branches[1] : branches[0];
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            Assert.AreEqual(start + 2, writer.StepCount(sceneId, old), "the undone move is kept on the old branch");
            Jumps.JumpTo(sceneId, start + 2, old);
            Assert.AreEqual(2, go.transform.localPosition.x, "restoring the old branch brings the undone move back");
            Assert.AreEqual(0, go.transform.localPosition.y);
        }

        [UnityTest]
        public IEnumerator NestedGroupsAreOneStepEachAndUndoOneAtATime()
        {
            var a = new GameObject("HS_OuterA");
            var b = new GameObject("HS_InnerB");
            yield return Quiet();
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            captured.Clear();
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName("Outer");
            Undo.RecordObject(a.transform, "Outer");
            a.transform.localPosition = new Vector3(1, 0, 0);
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName("Inner");
            Undo.RecordObject(b.transform, "Inner");
            b.transform.localPosition = new Vector3(2, 0, 0);
            yield return Quiet();
            CollectionAssert.AreEqual(new[] { "Outer", "Inner" }, Steps().ConvertAll(NameOf), Kinds());
            int count = Count(sceneId) - start;

            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(0, b.transform.localPosition.x);
            Assert.AreEqual(1, a.transform.localPosition.x);
            AssertAt(sceneId, count, count - 1);
            Undo.PerformUndo();
            yield return Quiet();
            AssertAt(sceneId, count, count - 2);
            Undo.PerformRedo();
            Undo.PerformRedo();
            yield return Quiet();
            AssertAt(sceneId, count, count);
            Assert.AreEqual(2, Steps().Count, "no step for undo or redo: " + Kinds());
        }

        [UnityTest]
        public IEnumerator CollapsedGroupIsUndoneAndRedoneWhole()
        {
            var a = new GameObject("HS_CollapseA");
            var b = new GameObject("HS_CollapseB");
            yield return Quiet();
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int before = Count(sceneId) - start;
            captured.Clear();
            Undo.IncrementCurrentGroup();
            int group = Undo.GetCurrentGroup();
            Undo.SetCurrentGroupName("Arrange");
            Undo.RecordObject(a.transform, "a");
            a.transform.localPosition = new Vector3(3, 0, 0);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(b.transform, "b");
            b.transform.localPosition = new Vector3(4, 0, 0);
            Undo.CollapseUndoOperations(group);
            yield return Quiet();
            int count = Count(sceneId) - start;
            Assert.Greater(count, before);
            Assert.AreEqual("Arrange", NameOf(Steps()[0]));

            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(0, a.transform.localPosition.x);
            Assert.AreEqual(0, b.transform.localPosition.x);
            AssertAt(sceneId, count, before);
            Undo.PerformRedo();
            yield return Quiet();
            Assert.AreEqual(4, b.transform.localPosition.x);
            AssertAt(sceneId, count, count);
            Assert.AreEqual(count - before, Steps().Count, "no step for undo or redo: " + Kinds());
        }

        [UnityTest]
        public IEnumerator UndoWhilePreviewingEndsThePreviewAndMovesTheCursor()
        {
            GameObject go = null;
            yield return OneEdit("HS_Preview", g => go = g, 2);
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, start), "preview opens");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to reach the scene's first step");
            Undo.PerformUndo();
            Assert.IsFalse(HindsightTimelineReplay.IsPreviewing, "the preview closes: the scene it showed changed");
            yield return Quiet();
            Assert.AreEqual(0, go.transform.localPosition.x);
            AssertAt(sceneId, 2, 1);
            Assert.AreEqual(0, Steps().Count, Kinds());

            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, start + 2), "preview opens again");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to reach step 2");
            Transform shown = Array.Find(StageUtility.GetCurrentStageHandle().FindComponentsOfType<Transform>(), t => t.name == "HS_Preview");
            Assert.IsNotNull(shown, "the object in the preview");
            Assert.AreEqual(2, shown.localPosition.x, "the preview starts where the scene is (the cursor) and replays the undone move");
            HindsightTimelineReplay.EndPreview();
        }

        [UnityTest]
        public IEnumerator UndoAndRedoAfterADomainReloadMoveTheCursor()
        {
            yield return OneEdit("HS_Reload", _ => { }, 2);
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start after the reload");
            yield return Quiet();
            // Fields and locals don't survive the reload; the scene and its objects do.
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());
            start = Jumps.Length(sceneId) - 2;
            AssertAt(sceneId, 2, 2);
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(0, GameObject.Find("HS_Reload").transform.localPosition.x);
            AssertAt(sceneId, 2, 1);
            Undo.PerformRedo();
            yield return Quiet();
            AssertAt(sceneId, 2, 2);
        }

        [UnityTest]
        public IEnumerator EachUntitledSceneHasItsOwnIdUntilItsFirstSave()
        {
            // Unity keeps one untitled scene open at a time, so the second replaces the first.
            string other = HindsightSceneCapture.GetSceneIdForHistory(scene);
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            string first = HindsightSceneCapture.GetSceneIdForHistory(scene);
            StringAssert.StartsWith("session:", first);
            Assert.AreNotEqual(other, first, "two untitled scenes, two timelines");
            Assert.AreEqual(first, HindsightSceneCapture.GetSceneIdForHistory(scene), "stable");

            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HS_UndoRedoTests");
            string atSave = null;
            EditorSceneManager.SceneSavingCallback saving = (s, path) => atSave = HindsightSceneCapture.GetSceneIdForHistory(s);
            EditorSceneManager.sceneSaving += saving;
            try { Assert.IsTrue(EditorSceneManager.SaveScene(scene, Folder + "/Titled.unity")); }
            finally { EditorSceneManager.sceneSaving -= saving; }
            Assert.AreEqual(first, atSave, "the save names the untitled scene's own ID (its history moves from there, #522)");
            Assert.AreEqual(AssetDatabase.AssetPathToGUID(Folder + "/Titled.unity"), HindsightSceneCapture.GetSceneIdForHistory(scene));
            yield return null;
        }

        [UnityTest]
        public IEnumerator SceneMadeAgainAtADeletedScenesPathKeepsItsNewHistory()
        {
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HS_UndoRedoTests");
            string path = Folder + "/Again.unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));
            string guid = AssetDatabase.AssetPathToGUID(path);
            yield return Quiet();
            yield return MakeObject("HS_Old");
            yield return WaitUntil(() => Kinds(guid).Contains("object-created"), "the first scene's step");

            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            Assert.IsTrue(AssetDatabase.DeleteAsset(path));
            yield return WaitUntil(() => Count(guid) == 0, "the deleted scene's history to go");

            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));
            if (AssetDatabase.AssetPathToGUID(path) != guid) Assert.Inconclusive("Unity gave the new scene a new GUID; nothing to check.");
            yield return Quiet();
            yield return MakeObject("HS_New");
            yield return WaitUntil(() => Kinds(guid).Contains("object-created"), "the new scene's step (the deleted scene's GUID must not remove it)");
            CollectionAssert.AreEqual(new[] { "scene-created", "object-created" }, Kinds(guid), "the new scene's steps only");
        }

        // ---- The first save and Save As (#522).

        private static List<Guid> Ids(string sceneId)
        {
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
            {
                var ids = new List<Guid>();
                for (int i = 0; i < history.Count; i++) ids.Add(history.ReadAt(i).Id);
                return ids;
            }
        }

        /// <summary>The journal as it is on disk now, as after a kill, opened by a new writer.</summary>
        private static void AfterAKill(Action<EngineStepWriter> look)
        {
            string copy = System.IO.Path.Combine(System.IO.Path.GetTempPath(), "hs-" + Guid.NewGuid().ToString("N") + ".journal");
            using (var from = new System.IO.FileStream(HindsightSceneCapture.EngineJournalPath, System.IO.FileMode.Open, System.IO.FileAccess.Read, System.IO.FileShare.ReadWrite | System.IO.FileShare.Delete))
            using (var to = System.IO.File.Create(copy)) from.CopyTo(to);
            try { using (var writer = new EngineStepWriter(copy, null, null)) look(writer); }
            finally { System.IO.File.Delete(copy); }
        }

        /// <summary>A new untitled scene whose steps are counted from its first one.</summary>
        private IEnumerator NewUntitled()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            start = 0;
            yield return Quiet();
        }

        private static void SetRecording(HindsightPreferences prefs, bool on)
        {
            prefs.recordingEnabled = on;
            HindsightSettings.Save();
        }

        private string SaveAs(string name)
        {
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HS_UndoRedoTests");
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, Folder + "/" + name + ".unity"));
            return HindsightSceneCapture.GetSceneIdForHistory(scene);
        }

        [UnityTest]
        public IEnumerator TheFirstSaveKeepsEveryStepAndUndoGoesOn()
        {
            yield return NewUntitled();
            string untitled = HindsightSceneCapture.GetSceneIdForHistory(scene);
            for (int i = 0; i < 5; i++) yield return MakeObject("HS_First" + i);
            yield return Quiet();
            List<Guid> before = Ids(untitled);
            List<string> kinds = Kinds(untitled);
            Assert.GreaterOrEqual(before.Count, 5);

            string saved = SaveAs("First");
            Assert.AreNotEqual(untitled, saved);
            CollectionAssert.AreEqual(before, Ids(saved), "every step from before, in order, and no step for the save");
            CollectionAssert.AreEqual(kinds, Kinds(saved));
            Assert.AreEqual(0, Count(untitled), "the history moved: it is not stored twice");
            AfterAKill(w => Assert.AreEqual(before.Count, w.StepCount(saved), "after a kill right after the save"));
            AssertTheFileAloneKnows(saved, before.Count, "HS_First0");

            Undo.PerformUndo();
            yield return Quiet();
            AssertAt(saved, before.Count, before.Count - 1);
            Undo.PerformRedo();
            yield return Quiet();
            AssertAt(saved, before.Count, before.Count);
            yield return MakeObject("HS_AfterSave");
            yield return Quiet();
            Assert.AreEqual(before.Count + 1, Count(saved), "the next change is one step, no catch-up");
        }

        [UnityTest]
        public IEnumerator TheFirstSaveOfASceneFromATemplateKeepsEveryStep()
        {
            yield return NewUntitled();
            SaveAs("Source");
            SceneTemplateAsset template = SceneTemplateService.CreateTemplateFromScene(AssetDatabase.LoadAssetAtPath<SceneAsset>(Folder + "/Source.unity"), Folder + "/T.scenetemplate");
            scene = SceneTemplateService.Instantiate(template, false).scene;
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Template" + i);
            yield return Quiet();
            List<Guid> before = Ids(HindsightSceneCapture.GetSceneIdForHistory(scene));
            Assert.AreEqual(4, before.Count, "the scene made and three objects");

            SaveAs("FromTemplate");
            yield return Quiet();
            scene = SceneManager.GetActiveScene(); // Unity 6000.0 opens it again by itself (a scene closed, a scene opened); 6000.7 keeps it open
            List<Guid> after = Ids(HindsightSceneCapture.GetSceneIdForHistory(scene));
            Assert.GreaterOrEqual(after.Count, before.Count);
            CollectionAssert.AreEqual(before, after.GetRange(0, before.Count));
        }

        [UnityTest]
        public IEnumerator TheFirstSaveKeepsTheBranchAndAnUndoBeforeIt()
        {
            yield return NewUntitled();
            string untitled = HindsightSceneCapture.GetSceneIdForHistory(scene);
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Line" + i);
            yield return Quiet();
            Undo.PerformUndo();
            yield return Quiet();
            yield return MakeObject("HS_Other");
            yield return MakeObject("HS_Undone");
            yield return Quiet();
            Undo.PerformUndo();
            yield return Quiet();
            int count = Count(untitled), branches = 0;
            AfterAKill(w => branches = w.BranchesOf(untitled).Count);
            Assert.AreEqual(2, branches, "the test made a branch");

            string saved = SaveAs("Branched");
            AssertAt(saved, count, count - 1);
            AfterAKill(w =>
            {
                Assert.AreEqual(2, w.BranchesOf(saved).Count, "both branches");
                Assert.AreEqual(count - 1, w.Position(saved), "still behind the undone step");
            });
        }

        [UnityTest]
        public IEnumerator TheFirstSaveAfterGoingBackKeepsThePositionAndTheStepsAhead()
        {
            yield return NewUntitled();
            string untitled = HindsightSceneCapture.GetSceneIdForHistory(scene);
            for (int i = 0; i < 4; i++) yield return MakeObject("HS_Back" + i);
            List<Guid> before = Ids(untitled);
            Jumps.JumpTo(untitled, before.Count - 2);
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Back2"), "the test went back");

            string saved = SaveAs("Back");
            yield return Quiet();
            AssertAt(saved, before.Count, before.Count - 2);
            Jumps.JumpTo(saved, before.Count);
            yield return Quiet();
            for (int i = 0; i < 4; i++) Assert.IsNotNull(GameObject.Find("HS_Back" + i), "forward again: HS_Back" + i);
            CollectionAssert.AreEqual(before, Ids(saved), "no step for the jumps or the save");
        }

        [UnityTest]
        public IEnumerator ADomainReloadAfterTheFirstSaveKeepsEveryStepAndUndo()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Reloaded" + i);
            SessionState.SetInt("HS_StepsBeforeSave", Count(HindsightSceneCapture.GetSceneIdForHistory(scene)));
            SaveAs("Reloaded");
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start after the reload");
            yield return Quiet();
            // Fields and locals don't survive the reload.
            int count = SessionState.GetInt("HS_StepsBeforeSave", -1);
            string saved = HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());
            start = 0;
            AssertAt(saved, count, count);
            Undo.PerformUndo();
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Reloaded2"));
            AssertAt(saved, count, count - 1);
        }

        [UnityTest]
        public IEnumerator TheFirstSaveKeepsTheObjectsHistoryWhenTheSceneIsClosedAndOpenedAgain()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Again" + i);
            string recorded = HindsightSceneCapture.GetObjectIdForHistory(GameObject.Find("HS_Again1"));
            List<Guid> before = Ids(HindsightSceneCapture.GetSceneIdForHistory(scene));
            string saved = SaveAs("Again");
            HindsightSceneCapture.WhileStopped(() => // as closing Unity: the journal is read from disk again, the objects are new instances
            {
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                scene = EditorSceneManager.OpenScene(Folder + "/Again.unity", OpenSceneMode.Single);
                return 0;
            });
            yield return Quiet();
            CollectionAssert.AreEqual(before, Ids(saved), "the same steps, and no catch-up step for objects it doesn't know");
            Assert.AreEqual(recorded, HindsightSceneCapture.GetObjectIdForHistory(GameObject.Find("HS_Again1")), "the object is still the one in the steps");
            Jumps.JumpTo(saved, before.Count - 1);
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Again2"), "the step that made it is taken back");
            Assert.IsNotNull(GameObject.Find("HS_Again1"));
        }

        /// <summary>Save As: the new scene has all the steps so far, under step IDs of its own.</summary>
        private static void AssertACopy(string from, string copy, List<Guid> steps)
        {
            Assert.AreEqual(steps.Count, Count(copy), "the new scene has the history so far");
            CollectionAssert.AreEqual(Kinds(from).GetRange(0, steps.Count), Kinds(copy));
            CollectionAssert.IsEmpty(Ids(copy).FindAll(steps.Contains), "the copy's steps have IDs of their own");
        }

        /// <summary>The branches of a scene after a restart, each as its step IDs, read with the scene's own file.</summary>
        private static List<List<Guid>> LinesAfterARestart(string sceneId)
        {
            var lines = new List<List<Guid>>();
            AfterAKill(w =>
            {
                foreach (string branch in w.BranchesOf(sceneId))
                {
                    w.MoveCursor(sceneId, branch, w.StepCount(sceneId, branch));
                    var line = new List<Guid>();
                    for (int i = 0; i < w.StepCount(sceneId); i++) line.Add(w.RecordAt(sceneId, i).Id);
                    lines.Add(line);
                }
            });
            return lines;
        }

        [UnityTest]
        public IEnumerator AJumpInTheCopyLeavesTheOpenOriginalAlone([Values(false, true)] bool twoQuickSaves)
        {
            yield return NewUntitled();
            for (int i = 0; i < 4; i++) yield return MakeObject("HS_Both" + i);
            SaveAs("Original");
            if (!twoQuickSaves) yield return Quiet();
            SaveAs("Copy");
            yield return Quiet();
            Scene original = EditorSceneManager.OpenScene(Folder + "/Original.unity", OpenSceneMode.Additive);
            yield return Quiet();
            Jumps.JumpTo(HindsightSceneCapture.GetSceneIdForHistory(scene), 2);
            yield return Quiet();
            Assert.AreEqual(4, original.rootCount, "the original is not the scene the jump was in");
            int left = scene.rootCount;
            Assert.Less(left, 4, "the copy went back");
            Jumps.JumpTo(HindsightSceneCapture.GetSceneIdForHistory(original), 3);
            yield return Quiet();
            Assert.AreEqual(left, scene.rootCount, "the copy is not the scene the second jump was in");
            Assert.AreEqual(left + 1, original.rootCount, "the original went back, one step less far");
        }

        [UnityTest]
        public IEnumerator TheCopySavedBackOverItsOriginalKeepsBothHistories()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Old" + i);
            string original = SaveAs("BackOver");
            SaveAs("BackOverCopy");
            yield return MakeObject("HS_InTheCopy");
            SaveAs("BackOverCopy");
            scene = EditorSceneManager.OpenScene(Folder + "/BackOver.unity");
            yield return MakeObject("HS_InTheOriginal");
            SaveAs("BackOver");
            List<Guid> own = Ids(original);
            scene = EditorSceneManager.OpenScene(Folder + "/BackOverCopy.unity");
            yield return Quiet();
            int copied = Count(HindsightSceneCapture.GetSceneIdForHistory(scene));
            Assert.AreEqual(original, SaveAs("BackOver"));

            for (int round = 0; round < 2; round++) // the second one after the next rewrite of the journal
            {
                List<List<Guid>> lines = LinesAfterARestart(original);
                Assert.IsTrue(lines.Exists(line => line.Count >= own.Count && line.GetRange(0, own.Count).TrueForAll(own.Contains)), "every step of the scene saved over");
                Assert.IsTrue(lines.Exists(line => line.Count >= copied && !line.Exists(own.Contains)), "every step of the scene saved over it");
                yield return MakeObject("HS_Later" + round);
                SaveAs("BackOver");
            }
        }

        [UnityTest]
        public IEnumerator ASaveOverASceneWhoseHistoryFileIsReadOnlyKeepsBothApartAndRecords()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Locked" + i);
            string target = SaveAs("Locked");
            string file = Folder + "/Locked.hindsight";
            System.IO.File.SetAttributes(file, System.IO.FileAttributes.ReadOnly);
            try
            {
                yield return NewUntitled();
                List<Guid> own = Ids(target); // with the step that closed it
                yield return MakeObject("HS_Over0");
                yield return MakeObject("HS_Over1");
                List<Guid> over = Ids(HindsightSceneCapture.GetSceneIdForHistory(scene));
                LogAssert.Expect(LogType.Warning, new System.Text.RegularExpressions.Regex("could not write the history file"));
                Assert.AreEqual(target, SaveAs("Locked"));
                List<List<Guid>> lines = LinesAfterARestart(target);
                Assert.IsTrue(lines.Exists(line => string.Join(",", line) == string.Join(",", over)), "the new scene's steps are one line");
                Assert.IsTrue(lines.Exists(line => string.Join(",", line) == string.Join(",", own)), "the steps of the scene saved over are another");
                yield return MakeObject("HS_StillRecording");
                Assert.AreEqual(over.Count + 1, Count(target), "recording goes on");
            }
            finally { System.IO.File.SetAttributes(file, System.IO.FileAttributes.Normal); }
        }

        // Another program holds the history file during the save (a sync, a scanner): its line is there once it can be read again.
        [UnityTest]
        public IEnumerator ASaveOverASceneWhoseHistoryFileIsLockedKeepsItsLine()
        {
            yield return NewUntitled();
            for (int i = 0; i < 2; i++) yield return MakeObject("HS_Shut" + i);
            string target = SaveAs("Shut");
            Guid first = Ids(target)[0];
            WithJournal(1, path =>
            {
                LogAssert.ignoreFailingMessages = true; // the file can't be read
                try
                {
                    using (System.IO.File.Open(Folder + "/Shut.hindsight", System.IO.FileMode.Open, System.IO.FileAccess.Read, System.IO.FileShare.None))
                    using (var w = new EngineStepWriter(path, null, null)) w.Continue("a", target, true, null);
                }
                finally { LogAssert.ignoreFailingMessages = false; }
                using (var w = new EngineStepWriter(path, null, null))
                    Assert.IsTrue(w.BranchesOf(target).Exists(branch =>
                    {
                        w.MoveCursor(target, branch, w.StepCount(target, branch));
                        return w.StepCount(target) > 0 && w.RecordAt(target, 0).Id == first;
                    }), "the line of the scene saved over");
            });
        }

        [UnityTest]
        public IEnumerator TheFirstSaveOfOneOfTwoOpenScenesKeepsBothHistories()
        {
            string first = SaveAs("Left");
            yield return MakeObject("HS_Left");
            List<Guid> left = Ids(first);
            Scene right = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
            SceneManager.SetActiveScene(right);
            yield return Quiet();
            yield return MakeObject("HS_Right0");
            yield return MakeObject("HS_Right1");
            List<Guid> before = Ids(HindsightSceneCapture.GetSceneIdForHistory(right));
            Assert.GreaterOrEqual(before.Count, 2);

            Assert.IsTrue(EditorSceneManager.SaveScene(right, Folder + "/Right.unity"));
            CollectionAssert.AreEqual(before, Ids(HindsightSceneCapture.GetSceneIdForHistory(right)));
            CollectionAssert.AreEqual(left, Ids(first), "the other open scene is untouched");
        }

        [UnityTest]
        public IEnumerator TheFirstSaveAndSaveAsWithRecordOffKeepEveryStep()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Off" + i);
            List<Guid> before = Ids(HindsightSceneCapture.GetSceneIdForHistory(scene));
            HindsightPreferences prefs = HindsightSettings.Preferences;
            string saved, second;
            try
            {
                SetRecording(prefs, false);
                saved = SaveAs("Off");
                // Unity may be closed before Record goes on again, so it must be on disk now.
                AfterAKill(w => Assert.AreEqual(before.Count, w.StepCount(saved), "the first save"));
                second = SaveAs("OffTwo");
                AfterAKill(w => Assert.AreEqual(before.Count, w.StepCount(second), "Save As"));
            }
            finally { SetRecording(prefs, true); }
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start again");
            yield return Quiet();
            AssertACopy(saved, second, before);
            CollectionAssert.AreEqual(before, Ids(saved));
        }

        [UnityTest]
        public IEnumerator TheFirstSaveWhileAPastStepIsPreviewedKeepsEveryStep()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Seen" + i);
            List<Guid> before = Ids(HindsightSceneCapture.GetSceneIdForHistory(scene));
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, 1), "preview opens");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle");
            string saved = SaveAs("Seen");
            HindsightTimelineReplay.EndPreview();
            yield return Quiet();
            CollectionAssert.AreEqual(before, Ids(saved));
            yield return MakeObject("HS_AfterSeen");
            Assert.AreEqual(before.Count + 1, Count(saved));
        }

        [UnityTest]
        public IEnumerator SaveAsGivesBothScenesTheHistoryAndThenEachItsOwn()
        {
            string first = SaveAs("One");
            yield return MakeObject("HS_Shared");
            yield return Quiet();
            List<Guid> shared = Ids(first);
            string second = SaveAs("Two");
            Assert.AreNotEqual(first, second);
            AssertACopy(first, second, shared);
            yield return MakeObject("HS_OnlyInTwo");
            yield return Quiet();
            Assert.AreEqual(shared.Count + 1, Count(second));
            CollectionAssert.AreEqual(shared, Ids(first), "the old scene keeps its own");

            // Saved over the first scene: every step of it is in the line saved over it, so that line alone holds them all.
            List<string> had = Walk(first), copied = Origins(first)[0];
            Assert.AreEqual(1, had.Count);
            string over = SaveAs("One");
            Assert.AreEqual(first, over);
            Assert.AreEqual(shared.Count + 1, Count(over));
            List<List<string>> held = Origins(over);
            Assert.AreEqual(1, held.Count, "one line");
            CollectionAssert.AreEqual(copied, held[0].GetRange(0, copied.Count), "the steps of the scene saved over are still there");
            StringAssert.StartsWith(had[0] + " ", Walk(over)[0] + " ", "and so is the scene at each of them");

            // Worked on after the copy was made, the first scene has a step the second doesn't: then its line stays, as a branch.
            yield return MakeObject("HS_OnlyInOne");
            scene = EditorSceneManager.OpenScene(Folder + "/Two.unity");
            over = SaveAs("One");
            yield return Quiet();
            List<string> both = Walk(over);
            Assert.AreEqual(2, both.Count, "the step only the scene saved over has is still there");
            Assert.IsTrue(both.Exists(line => line.EndsWith("OnlyInOne+OnlyInTwo+Shared", StringComparison.Ordinal)), string.Join(" | ", both));
        }

        // ---- Helpers.

        /// <summary>As closing Unity and opening the scene again: the journal is read from disk, the objects are new instances.</summary>
        /// <summary>Every branch after a restart as the objects of the scene at each step, a state said once.</summary>
        private static List<string> Walk(string sceneId)
        {
            var lines = new List<string>();
            AfterAKill(w =>
            {
                foreach (string branch in w.BranchesOf(sceneId))
                {
                    var states = new List<string>();
                    for (int i = 0; i <= w.StepCount(sceneId, branch); i++)
                    {
                        var names = new List<string>();
                        foreach (RecordedObject o in w.StateAt(sceneId, branch, i, out _).Objects.Values) names.Add(o.State.name.Replace("HS_", string.Empty));
                        names.Sort(StringComparer.Ordinal);
                        string state = string.Join("+", names);
                        if (states.Count == 0 || states[states.Count - 1] != state) states.Add(state);
                    }
                    lines.Add(string.Join(" ", states).Trim());
                }
            });
            lines.Sort(StringComparer.Ordinal);
            return lines;
        }

        /// <summary>The steps of every line after a restart, each as the step it is a copy of, without the openings and closings
        /// of the scene: every opening adds one, whatever is saved over what.</summary>
        private static List<List<string>> Origins(string sceneId)
        {
            var lines = new List<List<string>>();
            string copy = System.IO.Path.Combine(System.IO.Path.GetTempPath(), "hs-" + Guid.NewGuid().ToString("N") + ".journal");
            var origins = new Dictionary<string, string>();
            void Read(string meta)
            {
                System.Text.RegularExpressions.Match id = IdField.Match(meta), origin = OriginField.Match(meta);
                if (id.Success) origins[id.Groups[1].Value] = origin.Success ? origin.Groups[1].Value : id.Groups[1].Value;
            }
            string file = HindsightFile.PathOfScene(sceneId); // the saved steps are there, not in the journal
            if (file != null && System.IO.File.Exists(file)) HindsightFile.Read(file).Metas.ForEach(Read);
            using (var from = new System.IO.FileStream(HindsightSceneCapture.EngineJournalPath, System.IO.FileMode.Open, System.IO.FileAccess.Read, System.IO.FileShare.ReadWrite | System.IO.FileShare.Delete))
            using (var to = System.IO.File.Create(copy)) from.CopyTo(to);
            try
            {
                using (var journal = new EngineJournal(copy))
                    foreach (EngineRecord r in journal.Read())
                        if (r.Type == EngineJournal.StepRecord) Read(Encoding.UTF8.GetString(r.Header));
            }
            finally { System.IO.File.Delete(copy); }
            AfterAKill(w =>
            {
                foreach (string branch in w.BranchesOf(sceneId))
                {
                    w.MoveCursor(sceneId, branch, w.StepCount(sceneId, branch));
                    var line = new List<string>();
                    for (int i = 0; i < w.StepCount(sceneId); i++)
                    {
                        HistoryRecord step = w.RecordAt(sceneId, i);
                        string id = step.Id.ToString("N");
                        if (step.Kind != HindsightSceneEvents.Opened && step.Kind != HindsightSceneEvents.Closed) line.Add(origins.TryGetValue(id, out string own) ? own : id);
                    }
                    lines.Add(line);
                }
            });
            return lines;
        }

        private static int Total(string sceneId)
        {
            int total = 0;
            foreach (List<string> line in Origins(sceneId)) total += line.Count;
            return total;
        }

        /// <summary>A row of the table in the pull request: steps and lines of the scene, seconds for the save, size of the journal.</summary>
        private int Row(string what, Func<string> save)
        {
            var watch = System.Diagnostics.Stopwatch.StartNew();
            string id = save();
            watch.Stop();
            int total = Total(id);
            TestContext.WriteLine(what + ": steps " + total + ", lines " + Origins(id).Count + ", " + watch.ElapsedMilliseconds + " ms, journal " + new System.IO.FileInfo(HindsightSceneCapture.EngineJournalPath).Length + " bytes");
            return total;
        }

        private string OpenAndSaveOver(string open, string over)
        {
            scene = EditorSceneManager.OpenScene(Folder + "/" + open + ".unity");
            return SaveAs(over);
        }

        [UnityTest]
        public IEnumerator TwoScenesSavedOverEachOtherInTurnDontGrow()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_T" + i);
            int steps = Total(SaveAs("TurnA"));
            SaveAs("TurnB");
            var after = new List<int>();
            for (int save = 0; save < 10; save++)
            {
                after.Add(Row("two in turn, save " + (save + 1), () => OpenAndSaveOver(save % 2 == 0 ? "TurnA" : "TurnB", save % 2 == 0 ? "TurnB" : "TurnA")));
                yield return Quiet();
            }
            Assert.IsTrue(after.TrueForAll(total => total == steps), steps + " steps, and after each save " + string.Join(" ", after));
        }

        [UnityTest]
        public IEnumerator TheSameBackupAfterEachEditHoldsEachStepOnce()
        {
            yield return NewUntitled();
            yield return MakeObject("HS_E");
            SaveAs("Evening");
            List<int> own = new List<int>(), backup = new List<int>();
            for (int day = 0; day < 10; day++)
            {
                scene = EditorSceneManager.OpenScene(Folder + "/Evening.unity");
                yield return MakeObject("HS_E" + day);
                own.Add(Total(SaveAs("Evening")));
                backup.Add(Row("same backup, day " + day, () => SaveAs("EveningBackup")));
                yield return Quiet();
            }
            CollectionAssert.AreEqual(own, backup, "the scene's steps each day " + string.Join(" ", own) + ", its backup's " + string.Join(" ", backup));
        }

        [UnityTest]
        public IEnumerator BothScenesWorkedOnBetweenAllSavesLoseNothing()
        {
            yield return NewUntitled();
            yield return MakeObject("HS_W");
            SaveAs("WorkA");
            SaveAs("WorkB");
            string id = null;
            for (int save = 0; save < 10; save++)
            {
                string open = save % 2 == 0 ? "WorkA" : "WorkB", over = save % 2 == 0 ? "WorkB" : "WorkA";
                foreach (string name in new[] { over, open })
                {
                    scene = EditorSceneManager.OpenScene(Folder + "/" + name + ".unity");
                    yield return MakeObject("HS_" + name + save);
                    SaveAs(name);
                }
                Row("both edited, save " + (save + 1), () => id = SaveAs(over));
                yield return Quiet();
                string all = string.Join(" ", Walk(id));
                for (int i = 0; i <= save; i++)
                    foreach (string name in new[] { "WorkA", "WorkB" }) StringAssert.Contains(name + i, all, "after save " + (save + 1));
            }
        }

        [Test]
        public void ASceneThatWasOnlyOpenedStaysWhenItIsSavedOver() => WithJournal(4, path =>
        {
            using (var w = new EngineStepWriter(path))
            {
                w.Baseline("b", w.StateAt("a", 1, out _));
                w.Write(HindsightSceneEvents.Step(HindsightSceneEvents.Opened, "b", "b", "b.unity"));
                w.Continue("a", "b", false, new FreshIds("a", "b"));
                CollectionAssert.AreEqual(new[] { 4, 1 }, Lines(w, "b"), "no step says what it held, but its checkpoint does");
            }
        });

        [Test]
        public void AStateWithoutAnyStepStaysWhenItsSceneIsSavedOver() => WithJournal(4, path =>
        {
            byte[] held;
            using (var w = new EngineStepWriter(path))
            {
                w.Baseline("b", w.StateAt("a", 3, out _)); // as after clearing the history of the open scene
                CollectionAssert.AreEqual(new[] { 0 }, Lines(w, "b"));
                held = w.StateAt("b", 0, out _).ToBytes();
                for (int save = 0; save < 6; save++)
                {
                    string from = save % 2 == 0 ? "a" : "b", to = save % 2 == 0 ? "b" : "a";
                    w.Continue(from, to, false, new FreshIds(from, to));
                    CollectionAssert.AreEqual(new[] { 4, 0 }, Lines(w, to), "the state is held, once, save " + save);
                }
            }
            using (var w = new EngineStepWriter(path))
            {
                string branch = w.BranchesOf("b").Find(b => w.StepCount("b", b) == 0);
                Assert.IsNotNull(branch, "and it is there after a restart");
                Assert.AreEqual(FreshIds.Without(held), FreshIds.Without(w.StateAt("b", branch, 0, out _).ToBytes()));
            }
        });

        [UnityTest]
        public IEnumerator TwoScenesWorkedOnDifferentlyKeepBothLinesHoweverOftenTheyAreSavedOverEachOther([Values(false, true)] bool commonBeginning)
        {
            yield return NewUntitled();
            for (int i = 0; i < 2; i++) yield return MakeObject("HS_C" + i);
            SaveAs("BothA");
            if (commonBeginning) SaveAs("BothB");
            else
            {
                yield return NewUntitled();
                yield return MakeObject("HS_D");
            }
            yield return MakeObject("HS_Y");
            SaveAs("BothB");
            scene = EditorSceneManager.OpenScene(Folder + "/BothA.unity");
            yield return MakeObject("HS_X");
            SaveAs("BothA");
            var both = new List<string> { "C0 C0+C1 C0+C1+X", commonBeginning ? "C0 C0+C1 C0+C1+Y" : "D D+Y" };
            string id = null;
            for (int save = 0; save < 6; save++)
            {
                id = OpenAndSaveOver(save % 2 == 0 ? "BothA" : "BothB", save % 2 == 0 ? "BothB" : "BothA");
                yield return Quiet();
                CollectionAssert.AreEqual(both, Walk(id), "after save " + (save + 1));
            }
            // A jump into the other line, to a step behind its beginning, and to its end.
            foreach (string branch in Jumps.Branches(id))
            {
                int end = 0;
                AfterAKill(w => end = w.StepCount(id, branch));
                foreach (int step in new[] { end - 1, end })
                {
                    Jumps.JumpTo(id, step, branch);
                    yield return Quiet();
                    var want = new List<string>();
                    AfterAKill(w => { foreach (RecordedObject o in w.StateAt(id, branch, step, out _).Objects.Values) want.Add(o.State.name); });
                    var got = new List<string>();
                    foreach (GameObject root in scene.GetRootGameObjects()) got.Add(root.name);
                    CollectionAssert.AreEquivalent(want, got, "the scene at step " + step + " of " + branch);
                }
            }
        }

        [UnityTest]
        public IEnumerator UndoOverAJumpMadeBeforeSaveAsGoesBackInTheCopy()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Z" + i);
            string id = SaveAs("JumpThenSaveAs");
            Jumps.JumpTo(id, Jumps.Length(id) - 1);
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Z2"));
            string copy = SaveAs("JumpThenSaveAsCopy");
            int steps = Jumps.Length(copy), lines = Jumps.Branches(copy).Count;
            Undo.PerformUndo();
            yield return Quiet();
            Assert.IsNotNull(GameObject.Find("HS_Z2"), "the undo takes the jump back");
            Assert.AreEqual(lines, Jumps.Branches(copy).Count, "the undo starts no branch");
            Assert.AreEqual(steps, Jumps.Length(copy), "the undo is no step");
            Assert.AreEqual(steps, Jumps.Position(copy), "the copy is where it was before the jump");
        }

        private static readonly System.Text.RegularExpressions.Regex OriginField = new System.Text.RegularExpressions.Regex(",\"origin\":\"([0-9a-f]*)\"");
        private static readonly System.Text.RegularExpressions.Regex IdField = new System.Text.RegularExpressions.Regex("\"id\":\"([0-9a-f]*)\"");

        /// <summary>A journal with <paramref name="count"/> steps in scene a, for <paramref name="look"/>; deleted after.</summary>
        private void WithJournal(int count, Action<string> look)
        {
            string path = System.IO.Path.Combine(System.IO.Path.GetTempPath(), "hs-" + Guid.NewGuid().ToString("N") + ".journal");
            Func<GameObject, string> idOf = go => "session-object:" + Hash128.Compute(go.name);
            SceneState without = SceneState.Read(scene, idOf);
            new GameObject("HS_Journal");
            SceneState with = SceneState.Read(scene, idOf);
            try
            {
                using (var w = new EngineStepWriter(path))
                {
                    w.Baseline("a", without);
                    for (int i = 0; i < count; i++)
                    {
                        SceneStep step = i % 2 == 0 ? without.StepTo(with, "a", "Step " + i) : with.StepTo(without, "a", "Step " + i);
                        step.UtcTicks = DateTime.UtcNow.Ticks;
                        w.Write(step);
                    }
                }
                look(path);
            }
            finally { foreach (string left in System.IO.Directory.GetFiles(System.IO.Path.GetTempPath(), System.IO.Path.GetFileName(path) + "*")) System.IO.File.Delete(left); }
        }

        private static List<int> Lines(EngineStepWriter w, string sceneId) => w.BranchesOf(sceneId).ConvertAll(b => w.StepCount(sceneId, b));

        [Test]
        public void AStepEmptiedOnOneSideOnlyIsNeverTheReasonToDropTheOther([Values("a", "b")] string emptied) => WithJournal(4, path =>
        {
            string purged = path + ".purged", mixed = path + ".mixed";
            using (var w = new EngineStepWriter(path)) w.Continue("a", "b", false, new FreshIds("a", "b"));
            System.IO.File.Copy(path, purged);
            using (var w = new EngineStepWriter(purged)) w.PurgeAssets(new[] { Guid.NewGuid().ToString("N") });
            int empty = 0;
            using (var from = new EngineJournal(path)) using (var after = new EngineJournal(purged)) using (var to = new EngineJournal(mixed))
                foreach (string id in new[] { "a", "b" })
                    foreach (EngineRecord r in (id == emptied ? after : from).Read())
                        if (Encoding.UTF8.GetString(r.Header).Contains("\"scene\":\"" + id + "\""))
                        {
                            to.Append(r.Type, r.Header, r.Payload);
                            if (r.Type == EngineJournal.StepRecord && r.Payload.Length == 0) empty++;
                        }
            Assert.AreEqual(4, empty, "the purge emptied one side");
            using (var w = new EngineStepWriter(mixed))
            {
                w.Continue("a", "b", false, new FreshIds("a", "b"));
                CollectionAssert.AreEqual(emptied == "a" ? new[] { 4, 4 } : new[] { 4 }, Lines(w, "b"));
            }
        });

        [Test]
        public void CopiesFromBeforeStepsHadOriginsStayAndThenDontGrow() => WithJournal(4, path =>
        {
            string old = path + ".old";
            using (var w = new EngineStepWriter(path)) w.Continue("a", "b", false, new FreshIds("a", "b"));
            using (var from = new EngineJournal(path)) using (var to = new EngineJournal(old))
                foreach (EngineRecord r in from.Read()) to.Append(r.Type, Encoding.UTF8.GetBytes(OriginField.Replace(Encoding.UTF8.GetString(r.Header), string.Empty)), r.Payload);
            using (var w = new EngineStepWriter(old))
                for (int save = 0; save < 4; save++)
                {
                    w.Continue("a", "b", false, new FreshIds("a", "b"));
                    CollectionAssert.AreEqual(new[] { 4, 4 }, Lines(w, "b"), "save " + (save + 1));
                }
        });

        [Test]
        public void ALongHistorySavedOverAndOverStaysAsLongAndAsBig() => WithJournal(2003, path =>
        {
            long first = 0;
            using (var w = new EngineStepWriter(path))
                for (int save = 0; save < 10; save++)
                {
                    string from = save % 2 == 0 ? "a" : "b", to = save % 2 == 0 ? "b" : "a";
                    var watch = System.Diagnostics.Stopwatch.StartNew();
                    w.Continue(from, to, false, new FreshIds(from, to));
                    long size = new System.IO.FileInfo(path).Length;
                    TestContext.WriteLine("save " + (save + 1) + ": " + watch.ElapsedMilliseconds + " ms, journal " + size + " bytes, lines " + string.Join(" ", Lines(w, to)));
                    if (save == 0) first = size;
                    CollectionAssert.AreEqual(new[] { 2003 }, Lines(w, to));
                    Assert.Less(size, first * 1.1, "the journal's size after save " + (save + 1));
                }
        });

        private void Reopen(string name) => HindsightSceneCapture.WhileStopped(() =>
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            scene = EditorSceneManager.OpenScene(Folder + "/" + name + ".unity", OpenSceneMode.Single);
            return 0;
        });

        /// <summary>On another PC there is only the scene with its .hindsight file, no journal: it must hold every step and
        /// which object each recorded ID belongs to.</summary>
        private static void AssertTheFileAloneKnows(string sceneId, int steps, params string[] names)
        {
            string empty = System.IO.Path.Combine(System.IO.Path.GetTempPath(), "hs-" + Guid.NewGuid().ToString("N") + ".journal");
            try
            {
                using (var elsewhere = new EngineStepWriter(empty, null, null))
                {
                    Assert.AreEqual(steps, elsewhere.StepCount(sceneId), "the scene's own file holds every step");
                    foreach (string name in names)
                    {
                        GameObject gameObject = GameObject.Find(name);
                        string own = GlobalObjectId.GetGlobalObjectIdSlow(gameObject).ToString();
                        Assert.AreEqual(HindsightSceneCapture.GetObjectIdForHistory(gameObject), elsewhere.AliasOf(own) ?? own, name + " is the one in the steps, by the file alone");
                    }
                }
            }
            finally { System.IO.File.Delete(empty); }
        }

        private static int Named(string name)
        {
            int count = 0;
            foreach (GameObject root in SceneManager.GetActiveScene().GetRootGameObjects()) if (root.name == name) count++;
            return count;
        }

        // Redo makes an object again and the save after it gives it a new ID in the scene file (#522).
        [UnityTest]
        public IEnumerator ObjectsMadeAgainByRedoAreStillTheOnesInTheStepsAfterASaveAndReopening([Values(false, true)] bool saveAs)
        {
            yield return NewUntitled();
            for (int i = 0; i < 4; i++) yield return MakeObject("HS_Redone" + i);
            string id = SaveAs("Redone");
            yield return Quiet();
            if (saveAs) { id = SaveAs("RedoneCopy"); yield return Quiet(); }
            int steps = Count(id);
            for (int i = 0; i < 2; i++) { Undo.PerformUndo(); yield return Quiet(); }
            for (int i = 0; i < 2; i++) { Undo.PerformRedo(); yield return Quiet(); }
            SaveAs(saveAs ? "RedoneCopy" : "Redone");
            yield return Quiet();
            AssertTheFileAloneKnows(id, steps, "HS_Redone0", "HS_Redone1", "HS_Redone2", "HS_Redone3");
            Reopen(saveAs ? "RedoneCopy" : "Redone");
            yield return Quiet();
            Jumps.JumpTo(id, steps - 2);
            yield return Quiet();
            Assert.AreEqual(0, Named("HS_Redone2") + Named("HS_Redone3"), "the steps that made them are taken back");
            Jumps.JumpTo(id, steps);
            yield return Quiet();
            for (int i = 0; i < 4; i++) Assert.AreEqual(1, Named("HS_Redone" + i), "HS_Redone" + i + " is there once");
        }

        // The recorder's memory is empty after a script reload, Unity's redo is not.
        [UnityTest]
        public IEnumerator ObjectsMadeAgainByRedoAfterAScriptReloadAreStillTheOnesInTheSteps([Values(false, true)] bool saved)
        {
            yield return NewUntitled();
            for (int i = 0; i < 4; i++) yield return MakeObject("HS_Reload" + i);
            if (saved) { SaveAs("Reload"); yield return Quiet(); }
            SessionState.SetInt("HS_UndoRedoTests.Steps", Count(HindsightSceneCapture.GetSceneIdForHistory(scene)));
            for (int i = 0; i < 2; i++) { Undo.PerformUndo(); yield return Quiet(); }

            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload(); // fields and locals from before are gone
            scene = SceneManager.GetActiveScene();
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start again");
            for (int i = 0; i < 2; i++) { Undo.PerformRedo(); yield return Quiet(); }
            Assert.AreEqual(4, scene.rootCount, "Unity's redo made both again");
            SaveAs("Reload");
            yield return Quiet();
            Reopen("Reload");
            yield return Quiet();
            int steps = SessionState.GetInt("HS_UndoRedoTests.Steps", 0);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Jumps.JumpTo(id, steps - 2);
            yield return Quiet();
            Assert.AreEqual(0, Named("HS_Reload2") + Named("HS_Reload3"), "the steps that made them are taken back");
            Jumps.JumpTo(id, steps);
            yield return Quiet();
            for (int i = 0; i < 4; i++) Assert.AreEqual(1, Named("HS_Reload" + i), "HS_Reload" + i + " is there once");
        }

        private sealed class Other : ScriptableObject { public int value; }

        // Between the steps Unity's undo has entries of its own (a selection change), and it reports the undos and redos
        // of one update together, after the last one (#522).
        [UnityTest]
        public IEnumerator UndosAndRedosInOneUpdateMakeNoStepAndLoseNone([Values("", "new", "over")] string save, [Values(1, 2, 3, 5)] int times)
        {
            if (save == "over")
            {
                yield return NewUntitled();
                yield return MakeObject("HS_QuickOther");
                SaveAs("QuickB");
                yield return Quiet();
            }
            yield return NewUntitled();
            var other = ScriptableObject.CreateInstance<Other>();
            for (int i = 0; i < 3; i++)
            {
                yield return MakeObject("HS_Quick" + i);
                if (i == 0) SaveAs("QuickA");
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(other, "Selection Change");
                other.value++;
                yield return Quiet();
            }
            string id = save == "" ? HindsightSceneCapture.GetSceneIdForHistory(scene) : SaveAs(save == "new" ? "QuickC" : "QuickB");
            yield return Quiet();
            string steps = string.Join(",", Ids(id));
            int total = Jumps.Length(id);
            var wrong = new List<string>();
            for (int i = 0; i < times; i++) Undo.PerformUndo();
            yield return Quiet();
            Look("after undo", total - times / 2);
            for (int i = 0; i < times; i++) Undo.PerformRedo();
            yield return Quiet();
            Look("after redo", total);
            for (int step = total - 2; step <= total; step++)
            {
                Jumps.JumpTo(id, step);
                yield return Quiet();
                Look("click " + step, step);
            }
            UnityEngine.Object.DestroyImmediate(other);
            Assert.IsEmpty(wrong, string.Join("; ", wrong));

            void Look(string when, int position)
            {
                if (Jumps.Position(id) != position || Jumps.Length(id) != total) wrong.Add(when + ": " + Jumps.Position(id) + " of " + Jumps.Length(id) + " for " + position + " of " + total);
                if (string.Join(",", Ids(id)) != steps) wrong.Add(when + ": other steps, " + string.Join(" ", Kinds(id)));
                for (int i = 0; i < 3; i++)
                    if (Named("HS_Quick" + i) != (total - 2 + i <= position ? 1 : 0)) wrong.Add(when + ": object " + i + " there " + Named("HS_Quick" + i) + " times");
            }
        }

        // Pressed one after the other, each in an update of its own but before the recorder has settled: what the undo before
        // left to look at is not compared with a scene that has the next undo in it (#522).
        [UnityTest]
        public IEnumerator QuickUndosAndRedosInSeparateUpdatesMakeNoStepAndLoseNone([Values("object", "child", "parent", "move")] string kind, [Values(0, 0.03, 0.1, 0.2, 0.28)] double gap)
        {
            yield return NewUntitled();
            yield return MakeObject("HS_Host");
            for (int i = 0; i < 4 && kind == "parent"; i++) yield return MakeObject("HS_Fast" + i);
            Transform host = GameObject.Find("HS_Host").transform;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int first = Jumps.Length(id);
            var looks = new List<string> { Look() };
            for (int i = 0; i < 4; i++)
            {
                Undo.IncrementCurrentGroup();
                if (kind == "parent") Undo.SetTransformParent(GameObject.Find("HS_Fast" + i).transform, host, "Parent " + i);
                else if (kind == "move")
                {
                    Undo.RecordObject(host, "Move " + i);
                    host.localPosition = new Vector3(i + 1, 0, 0);
                }
                else
                {
                    var made = new GameObject("HS_Fast" + i);
                    if (kind == "child") made.transform.parent = host;
                    Undo.RegisterCreatedObjectUndo(made, "Create " + i);
                }
                yield return Quiet();
                looks.Add(Look());
            }
            int total = Jumps.Length(id);
            Assert.AreEqual(first + 4, total, "a step each: " + string.Join(" ", Kinds(id)));
            string steps = string.Join(",", Ids(id));
            var wrong = new List<string>();
            for (int press = 1; press <= 8; press++)
            {
                if (press <= 4) Undo.PerformUndo(); else Undo.PerformRedo();
                double end = EditorApplication.timeSinceStartup + gap;
                do yield return null; while (EditorApplication.timeSinceStartup < end);
                Compare("press " + press, press <= 4 ? 4 - press : press - 4);
            }
            yield return Quiet();
            Compare("at rest", 4);
            for (int step = 0; step <= 4; step++)
            {
                Jumps.JumpTo(id, first + step);
                yield return Quiet();
                Compare("click " + step, step);
            }
            Assert.IsEmpty(wrong, string.Join("; ", wrong));

            void Compare(string when, int step)
            {
                if (Jumps.Position(id) != first + step || Jumps.Length(id) != total) wrong.Add(when + ": " + Jumps.Position(id) + " of " + Jumps.Length(id) + " for " + (first + step) + " of " + total);
                if (string.Join(",", Ids(id)) != steps) wrong.Add(when + ": other steps, " + string.Join(" ", Kinds(id)));
                if (Look() != looks[step]) wrong.Add(when + ": the scene is " + Look() + " for " + looks[step]);
            }

            string Look()
            {
                var there = new List<string>();
                foreach (GameObject root in scene.GetRootGameObjects())
                    foreach (Transform t in root.GetComponentsInChildren<Transform>(true))
                        if (t.name.StartsWith("HS_", StringComparison.Ordinal)) there.Add(t.name + "<" + (t.parent != null ? t.parent.name : "") + " " + t.localPosition.x);
                there.Sort(StringComparer.Ordinal);
                return string.Join(" ", there);
            }
        }

        // Dragged in the Hierarchy: under another object, on to a third, and out to the scene again.
        [UnityTest]
        public IEnumerator AnObjectGivenAnotherParentIsAStepOfItsOwn()
        {
            yield return NewUntitled();
            foreach (string name in new[] { "HS_A", "HS_B", "HS_Moved" }) yield return MakeObject(name);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Transform moved = GameObject.Find("HS_Moved").transform;
            foreach (string parent in new[] { "HS_A", "HS_B", null })
            {
                int before = Jumps.Length(id);
                Undo.IncrementCurrentGroup();
                Undo.SetTransformParent(moved, parent == null ? null : GameObject.Find(parent).transform, "Parent");
                yield return Quiet();
                Assert.AreEqual(before + 1, Jumps.Length(id), "to " + (parent ?? "the scene") + ": " + string.Join(" ", Kinds(id)));
            }
        }

        // Reported together with the undos before it, the change was taken for a part of them and had no step (#522).
        [UnityTest]
        public IEnumerator AChangeInTheSameUpdateAsTheUndosIsAStepRightAfterThem([Values(1, 3)] int undos)
        {
            yield return NewUntitled();
            for (int i = 0; i < 4; i++) yield return MakeObject("HS_Same" + i);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int total = Jumps.Length(id);
            for (int i = 0; i < undos; i++) Undo.PerformUndo();
            Transform one = GameObject.Find("HS_Same0").transform;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(one, "Move");
            one.localPosition += Vector3.right;
            yield return Quiet();
            int after = total - undos + 1;
            Assert.AreEqual(after + " of " + after, Jumps.Position(id) + " of " + Jumps.Length(id), "the change's step");
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(after - 1 + " of " + after, Jumps.Position(id) + " of " + Jumps.Length(id), "after its undo");
        }

        // A jump's undo and a change in one update: the change was taken for a part of the jump's undo (#522).
        [UnityTest]
        public IEnumerator AChangeInTheSameUpdateAsAJumpsUndoIsAStep()
        {
            yield return NewUntitled();
            for (int i = 0; i < 4; i++) yield return MakeObject("HS_Same" + i);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int total = Jumps.Length(id);
            Jumps.JumpTo(id, total - 2);
            yield return Quiet();
            Undo.PerformUndo();
            Transform one = GameObject.Find("HS_Same0").transform;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(one, "Move");
            one.localPosition += Vector3.right;
            yield return Quiet();
            Assert.AreEqual(total + 1 + " of " + (total + 1), Jumps.Position(id) + " of " + Jumps.Length(id), string.Join(" ", Kinds(id)));
        }

        // A script's change without Undo leaves Unity's redo as it was, so the redo after it is still no step (#522).
        [UnityTest]
        public IEnumerator ARedoAfterAScriptsChangeWithoutUndoIsNoStep()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Same" + i);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int total = Jumps.Length(id);
            Undo.PerformUndo();
            yield return Quiet();
            new GameObject("HS_Script");
            yield return Quiet();
            Assert.AreEqual(total + " of " + total, Jumps.Position(id) + " of " + Jumps.Length(id), "the script's step");
            for (int round = 0; round < 2; round++)
            {
                Undo.PerformRedo();
                yield return Quiet();
                Assert.AreEqual(1, Named("HS_Same2"), "Unity's redo still works");
                Assert.AreEqual(total + " of " + total, Jumps.Position(id) + " of " + Jumps.Length(id), "redo " + round + ": " + string.Join(" ", Kinds(id)));
                Undo.PerformUndo();
                yield return Quiet();
                Assert.AreEqual(total, Jumps.Length(id), "undo " + round + ": " + string.Join(" ", Kinds(id)));
                Assert.AreEqual(1, Named("HS_Script"));
            }
            // Both lines have a step at this place: the position is on the redone one.
            Undo.PerformRedo();
            yield return Quiet();
            Jumps.JumpTo(id, total - 1);
            yield return Quiet();
            Assert.AreEqual(0, Named("HS_Same2"), "before the redone step");
            Jumps.JumpTo(id, total);
            yield return Quiet();
            Assert.AreEqual(1, Named("HS_Same2"), "away and back is the redone step, not the script's");
        }

        // An undo of a group without a step and a change in one update: the step is the change's, and its undo goes before it (#522).
        [UnityTest]
        public IEnumerator AChangeInTheSameUpdateAsAnUndoWithoutAStepKeepsItsNameAndGroup()
        {
            yield return NewUntitled();
            yield return MakeObject("HS_Same0");
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int total = Jumps.Length(id);
            var other = ScriptableObject.CreateInstance<Other>();
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(other, "Selection Change");
            other.value++;
            yield return Quiet();
            Undo.PerformUndo();
            Transform one = GameObject.Find("HS_Same0").transform;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(one, "Move");
            one.localPosition += Vector3.right;
            yield return Quiet();
            Assert.AreEqual(total + 1 + " of " + (total + 1), Jumps.Position(id) + " of " + Jumps.Length(id), "the change's step");
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(total + " of " + (total + 1), Jumps.Position(id) + " of " + Jumps.Length(id), "after its undo");
            UnityEngine.Object.DestroyImmediate(other);
        }

        // The rule (#522): an undo or redo, at any speed, moves the position and nothing else. Random histories, random bursts.
        [UnityTest]
        public IEnumerator RandomUndosAndRedosNeverAddOrRemoveAStep([Values(1, 2, 5, 17, 40, 41, 42, 43, 44, 45, 46, 47)] int seed)
        {
            var random = new System.Random(seed);
            yield return NewUntitled();
            yield return MakeObject("HS_Host");
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_R" + i);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int first = Jumps.Length(id), made = 3, count = random.Next(6, 11);
            var looks = new List<string> { Look() };
            var script = new List<bool> { false }; // no Undo of its own: goes with the group before it, but stays in the scene
            var did = new List<string>();
            var wrong = new List<string>();
            for (int i = 0; i < count; i++) yield return Change(random.Next(seed < 40 || i == 0 ? 9 : 11));
            string steps = string.Join(",", Ids(id));
            int at = count;
            double[] gaps = { 0, 0.03, 0.1, 0.2, 0.28, -1 };
            for (int burst = 0; burst < 4; burst++)
            {
                bool redo = at == 0 || at < looks.Count - 1 && random.Next(2) == 0;
                int presses = random.Next(1, 9);
                double gap = gaps[random.Next(gaps.Length)]; // -1: several in one update
                did.Add((redo ? "redo " : "undo ") + presses + " gap " + gap);
                for (int press = 0; press < presses && (redo ? at < looks.Count - 1 : at > 0); press++)
                {
                    if (redo) { Undo.PerformRedo(); at++; while (at < looks.Count - 1 && script[at + 1]) at++; }
                    else { Undo.PerformUndo(); while (script[at]) at--; at--; }
                    if (gap < 0) continue;
                    double end = EditorApplication.timeSinceStartup + gap;
                    do yield return null; while (EditorApplication.timeSinceStartup < end);
                }
                if (random.Next(4) == 0)
                {
                    // A real change right after the last press: one step, and what was ahead is another branch.
                    looks.RemoveRange(at + 1, looks.Count - at - 1);
                    script.RemoveRange(at + 1, script.Count - at - 1);
                    yield return Change(seed < 40 ? 3 : new[] { 3, 4, 5, 7 }[random.Next(4)]);
                    at++;
                    steps = string.Join(",", Ids(id));
                }
                yield return Quiet();
                Compare("burst " + burst, at);
            }
            for (int step = 0; step < looks.Count; step++)
            {
                Jumps.JumpTo(id, first + step);
                yield return Quiet();
                Compare("click " + step, step);
            }
            Assert.IsEmpty(wrong, "seed " + seed + ": " + string.Join(", ", did) + " | " + string.Join("; ", wrong));

            IEnumerator Change(int kind)
            {
                Transform host = GameObject.Find("HS_Host").transform;
                var all = new List<Transform>();
                foreach (Transform t in Resources.FindObjectsOfTypeAll<Transform>())
                    if (t.gameObject.scene == scene && t.name.StartsWith("HS_R", StringComparison.Ordinal)) all.Add(t);
                all.Sort((a, b) => string.CompareOrdinal(a.name, b.name));
                if (all.Count == 0 || kind == 6 && all.Count < 2) kind = 0;
                Transform one = all.Count > 0 ? all[random.Next(all.Count)] : host;
                Undo.IncrementCurrentGroup();
                switch (kind)
                {
                    case 0: case 1:
                        var fresh = new GameObject("HS_R" + made++);
                        if (kind == 1) fresh.transform.parent = host;
                        Undo.RegisterCreatedObjectUndo(fresh, "Create");
                        break;
                    case 2: Undo.SetTransformParent(one, one.parent == null ? host : null, "Parent"); break;
                    case 4: Undo.RecordObject(one.gameObject, "Rename"); one.name = "HS_R" + made++; break;
                    case 5:
                        if (one.TryGetComponent(out BoxCollider box)) Undo.DestroyObjectImmediate(box);
                        else Undo.AddComponent<BoxCollider>(one.gameObject);
                        break;
                    case 6: Undo.DestroyObjectImmediate(one.gameObject); break;
                    case 7: // two in one group
                        Undo.RecordObject(one, "Two"); one.localPosition += Vector3.up;
                        Undo.RecordObject(host, "Two"); host.localPosition += Vector3.up;
                        break;
                    case 8: // a held drag
                        for (int i = 0; i < 4; i++) { Undo.RecordObject(one, "Drag"); one.localPosition += Vector3.right; yield return null; }
                        break;
                    case 9: case 10: new GameObject("HS_S" + made++); break; // a script's, without Undo
                    default: Undo.RecordObject(one, "Move"); one.localPosition += Vector3.right; break;
                }
                did.Add("change " + kind);
                yield return Quiet();
                looks.Add(Look());
                script.Add(kind > 8);
                if (Jumps.Length(id) != first + looks.Count - 1) wrong.Add("change " + kind + ": " + Jumps.Length(id) + " steps for " + (first + looks.Count - 1));
            }

            void Compare(string when, int step)
            {
                int total = first + looks.Count - 1;
                if (Jumps.Position(id) != first + step || Jumps.Length(id) != total) wrong.Add(when + ": " + Jumps.Position(id) + " of " + Jumps.Length(id) + " for " + (first + step) + " of " + total);
                if (string.Join(",", Ids(id)) != steps) wrong.Add(when + ": other steps");
                bool click = when.StartsWith("click", StringComparison.Ordinal);
                string now = click ? Look() : Undoable(Look()), then = click ? looks[step] : Undoable(looks[step]);
                if (now != then) wrong.Add(when + ": the scene is " + now + " for " + then);
            }

            string Undoable(string look) => System.Text.RegularExpressions.Regex.Replace(look, "HS_S[^H]*", "").Trim();

            string Look()
            {
                var there = new List<string>();
                foreach (GameObject root in scene.GetRootGameObjects())
                    foreach (Transform t in root.GetComponentsInChildren<Transform>(true))
                        if (t.name.StartsWith("HS_", StringComparison.Ordinal))
                            there.Add(t.name + "<" + (t.parent != null ? t.parent.name : "") + " " + t.localPosition.x + " " + t.localPosition.y + (t.GetComponent<BoxCollider>() != null ? " box" : ""));
                there.Sort(StringComparer.Ordinal);
                return string.Join(" ", there);
            }
        }

        // A script's object an undo left in the scene (#522): the next step is on a new line, and what it leaves the scene like has the object.
        [UnityTest]
        public IEnumerator WhatAnUndoLeftInTheSceneIsInTheStepAfterIt()
        {
            yield return NewUntitled();
            yield return MakeObject("HS_Host");
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int first = Jumps.Length(id);
            yield return MakeObject("HS_A");
            Undo.IncrementCurrentGroup();
            new GameObject("HS_Script");
            yield return Quiet();
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(first + " of " + (first + 2), Jumps.Position(id) + " of " + Jumps.Length(id), "after the undo");
            Undo.IncrementCurrentGroup();
            Transform host = GameObject.Find("HS_Host").transform;
            Undo.RecordObject(host, "Move");
            host.localPosition += Vector3.right;
            yield return Quiet();
            Assert.AreEqual(first + 1 + " of " + (first + 1), Jumps.Position(id) + " of " + Jumps.Length(id), "after the move");
            Jumps.JumpTo(id, first);
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Script"), "before the move's step");
            Jumps.JumpTo(id, first + 1);
            yield return Quiet();
            Assert.IsNotNull(GameObject.Find("HS_Script"), "at the move's step");
            Assert.AreEqual(1f, GameObject.Find("HS_Host").transform.localPosition.x, "the move");
        }

        // The order of siblings an undo shifts, or an earlier step shifted, is no change of theirs (#522, seeds 50 and 68).
        [UnityTest]
        public IEnumerator SiblingsThatOnlyMovedUpOrDownAreNoStepOfAnUndo()
        {
            yield return NewUntitled();
            foreach (string name in new[] { "HS_Host", "HS_A", "HS_B" }) yield return MakeObject(name);
            Transform host = GameObject.Find("HS_Host").transform, a = GameObject.Find("HS_A").transform, b = GameObject.Find("HS_B").transform;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            foreach ((Transform child, Transform parent) in new[] { (b, host), (a, host), (b, (Transform)null) })
            {
                Undo.IncrementCurrentGroup();
                Undo.SetTransformParent(child, parent, "Parent");
                yield return Quiet();
            }
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(host, "Move");
            host.localPosition += Vector3.up;
            yield return Quiet();
            int length = Jumps.Length(id);
            string steps = string.Join(",", Ids(id));
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(steps, string.Join(",", Ids(id)), "the undo wrote or cut a step");
            Assert.AreEqual(length - 1, Jumps.Position(id));
        }

        [UnityTest]
        public IEnumerator AClickOnTheStepAnUndoWentBackToGivesThatStepsSceneAndTheNextOneTheScriptsObjectBack()
        {
            yield return NewUntitled();
            foreach (string name in new[] { "HS_Host", "HS_A", "HS_B" }) yield return MakeObject(name);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int before = Jumps.Length(id);
            Undo.IncrementCurrentGroup();
            Undo.DestroyObjectImmediate(GameObject.Find("HS_A"));
            yield return Quiet();
            new GameObject("HS_Script");
            yield return Quiet();
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(before, Jumps.Position(id));
            Assert.IsNotNull(GameObject.Find("HS_Script"), "an undo leaves what Unity's undo leaves");
            Jumps.JumpTo(id, before);
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Script"), "the step clicked has no such object");
            Assert.IsNotNull(GameObject.Find("HS_A"));
            Jumps.JumpTo(id, before + 2);
            yield return Quiet();
            Assert.IsNotNull(GameObject.Find("HS_Script"), "its own step has it");
        }

        // Undos in quick succession compare the scene with the recorded state: what a script left there doesn't get into that
        // state (#522, seeds 58 and 59), or the click keeps it. The click's undo gives the object back, its redo takes it again.
        [UnityTest]
        public IEnumerator AClickAfterUndosTakesTheScriptsObjectAndItsUndoGivesItBack([Values(false, true)] bool quick)
        {
            yield return NewUntitled();
            yield return MakeObject("HS_Host");
            Transform host = GameObject.Find("HS_Host").transform;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int first = Jumps.Length(id);
            for (int i = 1; i <= 2; i++)
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(host, "Move");
                host.localPosition = Vector3.right * i;
                yield return Quiet();
            }
            new GameObject("HS_Script");
            yield return Quiet();
            string steps = string.Join(",", Ids(id));
            Undo.PerformUndo();
            if (quick) yield return null;
            else yield return Quiet();
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(first, Jumps.Position(id), "after the undos");
            Assert.IsNotNull(GameObject.Find("HS_Script"), "an undo leaves what Unity's undo leaves");
            Jumps.JumpTo(id, first);
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Script"), "the step clicked has no such object");
            Undo.PerformUndo();
            yield return Quiet();
            Assert.IsNotNull(GameObject.Find("HS_Script"), "the click undone");
            Undo.PerformRedo();
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Script"), "the click redone");
            Undo.PerformUndo();
            yield return Quiet();
            Assert.IsNotNull(GameObject.Find("HS_Script"), "undone again");
            Assert.AreEqual(first, Jumps.Position(id), "the click's undo and redo");
            Jumps.JumpTo(id, first);
            yield return Quiet();
            Assert.IsNull(GameObject.Find("HS_Script"), "clicked again");
            Assert.AreEqual(steps, string.Join(",", Ids(id)), "a step was added or lost");
            Jumps.JumpTo(id, first + 3);
            yield return Quiet();
            Assert.IsNotNull(GameObject.Find("HS_Script"), "its own step has it");
            Assert.AreEqual(2f, GameObject.Find("HS_Host").transform.localPosition.x, "the moves");
        }

        // A change still pending when the undo comes: undone itself, or left in the scene by an undo of something else.
        [UnityTest]
        public IEnumerator AChangePendingWhenTheUndoComesIsNeitherLostNorWrittenAsTheUndosOwn([Values("undone", "kept", "same group")] string change)
        {
            yield return NewUntitled();
            yield return MakeObject("HS_Host");
            Transform host = GameObject.Find("HS_Host").transform;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int first = Jumps.Length(id);
            var other = ScriptableObject.CreateInstance<Other>();
            if (change == "kept")
            {
                // An undo without a step some time before: what is changed after it is a step of its own group all the same.
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(other, "Selection Change");
                other.value++;
                yield return Quiet();
                Undo.PerformUndo();
                yield return Quiet();
            }
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(host, "Move");
            host.localPosition = Vector3.right;
            if (change == "same group")
            {
                yield return Quiet();
                Assert.AreEqual(first + 1, Jumps.Length(id));
                Undo.RecordObject(host, "Move");
                host.localPosition = Vector3.right * 2;
            }
            if (change == "kept")
            {
                yield return null;
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(other, "Selection Change");
                other.value++;
            }
            yield return null;
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(change == "kept" ? 1f : 0f, host.localPosition.x);
            Assert.AreEqual(first + (change == "undone" ? 0 : 1), Jumps.Length(id), "steps: " + string.Join(" ", Kinds(id)));
            Assert.AreEqual(first + (change == "kept" ? 1 : 0), Jumps.Position(id), "the scene's position");
            // Changed again: a step of its own, and every step gives the scene it stood for.
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(host, "Move again");
            host.localPosition = Vector3.right * 5;
            yield return Quiet();
            int last = Jumps.Length(id);
            Jumps.JumpTo(id, last - 1);
            yield return Quiet();
            Assert.AreEqual(change == "kept" ? 1f : 0f, GameObject.Find("HS_Host").transform.localPosition.x, "before the last change");
            Jumps.JumpTo(id, last);
            yield return Quiet();
            Assert.AreEqual(5f, GameObject.Find("HS_Host").transform.localPosition.x, "the last change");
            UnityEngine.Object.DestroyImmediate(other);
        }

        // A held drag, its first part a step already, dragged on and undone at once: the undo takes both parts, the redo brings
        // both back. What a script made in the same group without Undo stays in the scene, so it stays in the history.
        [UnityTest]
        public IEnumerator TheRestOfAGroupUndoneBeforeItIsAStepComesBackWithTheRedo([Values(false, true)] bool script)
        {
            yield return NewUntitled();
            yield return MakeObject("HS_Host");
            Transform host = GameObject.Find("HS_Host").transform;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int first = Jumps.Length(id);
            Undo.IncrementCurrentGroup();
            for (int x = 1; x <= 2; x++)
            {
                Undo.RecordObject(host, "Move");
                host.localPosition = Vector3.right * x;
                if (x == 1) yield return Quiet();
            }
            if (script) new GameObject("HS_Script");
            yield return null;
            yield return null;
            for (int round = 0; round < 2; round++)
            {
                Undo.PerformUndo();
                yield return Quiet();
                yield return Holds("undo " + round, 0, script ? first + 1 : first);
                Undo.PerformRedo();
                yield return Quiet();
                yield return Holds("redo " + round, 2, script ? -1 : first + 2);
            }
            if (!script) Assert.AreEqual(first + 2, Jumps.Length(id), string.Join(" ", Kinds(id)));

            // The scene is what its position stands for: away and back gives it again.
            IEnumerator Holds(string when, float x, int position)
            {
                int at = Jumps.Position(id), objects = Named("HS_Script");
                Assert.AreEqual(x, GameObject.Find("HS_Host").transform.localPosition.x, when);
                Assert.AreEqual(script ? 1 : 0, objects, when);
                if (position >= 0) Assert.AreEqual(position, at, when + ": " + string.Join(" ", Kinds(id)));
                if (when != "redo 1") yield break; // a jump is an undo entry of its own
                Jumps.JumpTo(id, first);
                yield return Quiet();
                Jumps.JumpTo(id, at);
                yield return Quiet();
                Assert.AreEqual(x, GameObject.Find("HS_Host").transform.localPosition.x, when + ", away and back");
                Assert.AreEqual(objects, Named("HS_Script"), when + ", away and back");
            }
        }

        // An undo Hindsight has no step for that did change the scene still counts when it comes together with one that has.
        [UnityTest]
        public IEnumerator AnUnknownUndoInTheSameUpdateIsStillRecorded()
        {
            yield return NewUntitled();
            yield return MakeObject("HS_Quick0");
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            HindsightUndoSteps.instance.Forget(id);
            yield return MakeObject("HS_Quick1");
            int total = Jumps.Length(id);
            Undo.PerformUndo();
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(0, Named("HS_Quick0") + Named("HS_Quick1"));
            int position = Jumps.Position(id);
            Assert.AreEqual(total, position, "one step back and one for the undo without a step");
            Jumps.JumpTo(id, position - 1);
            yield return Quiet();
            Assert.AreEqual(1, Named("HS_Quick0"), "before that undo");
            Assert.AreEqual(0, Named("HS_Quick1"), "before that undo");
            Jumps.JumpTo(id, position);
            yield return Quiet();
            Assert.AreEqual(0, Named("HS_Quick0") + Named("HS_Quick1"), "after it");
        }

        // Work from before the history was cleared: each undo of it changes the scene, so each is a step.
        [UnityTest]
        public IEnumerator UndosWithoutAStepAreAStepEach()
        {
            yield return NewUntitled();
            for (int i = 0; i < 3; i++) yield return MakeObject("HS_Before" + i);
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            HindsightUndoSteps.instance.Forget(id);
            int total = Jumps.Length(id);
            for (int undone = 1; undone <= 2; undone++)
            {
                Undo.PerformUndo();
                yield return Quiet();
                Assert.AreEqual(total + undone, Jumps.Position(id), "undo " + undone + ": " + string.Join(" ", Kinds(id)));
            }
            Jumps.JumpTo(id, total + 1);
            yield return Quiet();
            Assert.AreEqual("1 0", Named("HS_Before1") + " " + Named("HS_Before2"), "between the two undos");
        }

        [Test]
        public void SavingOverASceneWhoseOnlyStateIsUnreadableKeepsIt() => WithJournal(0, path =>
        {
            string broken = path + ".broken";
            byte[] junk = { 1, 2, 3, 4, 5, 6, 7, 8 };
            int states = 0;
            using (var from = new EngineJournal(path)) using (var to = new EngineJournal(broken))
                foreach (string id in new[] { "a", "b" })
                    foreach (EngineRecord r in from.Read())
                    {
                        string header = Encoding.UTF8.GetString(r.Header).Replace("\"scene\":\"a\"", "\"scene\":\"" + id + "\"");
                        bool state = id == "b" && header.Contains("\"crc\":");
                        if (state) { header = System.Text.RegularExpressions.Regex.Replace(header, "\"crc\":-?[0-9]+", "\"crc\":" + HindsightEngine.Crc32(junk)); states++; }
                        to.Append(r.Type, Encoding.UTF8.GetBytes(header), state ? junk : r.Payload);
                    }
            Assert.AreEqual(1, states);
            using (var w = new EngineStepWriter(broken))
            {
                Assert.DoesNotThrow(() => w.Continue("a", "b", false, new FreshIds("a", "b")));
                Assert.AreEqual(2, Lines(w, "b").Count, "the unreadable line stays beside the new one");
            }
        });

        // Not in the scene at Save As, back by undo (of its delete) or redo (of its creation): it is the copy's then, like the others (#522).
        [UnityTest]
        public IEnumerator AnObjectThatComesBackAfterSaveAsIsInTheCopyOnce([Values(false, true)] bool byRedo, [Values("", "before", "after")] string scriptReload)
        {
            // A script reload empties fields, locals and arguments.
            SessionState.SetBool("HS_UndoRedoTests.ByRedo", byRedo);
            SessionState.SetString("HS_UndoRedoTests.Reload", scriptReload);
            yield return NewUntitled();
            yield return MakeObject("HS_BackX");
            yield return MakeObject("HS_BackY");
            SessionState.SetString("HS_UndoRedoTests.Original", SaveAs("BackA"));
            yield return Quiet();
            if (byRedo) Undo.PerformUndo();
            else
            {
                Undo.IncrementCurrentGroup();
                Undo.DestroyObjectImmediate(GameObject.Find("HS_BackY"));
            }
            yield return Quiet();
            Assert.AreEqual(0, Named("HS_BackY"), "it is gone before Save As");
            SessionState.SetString("HS_UndoRedoTests.Steps", string.Join(",", Ids(SessionState.GetString("HS_UndoRedoTests.Original", ""))));
            if (SessionState.GetString("HS_UndoRedoTests.Reload", "") == "before")
            {
                EditorUtility.RequestScriptReload();
                yield return new WaitForDomainReload();
                scene = SceneManager.GetActiveScene();
                yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start again");
            }
            SaveAs("BackB");
            yield return Quiet();
            if (SessionState.GetString("HS_UndoRedoTests.Reload", "") == "after")
            {
                EditorUtility.RequestScriptReload();
                yield return new WaitForDomainReload();
                scene = SceneManager.GetActiveScene();
                yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start again");
            }
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int length = Count(id), lines = Jumps.Branches(id).Count;
            if (SessionState.GetBool("HS_UndoRedoTests.ByRedo", false)) Undo.PerformRedo(); else Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(1, Named("HS_BackY"), "Unity brought it back");
            Assert.AreEqual(length + " in " + lines, Count(id) + " in " + Jumps.Branches(id).Count, "coming back is no step and starts no branch: " + string.Join(" ", Kinds(id)));
            Assert.AreEqual(SessionState.GetBool("HS_UndoRedoTests.ByRedo", false) ? length : length - 1, Jumps.Position(id), "the copy's position");
            Transform back = GameObject.Find("HS_BackY").transform;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(back, "Move it");
            back.position = new Vector3(5, 0, 0);
            yield return Quiet();
            int steps = Count(id);
            Jumps.JumpTo(id, 1);
            yield return Quiet();
            Assert.AreEqual(0, Named("HS_BackY"), "not made yet at the first step");
            Jumps.JumpTo(id, steps);
            yield return Quiet();
            Assert.AreEqual(1, Named("HS_BackX"));
            Assert.AreEqual(1, Named("HS_BackY"), "there once at the last step");
            Assert.AreEqual(5f, GameObject.Find("HS_BackY").transform.position.x);
            SaveAs("BackB");
            yield return Quiet();
            string[] inFile = System.IO.File.ReadAllText(Folder + "/BackB.unity").Split(new[] { "m_Name: HS_BackY" }, StringSplitOptions.None);
            Assert.AreEqual(1, inFile.Length - 1, "and once in the scene file");
            Assert.AreEqual(SessionState.GetString("HS_UndoRedoTests.Steps", ""), string.Join(",", Ids(SessionState.GetString("HS_UndoRedoTests.Original", ""))), "the original's steps are untouched");
        }

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        private List<HistoryRecord> Steps() => captured.FindAll(r => Array.IndexOf(StepKinds, r.Kind) >= 0);

        private string Kinds() => string.Join(", ", captured.ConvertAll(r => r.Kind));

        // By hand on #541: one drag of an object onto another in the Hierarchy was two steps, the second a sibling that moved up.
        [UnityTest]
        public IEnumerator SiblingsThatMoveAlongAreNoStepAndEveryStepKeepsItsOrder([Values("parent", "reorder", "delete", "duplicate")] string action)
        {
            yield return NewUntitled();
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int first = Jumps.Length(id);
            var orders = new List<string> { Order(scene) };
            foreach (string name in new[] { "HS_P0", "HS_P1", "HS_P2", "HS_P3" })
            {
                yield return MakeObject(name);
                orders.Add(Order(scene));
            }
            if (action == "reorder")
                foreach (string name in new[] { "HS_P1", "HS_P2", "HS_P3" })
                {
                    Undo.IncrementCurrentGroup();
                    Undo.SetTransformParent(GameObject.Find(name).transform, GameObject.Find("HS_P0").transform, "Parent");
                    yield return Quiet();
                    orders.Add(Order(scene));
                }
            Assert.AreEqual(first + orders.Count - 1, Jumps.Length(id), "one step each so far: " + Labels(id));

            Undo.IncrementCurrentGroup();
            if (action == "parent") Undo.SetTransformParent(GameObject.Find("HS_P1").transform, GameObject.Find("HS_P2").transform, "Change HS_P1 Parent");
            else if (action == "reorder") Undo.SetSiblingIndex(GameObject.Find("HS_P3").transform, 0, "Reorder");
            else if (action == "delete") Undo.DestroyObjectImmediate(GameObject.Find("HS_P1"));
            else
            {
                Selection.activeGameObject = GameObject.Find("HS_P1");
                Unsupported.DuplicateGameObjectsUsingPasteboard();
            }
            yield return Quiet();
            Assert.AreNotEqual(orders[orders.Count - 1], Order(scene), "the action did nothing");
            orders.Add(Order(scene));
            Assert.AreEqual(first + orders.Count - 1, Jumps.Length(id), "one action, one step: " + Labels(id));

            foreach (string name in new[] { "HS_P2", "HS_P3" }) // a real change of a sibling: one step, in its place
            {
                Transform sibling = GameObject.Find(name).transform;
                Selection.activeGameObject = sibling.gameObject;
                yield return Quiet();
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(sibling, "Move");
                sibling.localPosition += Vector3.up;
                yield return Quiet();
                orders.Add(Order(scene));
            }
            Assert.AreEqual(first + orders.Count - 1, Jumps.Length(id), "and one for each move: " + Labels(id));

            for (int i = orders.Count - 1; i >= 0; i--) { Jumps.JumpTo(id, first + i); Assert.AreEqual(orders[i], Order(scene), "back at step " + i); }
            for (int i = 0; i < orders.Count; i++) { Jumps.JumpTo(id, first + i); Assert.AreEqual(orders[i], Order(scene), "forward at step " + i); }
            Assert.AreEqual(first + orders.Count - 1, Jumps.Length(id), "the jumps added a step: " + Labels(id));
        }

        /// <summary>Every object of the scene in Hierarchy order, children in brackets.</summary>
        private static string Order(Scene of)
        {
            string Under(Transform parent)
            {
                var names = new List<string>();
                foreach (Transform child in parent) names.Add(child.name + Under(child));
                return names.Count == 0 ? "" : "(" + string.Join(",", names) + ")";
            }
            return string.Join(",", Array.ConvertAll(of.GetRootGameObjects(), root => root.name + Under(root.transform)));
        }

        private static string Labels(string id)
        {
            var labels = new List<string>();
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(id))
                for (int i = 0; i < history.Count; i++) labels.Add(Timeline.SceneHistorySource.Label(history.ReadAt(i)));
            return string.Join(" | ", labels);
        }

        private static string NameOf(HistoryRecord record)
            => JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(record.CopyPayload())).name;

        /// <summary>A new object (one step), then one move of it along x (a second step).</summary>
        private IEnumerator OneEdit(string name, Action<GameObject> made, float x)
        {
            yield return MakeObject(name);
            GameObject go = GameObject.Find(name);
            made(go);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(go.transform, "Move " + name);
            go.transform.localPosition = new Vector3(x, 0, 0);
            yield return Quiet();
            captured.Clear();
        }

        private static IEnumerator MakeObject(string name)
        {
            Undo.IncrementCurrentGroup();
            Undo.RegisterCreatedObjectUndo(new GameObject(name), "Create " + name);
            yield return Quiet();
        }

        private static int Count(string sceneId)
        {
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId)) return history.Count;
        }

        private static List<string> Kinds(string sceneId)
        {
            var kinds = new List<string>();
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                for (int i = 0; i < history.Count; i++) kinds.Add(history.ReadAt(i).Kind);
            return kinds;
        }

        /// <summary>The test's own steps on the scene's branch, and its position among them.</summary>
        private void AssertAt(string sceneId, int count, int position)
        {
            Assert.AreEqual(start + count, Jumps.Length(sceneId), "steps on the scene's branch");
            Assert.AreEqual(start + position, Jumps.Position(sceneId), "the scene's position");
        }

        private static IEnumerator Quiet()
        {
            double end = EditorApplication.timeSinceStartup + QuietSeconds;
            while (EditorApplication.timeSinceStartup < end) yield return null;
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
