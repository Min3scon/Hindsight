using System;
using System.Collections;
using System.IO;
using System.Reflection;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>A step still pending when its scene closes is the edit it was, never deletes of its objects (found in
    /// #179): switching scenes, closing or unloading an additive scene, quitting. The journal is then read again, as the
    /// next editor session reads it, and walked.</summary>
    public class SceneCloseTests
    {
        private const string EditedPath = "Assets/HSClose_Edited.unity";
        private const string OtherPath = "Assets/HSClose_Other.unity";
        private const string QuitKey = "Hindsight.Tests.QuitWithAPendingEdit";
        private string journalPath;

        [TearDown]
        public void TearDown()
        {
            if (HindsightSceneCapture.StepWriter is EngineStepWriter own) { HindsightSceneCapture.StepWriter = null; own.Dispose(); }
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(EditedPath);
            AssetDatabase.DeleteAsset(OtherPath);
            if (journalPath != null && File.Exists(journalPath)) File.Delete(journalPath);
        }

        [UnityTest]
        public IEnumerator WithoutAClose_TheSameEditSettlesIntoOneStep() => EditThenClose(null, false);

        [UnityTest]
        public IEnumerator SwitchingToANewSceneRecordsThePendingEdit()
            => EditThenClose(scene => EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single), false);

        [UnityTest]
        public IEnumerator OpeningAnotherSceneRecordsThePendingEdit()
            => EditThenClose(scene => EditorSceneManager.OpenScene(OtherPath, OpenSceneMode.Single), false);

        [UnityTest]
        public IEnumerator ClosingAnAdditiveSceneRecordsThePendingEdit()
            => EditThenClose(scene => Assert.IsTrue(EditorSceneManager.CloseScene(scene, true)), true);

        [UnityTest]
        public IEnumerator UnloadingAnAdditiveSceneRecordsThePendingEdit()
            => EditThenClose(scene => Assert.IsTrue(EditorSceneManager.CloseScene(scene, false)), true);

        [UnityTest]
        public IEnumerator QuittingRecordsThePendingEdit()
        {
            if (SessionState.GetString(QuitKey, "").Length == 0)
            {
                yield return EditThenClose(scene => Quit(), false);
                // Quitting stopped the recorder: a new domain starts it again, as the next editor session does.
                SessionState.SetString(QuitKey, "quit");
                EditorUtility.RequestScriptReload();
                yield return new WaitForDomainReload();
            }
            SessionState.EraseString(QuitKey);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording after the reload");
        }

        /// <summary>Edits a saved scene (a move, an added component and a new parent, one operation), closes it within the
        /// settle time, then walks the journal read again: the scene before the edit, then the edit, and no step more.</summary>
        private IEnumerator EditThenClose(Action<Scene> close, bool additive)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            journalPath = Path.Combine(Path.GetTempPath(), "hsclose-" + Guid.NewGuid().ToString("N") + ".journal");
            var own = new EngineStepWriter(journalPath);
            HindsightSceneCapture.StepWriter = own;
            Assert.IsTrue(EditorSceneManager.SaveScene(EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single), OtherPath));
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, additive ? NewSceneMode.Additive : NewSceneMode.Single);
            SceneManager.SetActiveScene(scene);
            GameObject a = GameObject.CreatePrimitive(PrimitiveType.Cube);
            a.name = "HS_a";
            GameObject b = GameObject.CreatePrimitive(PrimitiveType.Sphere);
            b.name = "HS_b";
            var child = new GameObject("HS_child");
            child.transform.SetParent(b.transform, false);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, EditedPath)); // the scene's own IDs from here on
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Quiet(own, sceneId);
            int before = own.StepCount(sceneId);
            SceneState seeded = Live(scene);

            Undo.IncrementCurrentGroup();
            // The new parent first, while it is at the origin: a parent that already moved changes the child's local
            // position too, which the recorder misses with or without a close (a separate bug).
            Undo.SetTransformParent(child.transform, a.transform, "Edit");
            Undo.RecordObject(a.transform, "Edit");
            a.transform.localPosition = new Vector3(1, 2, 3);
            Undo.AddComponent<Rigidbody>(b).mass = 3f;
            Undo.FlushUndoRecordObjects();
            SceneState edited = Live(scene);
            yield return null; // Unity reports the edit on the next update, as after an Inspector change
            Assert.AreEqual(before, own.StepCount(sceneId), "the edit is still pending when the scene closes");
            if (close != null) close(scene);
            else yield return WaitUntil(() => own.StepCount(sceneId) > before, "the edit as a step");
            yield return null;
            yield return Quiet(own, sceneId);
            Assert.AreEqual(before + 1, own.StepCount(sceneId), "one step: the edit");

            HindsightSceneCapture.StepWriter = null;
            own.Dispose();
            using (var reopened = new EngineStepWriter(journalPath))
            {
                AssertSame(seeded, reopened.StateAt(sceneId, before, out _), "the scene before the edit");
                AssertSame(edited, reopened.StateAt(sceneId, before + 1, out _), "the edit, with no object deleted,");
            }
            File.Delete(journalPath);
        }
        /// <summary>What quitting does for the recorder, with the scene still loaded: the handler it gives
        /// EditorApplication.quitting (Unity 6 keeps those handlers out of reach of a test, behind a tracker).</summary>
        private static void Quit()
            => typeof(HindsightSceneCapture).GetMethod("Shutdown", BindingFlags.NonPublic | BindingFlags.Static).Invoke(null, null);
    }
}
