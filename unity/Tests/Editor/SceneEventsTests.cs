using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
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
    /// <summary>Scene-level steps (#183, ported onto the engine step writer): a scene made, opened or loaded, unloaded, removed or closed, saved
    /// under a new path, or renamed in the Project is a step in that scene's own timeline; a scene deleted
    /// in the Project takes its history with it; and the Editor state that is never recorded is named.</summary>
    public class SceneEventsTests
    {
        private const double TimeoutSeconds = 15;
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;
        // A folder of its own for each test: Unity gives an asset made again at a deleted path the same GUID,
        // and the asset-deletion policy would then remove that scene's records as they arrive.
        private string Folder;

        [Serializable]
        private class ScenePayload
        {
            public string sceneId, name, path, previousSceneId, previousName, previousPath, mode;
            public bool removed, discardedChanges;
        }

        [Serializable] private class StepPayload { public ScenePayload scene; }
        [Serializable] private class ObjectPayload { public Entry[] objects; }
        [Serializable] private class Entry { public State before; public State after; }
        [Serializable] private class State { public string name; }

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            string folderName = "HS_SceneEvents_" + Guid.NewGuid().ToString("N").Substring(0, 8);
            Folder = "Assets/" + folderName;
            AssetDatabase.CreateFolder("Assets", folderName);
            // A saved base scene: Unity creates a scene additively only next to saved ones.
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, Folder + "/HS_Base.unity"), "the base scene should save");
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            yield return ChangeAndSettle("HS_Seed");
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
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            if (AssetDatabase.IsValidFolder(Folder)) AssetDatabase.DeleteAsset(Folder);
        }

        [UnityTest]
        public IEnumerator ANewSceneIsAStepInItsTimelineAfterTheCloseOfTheSceneItReplaces()
        {
            string baseId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Scene made = EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);
            string madeId = HindsightSceneCapture.GetSceneIdForHistory(made);

            yield return WaitForStep("scene-created", madeId);
            HistoryRecord created = Step("scene-created", madeId);
            Assert.AreEqual("single", Read(created).mode);
            HistoryRecord closed = Step("scene-closed", baseId);
            Assert.IsNotNull(closed, "the base scene it replaces should get a close step");
            Assert.IsTrue(Read(closed).removed, "a scene replaced by a new one leaves the Hierarchy");
            Assert.Less(captured.IndexOf(closed), captured.IndexOf(created), "the close comes before the making");

            yield return WaitInTimeline(madeId, created.Id);
            yield return WaitInTimeline(baseId, closed.Id);
        }

        [UnityTest]
        public IEnumerator AnAdditiveNewSceneAndItsRemovalAreSteps()
        {
            Scene extra = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
            string extraId = HindsightSceneCapture.GetSceneIdForHistory(extra);
            yield return WaitForStep("scene-created", extraId);
            Assert.AreEqual("additive", Read(Step("scene-created", extraId)).mode);
            Assert.IsNull(Step("scene-closed", HindsightSceneCapture.GetSceneIdForHistory(scene)),
                "making a scene additively closes nothing");

            Assert.IsTrue(EditorSceneManager.CloseScene(extra, true));
            yield return WaitForStep("scene-closed", extraId);
            Assert.IsTrue(Read(Step("scene-closed", extraId)).removed);
        }

        [UnityTest]
        public IEnumerator OpeningUnloadingLoadingAndClosingASceneAreSteps()
        {
            string path = MakeSceneAsset("HS_Open");
            string id = AssetDatabase.AssetPathToGUID(path);
            string baseId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            captured.Clear();

            Scene opened = EditorSceneManager.OpenScene(path, OpenSceneMode.Additive);
            Assert.IsTrue(EditorSceneManager.CloseScene(opened, false), "unload");
            opened = EditorSceneManager.OpenScene(path, OpenSceneMode.Additive);
            Assert.IsTrue(EditorSceneManager.CloseScene(opened, true), "remove");
            EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
            yield return WaitUntil(() => Steps(id).Count >= 5, "five scene steps for " + path);

            List<HistoryRecord> steps = Steps(id);
            CollectionAssert.AreEqual(
                new[] { "scene-opened", "scene-closed", "scene-opened", "scene-closed", "scene-opened" },
                steps.ConvertAll(r => r.Kind));
            Assert.AreEqual("additive", Read(steps[0]).mode);
            Assert.IsFalse(Read(steps[1]).removed, "an unloaded scene stays in the Hierarchy");
            Assert.IsTrue(Read(steps[3]).removed);
            Assert.AreEqual("single", Read(steps[4]).mode);
            Assert.AreEqual(path, Read(steps[4]).path);
            HistoryRecord baseClosed = Step("scene-closed", baseId);
            Assert.IsNotNull(baseClosed, "opening a scene alone closes the base scene");
            Assert.Less(captured.IndexOf(baseClosed), captured.IndexOf(steps[4]));

            yield return WaitInTimeline(id, steps[4].Id);
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(id))
            {
                var kinds = new List<string>();
                for (int i = 0; i < history.Count; i++) kinds.Add(history.ReadAt(i).Kind);
                int first = kinds.IndexOf("scene-opened");
                Assert.GreaterOrEqual(first, 0);
                CollectionAssert.AreEqual(steps.ConvertAll(r => r.Kind), kinds.GetRange(first, 5),
                    "the steps reach the scene's timeline in order");
            }
        }

        [UnityTest]
        public IEnumerator StartingCaptureWhileItMovesStepsIntoASceneFileHooksEachEventOnce()
        {
            // #199: a scene saved under a new path keeps its steps in the journal until its .hindsight file is written. Capture
            // starting then (Record Everything turned on, or after a domain reload) moves them into the file, and that file's
            // import tells the settings the project changed, which started capture a second time inside the first: every
            // scene event after it was recorded twice (OpeningUnloadingLoadingAndClosingASceneAreSteps' doubled steps).
            string path = MakeSceneAsset("HS_Moved");
            string id = AssetDatabase.AssetPathToGUID(path);
            HindsightPreferences prefs = HindsightSettings.Preferences;
            prefs.recordingEnabled = false;
            HindsightSettings.Save();
            try { Assert.IsFalse(File.Exists(HindsightFile.SiblingOf(path)), "the steps are still in the journal only"); }
            finally
            {
                prefs.recordingEnabled = true;
                HindsightSettings.Save();
            }
            Assert.IsTrue(File.Exists(HindsightFile.SiblingOf(path)), "starting capture moved them into the scene's file");
            captured.Clear();
            Scene opened = EditorSceneManager.OpenScene(path, OpenSceneMode.Additive);
            yield return WaitForStep("scene-opened", id);
            yield return null;
            Assert.AreEqual(1, Steps(id).Count, "one step for one open: " + string.Join(", ", Steps(id).ConvertAll(r => r.Kind)));
            Assert.IsTrue(EditorSceneManager.CloseScene(opened, true));
        }

        [UnityTest]
        public IEnumerator SavingAnUntitledSceneStartsItsTimelineWithASaveStepAndAPlainSaveIsNotAStep()
        {
            Scene untitled = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return ChangeAndSettle("HS_Untitled");
            string untitledId = HindsightSceneCapture.GetSceneIdForHistory(untitled);
            StringAssert.StartsWith("session:", untitledId);
            captured.Clear();

            string path = Folder + "/HS_Saved.unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(untitled, path));
            string savedId = HindsightSceneCapture.GetSceneIdForHistory(untitled);
            Assert.AreEqual(AssetDatabase.AssetPathToGUID(path), savedId);
            yield return WaitForStep("scene-saved", savedId);
            ScenePayload saved = Read(Step("scene-saved", savedId));
            Assert.AreEqual(untitledId, saved.previousSceneId);
            Assert.AreEqual(string.Empty, saved.previousPath ?? string.Empty);
            Assert.AreEqual(path, saved.path);
            Assert.AreEqual("HS_Saved", saved.name);

            new GameObject("HS_AfterSave");
            Assert.IsTrue(EditorSceneManager.SaveScene(untitled));
            yield return null;
            Assert.AreEqual(1, Steps(savedId).FindAll(r => r.Kind == "scene-saved").Count,
                "a plain save changes nothing in the scene");
        }

        [UnityTest]
        public IEnumerator RenamingASceneInTheProjectIsAStepAndKeepsItsHistory()
        {
            string path = MakeSceneAsset("HS_Rename");
            string id = AssetDatabase.AssetPathToGUID(path);
            captured.Clear();

            Assert.AreEqual(string.Empty, AssetDatabase.RenameAsset(path, "HS_Renamed"));
            yield return WaitForStep("scene-renamed", id);
            ScenePayload renamed = Read(Step("scene-renamed", id));
            Assert.AreEqual(Folder + "/HS_Renamed.unity", renamed.path);
            Assert.AreEqual("HS_Renamed", renamed.name);
            Assert.AreEqual(path, renamed.previousPath);
            Assert.AreEqual("HS_Rename", renamed.previousName);

            yield return WaitInTimeline(id, Step("scene-renamed", id).Id);
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(id))
                Assert.AreEqual("scene-saved", history.ReadAt(0).Kind, "the steps from before the rename stay");
        }

        [UnityTest]
        public IEnumerator DeletingASceneInTheProjectRemovesItsHistory()
        {
            string path = MakeSceneAsset("HS_Doomed");
            string id = AssetDatabase.AssetPathToGUID(path);
            Scene doomed = EditorSceneManager.OpenScene(path, OpenSceneMode.Additive);
            yield return ChangeAndSettle("HS_Seed2");
            SceneManager.SetActiveScene(doomed);
            new GameObject("HS_InDoomed");
            yield return WaitUntil(() => captured.Exists(r => r.Kind == "object-created" && r.SceneId == id),
                "an object step in the scene");
            Assert.IsTrue(EditorSceneManager.SaveScene(doomed));
            Assert.IsTrue(EditorSceneManager.CloseScene(doomed, true));
            yield return WaitUntil(() => TimelineCount(id) >= 3, "the scene's steps in its timeline");

            Assert.IsTrue(AssetDatabase.DeleteAsset(path));
            yield return WaitUntil(() => TimelineCount(id) == 0, "the deleted scene's history to go");
        }

        [UnityTest]
        public IEnumerator ClosingASceneRecordsItsPendingChangesFirst()
        {
            Scene extra = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
            SceneManager.SetActiveScene(extra);
            yield return ChangeAndSettle("HS_ExtraSeed");
            string extraId = HindsightSceneCapture.GetSceneIdForHistory(extra);
            captured.Clear();

            new GameObject("HS_Pending");   // no reconcile has run for this yet
            Assert.IsTrue(EditorSceneManager.CloseScene(extra, true));
            yield return WaitForStep("scene-closed", extraId);

            int made = captured.FindIndex(r => r.Kind == "object-created" && Names(r, "HS_Pending"));
            Assert.GreaterOrEqual(made, 0, "the change made just before the close is recorded");
            Assert.Less(made, captured.IndexOf(Step("scene-closed", extraId)));
            Assert.AreEqual(extraId, captured[made].SceneId);
        }

        [UnityTest]
        public IEnumerator SceneStepsChangeNothingInThePreview()
        {
            string path = Folder + "/HS_Preview.unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));   // save as: a scene-saved step
            yield return ChangeAndSettle("HS_PreviewSeed");
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Scene extra = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
            Assert.IsTrue(EditorSceneManager.SaveScene(extra, Folder + "/HS_Other.unity"));
            Assert.IsTrue(EditorSceneManager.CloseScene(extra, true));
            new GameObject("HS_Replay");
            yield return WaitUntil(() => captured.Exists(r => r.Kind == "object-created" && Names(r, "HS_Replay")),
                "the object step");
            Guid made = captured.FindLast(r => r.Kind == "object-created" && Names(r, "HS_Replay")).Id;
            yield return WaitInTimeline(id, made);

            int savedStep = -1, madeStep = -1, count;
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(id))
            {
                count = history.Count;
                for (int i = 0; i < count; i++)
                {
                    HistoryRecord record = history.ReadAt(i);
                    if (record.Kind == "scene-saved") savedStep = i;
                    if (record.Id == made) madeStep = i;
                }
            }
            Assert.GreaterOrEqual(savedStep, 0, "the save step is in the timeline");
            Assert.Greater(madeStep, savedStep);

            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, 0), "the preview should open");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle at the start");
            Assert.IsFalse(PreviewObject("HS_Replay").activeSelf, "before its making the object is hidden");
            HindsightTimelineReplay.SetSelectedStep(savedStep + 1);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle after the save");
            Assert.IsFalse(PreviewObject("HS_Replay").activeSelf);
            HindsightTimelineReplay.SetSelectedStep(count);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle at the end");
            Assert.IsTrue(PreviewObject("HS_Replay").activeSelf);
            LogAssert.NoUnexpectedReceived();
        }

        [Test]
        public void TheEditorStateThatIsNeverRecordedIsNamed()
        {
            StringAssert.Contains("window layout", HindsightSceneEvents.NeverRecorded);
            StringAssert.Contains("selection", HindsightSceneEvents.NeverRecorded);
        }

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        private string MakeSceneAsset(string name)
        {
            Scene made = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
            string path = Folder + "/" + name + ".unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(made, path));
            Assert.IsTrue(EditorSceneManager.CloseScene(made, true));
            return path;
        }

        private List<HistoryRecord> Steps(string sceneId)
            => captured.FindAll(r => r.Kind.StartsWith("scene-", StringComparison.Ordinal) && r.SceneId == sceneId);

        private HistoryRecord Step(string kind, string sceneId)
            => captured.FindLast(r => r.Kind == kind && r.SceneId == sceneId);

        private IEnumerator WaitForStep(string kind, string sceneId)
            => WaitUntil(() => Step(kind, sceneId) != null, "a " + kind + " step for " + sceneId);

        private static int TimelineCount(string sceneId)
        {
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId)) return history.Count;
        }

        private static IEnumerator WaitInTimeline(string sceneId, Guid recordId)
            => WaitUntil(() =>
            {
                using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                    for (int i = history.Count - 1; i >= 0; i--)
                        if (history.ReadAt(i).Id == recordId) return true;
                return false;
            }, "record " + recordId + " in the timeline of " + sceneId);

        private static ScenePayload Read(HistoryRecord record)
            => JsonUtility.FromJson<StepPayload>(Encoding.UTF8.GetString(record.CopyPayload())).scene;

        /// <summary>Whether the step (schema 2: every object of one operation) names <paramref name="name"/>.</summary>
        private static bool Names(HistoryRecord record, string name)
        {
            var payload = JsonUtility.FromJson<ObjectPayload>(Encoding.UTF8.GetString(record.CopyPayload()));
            foreach (Entry entry in payload.objects ?? new Entry[0])
                if ((!string.IsNullOrEmpty(entry.after?.name) ? entry.after.name : entry.before?.name) == name) return true;
            return false;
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

        // Make one change and wait for the capture's reconcile, which adopts every loaded scene.
        private static IEnumerator ChangeAndSettle(string seedName)
        {
            bool changed = false, settled = false;
            Action onChanged = () => changed = true;
            EditorApplication.hierarchyChanged += onChanged;
            new GameObject(seedName);
            yield return WaitUntil(() => changed, "a hierarchy change");
            EditorApplication.hierarchyChanged -= onChanged;
            // delayCalls run in order, so this one runs after the reconcile the capture queued.
            EditorApplication.delayCall += () => settled = true;
            yield return WaitUntil(() => settled, "the capture to settle");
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
