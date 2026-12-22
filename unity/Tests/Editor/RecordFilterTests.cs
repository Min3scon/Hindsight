using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using Hindsight.Data;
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
    /// <summary>#271: an object's own Record switch and the project's filters (tag, layer, name, component type, asset
    /// folder) leave things out. A left-out object makes no step and jumps leave it alone; its history is kept, and
    /// including it again records what changed meanwhile as one step.</summary>
    public class RecordFilterTests
    {
        private const string Transform = "UnityEngine.Transform#0";
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;
        private string sceneId, path;
        private EngineStepWriter writer;

        [Serializable] private class Payload { public string name; public Change[] objects; }
        [Serializable] private class Change { public string objectId; public Property[] properties; }
        [Serializable] private class Property { public string component; public string path; public string before; public string after; }

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            ClearFilters();
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            // Saved, so the scene has a history ID of its own (every untitled scene of a session shares one).
            path = "Assets/HS271_" + Guid.NewGuid().ToString("N") + ".unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            Assert.NotNull(writer, "the engine writer records steps");
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            captured.Clear();
            HindsightSceneCapture.RecordCaptured += OnCaptured;
        }

        [TearDown]
        public void TearDown()
        {
            HindsightSceneCapture.RecordCaptured -= OnCaptured;
            ClearFilters();
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(path);
        }

        [UnityTest]
        public IEnumerator AnObjectSwitchedOffMakesNoStepAndTheOthersStillRecord()
        {
            GameObject a = null, child = null, b = null;
            yield return Made("HS_a", g => a = g);
            yield return Made("HS_child", g => { child = g; g.transform.SetParent(a.transform, false); });
            yield return Made("HS_b", g => b = g);
            Assert.IsTrue(HindsightRecordFilter.Records(a), "recorded by default");

            HindsightRecordFilter.SetRecorded(a, false);
            Assert.IsFalse(HindsightRecordFilter.Records(a));
            Assert.IsTrue(HindsightRecordFilter.Excludes(a));
            Assert.IsTrue(HindsightRecordFilter.Excludes(child), "everything below a left-out object is left out");
            Assert.IsFalse(HindsightRecordFilter.Excludes(b));
            Assert.IsTrue(HindsightSettings.Preferences.leftOutObjects.Contains(HindsightSceneCapture.GetObjectIdForHistory(a)),
                "the switch is kept in the settings file (#176)");

            int head = writer.StepCount(sceneId);
            Move(a, new Vector3(1, 0, 0));
            Move(child, new Vector3(0, 2, 0));
            yield return Settle();
            Assert.AreEqual(head, writer.StepCount(sceneId), "a left-out object's edits make no step");
            Assert.IsTrue(writer.StateNow(sceneId).Objects.ContainsKey(HindsightSceneCapture.GetObjectIdForHistory(a)),
                "its history is kept");

            captured.Clear();
            Move(b, new Vector3(0, 0, 3));
            yield return WaitUntil(() => writer.StepCount(sceneId) > head, "b's step");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head + 1, writer.StepCount(sceneId), "the others still record, one step");
            CollectionAssert.AreEquivalent(new[] { Id(b) }, Ids(Last()), "only b is in the step");
        }

        [UnityTest]
        public IEnumerator IncludingItAgainRecordsWhatChangedMeanwhileAsOneStep()
        {
            GameObject a = null;
            yield return Made("HS_a", g => a = g);
            HindsightRecordFilter.SetRecorded(a, false);
            Move(a, new Vector3(3, 0, 0));
            yield return Settle();
            int head = writer.StepCount(sceneId);

            captured.Clear();
            HindsightRecordFilter.SetRecorded(a, true);
            yield return WaitUntil(() => writer.StepCount(sceneId) > head, "the catch-up step");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head + 1, writer.StepCount(sceneId), "one step");
            Payload step = Read(Last());
            Assert.AreEqual(HindsightSceneCapture.ChangesWhileExcluded, step.name);
            CollectionAssert.AreEquivalent(new[] { Id(a) }, Ids(Last()));
            Property x = Find(step.objects[0], Transform, "m_LocalPosition.x");
            Assert.AreEqual("0", x.before);
            Assert.AreEqual("3", x.after);

            // Recorded again: its next edit is a step as before.
            Move(a, new Vector3(4, 0, 0));
            yield return WaitUntil(() => writer.StepCount(sceneId) > head + 1, "the next edit's step");
        }

        [UnityTest]
        public IEnumerator AnObjectMadeWhileLeftOutIsCreatedWhenIncludedAgain()
        {
            SetFilters(p => p.leaveOutNames.Add("HS_Gen*"));
            int head = writer.StepCount(sceneId);
            Undo.IncrementCurrentGroup();
            var made = new GameObject("HS_Gen_1");
            Undo.RegisterCreatedObjectUndo(made, "Create");
            new GameObject("HS_under").transform.SetParent(made.transform, false);
            yield return Settle();
            Assert.AreEqual(head, writer.StepCount(sceneId), "a left-out object's creation makes no step");

            captured.Clear();
            SetFilters(p => p.leaveOutNames.Clear());
            yield return WaitUntil(() => writer.StepCount(sceneId) > head, "the catch-up step");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head + 1, writer.StepCount(sceneId));
            Assert.IsTrue(writer.StateNow(sceneId).Objects.ContainsKey(Id(made)), "it is in the history now");
            Assert.IsTrue(writer.StateNow(sceneId).Objects.ContainsKey(Id(made.transform.GetChild(0).gameObject)), "and its child");
        }

        [UnityTest]
        public IEnumerator TagLayerNameAndComponentFiltersLeaveObjectsOut()
        {
            GameObject tagged = null, layered = null, named = null, typed = null, under = null, plain = null;
            yield return Made("HS_tagged", g => { tagged = g; g.tag = "EditorOnly"; });
            yield return Made("HS_under", g => { under = g; g.transform.SetParent(tagged.transform, false); });
            yield return Made("HS_layered", g => { layered = g; g.layer = 2; });
            yield return Made("HS_Gen_7", g => named = g);
            yield return Made("HS_typed", g => { typed = g; g.AddComponent<BoxCollider>(); });
            yield return Made("HS_plain", g => plain = g);
            SetFilters(p =>
            {
                p.leaveOutTags.Add("EditorOnly");
                p.leaveOutLayers = 1 << 2;
                p.leaveOutNames.Add("hs_gen_*");
                p.leaveOutComponents.Add("BoxCollider");
            });
            foreach (GameObject g in new[] { tagged, under, layered, named, typed })
                Assert.IsTrue(HindsightRecordFilter.Excludes(g), g.name + " is left out");
            Assert.IsFalse(HindsightRecordFilter.Excludes(plain));

            int head = writer.StepCount(sceneId);
            captured.Clear();
            Undo.IncrementCurrentGroup();
            foreach (GameObject g in new[] { tagged, under, layered, named, typed, plain })
            {
                Undo.RecordObject(g.transform, "Move all");
                g.transform.localPosition = new Vector3(5, 0, 0);
            }
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => writer.StepCount(sceneId) > head, "the step");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head + 1, writer.StepCount(sceneId));
            CollectionAssert.AreEquivalent(new[] { Id(plain) }, Ids(Last()), "only the plain object is in the step");
        }

        [UnityTest]
        public IEnumerator AJumpLeavesALeftOutObjectAlone()
        {
            GameObject a = null, b = null;
            yield return Made("HS_a", g => a = g);
            yield return Made("HS_b", g => b = g);
            int start = writer.StepCount(sceneId);
            Move(a, new Vector3(1, 0, 0));
            yield return WaitUntil(() => writer.StepCount(sceneId) > start, "a's step");
            yield return Quiet(writer, sceneId);
            Move(b, new Vector3(2, 0, 0));
            yield return WaitUntil(() => writer.StepCount(sceneId) > start + 1, "b's step");
            yield return Quiet(writer, sceneId);

            HindsightRecordFilter.SetRecorded(a, false);
            HindsightRestore.Instance.JumpTo(sceneId, start);
            Assert.AreEqual(Vector3.zero, b.transform.localPosition, "the recorded object went back");
            Assert.AreEqual(new Vector3(1, 0, 0), a.transform.localPosition, "the left-out object is untouched");
            HindsightRestore.Instance.JumpTo(sceneId, start + 2);
            Assert.AreEqual(new Vector3(2, 0, 0), b.transform.localPosition);
            Assert.AreEqual(new Vector3(1, 0, 0), a.transform.localPosition);
        }

        /// <summary>Clearing deletes the .hindsight file, and Unity says "the project changed" in the middle of it: capture
        /// must not start before the clearing is done, or it records into a journal that is replaced under it.</summary>
        [UnityTest]
        public IEnumerator WhatIsRecordedAfterClearingASceneWithAHistoryFileIsKept()
        {
            yield return Made("HS_before", _ => { });
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            Assert.IsTrue(System.IO.File.Exists(System.IO.Path.ChangeExtension(path, ".hindsight")), "the scene has a history file");
            yield return ClearedAndStillRecording("HS_after");
        }

        [UnityTest]
        public IEnumerator WhatIsRecordedAfterClearingTwiceIsKept()
        {
            yield return Made("HS_before", _ => { });
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            yield return ClearedAndStillRecording("HS_once");
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            Assert.IsTrue(System.IO.File.Exists(System.IO.Path.ChangeExtension(path, ".hindsight")), "the scene has a history file again");
            yield return ClearedAndStillRecording("HS_twice");
        }

        [UnityTest]
        public IEnumerator WhatIsRecordedAfterSaveAsAndClearingIsKeptAndSoIsTheFirstScenesFile()
        {
            yield return Made("HS_before", _ => { });
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            string first = path, history = System.IO.Path.ChangeExtension(first, ".hindsight");
            byte[] saved = System.IO.File.ReadAllBytes(history);
            try
            {
                path = path.Replace("HS271_", "HS271_As_");
                Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));
                sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
                yield return Made("HS_as", _ => { });
                Assert.IsTrue(EditorSceneManager.SaveScene(scene));
                Assert.IsTrue(System.IO.File.Exists(System.IO.Path.ChangeExtension(path, ".hindsight")), "the new scene has a history file");
                yield return ClearedAndStillRecording("HS_after");
                CollectionAssert.AreEqual(saved, System.IO.File.ReadAllBytes(history), "the first scene's history is untouched");
            }
            finally { AssetDatabase.DeleteAsset(first); }
        }

        [UnityTest]
        public IEnumerator ClearingOneOfTwoOpenScenesKeepsWhatIsRecordedInBoth()
        {
            Scene first = scene;
            string firstId = sceneId, second = path.Replace("HS271_", "HS271_Second_");
            yield return Made("HS_before", _ => { });
            Assert.IsTrue(EditorSceneManager.SaveScene(first));
            try
            {
                Scene other = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
                Assert.IsTrue(EditorSceneManager.SaveScene(other, second));
                string otherId = HindsightSceneCapture.GetSceneIdForHistory(other);
                UnityEngine.SceneManagement.SceneManager.SetActiveScene(other);
                sceneId = otherId;
                yield return Made("HS_other", _ => { });
                int before = writer.StepCount(otherId);

                HindsightSceneCapture.ClearSceneHistory(firstId);
                writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
                Assert.AreEqual(before, writer.StepCount(otherId), "the other scene's steps are not cleared");
                yield return Made("HS_other_after", _ => { });
                UnityEngine.SceneManagement.SceneManager.SetActiveScene(first);
                sceneId = firstId;
                yield return Made("HS_after", _ => { });
                yield return SetRecord(false);
                yield return SetRecord(true);
                Assert.AreEqual(1, writer.StepCount(firstId), "the cleared scene's step is in the journal");
                Assert.AreEqual(before + 1, writer.StepCount(otherId), "and the other scene's");
            }
            finally
            {
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                AssetDatabase.DeleteAsset(second);
            }
        }

        /// <summary>A history from before holds hidden objects in its first state; this version leaves them out. Going back
        /// and forward over the time it was opened must neither make them a second time nor delete them.</summary>
        [UnityTest]
        public IEnumerator AHistoryThatHoldsHiddenObjectsNeverMakesThemTwice()
        {
            GameObject a = null, hidden = null;
            yield return Made("HS_shown", g => a = g);
            yield return Made("HS_hidden", g => hidden = g);
            yield return Settle();
            int before = writer.StepCount(sceneId);
            int Count() => Array.FindAll(Resources.FindObjectsOfTypeAll<GameObject>(), g => g.scene == scene && g.name == "HS_hidden").Length;
            yield return SetRecord(false);
            hidden.hideFlags = HideFlags.HideInHierarchy; // recorded, and left out from now on
            a.transform.localPosition = new Vector3(4, 0, 0);
            yield return SetRecord(true);
            yield return Quiet(writer, sceneId);
            int after = writer.StepCount(sceneId);
            Assert.AreEqual(before + 1, after, "the move is one catch-up step");
            CollectionAssert.AreEquivalent(new[] { Id(a) }, Ids(Last()), "the hidden object is not in it");

            HindsightRestore.Instance.JumpTo(sceneId, before);
            Assert.AreEqual(Vector3.zero, a.transform.localPosition, "went back");
            Assert.AreEqual(1, Count(), "hidden objects after going back");
            HindsightRestore.Instance.JumpTo(sceneId, after);
            Assert.AreEqual(1, Count(), "hidden objects after going forward");
            Assert.IsTrue(hidden != null, "and it is the same one");
        }

        /// <summary>With #269: what changed while Record was off is one catch-up step when it is on again, but a left-out
        /// object's changes never enter it, and a left-out object made in front of the others moves no one into it.</summary>
        [UnityTest]
        public IEnumerator ALeftOutObjectNeverEntersTheCatchUpStep()
        {
            GameObject a = null, b = null;
            yield return Made("HS_a", g => a = g);
            yield return Made("HS_b", g => b = g);
            HindsightRecordFilter.SetRecorded(a, false);
            SetFilters(p => p.leaveOutNames.Add("HS_left*"));
            yield return Settle();
            int head = writer.StepCount(sceneId);
            try
            {
                yield return SetRecord(false);
                a.transform.localPosition = new Vector3(3, 0, 0);
                new GameObject("HS_left_made").transform.SetSiblingIndex(0);
                yield return SetRecord(true);
                yield return Quiet(writer, sceneId);
                Assert.AreEqual(head, writer.StepCount(sceneId), "only left-out objects changed: no catch-up step");

                yield return SetRecord(false);
                a.transform.localPosition = new Vector3(4, 0, 0);
                b.transform.localPosition = new Vector3(0, 5, 0);
                captured.Clear();
                yield return SetRecord(true);
                yield return Quiet(writer, sceneId);
                Assert.AreEqual(head + 1, writer.StepCount(sceneId), "one catch-up step");
                Assert.AreEqual(HindsightSceneCapture.ChangesWhileOff, Read(Last()).name);
                CollectionAssert.AreEquivalent(new[] { Id(b) }, Ids(Last()), "only the recorded object is in it");
            }
            finally
            {
                if (!HindsightSettings.Preferences.recordingEnabled) { HindsightSettings.Preferences.recordingEnabled = true; HindsightSettings.Save(); }
            }
        }

        [Test]
        public void ALeftOutAssetFolderIsNotRecorded()
        {
            Assert.IsTrue(HindsightAssetHistory.Recordable("Assets/HS271Gen/a.mat"));
            SetFilters(p => p.leaveOutFolders.Add("Assets/HS271Gen/"));
            Assert.IsFalse(HindsightAssetHistory.Recordable("Assets/HS271Gen/a.mat"));
            Assert.IsFalse(HindsightAssetHistory.Recordable("Assets/HS271Gen/deeper/b.mat"));
            Assert.IsTrue(HindsightAssetHistory.Recordable("Assets/HS271Generated/a.mat"), "a folder, not a name prefix");
        }

        [Test]
        public void TheFiltersAreKeptInTheSettingsFile()
        {
            string file = "Temp/HS271/Settings.asset";
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            HindsightPreferences loaded = null;
            try
            {
                prefs.leaveOutTags.Add("EditorOnly");
                prefs.leaveOutLayers = 1 << 4;
                prefs.leaveOutNames.Add("Gen*");
                prefs.leaveOutComponents.Add("Terrain");
                prefs.leaveOutFolders.Add("Assets/Scans");
                prefs.leftOutObjects.Add("GlobalObjectId_V1-2-x-1-0");
                HindsightSettingsStore.Save(prefs, file);
                loaded = HindsightSettingsStore.Load(file, null);
                CollectionAssert.AreEqual(prefs.leaveOutTags, loaded.leaveOutTags);
                Assert.AreEqual(prefs.leaveOutLayers.value, loaded.leaveOutLayers.value);
                CollectionAssert.AreEqual(prefs.leaveOutNames, loaded.leaveOutNames);
                CollectionAssert.AreEqual(prefs.leaveOutComponents, loaded.leaveOutComponents);
                CollectionAssert.AreEqual(prefs.leaveOutFolders, loaded.leaveOutFolders);
                CollectionAssert.AreEqual(prefs.leftOutObjects, loaded.leftOutObjects);
            }
            finally
            {
                if (loaded != null) { UnityEngine.Object.DestroyImmediate(loaded.colours); UnityEngine.Object.DestroyImmediate(loaded); }
                UnityEngine.Object.DestroyImmediate(prefs);
                if (File.Exists(file)) File.Delete(file);
            }
        }

        /// <summary>The filter check runs on every changed object, so it must stay a small part of the Record budget
        /// (1.5 ms a step, PerfTests): every filter set, 5,000 objects ten deep, none left out.</summary>
        [Test, Category("Perf")]
        public void TheFilterCheckIsCheap()
        {
            const double BudgetMs = 0.075; // per object checked; 3 times the median measured on #271 (0.025 ms, loaded PC)
            Scene preview = EditorSceneManager.NewPreviewScene();
            try
            {
                var all = new List<GameObject>();
                for (int i = 0; i < 5000; i++)
                {
                    var go = new GameObject("HS_perf_" + i);
                    SceneManager.MoveGameObjectToScene(go, preview);
                    if (i % 10 != 0) go.transform.SetParent(all[i - 1].transform, false);
                    all.Add(go);
                }
                SetFilters(p =>
                {
                    p.leaveOutTags.Add("EditorOnly");
                    p.leaveOutLayers = 1 << 2;
                    p.leaveOutNames.Add("Gen*");
                    p.leaveOutNames.Add("Scan_?");
                    p.leaveOutComponents.Add("Terrain");
                    p.leaveOutComponents.Add("UnityEngine.ParticleSystem");
                    for (int i = 0; i < 10; i++) p.leftOutObjects.Add("GlobalObjectId_V1-2-" + Guid.NewGuid().ToString("N") + "-1-0");
                });
                foreach (GameObject go in all) Assert.IsFalse(HindsightRecordFilter.Excludes(go));
                var rounds = new List<double>();
                var clock = new Stopwatch();
                for (int r = 0; r < 5; r++)
                {
                    clock.Restart();
                    foreach (GameObject go in all) HindsightRecordFilter.Excludes(go);
                    rounds.Add(clock.Elapsed.TotalMilliseconds / all.Count);
                }
                rounds.Sort();
                double median = rounds[rounds.Count / 2];
                Debug.Log("#271 filter check: " + median.ToString("F4") + " ms an object (median of 5 rounds over 5,000)");
                Assert.Less(median, BudgetMs);
            }
            finally { EditorSceneManager.ClosePreviewScene(preview); }
        }

        // ---- Helpers

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        private static void SetFilters(Action<HindsightPreferences> set)
        {
            set(HindsightSettings.Preferences);
            HindsightSettings.Save();
        }

        private static void ClearFilters() => SetFilters(p =>
        {
            p.leaveOutTags.Clear();
            p.leaveOutLayers = 0;
            p.leaveOutNames.Clear();
            p.leaveOutComponents.Clear();
            p.leaveOutFolders.Clear();
            p.leftOutObjects.Clear();
        });

        /// <summary>Makes an object as one recorded step, then waits for the recorder to go quiet.</summary>
        private IEnumerator Made(string name, Action<GameObject> made)
        {
            int before = writer.StepCount(sceneId);
            Undo.IncrementCurrentGroup();
            var go = new GameObject(name);
            Undo.RegisterCreatedObjectUndo(go, "Create " + name);
            made(go);
            yield return WaitUntil(() => writer.StepCount(sceneId) > before, name + "'s step");
            yield return Quiet(writer, sceneId);
        }

        /// <summary>Clears the scene and records one step, which must be in the journal when it is opened again.</summary>
        private IEnumerator ClearedAndStillRecording(string name)
        {
            HindsightSceneCapture.ClearSceneHistory(sceneId);
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            Assert.AreEqual(0, writer.StepCount(sceneId), "cleared");
            yield return Made(name, _ => { });
            yield return SetRecord(false);
            yield return SetRecord(true);
            Assert.AreEqual(1, writer.StepCount(sceneId), "the step made after clearing is in the journal");
        }

        private static void Move(GameObject go, Vector3 to)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(go.transform, "Move " + go.name);
            go.transform.localPosition = to;
            Undo.FlushUndoRecordObjects();
        }

        private IEnumerator SetRecord(bool on)
        {
            HindsightSettings.Preferences.recordingEnabled = on;
            HindsightSettings.Save();
            if (on) yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to restart");
            else yield return WaitUntil(() => !HindsightSceneCapture.IsRecording, "recording to stop");
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
        }

        /// <summary>Long enough for a step to have been written if there were one.</summary>
        private static IEnumerator Settle()
        {
            for (double until = EditorApplication.timeSinceStartup + 1; EditorApplication.timeSinceStartup < until;) yield return null;
        }

        private HistoryRecord Last()
        {
            Assert.IsNotEmpty(captured, "a step was captured");
            return captured[captured.Count - 1];
        }

        private static string Id(GameObject go) => HindsightSceneCapture.GetObjectIdForHistory(go);

        private static Payload Read(HistoryRecord record) => JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(record.CopyPayload()));

        private static List<string> Ids(HistoryRecord record)
        {
            var ids = new List<string>();
            foreach (Change change in Read(record).objects) ids.Add(change.objectId);
            return ids;
        }

        private static Property Find(Change change, string component, string path)
        {
            var parts = new List<string>();
            foreach (Property p in change.properties ?? new Property[0])
            {
                if (p.component == component && p.path == path) return p;
                parts.Add(p.component + ":" + p.path + "=" + p.before + "->" + p.after);
            }
            Assert.Fail(component + " " + path + " not recorded: " + string.Join("; ", parts));
            return null;
        }
    }
}
