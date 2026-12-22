using System;
using System.Collections;
using System.Collections.Generic;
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

        /// <summary>Unity's undo leaves what a script did without Undo in the scene, so the history must hold it too.</summary>
        [UnityTest]
        public IEnumerator UndoKeepsWhatWasDoneWithoutUndoInTheHistory()
        {
            GameObject go = null;
            yield return OneEdit("HS_Undone", g => go = g, 2);
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Undo.IncrementCurrentGroup();
            var plain = new GameObject("HS_NoUndo");
            EditorSceneManager.MarkSceneDirty(scene);
            yield return Quiet();
            AssertAt(sceneId, 3, 3);

            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(0, go.transform.localPosition.x, "Unity undid the move");
            Assert.IsTrue(plain != null, "and left the object made without Undo");
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            CollectionAssert.IsEmpty(CheckpointTests.Live(scene).Differences(writer.StateNow(sceneId), 5), "the recorded state is the scene");

            Undo.PerformRedo();
            yield return Quiet();
            Assert.AreEqual(2, go.transform.localPosition.x, "Unity redid the move");
            CollectionAssert.IsEmpty(CheckpointTests.Live(scene).Differences(writer.StateNow(sceneId), 5), "after redo too");
        }

        [UnityTest]
        public IEnumerator UndoKeepsWhatTheSameStepChangedWithoutUndoOnTheSameObject()
        {
            GameObject go = null;
            yield return OneEdit("HS_Both", g => go = g, 2);
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(go.transform, "Move HS_Both");
            go.transform.localPosition = new Vector3(5, 0, 0);
            go.AddComponent<BoxCollider>();
            yield return Quiet();
            AssertAt(sceneId, 3, 3);

            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(2, go.transform.localPosition.x, "Unity undid the move");
            Assert.IsTrue(go.GetComponent<BoxCollider>() != null, "and left the component added without Undo");
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            CollectionAssert.IsEmpty(CheckpointTests.Live(scene).Differences(writer.StateNow(sceneId), 5), "the recorded state is the scene");

            Undo.PerformRedo();
            yield return Quiet();
            Assert.AreEqual(5, go.transform.localPosition.x, "Unity redid the move");
            CollectionAssert.IsEmpty(CheckpointTests.Live(scene).Differences(writer.StateNow(sceneId), 5), "after redo too");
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
            Assert.AreEqual(first, atSave, "the save names the untitled scene's own ID (#183's scene-saved step)");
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
            CollectionAssert.AreEqual(new[] { "scene-saved", "object-created" }, Kinds(guid), "the new scene's steps only");
        }

        // ---- Helpers.

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        private List<HistoryRecord> Steps() => captured.FindAll(r => Array.IndexOf(StepKinds, r.Kind) >= 0);

        private string Kinds() => string.Join(", ", captured.ConvertAll(r => r.Kind));

        private static readonly string[] Paces =
        {
            "scene 0", "scene 1", "scene 2", "scene 3", "scene slow", "scene dragged 0", "scene dragged 1", "scene dragged slow",
            "object 0", "object 1", "object 2", "object slow", "scene two 0", "scene two 1", "scene two slow", "object two 1",
            "scene elsewhere 0", "scene elsewhere 1", "scene elsewhere 2", "scene elsewhere slow", "object elsewhere 0", "object elsewhere 1"
        };

        /// <summary>Seven steps, back to step 3 (the scene, or the object alone as its own view does), then Ctrl+Z and
        /// Ctrl+Y five times, so many frames apart: no step nobody made, and the position is the step the scene really shows.</summary>
        [UnityTest]
        public IEnumerator UndosAndRedosAcrossAJumpAddNoStep([ValueSource(nameof(Paces))] string pace)
        {
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            GameObject cube = GameObject.CreatePrimitive(PrimitiveType.Cube), other = cube;
            Undo.RegisterCreatedObjectUndo(cube, "Create Cube");
            yield return Settled();
            if (pace.Contains("two"))
            {
                Undo.IncrementCurrentGroup();
                Undo.RegisterCreatedObjectUndo(other = new GameObject("HS_Other"), "Create HS_Other");
                yield return Settled();
                start++;
            }
            for (int x = 1; x <= 3; x++) yield return Edit((x == 2 ? other : cube).transform, t => t.localPosition = new Vector3(x, 0, 0));
            yield return Edit(other.transform, t => t.localScale = Vector3.one * 2);
            yield return Edit(cube.GetComponent<BoxCollider>(), c => c.isTrigger = true);
            yield return Edit(cube.GetComponent<MeshRenderer>(), r => r.enabled = false);
            AssertAt(sceneId, 7, 7);

            // A selection or a window's setting is an Undo group too, one the recorder has no step for.
            var elsewhere = new TextAsset { hideFlags = HideFlags.DontSave };
            if (pace.Contains("elsewhere")) yield return Edit(elsewhere, t => t.name = "before");
            if (pace.StartsWith("object")) Jumps.RestoreObject(sceneId, HindsightSceneCapture.GetObjectIdForHistory(cube), start + 3);
            else
                for (int step = pace.Contains("dragged") ? 6 : 3; step >= 3; step--)
                {
                    Jumps.JumpTo(sceneId, start + step);
                    yield return Settled();
                }
            yield return Settled();
            if (pace.Contains("elsewhere")) yield return Edit(elsewhere, t => t.name = "after");
            int length = Jumps.Length(sceneId), position = Jumps.Position(sceneId);

            for (int i = 0; i < 5; i++) { Undo.PerformUndo(); yield return Wait(pace); }
            yield return Quiet();
            AssertShown(sceneId, length, "after the undos");
            for (int i = 0; i < 5; i++) { Undo.PerformRedo(); yield return Wait(pace); }
            yield return Quiet();
            AssertShown(sceneId, length, "after the redos");
            Assert.AreEqual(position, Jumps.Position(sceneId), "every undo was redone, so the position is where it was");
        }

        private static IEnumerator Wait(string pace)
        {
            if (pace.EndsWith("slow")) yield return Quiet();
            else for (int frames = pace[pace.Length - 1] - '0'; frames > 0; frames--) yield return null;
        }

        /// <summary>One edit in an Undo group of its own, recorded.</summary>
        private static IEnumerator Edit<T>(T target, Action<T> change) where T : UnityEngine.Object
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(target, "Edit");
            change(target);
            yield return Settled();
        }

        /// <summary>Unity reports a change in the next frame.</summary>
        private static IEnumerator Settled()
        {
            for (int frames = 0; frames < 3; frames++) yield return null;
            HindsightSceneCapture.CommitNow();
        }

        /// <summary>No step more than <paramref name="length"/>, and the scene is as the history has it at its position.</summary>
        private void AssertShown(string sceneId, int length, string when)
        {
            var added = new List<string>();
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                for (int i = length; i < history.Count; i++) added.Add(NameOf(history.ReadAt(i)));
            Assert.AreEqual(length, Jumps.Length(sceneId), when + ", steps nobody made: " + string.Join(", ", added));
            SceneState recorded = ((EngineStepWriter)HindsightSceneCapture.DefaultWriter).StateNow(sceneId);
            SceneState live = SceneState.Read(scene, HindsightSceneCapture.GetObjectIdForHistory);
            SceneStep differs = recorded.StepTo(live, sceneId, when);
            Assert.AreEqual(0, differs.Objects.Count, when + ", the scene isn't as it was recorded at step " + Jumps.Position(sceneId));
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
