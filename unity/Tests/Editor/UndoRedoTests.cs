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
    /// <summary>#178: one step per Unity Undo group, named after it; Unity's undo and redo move the scene's cursor
    /// (undo and redo records) and never record a step. Also two recorder bugs found by #183: untitled scenes
    /// sharing one ID, and a scene made again at a deleted scene's path losing its history.</summary>
    public class UndoRedoTests
    {
        private const double TimeoutSeconds = 20;
        private const double QuietSeconds = 1.0;
        private const string Folder = "Assets/HS_UndoRedoTests";
        private static readonly string[] StepKinds = { "object-created", "object-deleted", "transform-changed", "object-state-changed" };
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;

        [Serializable] private class Payload { public string name; }

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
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
        public IEnumerator AStepAfterUndoReplacesTheUndoneOne()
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
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
            {
                Assert.AreEqual(2, history.Count, "the created step and the new one; the undone move is gone");
                Assert.AreEqual(2, history.Cursor);
                Assert.AreEqual("Lift", NameOf(history.ReadAt(1)));
            }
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
            int count = Count(sceneId);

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
            int before = Count(sceneId);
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
            int count = Count(sceneId);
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
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, 0), "preview opens");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to reach step 0");
            Undo.PerformUndo();
            Assert.IsFalse(HindsightTimelineReplay.IsPreviewing, "the preview closes: the scene it showed changed");
            yield return Quiet();
            Assert.AreEqual(0, go.transform.localPosition.x);
            AssertAt(sceneId, 2, 1);
            Assert.AreEqual(0, Steps().Count, Kinds());

            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, 2), "preview opens again");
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
            yield return WaitUntil(() => Count(guid) == 1, "the first scene's step");

            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            Assert.IsTrue(AssetDatabase.DeleteAsset(path));
            yield return WaitUntil(() => Count(guid) == 0, "the deleted scene's history to go");

            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));
            if (AssetDatabase.AssetPathToGUID(path) != guid) Assert.Inconclusive("Unity gave the new scene a new GUID; nothing to check.");
            yield return Quiet();
            yield return MakeObject("HS_New");
            yield return WaitUntil(() => Count(guid) == 1, "the new scene's step (the deleted scene's GUID must not remove it)");
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(guid))
                Assert.AreEqual("object-created", history.ReadAt(0).Kind);
        }

        // ---- Helpers.

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        private List<HistoryRecord> Steps() => captured.FindAll(r => Array.IndexOf(StepKinds, r.Kind) >= 0);

        private string Kinds() => string.Join(", ", captured.ConvertAll(r => r.Kind));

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

        private static void AssertAt(string sceneId, int count, int cursor)
        {
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
            {
                Assert.AreEqual(count, history.Count, "steps in the scene's timeline");
                Assert.AreEqual(cursor, history.Cursor, "the scene's cursor");
            }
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
