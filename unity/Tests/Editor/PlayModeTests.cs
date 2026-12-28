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
            HindsightHelp.SetRecording(true);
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
            var own = (EngineStepWriter)HindsightSceneCapture.DefaultWriter; // a preview shows the project's journal, no other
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

        private const string KeptSteps = "HSPlay.Steps", KeptScene = "HSPlay.Scene", KeptRound = "HSPlay.Round";
        private static EngineStepWriter Own => (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        private static string UntitledOrSaved => HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());

        /// <summary>WHICH steps there are, with their contents, and the position: a count hides one cut and one made.</summary>
        private static string Steps(string sceneId)
        {
            var text = new System.Text.StringBuilder("at ").Append(Own.Position(sceneId)).Append(" on ").Append(Own.BranchOf(sceneId));
            using (var history = new HindsightSceneHistory(Own, sceneId))
                for (int i = 0; i < history.Count; i++)
                {
                    Hindsight.Data.HistoryRecord step = history.ReadAt(i);
                    text.Append("\n").Append(i + 1).Append(' ').Append(step.Id).Append(' ').Append(step.Kind).Append(' ').Append(System.Text.Encoding.UTF8.GetString(step.CopyPayload()));
                }
            return text.ToString();
        }

        private static IEnumerator Edit(string name, Action edit)
        {
            string sceneId = UntitledOrSaved;
            int before = Own.StepCount(sceneId);
            Undo.IncrementCurrentGroup();
            Undo.SetCurrentGroupName(name);
            edit();
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => Own.StepCount(sceneId) > before, "the step of " + name);
            yield return Quiet(Own, sceneId);
        }

        private static IEnumerator EightSteps(bool saved)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);
            if (saved) Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath));
            yield return Quiet(Own, UntitledOrSaved);
            GameObject cube = null;
            yield return Edit("Create Cube", () => Undo.RegisterCreatedObjectUndo(cube = GameObject.CreatePrimitive(PrimitiveType.Cube), "Create Cube"));
            yield return Edit("Move", () => { Undo.RecordObject(cube.transform, "Move"); cube.transform.localPosition = new Vector3(1, 2, 3); });
            yield return Edit("Scale", () => { Undo.RecordObject(cube.transform, "Scale"); cube.transform.localScale = new Vector3(2, 2, 2); });
            yield return Edit("Trigger", () => { Undo.RecordObject(cube.GetComponent<BoxCollider>(), "Trigger"); cube.GetComponent<BoxCollider>().isTrigger = true; });
            yield return Edit("Renderer", () => { Undo.RecordObject(cube.GetComponent<MeshRenderer>(), "Renderer"); cube.GetComponent<MeshRenderer>().enabled = false; });
            yield return Edit("Static", () => { Undo.RecordObject(cube, "Static"); cube.isStatic = true; });
            yield return Edit("Duplicate", () => { var copy = UnityEngine.Object.Instantiate(cube); copy.name = "Cube (1)"; Undo.RegisterCreatedObjectUndo(copy, "Duplicate"); });
            yield return Edit("Delete", () => Undo.DestroyObjectImmediate(cube));
        }

        private static IEnumerator Settled()
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to go on");
            double until = EditorApplication.timeSinceStartup + 1.5; // longer than the settle time and the dirty check
            while (EditorApplication.timeSinceStartup < until) yield return null;
            yield return Quiet(Own, UntitledOrSaved);
        }

        public enum Reload { DomainAndScene, SceneOnly, Nothing }

        /// <summary>Play and Stop, twice, make and cut no step wherever the slider stands (#553).</summary>
        [UnityTest]
        public IEnumerator PlayAndStopLeaveEveryStep([Values] Reload reload, [Values] bool saved, [Values(0, 1, 8)] int back)
        {
            yield return EightSteps(saved);
            if (back > 0) Jumps.JumpTo(UntitledOrSaved, Own.StepCount(UntitledOrSaved) - back);
            yield return Settled();
            EditorSettings.enterPlayModeOptionsEnabled = reload != Reload.DomainAndScene;
            EditorSettings.enterPlayModeOptions = reload == Reload.Nothing ? EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload : EnterPlayModeOptions.DisableDomainReload;
            SessionState.SetString(KeptScene, UntitledOrSaved);
            SessionState.SetString(KeptSteps, Steps(UntitledOrSaved));
            // A domain reload empties this method's locals, never its arguments.
            for (SessionState.SetInt(KeptRound, 1); SessionState.GetInt(KeptRound, 0) <= 2; SessionState.SetInt(KeptRound, SessionState.GetInt(KeptRound, 0) + 1))
            {
                yield return new EnterPlayMode(reload == Reload.DomainAndScene);
                GameObject.Find("Main Camera").transform.position = new Vector3(9, 9, 9);
                new GameObject("HS_played");
                yield return Settled0();
                yield return new ExitPlayMode();
                yield return Settled();
                Assert.AreEqual(SessionState.GetString(KeptScene, ""), UntitledOrSaved, "the scene's history");
                Assert.AreEqual(SessionState.GetString(KeptSteps, ""), Steps(UntitledOrSaved), "the steps after round " + SessionState.GetInt(KeptRound, 0));
                AssertSame(Own.StateAt(UntitledOrSaved, Own.Position(UntitledOrSaved), out _), Live(SceneManager.GetActiveScene()), "the recorded state where the slider stands");
            }
        }

        public enum During { AwakeScript, ScriptReload, PauseAndStep, PersonMoves, RecordOnInPlay }

        /// <summary>What can happen while it plays, one step back: no step, no cut and no value of Play in the history; the first change after Stop is one step (#553).</summary>
        [UnityTest]
        public IEnumerator WhatHappensInPlayIsNoStep([Values] Reload reload, [Values] bool saved, [Values] During during)
        {
            yield return EightSteps(saved);
            if (during == During.AwakeScript) yield return Edit("Script", () => Undo.AddComponent<Hindsight.Tests.Fixtures.HindsightPlayFixture>(GameObject.Find("Cube (1)")));
            Jumps.JumpTo(UntitledOrSaved, Own.StepCount(UntitledOrSaved) - 1);
            if (during == During.AwakeScript) Jumps.JumpTo(UntitledOrSaved, Own.StepCount(UntitledOrSaved));
            yield return Settled();
            EditorSettings.enterPlayModeOptionsEnabled = reload != Reload.DomainAndScene;
            EditorSettings.enterPlayModeOptions = reload == Reload.Nothing ? EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload : EnterPlayModeOptions.DisableDomainReload;
            SessionState.SetString(KeptScene, UntitledOrSaved);
            SessionState.SetString(KeptSteps, Steps(UntitledOrSaved));
            if (during == During.RecordOnInPlay) HindsightHelp.SetRecording(false);
            yield return new EnterPlayMode(reload == Reload.DomainAndScene);
            GameObject camera = GameObject.Find("Main Camera");
            if (during == During.PersonMoves) Undo.RecordObject(camera.transform, "Move");
            camera.transform.position = new Vector3(9, 9, 9);
            new GameObject("HS_played");
            if (during == During.PersonMoves) Undo.FlushUndoRecordObjects();
            yield return Settled0();
            if (during == During.RecordOnInPlay) HindsightHelp.SetRecording(true);
            if (during == During.PauseAndStep)
            {
                EditorApplication.isPaused = true;
                for (int i = 0; i < 3; i++) { EditorApplication.Step(); yield return null; }
                EditorApplication.isPaused = false;
            }
            if (during == During.ScriptReload) { EditorUtility.RequestScriptReload(); yield return new WaitForDomainReload(); }
            yield return Settled0();
            yield return new ExitPlayMode();
            yield return Settled();
            Assert.AreEqual(SessionState.GetString(KeptScene, ""), UntitledOrSaved, "the scene's history");
            Assert.AreEqual(SessionState.GetString(KeptSteps, ""), Steps(UntitledOrSaved), "the steps");
            AssertSame(Own.StateAt(UntitledOrSaved, Own.Position(UntitledOrSaved), out _), Live(SceneManager.GetActiveScene()), "the recorded state where the slider stands");
        }

        /// <summary>A change in the first moment after Stop is one step (#553).</summary>
        [UnityTest]
        public IEnumerator TheFirstChangeAfterStopIsOneStep([Values] Reload reload, [Values] bool saved)
        {
            yield return EightSteps(saved);
            EditorSettings.enterPlayModeOptionsEnabled = reload != Reload.DomainAndScene;
            EditorSettings.enterPlayModeOptions = reload == Reload.Nothing ? EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload : EnterPlayModeOptions.DisableDomainReload;
            SessionState.SetInt(KeptRound, Own.StepCount(UntitledOrSaved));
            yield return new EnterPlayMode(reload == Reload.DomainAndScene);
            GameObject.Find("Main Camera").transform.position = new Vector3(9, 9, 9);
            yield return Settled0();
            yield return new ExitPlayMode();
            Transform camera = GameObject.Find("Main Camera").transform;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(camera, "Move");
            camera.localPosition = new Vector3(4, 5, 6);
            Undo.FlushUndoRecordObjects();
            yield return Settled();
            int count = SessionState.GetInt(KeptRound, 0);
            Assert.AreEqual(count + 1, Own.StepCount(UntitledOrSaved), Steps(UntitledOrSaved));
            StringAssert.DoesNotContain("Changes Outside Hindsight", Steps(UntitledOrSaved), "the step keeps its own name");
            AssertSame(Own.StateAt(UntitledOrSaved, count + 1, out _), Live(SceneManager.GetActiveScene()), "the change after Stop");
            Jumps.JumpTo(UntitledOrSaved, count);
            Assert.AreEqual(new Vector3(0, 1, -10), GameObject.Find("Main Camera").transform.localPosition, "one step back: the value before Play");
        }

        /// <summary>A script cancels Play as it begins: Unity stays in Edit Mode, and the scene's steps go on (#370).</summary>
        [UnityTest]
        public IEnumerator ACancelledPlayLosesNoStep([Values] bool saved)
        {
            yield return EightSteps(saved);
            string sceneId = UntitledOrSaved, before = Steps(sceneId);
            void Cancel(PlayModeStateChange change) { if (change == PlayModeStateChange.ExitingEditMode) EditorApplication.isPlaying = false; }
            EditorApplication.playModeStateChanged += Cancel;
            try
            {
                EditorApplication.isPlaying = true;
                yield return Settled();
            }
            finally { EditorApplication.playModeStateChanged -= Cancel; }
            Assert.IsFalse(EditorApplication.isPlaying, "Play was cancelled");
            Assert.AreEqual(before, Steps(sceneId), "the steps");
            yield return Edit("Move", () => { Transform t = GameObject.Find("Main Camera").transform; Undo.RecordObject(t, "Move"); t.localPosition = new Vector3(4, 5, 6); });
            int count = Own.StepCount(sceneId);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return Quiet(Own, UntitledOrSaved);
            Assert.AreEqual(count + 1, Own.StepCount(sceneId), "closing the scene is a step: " + Steps(sceneId));
        }

        public enum Around { SecondSceneNeverSaved, RecordOffThroughPlay, UndoAfterStop }

        /// <summary>Two scenes, Record off all through Play, Undo after Stop: the same steps, and the scene is where the slider is (#553).</summary>
        [UnityTest]
        public IEnumerator AroundPlayEveryStepStays([Values] Reload reload, [Values] Around around)
        {
            yield return EightSteps(true);
            if (around == Around.SecondSceneNeverSaved)
            {
                SceneManager.SetActiveScene(EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive));
                yield return Quiet(Own, UntitledOrSaved);
                yield return Edit("Create Sphere", () => Undo.RegisterCreatedObjectUndo(GameObject.CreatePrimitive(PrimitiveType.Sphere), "Create Sphere"));
                Jumps.JumpTo(IdAt(0), Own.StepCount(IdAt(0)) - 1);
                yield return Settled();
            }
            EditorSettings.enterPlayModeOptionsEnabled = reload != Reload.DomainAndScene;
            EditorSettings.enterPlayModeOptions = reload == Reload.Nothing ? EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload : EnterPlayModeOptions.DisableDomainReload;
            SessionState.SetString(KeptScene, AllIds());
            SessionState.SetString(KeptSteps, AllSteps());
            if (around == Around.RecordOffThroughPlay) HindsightHelp.SetRecording(false);
            yield return new EnterPlayMode(reload == Reload.DomainAndScene);
            GameObject.Find("Main Camera").transform.position = new Vector3(9, 9, 9);
            new GameObject("HS_played");
            yield return Settled0();
            yield return new ExitPlayMode();
            if (around == Around.RecordOffThroughPlay) { yield return Settled0(); HindsightHelp.SetRecording(true); }
            yield return Settled();
            Assert.AreEqual(SessionState.GetString(KeptScene, ""), AllIds(), "the scenes' histories");
            Assert.AreEqual(SessionState.GetString(KeptSteps, ""), AllSteps(), "the steps");
            if (around == Around.UndoAfterStop)
            {
                string line = Steps(UntitledOrSaved);
                Undo.PerformUndo();
                yield return Settled();
                string after = Steps(UntitledOrSaved);
                Assert.AreEqual(line.Substring(line.IndexOf('\n')), after.Substring(after.IndexOf('\n')), "the steps after Undo");
            }
            for (int i = 0; i < SceneManager.sceneCount; i++)
                AssertSame(Own.StateAt(IdAt(i), Own.Position(IdAt(i)), out _), Live(SceneManager.GetSceneAt(i)), "the recorded state of scene " + i);
        }

        private static string IdAt(int i) => HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetSceneAt(i));
        private static string AllIds() { string t = ""; for (int i = 0; i < SceneManager.sceneCount; i++) t += IdAt(i) + "\n"; return t; }
        private static string AllSteps() { string t = ""; for (int i = 0; i < SceneManager.sceneCount; i++) t += Steps(IdAt(i)) + "\n"; return t; }

        public enum Changer { ScriptInTheScene, EditorScript, EditorScriptUnmarked, EditorScriptCleanScene }

        /// <summary>A script that changes the scene as Play ends, in Edit Mode: no step from before is cut or changed, at most one is new, and it holds the scene (#553).</summary>
        [UnityTest]
        public IEnumerator AScriptThatChangesTheSceneAfterStopIsOneStepAtMost([Values] Reload reload, [Values] Changer changer)
        {
            yield return EightSteps(true);
            if (changer == Changer.ScriptInTheScene) yield return Edit("Script", () => Undo.AddComponent<Hindsight.Tests.Fixtures.HindsightAlwaysFixture>(GameObject.Find("Cube (1)")));
            if (changer == Changer.EditorScriptCleanScene) Assert.IsTrue(EditorSceneManager.SaveScene(SceneManager.GetActiveScene()));
            yield return Settled();
            EditorSettings.enterPlayModeOptionsEnabled = reload != Reload.DomainAndScene;
            EditorSettings.enterPlayModeOptions = reload == Reload.Nothing ? EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload : EnterPlayModeOptions.DisableDomainReload;
            string steps = Steps(UntitledOrSaved);
            SessionState.SetString(KeptSteps, steps.Substring(steps.IndexOf('\n')));
            SessionState.SetInt(KeptRound, Own.StepCount(UntitledOrSaved));
            yield return new EnterPlayMode(reload == Reload.DomainAndScene);
            GameObject.Find("Main Camera").transform.position = new Vector3(9, 9, 9);
            yield return Settled0();
            void Change(PlayModeStateChange change)
            {
                if (change != PlayModeStateChange.EnteredEditMode) return;
                Transform camera = GameObject.Find("Main Camera").transform;
                camera.localPosition = new Vector3(0, 3, 0);
                if (changer == Changer.EditorScript) EditorUtility.SetDirty(camera);
            }
            if (changer != Changer.ScriptInTheScene) EditorApplication.playModeStateChanged += Change;
            yield return new ExitPlayMode();
            EditorApplication.playModeStateChanged -= Change;
            yield return Settled();
            string now = Steps(UntitledOrSaved), kept = SessionState.GetString(KeptSteps, "");
            TestContext.WriteLine("HSPROBE " + reload + " " + changer + " new steps " + (Own.StepCount(UntitledOrSaved) - SessionState.GetInt(KeptRound, 0)));
            StringAssert.StartsWith(kept, now.Substring(now.IndexOf('\n')), "the steps from before");
            string added = now.Substring(now.IndexOf('\n') + kept.Length);
            TestContext.WriteLine("HSPROBE " + (added.Length > 400 ? added.Substring(0, 400) : added));
            Assert.LessOrEqual(Own.StepCount(UntitledOrSaved) - SessionState.GetInt(KeptRound, 0), 1, added);
            StringAssert.DoesNotContain("HS_played", added);
            if (changer != Changer.ScriptInTheScene) Assert.AreEqual(1, Own.StepCount(UntitledOrSaved) - SessionState.GetInt(KeptRound, 0), "an editor script's change is a step, marked or not");
            AssertSame(Own.StateAt(UntitledOrSaved, Own.Position(UntitledOrSaved), out _), Live(SceneManager.GetActiveScene()), "the recorded state");
            int count = Own.StepCount(UntitledOrSaved);
            yield return Edit("Move", () => { Transform t = GameObject.Find("Main Camera").transform; Undo.RecordObject(t, "Move"); t.localPosition = new Vector3(4, 5, 6); });
            Assert.AreEqual(count + 1, Own.StepCount(UntitledOrSaved), "the next change is one step");
        }

        private static IEnumerator Settled0()
        {
            double until = EditorApplication.timeSinceStartup + 1;
            while (EditorApplication.timeSinceStartup < until) yield return null;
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
