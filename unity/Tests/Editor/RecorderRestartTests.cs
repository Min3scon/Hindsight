using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Hindsight.Data;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>After an error the recorder starts again by itself (#411): what changed meanwhile is one step, the steps before
    /// it stay as they were, stepping back over it gives the scene from before, and the next edit is recorded.</summary>
    public class RecorderRestartTests
    {
        private const string ScenePath = "Assets/HSRestart_Scene.unity", OtherPath = "Assets/HSRestart_Other.unity", AssetPath = "Assets/HSRestart_Mat.mat", GonePath = "Assets/HSRestart_Gone.mat";
        private static readonly double[] secondsWere = HindsightSceneCapture.RetrySeconds;
        private static EngineStepWriter Writer => (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        private static bool Works => HindsightSceneCapture.IsRecording && HindsightSceneCapture.LastError == null && Writer != null;
        [SerializeField] private string sceneId; // serialized: kept through the domain reload
        [SerializeField] private int before;
        private SceneState good;
        private Action<HistoryRecord> listener;

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            LogAssert.ignoreFailingMessages = true;
            Heal();
            if (listener != null) HindsightSceneCapture.RecordCaptured -= listener;
            HindsightSceneCapture.RetrySeconds = secondsWere;
            if (EditorApplication.isPlaying) yield return new ExitPlayMode();
            HindsightSettings.Preferences.recordingEnabled = false; // Record off and on: no error is left for the next test
            HindsightSceneCapture.Configure();
            HindsightSettings.Preferences.recordingEnabled = true;
            HindsightSceneCapture.Configure();
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            foreach (string path in new[] { ScenePath, OtherPath, AssetPath, GonePath }) AssetDatabase.DeleteAsset(path);
        }

        private static void Heal()
        {
            EngineStepWriter.Fault = null;
            HindsightPropertyValues.Fault = null;
        }

        private static void FailAt(string place, int times = int.MaxValue)
            => EngineStepWriter.Fault = at => { if (at == place && times-- > 0) throw new IOException("There is not enough space on the disk."); };

        private static void Unreadable(string name)
            => HindsightPropertyValues.Fault = target => { if (target is Component c && c.name == name || target is GameObject g && g.name == name) throw new InvalidOperationException("unreadable " + name); };

        private static void Move(string name, float x)
        {
            Transform t = GameObject.Find(name).transform;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(t, "Move " + name);
            t.localPosition = new Vector3(x, 0, 0);
            Undo.FlushUndoRecordObjects();
        }

        private IEnumerator Begin()
        {
            LogAssert.ignoreFailingMessages = true; // the Console lines are counted where they matter
            HindsightSceneCapture.RetrySeconds = new[] { .3, .6, 1.2 };
            yield return WaitUntil(() => Works, "recording to start");
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            new GameObject("HS_a");
            new GameObject("HS_b");
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath));
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Quiet(Writer, sceneId);
            Move("HS_a", 1);
            yield return Quiet(Writer, sceneId);
            before = Writer.StepCount(sceneId);
            Assert.Greater(before, 0, "an edit is recorded before the error");
            good = Live(scene);
            AssertSame(good, Writer.StateAt(sceneId, before, out _), "the state before the error");
        }

        private List<string> Steps()
        {
            var texts = new List<string>();
            using (var history = new HindsightSceneHistory(Writer, sceneId))
                for (int i = 0; i < history.Count; i++) texts.Add(Encoding.UTF8.GetString(history.ReadAt(i).CopyPayload()));
            return texts;
        }

        private IEnumerator Recovered(int gapSteps = 1)
        {
            yield return WaitUntil(() => Works && Writer.StepCount(sceneId) > before, "recording to start again by itself and write what it missed");
            yield return Quiet(Writer, sceneId);
            Scene scene = SceneManager.GetActiveScene();
            int after = Writer.StepCount(sceneId);
            SceneState now = Live(scene);
            AssertSame(now, Writer.StateAt(sceneId, after, out _), "the state after the error");
            Assert.AreEqual(gapSteps, Steps().Count(s => s.Contains(HindsightSceneCapture.ChangesAfterError)), "steps named " + HindsightSceneCapture.ChangesAfterError);
            if (good != null) AssertSame(good, Writer.StateAt(sceneId, before, out _), "the last good step");

            Move("HS_b", 5);
            yield return WaitUntil(() => Writer.StepCount(sceneId) > after, "the next edit");
            yield return Quiet(Writer, sceneId);
            Assert.AreEqual(after + 1, Writer.StepCount(sceneId), "the next edit is one step");
            SceneState end = Live(scene);
            HindsightRestore.Instance.JumpTo(sceneId, before);
            Assert.AreEqual(1, GameObject.Find("HS_a").transform.localPosition.x, "HS_a, stepped back over the gap");
            if (good != null) AssertSame(good, Live(scene), "the scene, stepped back over the gap");
            HindsightRestore.Instance.JumpTo(sceneId, after + 1);
            AssertSame(end, Live(scene), "the scene, forward again");
        }

        /// <summary>The error, two edits while it lasts, <paramref name="between"/>, the end of the error, and the checks.</summary>
        private IEnumerator Gap(Action fail, Action between = null)
        {
            yield return Begin();
            fail();
            Move("HS_a", 2);
            yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            Move("HS_a", 3);
            between?.Invoke();
            Heal();
            yield return Recovered();
            Assert.IsNull(HindsightSceneCapture.Notice, "nothing left to say");
        }

        [UnityTest] public IEnumerator ADiskThatIsFull() => Gap(() => FailAt("append"));

        [UnityTest] public IEnumerator ADiskThatIsFull_ThenSaved()
            => Gap(() => FailAt("append"), () => EditorSceneManager.SaveScene(SceneManager.GetActiveScene()));

        [UnityTest] public IEnumerator AnErrorInACallback()
            => Gap(() => HindsightSceneCapture.Timed(() => throw new InvalidOperationException("a callback failed")));

        [UnityTest] public IEnumerator AnErrorInACallback_ThenSaved()
            => Gap(() => HindsightSceneCapture.Timed(() => throw new InvalidOperationException("a callback failed")), () => EditorSceneManager.SaveScene(SceneManager.GetActiveScene()));

        [UnityTest] public IEnumerator AJournalThatCannotBeOpenedOrWritten_ThenSaved()
            => Gap(() => EngineStepWriter.Fault = _ => throw new IOException("locked"), () => EditorSceneManager.SaveScene(SceneManager.GetActiveScene()));

        private IEnumerator Same()
        {
            yield return WaitUntil(() => Works && HindsightSceneCapture.Notice == null, "nothing left to say");
            yield return Quiet(Writer, sceneId);
            AssertSame(Live(SceneManager.GetSceneByPath(ScenePath)), Writer.StateNow(sceneId), "the scene and its history");
        }

        /// <summary>HS_a can't be read, <paramref name="during"/> happens, HS_a can be read again: recording never stopped and nothing is missing.</summary>
        private IEnumerator Try(Action during, int frames = 60)
        {
            yield return Begin();
            Unreadable("HS_a");
            Move("HS_a", 3);
            yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            during();
            for (int i = 0; i < frames; i++) { Assert.IsNull(HindsightSceneCapture.LastError, "it goes on recording"); yield return null; }
            Heal();
            yield return Same();
        }

        private static void Save() => EditorSceneManager.SaveScene(SceneManager.GetActiveScene());

        /// <summary>A crash right after the save: the next session must read the scene, not trust that its file is the history's last state.</summary>
        [UnityTest] public IEnumerator SavedWhileUnreadable_TheNextSessionReadsTheScene()
        {
            yield return Try(() =>
            {
                Save();
                Assert.IsNull(Writer.Reopened(sceneId, HindsightSceneCapture.SceneFileFingerprint(ScenePath)), "the file counts as read");
            });
            // Its own step or the catch-up step, whichever could read HS_a first.
            Assert.AreEqual(1, Steps().Skip(before).Count(s => s.Contains("\"path\":\"m_LocalPosition.x\",\"before\":\"1\",\"after\":\"3\"")), "steps that hold the move");
            HindsightRestore.Instance.JumpTo(sceneId, before);
            Assert.AreEqual(1, GameObject.Find("HS_a").transform.localPosition.x, "stepped back over it");
        }

        [UnityTest] public IEnumerator SavedClosedAndOpenedWhileUnreadable()
            => Try(() => { Save(); EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single); EditorSceneManager.OpenScene(ScenePath); });

        /// <summary>It could be read when it moved, not when Unity's undo moved it back, and the recorder looks at it again before it
        /// starts again: said, no step of its own (it would throw away the steps after it), and redo still works.</summary>
        [UnityTest] public IEnumerator UndoneWhileUnreadable()
        {
            yield return Begin();
            HindsightSceneCapture.RetrySeconds = new[] { 2.0 };
            Unreadable("HS_a");
            Undo.PerformUndo();
            Assert.AreEqual(0, GameObject.Find("HS_a").transform.localPosition.x, "undone");
            yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            Heal();
            EditorUtility.SetDirty(GameObject.Find("HS_a").transform);
            yield return Same();
            Assert.AreEqual(before, Writer.StepCount(sceneId), "steps after the undo");
            Undo.PerformRedo();
            yield return Same();
            Assert.AreEqual(1, GameObject.Find("HS_a").transform.localPosition.x, "redone");
            Assert.AreEqual(before, Writer.StepCount(sceneId), "steps after the redo");
        }

        /// <summary>Unity's undo goes back over a change made without Undo, and only the look at what it left behind can't read that
        /// object, once: the recorder still comes back for it.</summary>
        [UnityTest] public IEnumerator UnreadableOnlyWhenTheUndoLooksAtWhatItLeft()
        {
            yield return Begin();
            GameObject b = GameObject.Find("HS_b");
            Selection.activeGameObject = b;
            yield return Quiet(Writer, sceneId);
            Undo.IncrementCurrentGroup();
            b.layer = 2;
            EditorUtility.SetDirty(b);
            yield return WaitUntil(() => Writer.StepCount(sceneId) > before, "the change without Undo");
            yield return Quiet(Writer, sceneId);
            b.layer = 3;
            EditorUtility.SetDirty(b);
            HindsightPropertyValues.Fault = target => { if (target == b) { Heal(); throw new InvalidOperationException("unreadable once"); } };
            Undo.PerformUndo();
            Assert.AreEqual(0, GameObject.Find("HS_a").transform.localPosition.x, "undone");
            yield return WaitUntil(() => HindsightPropertyValues.Fault == null, "the read that fails");
            yield return Same();
        }

        /// <summary>Deleted after more than one failed try: nothing unreadable is left, so the window stops saying so by itself.</summary>
        [UnityTest] public IEnumerator DestroyedWhileUnreadable()
        {
            yield return Begin();
            Unreadable("HS_a");
            Move("HS_a", 3);
            yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            double twoTries = EditorApplication.timeSinceStartup + 1.5;
            yield return WaitUntil(() => EditorApplication.timeSinceStartup > twoTries, "two more tries");
            int steps = Writer.StepCount(sceneId);
            Undo.DestroyObjectImmediate(GameObject.Find("HS_a"));
            yield return WaitUntil(() => Writer.StepCount(sceneId) > steps, "the delete");
            yield return Same(); // not healed: whatever still asks for HS_a fails
            Heal();
            HindsightRestore.Instance.JumpTo(sceneId, before);
            Assert.AreEqual(1, GameObject.Find("HS_a").transform.localPosition.x, "stepped back over the delete");
        }

        /// <summary>Each try reads that object alone: starting again reads every scene, which is felt in a big one.</summary>
        [UnityTest] public IEnumerator AnObjectThatStaysUnreadable_DoesNotReadTheSceneAgain()
        {
            yield return Begin();
            int tries = 0;
            HindsightPropertyValues.Fault = target => { if (target is Transform t && t.name == "HS_a") { tries++; throw new InvalidOperationException("unreadable"); } };
            Move("HS_a", 3);
            yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            Move("HS_b", 4);
            yield return WaitUntil(() => Writer.StepCount(sceneId) > before, "the other object's edit");
            int reads = HindsightSceneCapture.WholeSceneReads(sceneId), from = tries;
            yield return WaitUntil(() => tries >= from + 3, "three more tries");
            Assert.AreEqual(reads, HindsightSceneCapture.WholeSceneReads(sceneId), "reads of the whole scene");
            Assert.IsNotNull(HindsightSceneCapture.Notice, "the window still says so");
            Heal();
            yield return Same();
        }

        /// <summary>Opened for the first time with an object that can't be read: said, and tried again.</summary>
        [UnityTest] public IEnumerator OpenedWhileUnreadable_IsTriedAgain()
        {
            yield return Begin();
            Assert.IsTrue(EditorSceneManager.SaveScene(SceneManager.GetActiveScene(), OtherPath, true));
            Unreadable("HS_a");
            EditorSceneManager.OpenScene(OtherPath);
            Assert.IsNotNull(HindsightSceneCapture.Notice, "the window says so");
            Heal();
            yield return WaitUntil(() => Works && HindsightSceneCapture.Notice == null, "nothing left to say");
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());
            yield return Quiet(Writer, sceneId);
            AssertSame(Live(SceneManager.GetActiveScene()), Writer.StateNow(sceneId), "the scene and its history");
        }

        /// <summary>A getter whose message is another one each time, on 1,000 objects of one name: one Console line, and the others are recorded.</summary>
        [UnityTest] public IEnumerator AThousandUnreadableObjects_AreSaidOnce()
        {
            int lines = 0, throws = 0;
            void Count(string text, string stack, LogType type) { if (text.Contains("could not read 'HS_many'")) lines++; }
            yield return Begin();
            for (int i = 0; i < 1000; i++) new GameObject("HS_many");
            yield return Quiet(Writer, sceneId);
            Application.logMessageReceived += Count;
            try
            {
                HindsightPropertyValues.Fault = target => { if (target is Transform t && t.name == "HS_many") throw new InvalidOperationException("try " + throws++); };
                Selection.objects = SceneManager.GetActiveScene().GetRootGameObjects();
                foreach (GameObject root in SceneManager.GetActiveScene().GetRootGameObjects()) root.transform.localPosition = Vector3.one;
                HindsightSceneCapture.CheckEveryObject();
                yield return WaitUntil(() => HindsightSceneCapture.Notice != null && throws > 2000, "two tries");
                Assert.IsNull(HindsightSceneCapture.LastError, "it goes on recording");
                Assert.AreEqual(1, lines, "Console lines");
                int steps = Writer.StepCount(sceneId);
                Move("HS_b", 7);
                yield return WaitUntil(() => Writer != null && Writer.StepCount(sceneId) > steps, "the other object's edit");
            }
            finally { Application.logMessageReceived -= Count; }
            Selection.objects = new UnityEngine.Object[0];
            Heal();
            yield return Same();
        }

        [UnityTest] public IEnumerator ADiskThatIsFull_AndAnObjectThatCannotBeRead()
            => Gap(() => { FailAt("append"); Unreadable("HS_a"); });

        [UnityTest]
        public IEnumerator SelectingAnObjectThatCannotBeRead_DoesNotStopRecording()
        {
            yield return Begin();
            Unreadable("HS_b");
            Selection.activeGameObject = GameObject.Find("HS_b");
            yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            Assert.IsNull(HindsightSceneCapture.LastError, "it goes on recording");
            Selection.activeGameObject = null;
            Heal();
            Move("HS_a", 2);
            yield return Recovered(0);
        }

        [UnityTest]
        public IEnumerator QuittingBeforeTheNextTry_KeepsWhatWasMissed()
        {
            yield return Begin();
            HindsightSceneCapture.RetrySeconds = new[] { 600.0 };
            FailAt("append", 1);
            Move("HS_a", 2);
            yield return WaitUntil(() => HindsightSceneCapture.LastError != null, "the error");
            Move("HS_a", 3);
            HindsightSceneCapture.Shutdown(); // what EditorApplication.quitting calls
            SessionState.EraseBool("Hindsight.RecordError"); // the next session knows nothing: only Shutdown can have named the step
            EditorUtility.RequestScriptReload(); // hooks everything again
            yield return new WaitForDomainReload();
            LogAssert.ignoreFailingMessages = true;
            yield return Recovered();
        }

        /// <summary>One asset changed and one deleted between the error and the next try, and the scripts reload while the error
        /// lasts. The session's note is erased: what a crash leaves is the file alone.</summary>
        [UnityTest]
        public IEnumerator AssetsChangedWhileTheErrorLasts_SurviveAReload()
        {
            yield return Begin();
            foreach (string path in new[] { AssetPath, GonePath })
                AssetDatabase.CreateAsset(new Material(Shader.Find("Hidden/InternalErrorShader")) { renderQueue = 2001 }, path);
            yield return Quiet(Writer, sceneId);
            before = Writer.StepCount(sceneId);
            HindsightSceneCapture.RetrySeconds = new[] { 600.0 };
            FailAt("append");
            Move("HS_a", 2);
            yield return WaitUntil(() => HindsightSceneCapture.LastError != null, "the error");
            var material = AssetDatabase.LoadAssetAtPath<Material>(AssetPath);
            material.renderQueue = 2002;
            EditorUtility.SetDirty(material);
            AssetDatabase.SaveAssetIfDirty(material);
            AssetDatabase.ImportAsset(AssetPath, ImportAssetOptions.ForceUpdate);
            AssetDatabase.DeleteAsset(GonePath);
            string noted = File.ReadAllText(HindsightAssetHistory.MissedPath);
            StringAssert.Contains(AssetPath, noted, "on disk at once");
            StringAssert.Contains(GonePath, noted, "on disk at once");
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();
            LogAssert.ignoreFailingMessages = true;
            yield return WaitUntil(() => Works && Writer.StepCount(sceneId) > before, "the catch-up step");
            yield return Quiet(Writer, sceneId);
            string step = Steps().Single(s => s.Contains(HindsightSceneCapture.ChangesAfterError));
            StringAssert.Contains(AssetPath, step);
            StringAssert.Contains(GonePath, step);
            Assert.IsFalse(File.Exists(HindsightAssetHistory.MissedPath), "nothing left to take");
            HindsightRestore.Instance.JumpTo(sceneId, before);
            Assert.IsTrue(File.Exists(GonePath), "the deleted asset, stepped back over the gap");
            Assert.AreEqual(2001, AssetDatabase.LoadAssetAtPath<Material>(AssetPath).renderQueue, "the changed asset, stepped back over the gap");
        }

        [UnityTest]
        public IEnumerator AnObjectThatCannotBeRead()
        {
            yield return Begin();
            Unreadable("HS_a");
            Move("HS_a", 2);
            yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            Move("HS_b", 4);
            yield return WaitUntil(() => Writer != null && Writer.StepCount(sceneId) > before, "the other object's edit");
            Heal();
            yield return WaitUntil(() => Works && Steps().Any(s => s.Contains(HindsightSceneCapture.ChangesAfterError)), "the catch-up step");
            yield return Recovered();
        }

        [UnityTest]
        public IEnumerator AnObjectThatCannotBeReadAtTheStart()
        {
            yield return Begin();
            Unreadable("HS_a");
            HindsightSceneCapture.WhileStopped(() => 0);
            yield return WaitUntil(() => Works, "recording with one object unreadable");
            Assert.IsNotNull(HindsightSceneCapture.Notice, "the window says so");
            Move("HS_b", 4);
            yield return WaitUntil(() => Writer != null && Writer.StepCount(sceneId) > before, "the other object's edit");
            Heal();
            Move("HS_a", 3);
            yield return Quiet(Writer, sceneId);
            yield return Recovered(Steps().Count(s => s.Contains(HindsightSceneCapture.ChangesAfterError)));
        }

        [UnityTest]
        public IEnumerator AJournalThatIsLocked()
        {
            yield return Begin();
            FileStream hold = null;
            HindsightSceneCapture.WhileStopped(() => hold = new FileStream(HindsightSceneCapture.EngineJournalPath, FileMode.Open, FileAccess.ReadWrite, FileShare.None));
            try
            {
                Assert.IsFalse(Works, "a locked journal can't be recorded to");
                Move("HS_a", 3);
                yield return null;
            }
            finally { hold.Dispose(); }
            yield return Recovered();
        }

        [UnityTest]
        public IEnumerator AListenerThatThrows_DoesNotStopRecording()
        {
            yield return Begin();
            HindsightSceneCapture.RecordCaptured += listener = _ => throw new InvalidOperationException("a window failed");
            Move("HS_a", 2);
            yield return WaitUntil(() => Writer != null && Writer.StepCount(sceneId) > before, "the edit");
            Assert.IsTrue(Works, "it goes on recording");
            yield return Recovered(0);
        }

        [UnityTest]
        public IEnumerator AnErrorThatStays_IsTriedLessOftenAndSaidOnce()
        {
            yield return Begin();
            int tries = 0, lines = 0;
            EngineStepWriter.Fault = at => { if (at == "open") tries++; throw new IOException("There is not enough space on the disk."); };
            void Count(string text, string stack, LogType type) { if (text.StartsWith("Hindsight")) lines++; }
            Application.logMessageReceived += Count;
            try
            {
                Move("HS_a", 2);
                double end = EditorApplication.timeSinceStartup + 6;
                while (EditorApplication.timeSinceStartup < end) yield return null;
            }
            finally { Application.logMessageReceived -= Count; }
            Assert.That(tries, Is.InRange(3, 7), "tries in 6 s at 0.3, 0.6, then every 1.2 s");
            Assert.That(lines, Is.InRange(1, 3), "Console lines");
            Heal();
            yield return Recovered();
        }

        [UnityTest]
        public IEnumerator ClosingTheSceneBeforeTheNextTry_KeepsWhatWasMissed()
        {
            yield return Begin();
            HindsightSceneCapture.RetrySeconds = new[] { 600.0 }; // only the closing scene can start it again
            FailAt("append", 1);
            Move("HS_a", 2);
            yield return WaitUntil(() => HindsightSceneCapture.LastError != null, "the error");
            Move("HS_a", 3);
            EditorSceneManager.SaveScene(SceneManager.GetActiveScene());
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
            yield return Recovered();
        }

        [UnityTest]
        public IEnumerator PlayModeWaits_AndItsChangesAreNoStep()
        {
            yield return Begin();
            FailAt("append", 1);
            HindsightSceneCapture.RetrySeconds = new[] { 2.0 };
            Move("HS_a", 2);
            yield return WaitUntil(() => HindsightSceneCapture.LastError != null, "the error");
            bool optionsWere = EditorSettings.enterPlayModeOptionsEnabled;
            EnterPlayModeOptions flagsWere = EditorSettings.enterPlayModeOptions;
            EditorSettings.enterPlayModeOptionsEnabled = true;
            EditorSettings.enterPlayModeOptions = EnterPlayModeOptions.DisableDomainReload;
            yield return new EnterPlayMode(false);
            GameObject.Find("HS_a").transform.localPosition = new Vector3(9, 9, 9);
            double end = EditorApplication.timeSinceStartup + 3;
            while (EditorApplication.timeSinceStartup < end) yield return null;
            yield return new ExitPlayMode();
            EditorSettings.enterPlayModeOptions = flagsWere;
            EditorSettings.enterPlayModeOptionsEnabled = optionsWere;
            Assert.AreEqual(2, GameObject.Find("HS_a").transform.localPosition.x, "the edit from before Play Mode");
            yield return Recovered();
        }

        [UnityTest]
        public IEnumerator ADomainReloadBeforeTheNextTry_KeepsWhatWasMissed()
        {
            yield return Begin();
            HindsightSceneCapture.RetrySeconds = new[] { 600.0 };
            FailAt("append", 1);
            Move("HS_a", 2);
            yield return WaitUntil(() => HindsightSceneCapture.LastError != null, "the error");
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();
            LogAssert.ignoreFailingMessages = true;
            yield return Recovered();
        }

        [UnityTest] public IEnumerator AnAssetInAStepThatWasNotWritten() => Asset(() => { FailAt("append", 1); return null; });

        [UnityTest] public IEnumerator AnAssetThatCannotBeRead()
            => Asset(() => new FileStream(AssetPath + ".meta", FileMode.Open, FileAccess.ReadWrite, FileShare.None));

        private IEnumerator Asset(Func<IDisposable> fail)
        {
            yield return Begin();
            var material = new Material(Shader.Find("Hidden/InternalErrorShader")) { renderQueue = 2001 };
            AssetDatabase.CreateAsset(material, AssetPath);
            yield return Quiet(Writer, sceneId);
            before = Writer.StepCount(sceneId);
            using (fail())
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(material, "Queue");
                material.renderQueue = 2002;
                Undo.FlushUndoRecordObjects();
                yield return WaitUntil(() => HindsightSceneCapture.Notice != null, "the window to say so");
            }
            yield return WaitUntil(() => Works && Writer.StepCount(sceneId) > before, "the asset's change");
            yield return Quiet(Writer, sceneId);
            Assert.AreEqual(1, Steps().Skip(before).Count(s => s.Contains(AssetPath)), "steps with the asset's change");
            yield return Recovered();
        }
    }
}
