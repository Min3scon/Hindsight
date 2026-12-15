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
    /// <summary>Pins what the baseline does today: objects created, deleted and moved are recorded,
    /// Unity Undo of each is recorded too, and the steps reach the journal and replay in the preview.</summary>
    public class BaselineRecordingTests
    {
        private const double TimeoutSeconds = 15;
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;

        [Serializable] private class Payload { public string objectId; public State before; public State after; public Entry[] objects; }
        [Serializable] private class Entry { public State before; public State after; }
        [Serializable] private class State { public string name; public bool active; public Vector3 localPosition; }

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            // A new scene fires no hierarchy change, and the first reconcile after one only adopts the
            // scene without recording, so make one change and wait for that reconcile to run.
            bool changed = false, settled = false;
            Action onChanged = () => changed = true;
            EditorApplication.hierarchyChanged += onChanged;
            new GameObject("HS_Seed");
            yield return WaitUntil(() => changed, "a hierarchy change");
            EditorApplication.hierarchyChanged -= onChanged;
            // delayCalls run in order, so this one runs after the reconcile the capture queued.
            EditorApplication.delayCall += () => settled = true;
            yield return WaitUntil(() => settled, "the capture to adopt the new scene");
            captured.Clear();
            HindsightSceneCapture.RecordCaptured += OnCaptured;
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            HindsightSceneCapture.RecordCaptured -= OnCaptured;
            if (HindsightTimelineReplay.IsPreviewing)
            {
                HindsightTimelineReplay.EndPreview();
                yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            }
        }

        [UnityTest]
        public IEnumerator CreateIsRecordedAndUndoingItMovesThePositionBack()
        {
            Undo.IncrementCurrentGroup();
            var go = new GameObject("HS_Create");
            Undo.RegisterCreatedObjectUndo(go, "Create HS_Create");
            yield return WaitForRecords("object-created", "HS_Create", 1);

            int at = Position();
            Undo.PerformUndo();
            Assert.IsTrue(go == null, "Undo should remove the created object");
            yield return WaitForUndo(at);
            Assert.AreEqual(0, Count("object-deleted", "HS_Create"), "#178: undo moves the position, it is no step");
        }

        [UnityTest]
        public IEnumerator DeleteIsRecordedAndUndoingItMovesThePositionBack()
        {
            var go = new GameObject("HS_Delete");
            yield return WaitForRecords("object-created", "HS_Delete", 1);

            Undo.IncrementCurrentGroup();
            Undo.DestroyObjectImmediate(go);
            yield return WaitForRecords("object-deleted", "HS_Delete", 1);

            int at = Position();
            Undo.PerformUndo();
            Assert.IsNotNull(GameObject.Find("HS_Delete"), "Undo should bring the object back");
            yield return WaitForUndo(at);
            Assert.AreEqual(1, Count("object-created", "HS_Delete"), "#178: undo moves the position, it is no step");
        }

        [UnityTest]
        public IEnumerator MoveIsRecordedAndUndoingItMovesThePositionBack()
        {
            var go = new GameObject("HS_Move");
            yield return WaitForRecords("object-created", "HS_Move", 1);

            yield return Move(go, new Vector3(1, 2, 3));
            Payload moved = Last("transform-changed", "HS_Move");
            Assert.AreEqual(Vector3.zero, moved.before.localPosition);
            Assert.AreEqual(new Vector3(1, 2, 3), moved.after.localPosition);

            int at = Position();
            Undo.PerformUndo();
            Assert.AreEqual(Vector3.zero, go.transform.localPosition, "Undo should move the object back");
            yield return WaitForUndo(at);
            Assert.AreEqual(1, Count("transform-changed", "HS_Move"), "#178: undo moves the position, it is no step");
        }

        [UnityTest]
        public IEnumerator RecordedStepsReachTheJournalAndReplayInThePreview()
        {
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            var go = new GameObject("HS_Replay");
            yield return WaitForRecords("object-created", "HS_Replay", 1);
            Guid createId = LastRecord("object-created", "HS_Replay").Id;
            yield return Move(go, new Vector3(4, 5, 6));
            Guid moveId = LastRecord("transform-changed", "HS_Replay").Id;

            int createStep = -1, moveStep = -1;
            yield return WaitUntil(() =>
            {
                using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                {
                    createStep = moveStep = -1;
                    for (int i = history.Count - 1; i >= 0 && (createStep < 0 || moveStep < 0); i--)
                    {
                        Guid id = history.ReadAt(i).Id;
                        if (id == createId) createStep = i;
                        if (id == moveId) moveStep = i;
                    }
                }
                return createStep >= 0 && moveStep > createStep;
            }, "the create and the move in the journal");

            // Step n shows the scene with the first n journal records applied.
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, moveStep), "the preview should open");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle before the move");
            GameObject clone = PreviewObject("HS_Replay");
            Assert.IsTrue(clone.activeSelf);
            Assert.AreEqual(Vector3.zero, clone.transform.localPosition);

            HindsightTimelineReplay.SetSelectedStep(moveStep + 1);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle after the move");
            Assert.AreEqual(new Vector3(4, 5, 6), clone.transform.localPosition);

            HindsightTimelineReplay.SetSelectedStep(createStep);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle before the create");
            Assert.IsFalse(clone.activeSelf, "before its create step the object is hidden");

            Assert.AreEqual(new Vector3(4, 5, 6), go.transform.localPosition, "the preview must not touch the live scene");
        }

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        private IEnumerator Move(GameObject go, Vector3 to)
        {
            int before = Count("transform-changed", go.name);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(go.transform, "Move " + go.name);
            go.transform.localPosition = to;
            Undo.FlushUndoRecordObjects();
            yield return WaitForRecords("transform-changed", go.name, before + 1);
        }

        private static GameObject PreviewObject(string name)
        {
            var stage = StageUtility.GetCurrentStage() as PreviewSceneStage;
            Assert.IsNotNull(stage, "the Hindsight preview stage should be open");
            foreach (GameObject root in stage.scene.GetRootGameObjects())
                if (root.name.StartsWith(name, StringComparison.Ordinal)) return root;
            Assert.Fail(name + " is not in the preview scene");
            return null;
        }

        private static Payload Read(HistoryRecord record)
            => JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(record.CopyPayload()));

        // JsonUtility writes a null state as an empty one, so the name comes from whichever side has it.
        private static string NameOf(State before, State after)
            => !string.IsNullOrEmpty(after?.name) ? after.name : before?.name;

        // Schema 2 (#177): one step can hold several objects; the first also fills the schema 1 fields.
        private static bool Names(Payload payload, string name)
            => NameOf(payload.before, payload.after) == name
                || (payload.objects != null && Array.Exists(payload.objects, e => NameOf(e.before, e.after) == name));

        private int Count(string kind, string name)
            => captured.FindAll(r => r.Kind == kind && Names(Read(r), name)).Count;

        private HistoryRecord LastRecord(string kind, string name)
            => captured.FindLast(r => r.Kind == kind && Names(Read(r), name));

        private Payload Last(string kind, string name) => Read(LastRecord(kind, name));

        private int Position() => HindsightRestore.Instance.Position(HindsightSceneCapture.GetSceneIdForHistory(scene));

        private IEnumerator WaitForUndo(int at)
        {
            yield return WaitUntil(() => Position() == at - 1, "the position one step back (Unity's undo moves it)");
            // Longer than the settle time, so a step recorded for the undo would have come by then.
            double end = EditorApplication.timeSinceStartup + 1.0;
            while (EditorApplication.timeSinceStartup < end) yield return null;
        }

        private IEnumerator WaitForRecords(string kind, string name, int count)
            => WaitUntil(() => Count(kind, name) >= count, count + " " + kind + " record(s) for " + name);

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
