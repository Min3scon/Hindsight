using System.Collections;
using System.IO;
using System.Linq;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>A scene and its history saved by another Unity version (#305). The two in OtherVersion~ were really saved by
    /// the version their folder names: a cube made, moved to (3, 4, 5), given a light, and the light set to 7.</summary>
    public class OtherVersionTests
    {
        private const string Folder = "Assets/HSOtherVersion", ScenePath = Folder + "/Smoke.unity";
        private const int Saved = 6; // steps in each history
        private static IHistoryJumps Jumps => HindsightRestore.Instance;

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Folder);
            yield return null;
        }

        [UnityTest]
        public IEnumerator EveryStepIsThereAfterOpening([Values("6000.0.56f1", "6000.7.1f1")] string version)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            string root = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(Hindsight.Data.HindsightEngine).Assembly).resolvedPath;
            Directory.CreateDirectory(Folder);
            foreach (string file in Directory.GetFiles(Path.Combine(root, "Tests/Editor/OtherVersion~", version)))
                File.Copy(file, Path.Combine(Folder, Path.GetFileName(file)));
            AssetDatabase.Refresh();
            Scene scene = EditorSceneManager.OpenScene(ScenePath);
            var own = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return WaitUntil(() => own.StepCount(sceneId) >= Saved, "the saved history");
            yield return Quiet(own, sceneId);

            // Opening may add steps, for values that only one of the two versions has: no value both have may differ.
            int last = own.StepCount(sceneId);
            for (int step = Saved + 1; step <= last; step++)
                foreach (string line in own.StateAt(sceneId, step - 1, out _).Clone().Differences(own.StateAt(sceneId, step, out _), 1000))
                    Assert.IsTrue(line.EndsWith(" != ") || line.Contains(": (absent) != "), "step " + step + " changed a value both versions have: " + line);
            if (Application.unityVersion == version) Assert.IsFalse(Enumerable.Range(Saved, last - Saved).Any(i => Kind(own, sceneId, i) == "object-state-changed"), "the same version adds no change");

            SceneState live = Live(scene);
            AssertCube(true, true, 7, "as opened");
            for (int round = 1; round <= 2; round++)
            {
                for (int step = last - 1; step >= 2; step--) yield return Visit(sceneId, step, "back");
                for (int step = 3; step <= last; step++) yield return Visit(sceneId, step, "forward");
                AssertSame(live, Live(scene), "the scene after walking back and forward, round " + round);
            }
            yield return Quiet(own, sceneId);
            Assert.AreEqual(last, own.StepCount(sceneId), "walking records nothing");
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count, "walking starts no branch");
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        private static string Kind(EngineStepWriter writer, string sceneId, int index)
        {
            using (var history = new HindsightSceneHistory(writer, sceneId)) return history.ReadAt(index).Kind;
        }

        /// <summary>Goes to a step and checks what the person had made by then.</summary>
        private static IEnumerator Visit(string sceneId, int step, string way)
        {
            Jumps.JumpTo(sceneId, step);
            yield return null;
            Assert.AreEqual(step, Jumps.Position(sceneId), way + ": the position");
            string when = way + " at step " + step;
            if (step < 3) Assert.IsNull(GameObject.Find("Smoke"), when + ": no cube yet");
            else AssertCube(step >= 4, step >= 5, step >= 6 ? 7 : 1, when);
        }

        private static void AssertCube(bool moved, bool lit, float intensity, string when)
        {
            GameObject cube = GameObject.Find("Smoke");
            Assert.IsNotNull(cube, when + ": the cube");
            Assert.IsNotNull(cube.GetComponent<MeshFilter>().sharedMesh, when + ": its mesh");
            Assert.AreEqual(moved ? new Vector3(3, 4, 5) : Vector3.zero, cube.transform.position, when + ": its place");
            Light light = cube.GetComponent<Light>();
            Assert.AreEqual(lit, light != null, when + ": its light");
            if (lit) Assert.AreEqual(intensity, light.intensity, when + ": the light's intensity");
        }
    }
}
