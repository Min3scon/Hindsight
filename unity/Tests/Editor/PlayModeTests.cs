using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>Play Mode with the domain reload turned off (Enter Play Mode Options), so no Shutdown runs (found in #225):
    /// an edit still pending when Play Mode starts is the edit it was, nothing done in Play Mode is a step, a jump is
    /// refused there, and recording and jumps work again after it.</summary>
    public class PlayModeTests
    {
        private const string ScenePath = "Assets/HSPlay_Scene.unity";
        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private bool optionsWere;
        private EnterPlayModeOptions flagsWere;
        private string journalPath;

        [SetUp]
        public void SetUp()
        {
            optionsWere = EditorSettings.enterPlayModeOptionsEnabled;
            flagsWere = EditorSettings.enterPlayModeOptions;
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            if (EditorApplication.isPlaying) yield return new ExitPlayMode();
            EditorSettings.enterPlayModeOptionsEnabled = optionsWere;
            EditorSettings.enterPlayModeOptions = flagsWere;
            if (HindsightSceneCapture.StepWriter is EngineStepWriter own) { HindsightSceneCapture.StepWriter = null; own.Dispose(); }
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(ScenePath);
            if (journalPath != null && File.Exists(journalPath)) File.Delete(journalPath);
        }

        [UnityTest]
        public IEnumerator WithTheSceneReloaded() => PlayWithoutADomainReload(EnterPlayModeOptions.DisableDomainReload);

        [UnityTest]
        public IEnumerator WithoutTheSceneReloaded()
            => PlayWithoutADomainReload(EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload);

        private static string Kinds(EngineStepWriter writer, string sceneId)
        {
            var kinds = new List<string>();
            using (var history = new HindsightSceneHistory(writer, sceneId))
                for (int i = 0; i < history.Count; i++) kinds.Add(history.ReadAt(i).Kind);
            return string.Join(", ", kinds);
        }

        /// <summary>Unity 6000.7's default, twice in one domain, each time from the middle of a preview (#305).</summary>
        [UnityTest]
        public IEnumerator TwiceFromThePreviewWithNothingReloaded()
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            journalPath = Path.Combine(Path.GetTempPath(), "hsplay-" + Guid.NewGuid().ToString("N") + ".journal");
            var own = new EngineStepWriter(journalPath);
            HindsightSceneCapture.StepWriter = own;
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            GameObject.CreatePrimitive(PrimitiveType.Cube).name = "HS_a";
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath));
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Quiet(own, sceneId);
            EditorSettings.enterPlayModeOptionsEnabled = true;
            EditorSettings.enterPlayModeOptions = EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload;
            for (int round = 1; round <= 2; round++)
            {
                int before = own.StepCount(sceneId);
                Transform a = GameObject.Find("HS_a").transform;
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(a, "Move");
                a.localPosition = new Vector3(round, 0, 0);
                Undo.FlushUndoRecordObjects();
                yield return WaitUntil(() => own.StepCount(sceneId) > before, "the edit of round " + round);
                yield return Quiet(own, sceneId);
                Assert.AreEqual(before + 1, own.StepCount(sceneId), "the edit is recorded once in round " + round + "; steps: " + Kinds(own, sceneId));
                SceneState edited = Live(scene);
                Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, before), "the preview opens in round " + round);

                yield return new EnterPlayMode(false);
                bool previewing = HindsightTimelineReplay.IsPreviewing;
                GameObject.Find("HS_a").transform.position = new Vector3(9, 9, 9);
                new GameObject("HS_played");
                double until = EditorApplication.timeSinceStartup + 1; // longer than the settle time
                while (EditorApplication.timeSinceStartup < until) yield return null;
                yield return new ExitPlayMode();
                yield return null;
                yield return Quiet(own, sceneId);

                Assert.IsFalse(previewing, "the preview is closed in Play Mode, round " + round);
                Assert.IsNull(HindsightSceneCapture.LastError);
                scene = SceneManager.GetSceneByPath(ScenePath);
                Assert.AreEqual(before + 1, own.StepCount(sceneId), "Play Mode is no step in round " + round + "; steps: " + Kinds(own, sceneId));
                Assert.AreEqual(before + 1, Jumps.Position(sceneId), "the position after round " + round);
                AssertSame(edited, Live(scene), "the scene after round " + round);
                AssertSame(edited, own.StateAt(sceneId, before + 1, out _), "the recorded edit of round " + round);
            }
        }

        private IEnumerator PlayWithoutADomainReload(EnterPlayModeOptions options)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            journalPath = Path.Combine(Path.GetTempPath(), "hsplay-" + Guid.NewGuid().ToString("N") + ".journal");
            var own = new EngineStepWriter(journalPath);
            HindsightSceneCapture.StepWriter = own;
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            GameObject a = GameObject.CreatePrimitive(PrimitiveType.Cube);
            a.name = "HS_a";
            GameObject.CreatePrimitive(PrimitiveType.Sphere).name = "HS_b";
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath));
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Quiet(own, sceneId);
            int before = own.StepCount(sceneId);
            SceneState seeded = Live(scene);

            Undo.IncrementCurrentGroup();
            Undo.RecordObject(a.transform, "Move");
            a.transform.localPosition = new Vector3(1, 2, 3);
            Undo.FlushUndoRecordObjects();
            SceneState edited = Live(scene);
            yield return null; // Unity reports the edit on the next update
            Assert.AreEqual(before, own.StepCount(sceneId), "the edit is still pending when Play Mode starts");

            EditorSettings.enterPlayModeOptionsEnabled = true;
            EditorSettings.enterPlayModeOptions = options;
            yield return new EnterPlayMode(false);
            GameObject.Find("HS_a").transform.position = new Vector3(9, 9, 9);
            new GameObject("HS_played");
            UnityEngine.Object.Destroy(GameObject.Find("HS_b"));
            double until = EditorApplication.timeSinceStartup + 1; // longer than the settle time
            while (EditorApplication.timeSinceStartup < until) yield return null;
            int position = Jumps.Position(sceneId);
            Assert.Throws<InvalidOperationException>(() => Jumps.JumpTo(sceneId, before), "a jump in Play Mode");
            Assert.AreEqual(position, Jumps.Position(sceneId), "the position after a refused jump");
            yield return new ExitPlayMode();
            yield return null;
            yield return Quiet(own, sceneId);

            scene = SceneManager.GetSceneByPath(ScenePath);
            Assert.AreEqual(before + 1, own.StepCount(sceneId), "one step: the edit made before Play Mode; steps: " + Kinds(own, sceneId));
            AssertSame(edited, Live(scene), "the scene after Play Mode");
            AssertSame(edited, own.StateAt(sceneId, before + 1, out _), "the edit made before Play Mode");

            a = GameObject.Find("HS_a");
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(a.transform, "Move");
            a.transform.localPosition = new Vector3(4, 5, 6);
            Undo.AddComponent<Rigidbody>(a).mass = 3f;
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => own.StepCount(sceneId) > before + 1, "a step after Play Mode");
            yield return Quiet(own, sceneId);
            Assert.AreEqual(before + 2, own.StepCount(sceneId), "one step: the edit after Play Mode");
            SceneState after = Live(scene);
            AssertSame(after, own.StateAt(sceneId, before + 2, out _), "the edit after Play Mode");

            Jumps.JumpTo(sceneId, before);
            AssertSame(seeded, Live(scene), "a jump back after Play Mode");
            Jumps.JumpTo(sceneId, before + 2);
            AssertSame(after, Live(scene), "a jump forward again");
            yield return Quiet(own, sceneId);
            Assert.AreEqual(before + 2, own.StepCount(sceneId), "a jump is not a step");
        }
    }
}
