using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using Hindsight.Data;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>#179 and #197: a jump restores the loaded scene to the recorded state (not a preview), as one Undo group;
    /// editing after a jump back starts a branch and keeps the old one; the position survives a reload; budgets.</summary>
    public class RestoreTests
    {
        private const double OneStepMs = 50;   // owner's budget for a one-step jump on 5,000 objects
        private const double AnyJumpMs = 1000; // owner's budget for any jump on 5,000 objects
        private const double RecorderAfterJumpMs = 50; // the recorder on a far jump's own writes (#179: 128-139 ms before it skipped them)
        private const string ReopenPath = "Assets/HS179_Reopen.unity";
        private const string BudgetPath = "Assets/HS179_Budget.unity";
        // Saved, so each test's scene has its own history ID (every untitled scene of a session shares one).
        private readonly List<string> recorded = new List<string>();

        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private readonly List<string> paths = new List<string>();
        private int savedEvery;
        private Scene scene;
        private string sceneId;
        private EngineStepWriter writer;
        private Dictionary<int, SceneState> expected;

        [SetUp]
        public void SetUp() => savedEvery = EngineStepWriter.CheckpointEvery;

        [TearDown]
        public void TearDown()
        {
            EngineStepWriter.CheckpointEvery = savedEvery;
            HindsightSceneCapture.RecordCaptured -= NoteCatchUp; // left on, the next test counts each step twice
            catchUps.Clear();
            if (HindsightSceneCapture.StepWriter is EngineStepWriter own) { HindsightSceneCapture.StepWriter = null; own.Dispose(); }
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            foreach (string asset in new[] { ReopenPath, BudgetPath }) AssetDatabase.DeleteAsset(asset);
            foreach (string asset in recorded) AssetDatabase.DeleteAsset(asset);
            recorded.Clear();
            foreach (string path in paths) if (File.Exists(path)) File.Delete(path);
            paths.Clear();
        }

        // ---- With the real recorder.

        [UnityTest]
        public IEnumerator JumpRestoresTheSceneExactlyAtEveryStep()
        {
            yield return Record(20, 179);
            int count = writer.StepCount(sceneId);
            var order = new List<int>(expected.Keys);
            var random = new System.Random(179);
            for (int i = order.Count - 1; i > 0; i--) { int j = random.Next(i + 1); (order[i], order[j]) = (order[j], order[i]); }
            foreach (int k in order)
            {
                Jumps.JumpTo(sceneId, k);
                Assert.AreEqual(k, Jumps.Position(sceneId), "the position after a jump to " + k);
                AssertDigest(expected[k], "the scene after a jump to step " + k + " of " + count);
            }
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(count, writer.StepCount(sceneId), "a jump is not a step");
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count, "a jump starts no branch");
        }

        [UnityTest]
        public IEnumerator UndoOfAJumpGoesBackAndRedoGoesThereAgain()
        {
            yield return Record(12, 1791);
            int head = writer.StepCount(sceneId);
            int k = Earliest(2);
            Jumps.JumpTo(sceneId, k);
            AssertDigest(expected[k], "the scene after the jump");
            Undo.PerformUndo();
            yield return null;
            Assert.AreEqual(head, Jumps.Position(sceneId), "Undo moves the position back");
            AssertDigest(expected[head], "the scene after Undo of the jump");
            Undo.PerformRedo();
            yield return null;
            Assert.AreEqual(k, Jumps.Position(sceneId), "Redo moves it to the step again");
            AssertDigest(expected[k], "the scene after Redo of the jump");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head, writer.StepCount(sceneId), "Undo and Redo of a jump are not steps");
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count);
        }

        [UnityTest]
        public IEnumerator EditingAfterGoingBackStartsABranchAndKeepsTheOldOne()
        {
            yield return Record(10, 1970);
            string main = Jumps.Branch(sceneId);
            int head = writer.StepCount(sceneId);
            int k = Earliest(2);
            Jumps.JumpTo(sceneId, k);
            Undo.IncrementCurrentGroup();
            GameObject cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
            cube.name = "HS_branch";
            Undo.RegisterCreatedObjectUndo(cube, "Create");
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => Jumps.Branch(sceneId) != main, "a new branch");
            yield return Quiet(writer, sceneId);
            string branch = Jumps.Branch(sceneId);
            int branchHead = Jumps.Length(sceneId);
            Assert.Greater(branchHead, k, "the edit is a step on the new branch");
            Assert.AreEqual(branchHead, Jumps.Position(sceneId));
            Assert.AreEqual(head, writer.StepCount(sceneId, main), "the old branch keeps its later steps");
            CollectionAssert.AreEqual(new[] { main, branch }, Jumps.Branches(sceneId));
            SceneState edited = Live(scene);

            Jumps.JumpTo(sceneId, head, main);
            Assert.AreEqual(main, Jumps.Branch(sceneId));
            AssertDigest(expected[head], "the old branch reopened at its last step");
            Jumps.JumpTo(sceneId, branchHead, branch);
            AssertDigest(edited, "the new branch reopened");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(2, Jumps.Branches(sceneId).Count);
            Assert.AreEqual(head, writer.StepCount(sceneId, main));
            Assert.AreEqual(branchHead, writer.StepCount(sceneId, branch));
        }

        [UnityTest]
        public IEnumerator RestoreSurvivesSavingAndReopeningTheScene()
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var objects = new List<GameObject>();
            for (int i = 0; i < 4; i++)
            {
                GameObject made = GameObject.CreatePrimitive(PrimitiveType.Cube);
                made.name = "HS_" + i;
                objects.Add(made);
            }
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ReopenPath)); // the scene's own IDs from here on
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            expected = new Dictionary<int, SceneState> { [writer.StepCount(sceneId)] = Live(scene) };
            for (int op = 0; op < 6; op++)
            {
                int before = writer.StepCount(sceneId);
                GameObject target = objects[op % objects.Count];
                Undo.IncrementCurrentGroup();
                if (op == 2) Undo.AddComponent<Rigidbody>(target).mass = 3f;
                else if (op == 4) Undo.SetTransformParent(objects[1].transform, objects[0].transform, "Parent");
                else
                {
                    Undo.RecordObject(target.transform, "Move");
                    target.transform.localPosition += new Vector3(op, 1, -op);
                }
                Undo.FlushUndoRecordObjects();
                yield return WaitUntil(() => writer.StepCount(sceneId) > before, "a step after operation " + op);
                yield return Quiet(writer, sceneId);
                expected[writer.StepCount(sceneId)] = Live(scene);
            }
            int head = writer.StepCount(sceneId), k = Earliest(1);
            Jumps.JumpTo(sceneId, k);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            scene = EditorSceneManager.OpenScene(ReopenPath, OpenSceneMode.Single);
            yield return null;
            Assert.AreEqual(sceneId, HindsightSceneCapture.GetSceneIdForHistory(scene));
            Assert.AreEqual(k, Jumps.Position(sceneId), "the position after reopening");
            AssertDigest(expected[k], "the reopened scene");
            Jumps.JumpTo(sceneId, head);
            AssertDigest(expected[head], "a jump forward after reopening");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head, writer.StepCount(sceneId));
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count);
        }

        [UnityTest]
        public IEnumerator AnUnchangedSceneOpenedAgainIsNotReadAndAChangedOneIs()
        {
            // #199 (U032): a scene its file holds as last saved is the state kept for it, adopted without a whole-scene read.
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            for (int i = 0; i < 3; i++) GameObject.CreatePrimitive(PrimitiveType.Cube).name = "HS_" + i;
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ReopenPath));
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            GameObject moved = GameObject.Find("HS_0");
            int before = writer.StepCount(sceneId);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(moved.transform, "Move");
            moved.transform.localPosition = new Vector3(4, 5, 6);
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => writer.StepCount(sceneId) > before, "the move as a step");
            yield return Quiet(writer, sceneId);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            SceneState saved = Live(scene);
            int reads = HindsightSceneCapture.WholeSceneReads(sceneId);

            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            scene = EditorSceneManager.OpenScene(ReopenPath, OpenSceneMode.Single);
            yield return null;
            Assert.AreEqual(reads, HindsightSceneCapture.WholeSceneReads(sceneId), "the unchanged scene is not read again");
            Assert.AreEqual(writer.StepCount(sceneId), Jumps.Position(sceneId), "still at the last step: the scene steps since change nothing in it");
            AssertDigest(saved, "the reopened scene");
            AssertDigest(writer.StateAt(sceneId, Jumps.Position(sceneId), out _), "the reopened scene against the state kept for it");

            // Changed outside the editor: read again, and the state adopted is the file's.
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            File.WriteAllText(ReopenPath, File.ReadAllText(ReopenPath).Replace("m_Name: HS_1", "m_Name: HS_Renamed"));
            AssetDatabase.ImportAsset(ReopenPath);
            scene = EditorSceneManager.OpenScene(ReopenPath, OpenSceneMode.Single);
            yield return null;
            Assert.AreEqual(reads + 1, HindsightSceneCapture.WholeSceneReads(sceneId), "the changed scene is read");
            Assert.IsNotNull(GameObject.Find("HS_Renamed"));
            AssertDigest(writer.StateNow(sceneId), "the changed scene against the state adopted for it");
        }

        [UnityTest]
        public IEnumerator AdoptingASceneScansNoObjectForItsAssetsAndADeleteStillNamesThem()
        {
            // #199 (U033): the asset manifests capture start keeps come from the state it adopts (read or kept), not from a
            // second pass over every object; a step still names exactly the assets a scan of the object finds.
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            const string materialPath = "Assets/HS199_Manifest.mat";
            recorded.Add(materialPath);
            AssetDatabase.CreateAsset(new Material(Shader.Find("Standard")), materialPath);
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            for (int i = 0; i < 3; i++) GameObject.CreatePrimitive(PrimitiveType.Cube).name = "HS_" + i;
            GameObject.Find("HS_1").GetComponent<MeshRenderer>().sharedMaterial = AssetDatabase.LoadAssetAtPath<Material>(materialPath);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ReopenPath));
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);

            int scans = HindsightSceneCapture.AssetScans;
            var steps = new List<HistoryRecord>();
            Action<HistoryRecord> onStep = steps.Add;
            HindsightSceneCapture.RecordCaptured += onStep;
            try
            {
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                yield return null;
                scene = EditorSceneManager.OpenScene(ReopenPath, OpenSceneMode.Single); // the kept state (U032)
                yield return null;
                Assert.AreEqual(scans, HindsightSceneCapture.AssetScans, "no object is scanned for its assets when the scene is adopted from its kept state");
                yield return DeleteNamesWhatAScanFinds("HS_1", steps);
                CollectionAssert.Contains(steps[steps.Count - 1].AssetGuids, AssetDatabase.AssetPathToGUID(materialPath));

                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                yield return null;
                File.WriteAllText(ReopenPath, File.ReadAllText(ReopenPath).Replace("m_Name: HS_2", "m_Name: HS_Renamed"));
                AssetDatabase.ImportAsset(ReopenPath);
                scans = HindsightSceneCapture.AssetScans;
                scene = EditorSceneManager.OpenScene(ReopenPath, OpenSceneMode.Single); // read: the file changed
                yield return null;
                Assert.AreEqual(scans, HindsightSceneCapture.AssetScans, "nor when it is read");
                yield return DeleteNamesWhatAScanFinds("HS_1", steps);
                yield return DeleteNamesWhatAScanFinds("HS_0", steps);
            }
            finally { HindsightSceneCapture.RecordCaptured -= onStep; }
        }

        private static IEnumerator DeleteNamesWhatAScanFinds(string name, List<HistoryRecord> steps)
        {
            GameObject gone = GameObject.Find(name);
            string[] scanned = HindsightSceneCapture.ScanAssetGuids(gone);
            Assert.IsNotNull(scanned);
            int count = steps.Count;
            Undo.IncrementCurrentGroup();
            Undo.DestroyObjectImmediate(gone);
            yield return WaitUntil(() => steps.Count > count, "the delete of " + name + " as a step");
            Assert.IsTrue(steps[steps.Count - 1].HasAssetManifest, name);
            CollectionAssert.AreEqual(scanned, steps[steps.Count - 1].AssetGuids, "the delete of " + name + " names what a scan finds");
        }

        [UnityTest]
        public IEnumerator AnObjectARestoreMadeAgainKeepsItsHistoryIdInANewEditorSession()
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            GameObject.CreatePrimitive(PrimitiveType.Cube).name = "HS_kept";
            GameObject gone = GameObject.CreatePrimitive(PrimitiveType.Sphere);
            gone.name = "HS_gone";
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ReopenPath));
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            string goneId = HindsightSceneCapture.GetObjectIdForHistory(gone);
            int before = writer.StepCount(sceneId);
            expected = new Dictionary<int, SceneState> { [before] = Live(scene) };
            Undo.IncrementCurrentGroup();
            Undo.DestroyObjectImmediate(gone);
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => writer.StepCount(sceneId) > before, "the delete as a step");
            yield return Quiet(writer, sceneId);
            int head = writer.StepCount(sceneId);
            expected[head] = Live(scene);
            Jumps.JumpTo(sceneId, before);
            GameObject made = GameObject.Find("HS_gone");
            Assert.NotNull(made, "the restore made the deleted object again");
            Assert.AreEqual(goneId, HindsightSceneCapture.GetObjectIdForHistory(made));
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            yield return null;

            // A new editor session keeps no SessionState (the key is the recorder's), and the scene is read again.
            SessionState.EraseString("Hindsight.ObjectRestored." + SessionId.Of(made));
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            scene = EditorSceneManager.OpenScene(ReopenPath, OpenSceneMode.Single);
            yield return null;
            Assert.AreEqual(goneId, HindsightSceneCapture.GetObjectIdForHistory(GameObject.Find("HS_gone")), "the made object's history ID");
            Assert.AreEqual(before, Jumps.Position(sceneId));
            AssertDigest(expected[before], "the reopened scene");
            Jumps.JumpTo(sceneId, head);
            AssertDigest(expected[head], "a jump forward deletes it again");
            Assert.IsNull(GameObject.Find("HS_gone"));
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head, writer.StepCount(sceneId), "no step");
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count);
        }

        // ---- #269: what changed while nothing recorded (Record off, outside Unity) is one step.

        private readonly List<KeyValuePair<string, int>> catchUps = new List<KeyValuePair<string, int>>();

        // c under b under a, then a under c: b stays under a, and each way one object goes below its own child (#366).
        [UnityTest]
        public IEnumerator AJumpAcrossSwappedParentsRestoresBothWays()
        {
            yield return RecordThreeCubes();
            Transform a = GameObject.Find("HS269_0").transform, b = GameObject.Find("HS269_1").transform, c = GameObject.Find("HS269_2").transform;
            string Parents() => string.Join(" ", Array.ConvertAll(new[] { a, b, c }, t => (t.parent != null ? t.parent.name : "-") + t.localPosition));
            IEnumerator Under(Transform child, Transform parent)
            {
                int before = writer.StepCount(sceneId);
                Undo.IncrementCurrentGroup();
                Undo.SetTransformParent(child, parent, "Parent");
                yield return WaitUntil(() => writer.StepCount(sceneId) > before, "the step of a new parent");
                yield return Quiet(writer, sceneId);
            }
            yield return Under(b, a);
            yield return Under(c, b);
            int first = writer.Position(sceneId);
            string wasFirst = Parents();
            yield return Under(c, null);
            yield return Under(a, c);
            int last = writer.Position(sceneId);
            string wasLast = Parents();
            Jumps.JumpTo(sceneId, first);
            string back = Parents();
            Jumps.JumpTo(sceneId, last);
            Assert.AreEqual(wasFirst + " | " + wasLast, back + " | " + Parents());
        }

        /// <summary>Notes each catch-up step written: its name and the step count after it.</summary>
        private void NoteCatchUp(Hindsight.Data.HistoryRecord record)
        {
            string payload = System.Text.Encoding.UTF8.GetString(record.CopyPayload());
            foreach (string name in new[] { HindsightSceneCapture.ChangesWhileOff, HindsightSceneCapture.ChangesOutside })
                if (payload.Contains("\"name\":\"" + name + "\""))
                    catchUps.Add(new KeyValuePair<string, int>(name, ((EngineStepWriter)HindsightSceneCapture.DefaultWriter).StepCount(record.SceneId)));
        }

        /// <summary>A saved scene with three cubes, each made by the real recorder as a step.</summary>
        private IEnumerator RecordThreeCubes()
        {
            yield return Record(0, 0);
            for (int i = 0; i < 3; i++)
            {
                int before = writer.StepCount(sceneId);
                Undo.IncrementCurrentGroup();
                GameObject cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
                cube.name = "HS269_" + i;
                cube.transform.position = new Vector3(i * 2, 0, 0);
                Undo.RegisterCreatedObjectUndo(cube, "Create");
                yield return WaitUntil(() => writer.StepCount(sceneId) > before, "the step of cube " + i);
                yield return Quiet(writer, sceneId);
            }
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            HindsightSceneCapture.RecordCaptured += NoteCatchUp;
        }

        private IEnumerator SetRecord(bool on)
        {
            HindsightSettings.Preferences.recordingEnabled = on;
            HindsightSettings.Save();
            if (on) yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to restart");
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
        }

        private IEnumerator Reopen()
        {
            string path = scene.path;
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            scene = EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
            yield return null;
            Assert.AreEqual(sceneId, HindsightSceneCapture.GetSceneIdForHistory(scene));
        }

        [UnityTest]
        public IEnumerator ASavedCopyIsNotASaveOfTheScene()
        {
            yield return RecordThreeCubes();
            int saved = writer.StepCount(sceneId);
            Transform cube = GameObject.Find("HS269_0").transform;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(cube, "Move");
            cube.position = new Vector3(0, 9, 0);
            yield return WaitUntil(() => writer.StepCount(sceneId) > saved, "the step of the move");
            yield return Quiet(writer, sceneId);
            string copy = scene.path.Replace(".unity", "_copy.unity");
            try
            {
                Assert.IsTrue(EditorSceneManager.SaveScene(scene, copy, true), "the copy saves");
                yield return Reopen();
                Assert.AreEqual(0f, GameObject.Find("HS269_0").transform.position.y, "the scene's own file never had the move");
                Assert.AreEqual(saved, writer.Position(sceneId), "the history is where the scene's own file was saved");
            }
            finally { AssetDatabase.DeleteAsset(copy); }
        }

        [UnityTest]
        public IEnumerator ChangesWhileRecordWasOffAreOneStepThatGoesBackToTheRecordedValues()
        {
            yield return RecordThreeCubes();
            int head = writer.StepCount(sceneId);
            SceneState recordedState = Live(scene);
            try
            {
                yield return SetRecord(false);
                GameObject a = GameObject.Find("HS269_0"), b = GameObject.Find("HS269_1"), c = GameObject.Find("HS269_2");
                a.transform.localPosition = new Vector3(5, 6, 7);
                a.name = "HS269_moved";
                b.GetComponent<BoxCollider>().size = new Vector3(3, 2, 1);
                UnityEngine.Object.DestroyImmediate(b.GetComponent<MeshRenderer>());
                b.transform.SetSiblingIndex(0);
                UnityEngine.Object.DestroyImmediate(c);
                new GameObject("HS269_made", typeof(Rigidbody)).transform.position = Vector3.one;
                yield return null;
                yield return null;
                SceneState edited = Live(scene);
                Assert.IsNotEmpty(recordedState.Differences(edited, 1));
                // The step alone rebuilds the new state (a jump uses it when the checkpoint after it is damaged).
                SceneState rebuilt = recordedState.Clone();
                rebuilt.Apply(recordedState.StepTo(edited, sceneId, HindsightSceneCapture.ChangesWhileOff));
                CollectionAssert.IsEmpty(rebuilt.Differences(edited, 12), "the step applied to the recorded state");
                Assert.IsTrue(rebuilt.Same(edited), "Same agrees with Differences");
                Assert.IsFalse(recordedState.Same(edited), "Same sees the changes");

                yield return SetRecord(true);
                Assert.AreEqual(head + 1, writer.StepCount(sceneId), "one step for what changed while Record was off");
                CollectionAssert.AreEqual(new[] { new KeyValuePair<string, int>(HindsightSceneCapture.ChangesWhileOff, head + 1) }, catchUps);
                AssertDigest(edited, "Record on leaves the scene as it is");
                Jumps.JumpTo(sceneId, head);
                AssertDigest(recordedState, "going back over the step: the recorded values");
                Jumps.JumpTo(sceneId, head + 1);
                AssertDigest(edited, "forward again: the changes made while Record was off");
                yield return Quiet(writer, sceneId);
                Assert.AreEqual(head + 1, writer.StepCount(sceneId), "no other step");
            }
            finally
            {
                HindsightSceneCapture.RecordCaptured -= NoteCatchUp;
                if (!HindsightSettings.Preferences.recordingEnabled) { HindsightSettings.Preferences.recordingEnabled = true; HindsightSettings.Save(); }
            }
        }

        [UnityTest]
        public IEnumerator ASceneFileChangedOutsideUnityIsOneStepWhenReopened()
        {
            yield return RecordThreeCubes();
            SceneState saved = Live(scene);
            try
            {
                // As a git pull would, while the scene is open; then Unity reloads it.
                string text = File.ReadAllText(scene.path);
                StringAssert.Contains("m_Name: HS269_0", text);
                File.WriteAllText(scene.path, text.Replace("m_Name: HS269_0", "m_Name: HS269_pulled"));
                AssetDatabase.ImportAsset(scene.path, ImportAssetOptions.ForceUpdate);
                int reads = HindsightSceneCapture.WholeSceneReads(sceneId);
                yield return Reopen();
                Assert.AreEqual(reads + 1, HindsightSceneCapture.WholeSceneReads(sceneId), "the changed file's fingerprint lets the compare run");
                Assert.NotNull(GameObject.Find("HS269_pulled"), "the reopened scene is the file's");
                SceneState outside = Live(scene);

                Assert.AreEqual(1, catchUps.Count, "one step for the change made outside Unity");
                Assert.AreEqual(HindsightSceneCapture.ChangesOutside, catchUps[0].Key);
                int at = catchUps[0].Value;
                Jumps.JumpTo(sceneId, at - 1);
                AssertDigest(saved, "going back over the step: the scene as last saved in Unity");
                Jumps.JumpTo(sceneId, at);
                AssertDigest(outside, "forward again: the file's change");
            }
            finally { HindsightSceneCapture.RecordCaptured -= NoteCatchUp; }
        }

        [UnityTest]
        public IEnumerator NoCatchUpStepWhenNothingChanged()
        {
            yield return RecordThreeCubes();
            int head = writer.StepCount(sceneId);
            SceneState saved = Live(scene);
            int reads = HindsightSceneCapture.WholeSceneReads(sceneId);
            try
            {
                // #236's fingerprint sits in front of #269's compare: the scene as its file was saved isn't read or compared.
                yield return Reopen();
                Assert.AreEqual(reads, HindsightSceneCapture.WholeSceneReads(sceneId), "the unchanged scene is adopted by its fingerprint");
                Assert.IsEmpty(catchUps, "no catch-up step when reopened unchanged");
                yield return Quiet(writer, sceneId);
                head = writer.StepCount(sceneId); // the reopen's scene steps
                yield return SetRecord(false);
                yield return null;
                yield return SetRecord(true);
                Assert.AreEqual(head, writer.StepCount(sceneId), "Record off and on again with nothing changed");
                yield return Reopen();
                yield return Quiet(writer, sceneId);
                AssertDigest(saved, "the reopened scene");
                Assert.IsEmpty(catchUps, "no catch-up step when nothing changed");
            }
            finally
            {
                HindsightSceneCapture.RecordCaptured -= NoteCatchUp;
                if (!HindsightSettings.Preferences.recordingEnabled) { HindsightSettings.Preferences.recordingEnabled = true; HindsightSettings.Save(); }
            }
        }

        [UnityTest]
        public IEnumerator PositionAndBranchesSurviveADomainReload()
        {
            const string Key = "Hindsight.Tests.Reload179";
            if (SessionState.GetString(Key, "").Length == 0)
            {
                yield return Record(8, 1972);
                string main = Jumps.Branch(sceneId);
                int head = writer.StepCount(sceneId), k = Earliest(2);
                Jumps.JumpTo(sceneId, k);
                Undo.IncrementCurrentGroup();
                Undo.RegisterCreatedObjectUndo(new GameObject("HS_reload"), "Create");
                Undo.FlushUndoRecordObjects();
                yield return WaitUntil(() => Jumps.Branch(sceneId) != main, "a new branch");
                yield return Quiet(writer, sceneId);
                Jumps.JumpTo(sceneId, k + 1, main); // behind the old branch's last step
                string[] saved = { sceneId, main, Jumps.Branch(sceneId), (k + 1).ToString(), head.ToString(),
                    string.Join(",", Jumps.Branches(sceneId)), Live(scene).Digest(), expected[head].Digest(), recorded[0] };
                SessionState.SetString(Key, string.Join("|", saved));
                EditorUtility.RequestScriptReload();
                yield return new WaitForDomainReload();
            }
            // A new domain: every static is new, the recorder starts again from the journal and the loaded scene.
            string[] was = SessionState.GetString(Key, "").Split('|');
            SessionState.EraseString(Key);
            recorded.Add(was[8]);
            savedEvery = EngineStepWriter.DefaultCheckpointEvery;
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording after the reload");
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            scene = SceneManager.GetActiveScene();
            sceneId = was[0];
            Assert.AreEqual(sceneId, HindsightSceneCapture.GetSceneIdForHistory(scene));
            Assert.AreEqual(was[2], Jumps.Branch(sceneId), "the branch after the reload");
            Assert.AreEqual(was[1], was[2], "it is the old branch");
            Assert.AreEqual(int.Parse(was[3]), Jumps.Position(sceneId), "the position after the reload");
            Assert.AreEqual(was[5], string.Join(",", Jumps.Branches(sceneId)), "both branches after the reload");
            Assert.AreEqual(was[6], Live(scene).Digest(), "the scene after the reload");
            Jumps.JumpTo(sceneId, int.Parse(was[4]));
            Assert.AreEqual(was[7], Live(scene).Digest(), "a jump to the old branch's last step after the reload");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(int.Parse(was[4]), writer.StepCount(sceneId), "no step");
        }

        // ---- The store alone: what a domain reload or reopening the project reads back.

        [Test]
        public void PositionAndBranchesSurviveReopeningTheJournal()
        {
            EngineStepWriter.CheckpointEvery = 4;
            string path = Path.Combine(Path.GetTempPath(), "hs179-" + Guid.NewGuid().ToString("N") + ".journal");
            paths.Add(path);
            string a, b;
            var digests = new Dictionary<string, string>();
            using (var w = new EngineStepWriter(path))
            {
                w.Baseline("s", Grid(3));
                for (int i = 1; i <= 10; i++) w.Write(Move("s", "o" + i % 3, i));
                a = w.BranchOf("s");
                w.MoveCursor("s", a, 6);
                Assert.AreEqual(10, w.StepCount("s"), "a jump drops nothing");
                w.Write(Move("s", "o0", 100));
                b = w.BranchOf("s");
                Assert.AreNotEqual(a, b, "a step after a jump back starts a branch");
                Assert.AreEqual(7, w.StepCount("s", b));
                Assert.AreEqual(10, w.StepCount("s", a), "the old branch keeps its steps");
                CollectionAssert.AreEquivalent(new[] { "o0" }, w.ObjectsBetween("s", a, 6, b, 7));
                w.MoveCursor("s", a, 9);
                foreach (string branch in new[] { a, b })
                    for (int k = 0; k <= w.StepCount("s", branch); k++) digests[branch + k] = w.StateAt("s", branch, k, out _).Digest();
                Assert.AreNotEqual(digests[a + 7], digests[b + 7]);
            }
            using (var reopened = new EngineStepWriter(path))
            {
                Assert.AreEqual(a, reopened.BranchOf("s"));
                Assert.AreEqual(9, reopened.Position("s"));
                CollectionAssert.AreEqual(new[] { a, b }, reopened.BranchesOf("s"));
                foreach (string branch in new[] { a, b })
                    for (int k = 0; k <= reopened.StepCount("s", branch); k++)
                        Assert.AreEqual(digests[branch + k], reopened.StateAt("s", branch, k, out _).Digest(), "branch " + branch + " step " + k);
                reopened.Write(Move("s", "o1", 200));
                Assert.AreEqual(3, reopened.BranchesOf("s").Count, "editing at step 9 of 10 branches again");
                Assert.AreEqual(10, reopened.StepCount("s"));
            }
        }

        // ---- Budgets: 5,000 objects, 1,000 steps, through the real jump (restore, Undo, the recorder taking it in).

        [UnityTest]
        public IEnumerator JumpBudgetsOnFiveThousandObjects()
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            EngineStepWriter.CheckpointEvery = EngineStepWriter.DefaultCheckpointEvery;
            string path = Path.Combine(Path.GetTempPath(), "hs179-" + Guid.NewGuid().ToString("N") + ".journal");
            paths.Add(path);
            writer = new EngineStepWriter(path);
            HindsightSceneCapture.StepWriter = writer;
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var all = new List<GameObject>();
            HindsightSceneCapture.Suspended = true; // made without steps: saving adopts the scene as it is
            try
            {
                for (int i = 0; i < 5000; i++)
                {
                    GameObject go = GameObject.CreatePrimitive(i % 2 == 0 ? PrimitiveType.Cube : PrimitiveType.Sphere);
                    go.name = "HS_" + i;
                    if (i >= 10 && i % 10 != 0) go.transform.SetParent(all[i - i % 10].transform, false);
                    go.transform.localPosition = new Vector3(i % 71, i % 13, i % 29);
                    all.Add(go);
                }
            }
            finally { HindsightSceneCapture.Suspended = false; }
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, BudgetPath));
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Assert.AreEqual(1, writer.StepCount(sceneId), "saving adopted the scene: its only step is the save under a new path (#183)");
            Assert.AreEqual(HindsightSceneEvents.Saved, writer.RecordAt(sceneId, 0).Kind);
            SceneState baseline = writer.StateAt(sceneId, 0, out _);
            var random = new System.Random(5000);
            for (int i = 1; i <= 1000; i++)
            {
                string id = HindsightSceneCapture.GetObjectIdForHistory(all[random.Next(5000)]);
                writer.Write(Move(sceneId, id, i, baseline.Objects[id].State));
            }
            writer.MoveCursor(sceneId, writer.BranchOf(sceneId), 0); // the scene is at step 0

            double Jump(int k)
            {
                var clock = Stopwatch.StartNew();
                Jumps.JumpTo(sceneId, k);
                return clock.Elapsed.TotalMilliseconds;
            }
            var far = new List<double>();
            foreach (int k in new[] { 1000, 3, 517, 999, 250, 750 }) far.Add(Jump(k));
            var one = new List<double>();
            foreach (int k in new[] { 751, 752, 751, 750, 749, 748, 701, 700, 699, 698, 699, 700, 701 })
            {
                if (Math.Abs(k - Jumps.Position(sceneId)) != 1) Jump(k);
                else one.Add(Jump(k));
            }
            // Unity reports a jump's writes next update; the recorder took them in already, so they cost it next to nothing.
            yield return Quiet(writer, sceneId);
            Jump(0);
            TimeSpan recorderBefore = HindsightSceneCapture.RecorderTime;
            yield return Quiet(writer, sceneId);
            double recorder = (HindsightSceneCapture.RecorderTime - recorderBefore).TotalMilliseconds;
            string report = string.Format(System.Globalization.CultureInfo.InvariantCulture,
                "#179 jump budgets, 5,000 objects, 1,000 steps, N={0}: one step median {1:F1} ms, worst {2:F1} ms; far jump median {3:F0} ms, worst {4:F0} ms; recorder after a far jump {5:F1} ms",
                EngineStepWriter.CheckpointEvery, Median(new List<double>(one)), Max(one), Median(new List<double>(far)), Max(far), recorder);
            // #283 decision 42: on a busy PC the budgets scale by PerfTests' load margin (1 when idle, at most 4), as PerfTests' do.
            double load = PerfTests.LoadFactor(PerfTests.SpinMs());
            report += string.Format(System.Globalization.CultureInfo.InvariantCulture, "; load margin x{0:F2}", load);
            Debug.Log(report);
            AssertDigest(writer.StateAt(sceneId, Jumps.Position(sceneId), out _), "the big scene after the jumps");
            Assert.Less(Median(new List<double>(one)), OneStepMs * load, report);
            Assert.Less(Max(far), AnyJumpMs * load, report);
            Assert.Less(recorder, RecorderAfterJumpMs * load, report);
            Assert.AreEqual(1001, writer.StepCount(sceneId), "jumps are not steps: the save step (#183) and the 1,000 moves");
        }

        // ---- Helpers

        /// <summary>A random history of <paramref name="ops"/> Undo operations, made by the real recorder in a new scene;
        /// <see cref="expected"/> holds the live scene after each step.</summary>
        // The review on #173, problem 10: an edit made without Undo on an object nothing watches (not selected, not among
        // the 32 most recently changed) is recorded before a jump, so the jump restores the recorded past, not a mix of
        // past and present, and the edit stays restorable at the newest step.
        [UnityTest]
        public IEnumerator AJumpFirstRecordsAnEditNothingWatchedSoItRestoresThePastAndKeepsTheEdit()
        {
            yield return Record(3, 1810);
            Undo.IncrementCurrentGroup();
            var other = new GameObject("HS_quiet2", typeof(BoxCollider));
            Undo.RegisterCreatedObjectUndo(other, "Create another quiet");
            int first = writer.StepCount(sceneId);
            yield return WaitUntil(() => writer.StepCount(sceneId) > first, "the other quiet object's step");
            yield return Quiet(writer, sceneId);
            Undo.IncrementCurrentGroup();
            var quiet = new GameObject("HS_quiet", typeof(BoxCollider));
            Undo.RegisterCreatedObjectUndo(quiet, "Create quiet");
            int before = writer.StepCount(sceneId);
            yield return WaitUntil(() => writer.StepCount(sceneId) > before, "the quiet object's step");
            yield return Quiet(writer, sceneId);
            int past = writer.StepCount(sceneId);
            SceneState pastState = Live(scene);
            Undo.IncrementCurrentGroup();
            for (int i = 0; i < 33; i++) Undo.RegisterCreatedObjectUndo(new GameObject("HS_many" + i), "Create many");
            yield return WaitUntil(() => writer.StepCount(sceneId) > past, "the step of 33 objects");
            yield return Quiet(writer, sceneId);
            Selection.activeObject = null;
            int head = writer.StepCount(sceneId);

            quiet.GetComponent<BoxCollider>().size = new Vector3(3, 1, 1); // as a script would, without Undo
            for (double until = EditorApplication.timeSinceStartup + 1; EditorApplication.timeSinceStartup < until;) yield return null;
            Assert.AreEqual(head, writer.StepCount(sceneId), "nothing watches the quiet object, so the recorder made no step");
            SceneState edited = Live(scene);

            Jumps.JumpTo(sceneId, past);
            AssertDigest(pastState, "the scene after the jump: the recorded past");
            Jumps.JumpTo(sceneId, Jumps.Length(sceneId));
            AssertDigest(edited, "the newest step: the edit is kept");
            HindsightRestore.RecordUnwatchedEdits = false; // the switch: the jump leaves such an edit in place
            try
            {
                other.GetComponent<BoxCollider>().size = new Vector3(5, 1, 1); // no step between names it
                int length = Jumps.Length(sceneId);
                Jumps.JumpTo(sceneId, past);
                Assert.AreEqual(length, Jumps.Length(sceneId), "switched off, no step is recorded first");
                Assert.AreEqual(new Vector3(5, 1, 1), other.GetComponent<BoxCollider>().size);
            }
            finally { HindsightRestore.RecordUnwatchedEdits = true; }
        }

        // ---- References to what a jump makes again (#419).

        private IEnumerator Operation(string what, Action change)
        {
            int before = Jumps.Position(sceneId);
            Undo.IncrementCurrentGroup();
            change();
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => Jumps.Position(sceneId) > before, "a step after: " + what);
            yield return Quiet(writer, sceneId);
        }

        private static readonly string[] ReferenceKinds = { "field", "array and list", "nested class", "managed reference", "UnityEvent",
            "second component of its type", "joint", "constraint", "LOD group", "probe anchor", "prefab instance" };

        private void PointAt(GameObject target, GameObject from, string kind)
        {
            var m = from.GetComponent<HindsightReferenceFixture>();
            switch (kind)
            {
                case "field": m.target = target; m.part = target.transform; break;
                case "array and list": m.array = new[] { null, target }; m.list = new List<Transform> { target.transform, null, target.transform }; break;
                case "nested class": m.nested.inner.body = target.GetComponent<Rigidbody>(); break;
                case "managed reference": m.managed = new HindsightReferenceFixture.Holder { at = target.transform }; break;
                case "UnityEvent": UnityEditor.Events.UnityEventTools.AddBoolPersistentListener(m.done, target.SetActive, true); break;
                case "second component of its type": m.part = target.GetComponents<BoxCollider>()[1]; break;
                case "joint": from.AddComponent<FixedJoint>().connectedBody = target.GetComponent<Rigidbody>(); break;
                case "constraint":
                    from.AddComponent<UnityEngine.Animations.ParentConstraint>().AddSource(
                        new UnityEngine.Animations.ConstraintSource { sourceTransform = target.transform, weight = 1 });
                    break;
                case "LOD group": from.AddComponent<LODGroup>().SetLODs(new[] { new LOD(0.5f, new Renderer[] { target.GetComponent<MeshRenderer>() }) }); break;
                case "probe anchor": from.AddComponent<MeshRenderer>().probeAnchor = target.transform; break;
                case "prefab instance":
                    string path = "Assets/HS419_" + Guid.NewGuid().ToString("N") + ".prefab";
                    recorded.Add(path);
                    PrefabUtility.SaveAsPrefabAssetAndConnect(from, path, InteractionMode.AutomatedAction);
                    m.target = target;
                    PrefabUtility.RecordPrefabInstancePropertyModifications(m);
                    break;
                default: Assert.Fail(kind); break;
            }
        }

        [UnityTest]
        public IEnumerator AJumpBackOverADeletePointsReferencesAtTheObjectMadeAgain([ValueSource(nameof(ReferenceKinds))] string kind)
        {
            GameObject target = null;
            yield return Record(0, 419, () =>
            {
                target = new GameObject("HS_target", typeof(Rigidbody), typeof(BoxCollider), typeof(BoxCollider), typeof(MeshRenderer));
                PointAt(target, new GameObject("HS_m", typeof(HindsightReferenceFixture)), kind);
            });
            int step = Jumps.Position(sceneId);
            SceneState with = Live(scene);
            yield return Operation("delete", () => Undo.DestroyObjectImmediate(target));
            int head = Jumps.Position(sceneId);
            Jumps.JumpTo(sceneId, step);
            AssertDigest(with, kind + ": the scene after the jump back");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head, writer.StepCount(sceneId), "the references written are not a step");
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count, "nor a branch");
        }

        [UnityTest]
        public IEnumerator ReferencesAmongObjectsMadeAgainFollowTheJumpItsUndoAndItsRedo()
        {
            GameObject parent = null, child = null, a = null, b = null, body = null, watcher = null;
            HindsightReferenceFixture On(GameObject g) => g.GetComponent<HindsightReferenceFixture>();
            yield return Record(0, 419, () =>
            {
                Type f = typeof(HindsightReferenceFixture);
                parent = new GameObject("HS_parent", f); child = new GameObject("HS_child", f); a = new GameObject("HS_a", f);
                b = new GameObject("HS_b", f); body = new GameObject("HS_body", typeof(Rigidbody)); watcher = new GameObject("HS_watcher", f);
                child.transform.SetParent(parent.transform);
                On(parent).target = child; On(child).target = parent; On(a).target = b; On(b).target = a;
                On(watcher).list = new List<Transform> { child.transform, a.transform };
                On(watcher).nested.inner.body = body.GetComponent<Rigidbody>();
                On(watcher).target = a;
            });
            yield return Operation("empty a field", () => { Undo.RecordObject(On(watcher), "Empty"); On(watcher).target = null; });
            int step = Jumps.Position(sceneId);
            SceneState with = Live(scene);
            yield return Operation("delete a parent and its child", () => Undo.DestroyObjectImmediate(parent));
            yield return Operation("delete one of two that point at each other", () => Undo.DestroyObjectImmediate(a));
            yield return Operation("delete a component", () => Undo.DestroyObjectImmediate(body.GetComponent<Rigidbody>()));
            int head = Jumps.Position(sceneId);
            SceneState without = Live(scene);
            Jumps.JumpTo(sceneId, step);
            AssertDigest(with, "after the jump back");
            Assert.IsTrue(On(watcher).target == null, "the field emptied on purpose stays empty");
            Undo.PerformUndo();
            yield return null;
            AssertDigest(without, "after Undo of the jump");
            Undo.PerformRedo();
            yield return null;
            AssertDigest(with, "after Redo of the jump");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head, writer.StepCount(sceneId), "no step came of it");
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count);
        }

        [UnityTest]
        public IEnumerator RestoringADeletedObjectPointsReferencesAtIt()
        {
            GameObject target = null;
            yield return Record(0, 419, () =>
            {
                target = new GameObject("HS_target");
                PointAt(target, new GameObject("HS_m", typeof(HindsightReferenceFixture)), "field");
            });
            int step = Jumps.Position(sceneId);
            string id = HindsightSceneCapture.GetObjectIdForHistory(target);
            SceneState with = Live(scene);
            yield return Operation("delete", () => Undo.DestroyObjectImmediate(target));
            int head = Jumps.Position(sceneId);
            Jumps.RestoreObject(sceneId, id, step);
            AssertDigest(with, "after the restore");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head + 1, Jumps.Position(sceneId), "the restore is one step");
            Undo.PerformUndo();
            yield return null;
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head, Jumps.Position(sceneId), "Undo of it goes back over that step and adds none");
        }

        [UnityTest]
        public IEnumerator AJumpBackOverADeleteInFiveThousandObjectsIsWithinItsBudget()
        {
            GameObject target = null;
            HindsightReferenceFixture m = null;
            yield return Record(0, 419, () =>
            {
                for (int i = 0; i < 5000; i++) GameObject.CreatePrimitive(PrimitiveType.Cube).name = "HS_" + i;
                target = new GameObject("HS_target");
                m = new GameObject("HS_m", typeof(HindsightReferenceFixture)).GetComponent<HindsightReferenceFixture>();
                m.target = target;
            });
            int step = Jumps.Position(sceneId);
            var times = new List<double>();
            for (int i = 0; i < 5; i++)
            {
                if (i == 0) yield return Operation("delete", () => Undo.DestroyObjectImmediate(target));
                else Jumps.JumpTo(sceneId, step + 1);
                var watch = Stopwatch.StartNew();
                Jumps.JumpTo(sceneId, step);
                times.Add(watch.Elapsed.TotalMilliseconds);
            }
            Debug.Log("#419 jump back over a delete, 5,000 objects, ms: " + string.Join(" ", times.ConvertAll(t => t.ToString("F1"))));
            Assert.Less(Max(times), AnyJumpMs * PerfTests.LoadFactor(PerfTests.SpinMs()), "#283 decision 42: scaled by the load margin, 1 on an idle PC");
            Assert.IsTrue(m.target != null, "the field names the object made again");
        }

        private IEnumerator Record(int ops, int seed, Action build = null)
        {
            EngineStepWriter.CheckpointEvery = 4;
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            build?.Invoke();
            string path = "Assets/HS179_" + Guid.NewGuid().ToString("N") + ".unity";
            recorded.Add(path);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            Assert.NotNull(writer, "the engine writer records steps");
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            expected = new Dictionary<int, SceneState> { [writer.StepCount(sceneId)] = Live(scene) };
            var random = new System.Random(seed);
            var objects = new List<GameObject>();
            for (int op = 0; op < ops; op++)
            {
                int before = writer.StepCount(sceneId);
                Operate(random, objects, op);
                yield return WaitUntil(() => writer.StepCount(sceneId) > before, "a step after operation " + op);
                yield return Quiet(writer, sceneId);
                expected[writer.StepCount(sceneId)] = Live(scene);
            }
        }

        private int Earliest(int atLeast)
        {
            int best = int.MaxValue;
            foreach (int k in expected.Keys) if (k >= atLeast && k < best) best = k;
            return best;
        }

        private void AssertDigest(SceneState want, string what)
        {
            SceneState live = Live(scene);
            if (live.Digest() == want.Digest()) return;
            Assert.Fail(what + " differs:\n" + string.Join("\n", want.Differences(live, 12)));
        }

        private static double Max(List<double> values)
        {
            double max = 0;
            foreach (double v in values) max = Math.Max(max, v);
            return max;
        }
    }
}
