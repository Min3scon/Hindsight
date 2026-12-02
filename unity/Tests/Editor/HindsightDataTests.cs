using System;
using System.Collections;
using System.IO;
using System.Linq;
using Hindsight.Editor.Preferences;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.UIElements;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#186: Remove Hindsight data asks first, then deletes Hindsight's own files and nothing else.</summary>
    public class HindsightDataTests
    {
        private const double TimeoutSeconds = 15;
        private string root;

        [SetUp]
        public void SetUp() => root = Path.GetFullPath("Temp/HindsightDataTests/" + Guid.NewGuid().ToString("N"));

        [TearDown]
        public void TearDown()
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }

        [Test]
        public void DeletesOnlyHindsightsFiles()
        {
            string[] ours =
            {
                ".hindsight/history.hnd", ".hindsight/history.hnd.lock", ".hindsight/history.hnd.deleted-assets",
                ".hindsight/history.hnd.redacting", ".hindsight/engine.journal", ".hindsight/old/other.hnd"
            };
            string[] theirs =
            {
                ".hindsight/notes.txt", "history.hnd", "engine.journal", "Assets/Scene.unity",
                "UserSettings/Hindsight/Settings.asset", "Assets/Plugins/Hindsight/Exports/capture.mp4"
            };
            foreach (string file in ours.Concat(theirs)) Make(file);

            CollectionAssert.AreEquivalent(ours.Select(Full), HindsightData.Files(root).Select(Path.GetFullPath));
            Assert.AreEqual(ours.Length, HindsightData.Delete(root));

            foreach (string file in ours) FileAssert.DoesNotExist(Full(file));
            foreach (string file in theirs) FileAssert.Exists(Full(file), "not Hindsight's: " + file);
            Assert.IsFalse(Directory.Exists(Full(".hindsight/old")), "a folder it empties goes too");
            Assert.IsTrue(Directory.Exists(Full(".hindsight")), "kept: something else is in it");
        }

        [Test]
        public void AlsoDeletesTheScenesHistoryFilesAndTheStoredAssetCopies()
        {
            // Review of #173, problem 4: each saved scene's .hindsight file (#224), the asset copies (#218) and the
            // walkable deletes (#226) are recorded history too.
            string[] ours =
            {
                "Assets/Scenes/Level.hindsight", "Assets/Scenes/Level.hindsight.meta", "Assets/Deep/A/B.hindsight",
                ".hindsight/assets/ab/ab0123456789abcdef0123456789abcd", ".hindsight/walkable-deletes.txt", ".hindsight/engine.journal"
            };
            string[] theirs =
            {
                "Assets/Scenes/Level.unity", "Assets/Scenes/Level.unity.meta", "Assets/notes.hindsight.txt", ".hindsight/notes.txt",
                "Library/Level.hindsight"
            };
            foreach (string file in ours.Concat(theirs)) Make(file);

            CollectionAssert.AreEquivalent(ours.Select(Full), HindsightData.Files(root).Select(Path.GetFullPath));
            Assert.AreEqual(ours.Length, HindsightData.Delete(root));
            foreach (string file in ours) FileAssert.DoesNotExist(Full(file));
            foreach (string file in theirs) FileAssert.Exists(Full(file), "not Hindsight's: " + file);
            Assert.IsFalse(Directory.Exists(Full(".hindsight/assets")), "the emptied asset store goes too");
        }

        [UnityTest]
        public IEnumerator RemoveAlsoTakesASavedScenesHistoryFileSoReopeningShowsNoHistory()
        {
            string folderName = "HS_DataTests_" + Guid.NewGuid().ToString("N").Substring(0, 8);
            string folder = "Assets/" + folderName, path = folder + "/HS_Data.unity";
            AssetDatabase.CreateFolder("Assets", folderName);
            try
            {
                Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                Assert.IsTrue(EditorSceneManager.SaveScene(scene, path));
                yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
                string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
                Undo.IncrementCurrentGroup();
                Undo.RegisterCreatedObjectUndo(new GameObject("HS_RemoveSaved"), "Create HS_RemoveSaved");
                yield return WaitUntil(() => ObjectSteps(sceneId) > 0, "a step in the history");
                Assert.IsTrue(EditorSceneManager.SaveScene(scene));
                string file = HindsightFile.PathOfScene(sceneId);
                FileAssert.Exists(file, "saving wrote the scene's history file");

                string asked = null;
                Assert.IsTrue(HindsightData.Remove((title, message) => { asked = message; return true; }));
                StringAssert.Contains("next to the scenes", asked, "the question names the scenes' history files");
                StringAssert.Contains("asset copies", asked);
                FileAssert.DoesNotExist(file);
                FileAssert.DoesNotExist(file + ".meta");

                EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
                yield return null;
                Assert.AreEqual(0, ObjectSteps(sceneId), "reopening the scene brings no history back");
            }
            finally
            {
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                AssetDatabase.DeleteAsset(folder);
            }
        }

        [Test]
        public void TheHindsightFolderGoesWhenItIsEmptied()
        {
            Make(".hindsight/history.hnd");
            Make(".hindsight/engine.journal");
            Assert.AreEqual(2, HindsightData.Delete(root));
            Assert.IsFalse(Directory.Exists(Full(".hindsight")));
            Assert.IsTrue(Directory.Exists(root));
        }

        [Test]
        public void AProjectWithoutHindsightDataHasNothingToRemove()
        {
            Directory.CreateDirectory(root);
            Assert.IsEmpty(HindsightData.Files(root));
            Assert.AreEqual(0, HindsightData.Delete(root));
        }

        [Test]
        public void ThePreferencesPageOffersIt()
        {
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            try
            {
                VisualElement page = HindsightPreferencesPage.Build(prefs);
                Assert.IsTrue(page.Query<Button>().ToList().Any(b => b.text == HindsightData.ButtonText));
            }
            finally { Object.DestroyImmediate(prefs); }
        }

        [UnityTest]
        public IEnumerator RemoveAsksFirstThenClearsTheRecordedHistory()
        {
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Undo.IncrementCurrentGroup();
            var go = new GameObject("HS_Remove");
            Undo.RegisterCreatedObjectUndo(go, "Create HS_Remove");
            try
            {
                yield return WaitUntil(() => Records(sceneId) > 0, "a step in the journal");

                string asked = null;
                Assert.IsFalse(HindsightData.Remove((title, message) => { asked = message; return false; }));
                Assert.Greater(Records(sceneId), 0, "Cancel removes nothing");
                StringAssert.Contains(".hindsight", asked, "the question says what goes");
                StringAssert.Contains("can't be undone", asked);

                Assert.IsTrue(HindsightData.Remove((title, message) => true));
                Assert.AreEqual(0, Records(sceneId), "the recorded history is gone");
                Assert.IsTrue(HindsightSceneCapture.IsRecording, "Record Everything is still on, so recording goes on");
            }
            finally { Object.DestroyImmediate(go); }
        }

        private string Full(string relative) => Path.GetFullPath(Path.Combine(root, relative));

        private void Make(string relative)
        {
            string path = Full(relative);
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.WriteAllText(path, relative);
        }

        private static int ObjectSteps(string sceneId)
        {
            int steps = 0;
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                for (int i = 0; i < history.Count; i++)
                    if (!HindsightSceneEvents.IsSceneEvent(history.ReadAt(i).Kind)) steps++;
            return steps;
        }

        private static int Records(string sceneId)
        {
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                return history.Count;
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
