using System;
using System.Collections;
using System.Collections.Generic;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>#270: going back in one object's history restores only that object (its components, children and their
    /// order), as one Undo group and one step ("Restore A to step N"); the rest of the scene keeps its later work.</summary>
    public class ObjectRestoreTests
    {
        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private readonly List<string> assets = new List<string>();
        private Scene scene;
        private string sceneId, path;
        private EngineStepWriter writer;
        private GameObject a, b;
        private int aAt1, head;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            path = "Assets/HS270_" + Guid.NewGuid().ToString("N") + ".unity";
            assets.Add(path);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path)); // the scene's own history ID
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            Assert.NotNull(writer, "the engine writer records steps");
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
        }

        [TearDown]
        public void TearDown()
        {
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            HindsightSceneCapture.ClearSceneHistory(sceneId);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            foreach (string asset in assets) AssetDatabase.DeleteAsset(asset);
            assets.Clear();
        }

        [UnityTest]
        public IEnumerator TheObjectViewRestoresOnlyThatObjectAndBKeepsItsLaterEdits()
        {
            yield return TwoObjects();
            var source = new SceneHistorySource(() => scene);
            try
            {
                TimelineScope view = TimelineScope.Object(Id(a), a.name);
                Assert.AreEqual(3, source.Read(view).Length, "A's own history: made, moved, moved again");
                source.Jump(view, 2, true);
                Assert.AreEqual(new Vector3(1, 0, 0), a.transform.localPosition, "A is as it was at its second step");
                Assert.AreEqual(new Vector3(2, 0, 0), b.transform.localPosition, "B keeps its later edit");
                Assert.AreEqual(head + 1, Head, "the restore is one step");
                Assert.AreEqual(head + 1, Jumps.Position(sceneId));
                Assert.AreEqual("Restore HS_A to step " + aAt1, source.StepLabel(TimelineScope.Global, head + 1));
                Assert.AreEqual(3, source.Read(view).Length, "a restore is not one of A's own steps");
                Assert.AreEqual(2, source.Read(view).Position, "A's view is at the step it went back to, so its step buttons walk its past");
                yield return Quiet(writer, sceneId);
                Assert.AreEqual(head + 1, Head, "the restore's own writes make no further step");
                SceneState restored = Live(scene);
                Jumps.JumpTo(sceneId, head);
                Assert.AreEqual(new Vector3(2, 0, 0), a.transform.localPosition, "going back over the restore gives A's later values");
                Jumps.JumpTo(sceneId, head + 1);
                AssertDigest(restored, "the restore's step, jumped to again");
            }
            finally { source.Dispose(); }
        }

        [UnityTest]
        public IEnumerator UndoOfARestoreGivesTheLaterValuesBackAndRedoRestoresAgain()
        {
            yield return TwoObjects();
            Jumps.RestoreObject(sceneId, Id(a), aAt1);
            Assert.AreEqual(new Vector3(1, 0, 0), a.transform.localPosition);
            Undo.PerformUndo();
            yield return null;
            Assert.AreEqual(new Vector3(2, 0, 0), a.transform.localPosition, "Undo: A has its later values again");
            Assert.AreEqual(new Vector3(2, 0, 0), b.transform.localPosition);
            Assert.AreEqual(head, Jumps.Position(sceneId), "Undo moves the position back over the restore");
            Undo.PerformRedo();
            yield return null;
            Assert.AreEqual(new Vector3(1, 0, 0), a.transform.localPosition, "Redo restores A again");
            Assert.AreEqual(new Vector3(2, 0, 0), b.transform.localPosition);
            Assert.AreEqual(head + 1, Jumps.Position(sceneId));
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head + 1, Head, "Undo and Redo of the restore are no steps");
        }

        [UnityTest]
        public IEnumerator ARestoreSurvivesSavingAndReopeningTheScene()
        {
            yield return TwoObjects();
            Jumps.RestoreObject(sceneId, Id(a), aAt1);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            scene = EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
            yield return null;
            a = GameObject.Find("HS_A");
            b = GameObject.Find("HS_B");
            Assert.AreEqual(new Vector3(1, 0, 0), a.transform.localPosition, "the reopened A");
            Assert.AreEqual(new Vector3(2, 0, 0), b.transform.localPosition, "the reopened B");
            int at = Jumps.Position(sceneId); // the restore, then the save's own scene steps
            Assert.GreaterOrEqual(at, head + 1, "the position after reopening");
            Jumps.JumpTo(sceneId, head);
            Assert.AreEqual(new Vector3(2, 0, 0), a.transform.localPosition, "going back over the restore after reopening");
            Jumps.JumpTo(sceneId, at);
            Assert.AreEqual(new Vector3(1, 0, 0), a.transform.localPosition);
            Assert.AreEqual(new Vector3(2, 0, 0), b.transform.localPosition);
        }

        [UnityTest]
        public IEnumerator ChildrenGoBackWithTheirParentAndADeletedOneIsMadeAgainWithItsHistoryId()
        {
            GameObject c = null;
            yield return Edit(() => a = Make("HS_A"));
            yield return Edit(() => c = Make("HS_C", a.transform));
            yield return Edit(() => b = Make("HS_B"));
            yield return Edit(() => { Undo.RecordObject(c.transform, "Move HS_C"); c.transform.localPosition = Vector3.up; });
            int past = Head;
            string cId = Id(c);
            yield return Edit(() => Undo.DestroyObjectImmediate(c));
            yield return Edit(() => Make("HS_D", a.transform));
            yield return Edit(() => Move(a, 4));
            yield return Edit(() => Move(b, 4));
            head = Head;

            Jumps.RestoreObject(sceneId, Id(a), past);
            Assert.AreEqual(1, a.transform.childCount, "A's children are as they were: C made again, D (made later) gone");
            GameObject again = a.transform.GetChild(0).gameObject;
            Assert.AreEqual("HS_C", again.name);
            Assert.AreEqual(Vector3.up, again.transform.localPosition);
            Assert.AreEqual(cId, Id(again), "C keeps its history ID");
            Assert.AreEqual(Vector3.zero, a.transform.localPosition);
            Assert.AreEqual(new Vector3(4, 0, 0), b.transform.localPosition, "B keeps its later edit");
            Assert.AreEqual(head + 1, Head, "one step");
            SceneState restored = Live(scene);

            Undo.PerformUndo();
            yield return null;
            Assert.AreEqual(1, a.transform.childCount);
            Assert.AreEqual("HS_D", a.transform.GetChild(0).name, "Undo: D is back and C is gone");
            Assert.AreEqual(new Vector3(4, 0, 0), a.transform.localPosition);
            Undo.PerformRedo();
            yield return null;
            AssertDigest(restored, "Redo of the restore");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head + 1, Head);
            Jumps.JumpTo(sceneId, head);
            Jumps.JumpTo(sceneId, head + 1);
            AssertDigest(restored, "the restore's step, jumped to again");
        }

        [UnityTest]
        public IEnumerator AReferenceGoesBackAndOneToAnObjectDeletedSinceIsLeftEmpty()
        {
            GameObject e = null;
            yield return Edit(() => { b = Make("HS_B"); Undo.AddComponent<Rigidbody>(b); });
            yield return Edit(() => { e = Make("HS_E"); Undo.AddComponent<Rigidbody>(e); });
            yield return Edit(() => { a = Make("HS_A"); Undo.AddComponent<FixedJoint>(a).connectedBody = b.GetComponent<Rigidbody>(); });
            int toB = Head;
            yield return Edit(() =>
            {
                var joint = a.GetComponent<FixedJoint>();
                Undo.RecordObject(joint, "Connect to HS_E");
                joint.connectedBody = e.GetComponent<Rigidbody>();
            });
            int toE = Head;
            yield return Edit(() => Move(b, 2));

            Jumps.RestoreObject(sceneId, Id(a), toB);
            Assert.AreSame(b.GetComponent<Rigidbody>(), a.GetComponent<FixedJoint>().connectedBody, "A points at B again");
            Assert.AreEqual(new Vector3(2, 0, 0), b.transform.localPosition, "B keeps its later edit");
            yield return Quiet(writer, sceneId);

            yield return Edit(() => Undo.DestroyObjectImmediate(e));
            int length = Head;
            Jumps.RestoreObject(sceneId, Id(a), toE);
            Assert.IsTrue(a.GetComponent<FixedJoint>().connectedBody == null, "HS_E was deleted since, and only A goes back: the reference is empty");
            Assert.IsNull(GameObject.Find("HS_E"), "HS_E stays deleted");
            Assert.AreEqual(length + 1, Head);
            SceneState restored = Live(scene);
            Jumps.JumpTo(sceneId, length);
            Jumps.JumpTo(sceneId, length + 1);
            AssertDigest(restored, "the restore's step, jumped to again");
        }

        [UnityTest]
        public IEnumerator ASharedMaterialKeepsItsLaterEditAndOnlyTheObjectsChoiceGoesBack()
        {
            GameObject probe = GameObject.CreatePrimitive(PrimitiveType.Cube);
            var shared = new Material(probe.GetComponent<MeshRenderer>().sharedMaterial);
            var other = new Material(shared);
            UnityEngine.Object.DestroyImmediate(probe);
            AssetDatabase.CreateAsset(shared, "Assets/HS270_Shared.mat");
            AssetDatabase.CreateAsset(other, "Assets/HS270_Other.mat");
            assets.Add("Assets/HS270_Shared.mat");
            assets.Add("Assets/HS270_Other.mat");
            yield return Edit(() => a = Cube("HS_A", shared));
            yield return Edit(() => b = Cube("HS_B", shared));
            int past = Head;
            yield return Edit(() =>
            {
                var renderer = a.GetComponent<MeshRenderer>();
                Undo.RecordObject(renderer, "Material of HS_A");
                renderer.sharedMaterial = other;
            });
            Undo.RecordObject(shared, "Render queue");
            shared.renderQueue = 2100;  // over 2449 Unity's own inspector sets an opaque material back to 2000
            EditorUtility.SetDirty(shared);
            yield return Quiet(writer, sceneId);

            Jumps.RestoreObject(sceneId, Id(a), past);
            Assert.AreEqual("Assets/HS270_Shared.mat", AssetDatabase.GetAssetPath(a.GetComponent<MeshRenderer>().sharedMaterial), "A uses the shared material again");
            Assert.AreEqual("Assets/HS270_Shared.mat", AssetDatabase.GetAssetPath(b.GetComponent<MeshRenderer>().sharedMaterial));
            Assert.AreEqual(2100, AssetDatabase.LoadAssetAtPath<Material>("Assets/HS270_Shared.mat").renderQueue, "the shared material is not A's own: its later edit stays");
        }

        [UnityTest]
        public IEnumerator AComponentRestoreLeavesTheObjectsOtherComponentsAlone()
        {
            yield return Edit(() => { a = Make("HS_A"); Undo.AddComponent<BoxCollider>(a); Undo.AddComponent<Rigidbody>(a); });
            int past = Head;
            yield return Edit(() =>
            {
                var box = a.GetComponent<BoxCollider>();
                var body = a.GetComponent<Rigidbody>();
                Undo.RecordObjects(new UnityEngine.Object[] { box, body, a.transform }, "Change HS_A");
                box.size = new Vector3(3, 1, 1);
                body.mass = 5;
                a.transform.localPosition = Vector3.one;
            });
            head = Head;

            Jumps.RestoreObject(sceneId, Id(a), past, "UnityEngine.BoxCollider#0");
            Assert.AreEqual(Vector3.one, a.GetComponent<BoxCollider>().size, "the collider is as it was");
            Assert.AreEqual(5, a.GetComponent<Rigidbody>().mass, "the other components keep their later values");
            Assert.AreEqual(Vector3.one, a.transform.localPosition);
            Assert.AreEqual(head + 1, Head, "one step");
            Undo.PerformUndo();
            yield return null;
            Assert.AreEqual(new Vector3(3, 1, 1), a.GetComponent<BoxCollider>().size, "Undo gives the later size back");
            Assert.AreEqual(head, Jumps.Position(sceneId));
        }

        /// <summary>A and B made, then each moved to x = 1 and to x = 2 in turn; <see cref="aAt1"/> is the step that moved A
        /// to 1, <see cref="head"/> the last.</summary>
        private IEnumerator TwoObjects()
        {
            yield return Edit(() => a = Make("HS_A"));
            yield return Edit(() => b = Make("HS_B"));
            yield return Edit(() => Move(a, 1));
            aAt1 = Head;
            yield return Edit(() => Move(b, 1));
            yield return Edit(() => Move(a, 2));
            yield return Edit(() => Move(b, 2));
            head = Head;
        }

        private int Head => writer.StepCount(sceneId);

        private static string Id(GameObject gameObject) => HindsightSceneCapture.GetObjectIdForHistory(gameObject);

        /// <summary>One Undo operation, waited for until it is a step.</summary>
        private IEnumerator Edit(Action edit)
        {
            int before = Head;
            Undo.IncrementCurrentGroup();
            edit();
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => Head > before, "a step after an edit at step " + before);
            yield return Quiet(writer, sceneId);
        }

        private static GameObject Make(string name, Transform parent = null)
        {
            var gameObject = new GameObject(name);
            if (parent != null) gameObject.transform.SetParent(parent, false);
            Undo.RegisterCreatedObjectUndo(gameObject, "Create " + name);
            return gameObject;
        }

        private static GameObject Cube(string name, Material material)
        {
            GameObject cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
            cube.name = name;
            cube.GetComponent<MeshRenderer>().sharedMaterial = material;
            Undo.RegisterCreatedObjectUndo(cube, "Create " + name);
            return cube;
        }

        private static void Move(GameObject gameObject, float x)
        {
            Undo.RecordObject(gameObject.transform, "Move " + gameObject.name);
            gameObject.transform.localPosition = new Vector3(x, 0, 0);
        }

        private void AssertDigest(SceneState want, string what)
        {
            SceneState live = Live(scene);
            if (live.Digest() != want.Digest()) Assert.Fail(what + " differs:\n" + string.Join("\n", want.Differences(live, 12)));
        }
    }
}
