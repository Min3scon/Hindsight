using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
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
    /// <summary>#200: the time-lapse camera frames what every step changed and eases between shots; it and its lights
    /// live only in the export's preview scene, only while the export runs, and the user's scene, lighting and Undo stay
    /// exactly as they were.</summary>
    public class TimelapseCamrigTests
    {
        private const double TimeoutSeconds = 60;
        private const string OutputFolder = "Assets/HS_TimelapseTest";
        private static readonly Quaternion ThreeQuarter = Quaternion.Euler(30f, -40f, 0f);
        private static readonly Quaternion TopDown = Quaternion.LookRotation(Vector3.down, Vector3.forward);

        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;
        private GameObject cameraObject;
        private string savedFolder, savedCenter;
        private int savedFrames;
        private HindsightTimelapseFormat savedFormat;
        private HindsightCaptureCamera savedCamera;
        private Action<Camera, int> hook;

        [Serializable] private class Payload { public Entry[] objects; public string objectId; }
        [Serializable] private class Entry { public string objectId; }

        // ---- Framing (the plan alone)

        [Test]
        public void FramingCoversEveryChangedObjectAtEveryStep()
        {
            var frames = new List<Bounds[]>();
            void Hold(int count, params Bounds[] changed) { for (int i = 0; i < count; i++) frames.Add(changed); }
            Hold(3);                                                            // nothing changed yet
            Hold(6, Box(0, 0, 0, 1));
            Hold(2, Box(0.5f, 0, 0, 0.001f));                                   // a tiny change
            Hold(5, Box(40, 0, 0, 2), Box(-40, 5, 10, 2));                      // spread out
            Hold(1, Box(3, 1, -2, 1));                                          // one frame only
            Hold(1, Box(500, 0, 0, 1));                                         // a far outlier
            Hold(4, Box(0, 0, 0, 1), new Bounds(new Vector3(float.NaN, 0, 0), Vector3.one));   // a broken value
            Hold(3);                                                            // nothing visible changed
            Hold(6, Box(0, 20, 0, 30), Box(2, -1, 3, 0.2f));                    // big and small together

            var shots = new Bounds?[frames.Count];
            for (int i = 0; i < frames.Count; i++)
                foreach (Bounds changed in frames[i]) HindsightCamrig.Encapsulate(ref shots[i], changed);

            Camera camera = TestCamera();
            foreach (bool orthographic in new[] { false, true })
                foreach (Quaternion rotation in new[] { ThreeQuarter, TopDown })
                {
                    HindsightCamrig.Pose[] path = HindsightCamrig.Plan(shots, rotation, 60f, 16f / 9f, orthographic, 15);
                    Assert.AreEqual(frames.Count, path.Length, "one pose per frame");
                    camera.orthographic = orthographic;
                    camera.transform.rotation = rotation;
                    for (int i = 0; i < frames.Count; i++)
                    {
                        HindsightCamrig.Apply(camera, path[i]);
                        foreach (Bounds changed in frames[i])
                            if (!float.IsNaN(changed.center.x))
                                AssertInView(camera, changed, (orthographic ? "orthographic" : "perspective") + " view "
                                    + rotation.eulerAngles + ", frame " + i);
                    }
                }
        }

        [Test]
        public void PathEasesBetweenShotsWithoutJumps()
        {
            var shots = new Bounds?[80];
            for (int i = 0; i < shots.Length; i++) shots[i] = i < 40 ? Box(0, 0, 0, 1) : Box(30, 0, 0, 1);
            HindsightCamrig.Pose[] path = HindsightCamrig.Plan(shots, ThreeQuarter, 60f, 16f / 9f, false, 15);

            float travel = (path[79].position - path[0].position).magnitude;
            Assert.Greater(travel, 25f, "the camera follows the change from one place to the other");
            float largest = 0f;
            int firstMove = -1;
            for (int i = 0; i + 1 < path.Length; i++)
            {
                float step = (path[i + 1].position - path[i].position).magnitude;
                largest = Mathf.Max(largest, step);
                if (firstMove < 0 && step > 1e-4f) firstMove = i;
            }
            Assert.Less(largest, travel / 8f, "no frame jumps: the move is spread over many frames");
            Assert.Greater(firstMove, 5, "the camera holds still before the move");
            Assert.Less((path[firstMove + 1].position - path[firstMove].position).magnitude, largest / 4f, "the move eases in");
            Assert.Less((path[79].position - path[78].position).magnitude, 1e-4f, "and settles");
        }

        [Test]
        public void TinyChangesDoNotZoomInAbsurdlyClose()
        {
            var shots = new Bounds?[20];
            for (int i = 0; i < shots.Length; i++) shots[i] = Box(0, 0, 0, 0.001f);
            Camera camera = TestCamera();
            foreach (bool orthographic in new[] { false, true })
            {
                HindsightCamrig.Pose[] path = HindsightCamrig.Plan(shots, ThreeQuarter, 60f, 16f / 9f, orthographic, 15);
                camera.orthographic = orthographic;
                camera.transform.rotation = ThreeQuarter;
                HindsightCamrig.Apply(camera, path[10]);
                float depth = camera.WorldToViewportPoint(Vector3.zero).z;
                float height = orthographic ? camera.orthographicSize * 2f
                    : 2f * depth * Mathf.Tan(camera.fieldOfView * 0.5f * Mathf.Deg2Rad);
                Assert.GreaterOrEqual(height, 2f * HindsightCamrig.MinHalfSize, "a 1 mm change still shows at least a 1 m view");
            }
        }

        // ---- The export

        [UnityTest]
        public IEnumerator ExportFramesEveryChangeAndLeavesTheSceneLightingAndUndoUntouched()
        {
            yield return OpenScene();
            yield return Change(() =>
            {
                var sun = new GameObject("HS_UserSun", typeof(Light));
                sun.GetComponent<Light>().type = LightType.Directional;
                sun.GetComponent<Light>().color = new Color(1f, 0.4f, 0.2f);
                sun.GetComponent<Light>().intensity = 0.7f;
                Undo.RegisterCreatedObjectUndo(sun, "Create sun");
            });
            yield return Change(() =>
            {
                var settings = new SerializedObject(SettingsObject(typeof(RenderSettings), "GetRenderSettings"));
                settings.FindProperty("m_AmbientSkyColor").colorValue = new Color(0.2f, 0.3f, 0.4f);
                settings.ApplyModifiedProperties();
            });
            GameObject a = null;
            yield return Change(() => a = Cube("HS_A", Vector3.zero, 1f));
            yield return Change(() => { Undo.RecordObject(a.transform, "Move"); a.transform.position = new Vector3(30, 0, 0); });
            yield return Change(() => Cube("HS_B", new Vector3(-30, 10, 5), 0.01f));

            List<string[]> changedPerStep = ChangedPerStep();
            string sceneBefore = SceneDigest(), lightingBefore = LightingDigest(), undoBefore = UndoDigest();
            int framesChecked = 0;
            hook = (camera, frame) =>
            {
                AssertRigOnlyInPreview(camera);
                foreach (Light light in Rig<Light>()) Assert.IsFalse(light.isActiveAndEnabled, "the user's own sun lights the scene, so Hindsight's lights stay off");
                if (frame == 0) return;
                foreach (string id in changedPerStep[frame - 1])
                {
                    if (!HindsightTimelineReplay.TryGetPreviewObject(id, out GameObject changed) || !changed.activeInHierarchy) continue;
                    Renderer renderer = changed.GetComponent<Renderer>();
                    AssertInView(camera, renderer != null ? renderer.bounds : new Bounds(changed.transform.position, Vector3.zero),
                        changed.name + " changed in step " + (frame - 1));
                }
                framesChecked++;
            };
            yield return Export();

            StringAssert.StartsWith("Timelapse saved", HindsightTimelapseExport.Status);
            Assert.AreEqual(changedPerStep.Count, framesChecked, "every step's frame was checked");
            AssertNothingLeft();
            Assert.AreEqual(sceneBefore, SceneDigest(), "the user's scene is untouched");
            Assert.AreEqual(lightingBefore, LightingDigest(), "the user's lighting and render settings are untouched");
            Assert.AreEqual(undoBefore, UndoDigest(), "nothing lands on Undo");
            Assert.AreEqual(changedPerStep.Count, ChangedPerStep().Count, "nothing lands in the history");
        }

        [UnityTest]
        public IEnumerator AFailedExportRemovesItsCameraAndLights()
        {
            yield return OpenScene();
            GameObject a = null;
            yield return Change(() => a = Cube("HS_A", Vector3.zero, 1f));
            yield return Change(() => { Undo.RecordObject(a.transform, "Move"); a.transform.position = new Vector3(8, 0, 0); });
            string sceneBefore = SceneDigest(), lightingBefore = LightingDigest(), undoBefore = UndoDigest();
            bool lit = false;
            hook = (camera, frame) =>
            {
                AssertRigOnlyInPreview(camera);
                int on = 0;
                foreach (Light light in Rig<Light>()) if (light.isActiveAndEnabled) on++;
                Assert.AreEqual(3, on, "a scene without lights gets Hindsight's key, fill and rim, in the preview only");
                lit = true;
                if (frame == 1) throw new InvalidOperationException("forced failure");
            };
            yield return Export();

            Assert.IsTrue(lit);
            StringAssert.Contains("forced failure", HindsightTimelapseExport.Status);
            AssertNothingLeft();
            Assert.AreEqual(sceneBefore, SceneDigest(), "the user's scene is untouched");
            Assert.AreEqual(lightingBefore, LightingDigest(), "the user's lighting and render settings are untouched");
            Assert.AreEqual(undoBefore, UndoDigest(), "nothing lands on Undo");
        }

        /// <summary>#185: an MP4 export walks every step, drops unchanged frames and says which encoder wrote it.</summary>
        [UnityTest]
        public IEnumerator AnMp4ExportWalksEveryStepIntoACompactVideo([Values(false, true)] bool ffmpeg)
        {
            if (ffmpeg) TimelapseVideoTests.RequireFfmpeg();
            HindsightTimelapseVideo.UseFfmpeg = ffmpeg;
            yield return OpenScene();
            HindsightSettings.Preferences.timelapseFormat = HindsightTimelapseFormat.MP4;
            HindsightSettings.Preferences.timelapseFrameCount = HindsightPreferences.MaxTimelapseFrames;
            GameObject a = null;
            yield return Change(() => a = Cube("HS_A", Vector3.zero, 1f));
            yield return Change(() => { Undo.RecordObject(a.transform, "Move"); a.transform.position = new Vector3(4, 0, 0); });
            yield return Change(() => { Undo.RecordObject(a, "Rename"); a.name = "HS_Renamed"; });
            int steps = ChangedPerStep().Count;
            string sceneBefore = SceneDigest(), undoBefore = UndoDigest();
            yield return Export();

            StringAssert.StartsWith("Timelapse saved", HindsightTimelapseExport.Status);
            string folder = Path.GetDirectoryName(Path.GetFullPath(HindsightTimelapseExport.LastOutputPath));
            Assert.Greater(new FileInfo(Path.Combine(folder, "timelapse.mp4")).Length, 0);
            Manifest manifest = JsonUtility.FromJson<Manifest>(File.ReadAllText(Path.Combine(folder, "timelapse.json")));
            Assert.AreEqual(steps + 1, manifest.frameCount, "a frame for every step and the start");
            Assert.That(manifest.encodedFrames, Is.InRange(2, manifest.frameCount));
            StringAssert.Contains(ffmpeg ? "libx264" : "MediaEncoder", manifest.encoder, "H.264 by default (#283 decision 27)");
            AssertNothingLeft();
            Assert.AreEqual(sceneBefore, SceneDigest(), "the user's scene is untouched");
            Assert.AreEqual(undoBefore, UndoDigest(), "nothing lands on Undo");
        }

        /// <summary>#185: a failed MP4 export removes its camera, lights, encoder process, partial video and folder.</summary>
        [UnityTest]
        public IEnumerator AFailedMp4ExportLeavesNothingBehind([Values(false, true)] bool ffmpeg)
        {
            if (ffmpeg) TimelapseVideoTests.RequireFfmpeg();
            HindsightTimelapseVideo.UseFfmpeg = ffmpeg;
            yield return OpenScene();
            HindsightSettings.Preferences.timelapseFormat = HindsightTimelapseFormat.MP4;
            GameObject a = null;
            yield return Change(() => a = Cube("HS_A", Vector3.zero, 1f));
            yield return Change(() => { Undo.RecordObject(a.transform, "Move"); a.transform.position = new Vector3(8, 0, 0); });
            string sceneBefore = SceneDigest(), lightingBefore = LightingDigest(), undoBefore = UndoDigest();
            hook = (camera, frame) => { if (frame == 2) throw new InvalidOperationException("forced failure"); };
            yield return Export();

            StringAssert.Contains("forced failure", HindsightTimelapseExport.Status);
            AssertNothingLeft();
            string output = Path.GetFullPath(OutputFolder);
            Assert.AreEqual(0, Directory.Exists(output) ? Directory.GetFileSystemEntries(output).Length : 0,
                "no partial video, manifest or empty export folder is left");
            Assert.AreEqual(sceneBefore, SceneDigest(), "the user's scene is untouched");
            Assert.AreEqual(lightingBefore, LightingDigest(), "the user's lighting and render settings are untouched");
            Assert.AreEqual(undoBefore, UndoDigest(), "nothing lands on Undo");
        }

        [Serializable] private class Manifest { public int frameCount; public int encodedFrames; public string encoder; }

        [TearDown]
        public void TearDown()
        {
            HindsightTimelapseVideo.UseFfmpeg = true;
            if (hook != null) HindsightTimelapseExport.FrameRendering -= hook;
            hook = null;
            HindsightTimelapseExport.Cancel();
            HindsightCamrig.RemoveAll();
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            HindsightSceneCapture.RecordCaptured -= OnCaptured;
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (savedFolder != null && prefs != null)
            {
                prefs.timelapseOutputFolder = savedFolder;
                prefs.timelapseCenterPointId = savedCenter;
                prefs.timelapseFrameCount = savedFrames;
                prefs.timelapseFormat = savedFormat;
                prefs.captureCamera = savedCamera;
            }
            savedFolder = null;
            AssetDatabase.DeleteAsset(OutputFolder);
            if (cameraObject != null) UnityEngine.Object.DestroyImmediate(cameraObject);
        }

        // ---- Helpers

        private IEnumerator OpenScene()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            HindsightSceneCapture.ClearSceneHistory(HindsightSceneCapture.GetSceneIdForHistory(scene));   // untitled scenes share one history
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to restart");
            captured.Clear();
            HindsightSceneCapture.RecordCaptured += OnCaptured;
            HindsightPreferences prefs = HindsightSettings.Preferences;
            savedFolder = prefs.timelapseOutputFolder;
            savedCenter = prefs.timelapseCenterPointId;
            savedFrames = prefs.timelapseFrameCount;
            savedFormat = prefs.timelapseFormat;
            savedCamera = prefs.captureCamera;
            prefs.timelapseOutputFolder = OutputFolder;
            prefs.timelapseCenterPointId = string.Empty;
            prefs.timelapseFrameCount = 1000;             // one frame per step
            prefs.timelapseFormat = HindsightTimelapseFormat.GIF;
            prefs.captureCamera = HindsightCaptureCamera.SceneView;
        }

        private IEnumerator Export()
        {
            HindsightTimelapseExport.FrameRendering += hook;
            HindsightTimelapseExport.Start();
            Assert.IsTrue(HindsightTimelapseExport.IsRunning, "the export should start: " + HindsightTimelapseExport.Status);
            yield return WaitUntil(() => !HindsightTimelapseExport.IsRunning, "the export to finish");
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
        }

        [UnityTest]
        public IEnumerator AnExportDrawsSeveralFramesInOneEditorUpdate()
        {
            GameObject cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
            yield return Change(() => Undo.RegisterCreatedObjectUndo(cube, "Create"));
            for (int i = 0; i < 4; i++)
                yield return Change(() => { Undo.RecordObject(cube.transform, "Move"); cube.transform.position += Vector3.right; });
            int inThisUpdate = 0, most = 0;
            void Tick() => inThisUpdate = 0;
            hook = (camera, frame) => most = Math.Max(most, ++inThisUpdate);
            EditorApplication.update += Tick;
            try { yield return Export(); }
            finally { EditorApplication.update -= Tick; }
            Assert.Greater(most, 1, "the export should not wait for an editor update after every frame");
        }

        /// <summary>One line a frame: its hash and whether it went into the video.</summary>
        private IEnumerator ExportHashes(List<string> lines)
        {
            void Added(Texture2D frame, bool kept) => lines.Add(Hash128.Compute(frame.GetRawTextureData<uint>()) + (kept ? " kept" : " dropped"));
            HindsightTimelapseExport.FrameAdded += Added;
            try { yield return Export(); }
            finally { HindsightTimelapseExport.FrameAdded -= Added; }
        }

        [UnityTest]
        public IEnumerator OverlappedFramesAreTheSameAsOneAtATime()
        {
            if (HindsightTimelapseVideo.FindFfmpeg() == null) Assert.Ignore("needs ffmpeg on PATH");
            GameObject cube = Cube("Mover", Vector3.zero, 1f);
            yield return Change(() => Undo.RegisterCreatedObjectUndo(cube, "Create"));
            for (int i = 0; i < 11; i++)   // every third step moves nothing
                yield return Change(() => { Undo.RecordObject(cube.transform, "Move"); Undo.RecordObject(cube, "Name"); cube.name = "Mover " + i; if (i % 3 != 2) cube.transform.position += new Vector3(1f, 0.5f, 0f); });
            List<string> one = new List<string>(), overlapped = new List<string>();
            HindsightTimelapseExport.OneAtATime = true;
            try { yield return ExportHashes(one); }
            finally { HindsightTimelapseExport.OneAtATime = false; }
            yield return ExportHashes(overlapped);
            Assert.AreEqual(13, one.Count, "a frame for the start and for every step");
            CollectionAssert.AreEqual(one, overlapped);
            StringAssert.EndsWith(" kept", overlapped[overlapped.Count - 1], "the last frame is always in the video");
        }

        [UnityTest]
        public IEnumerator CancellingInTheMiddleLeavesNoFileAndNoFfmpeg()
        {
            if (HindsightTimelapseVideo.FindFfmpeg() == null) Assert.Ignore("needs ffmpeg on PATH");
            GameObject cube = Cube("Mover", Vector3.zero, 1f);
            yield return Change(() => Undo.RegisterCreatedObjectUndo(cube, "Create"));
            for (int i = 0; i < 7; i++)
                yield return Change(() => { Undo.RecordObject(cube.transform, "Move"); cube.transform.position += Vector3.right; });
            var before = new HashSet<int>();
            foreach (var process in System.Diagnostics.Process.GetProcessesByName("ffmpeg")) before.Add(process.Id);
            string folder = HindsightSettings.Preferences.timelapseOutputFolder;
            int files() => Directory.Exists(folder) ? Directory.GetFileSystemEntries(folder, "*", SearchOption.AllDirectories).Length : 0;
            int filesBefore = files();
            hook = (camera, frame) => { if (frame == 5) HindsightTimelapseExport.Cancel(); };
            yield return Export();
            StringAssert.Contains("cancelled", HindsightTimelapseExport.Status);
            Assert.AreEqual(filesBefore, files(), "a cancelled export leaves nothing behind");
            foreach (var process in System.Diagnostics.Process.GetProcessesByName("ffmpeg"))
                Assert.IsTrue(before.Contains(process.Id), "an ffmpeg outlived the export");
        }

        private void OnCaptured(HistoryRecord record) => captured.Add(record);
        private IEnumerator Change(Action change)
        {
            captured.Clear();
            Undo.IncrementCurrentGroup();
            change();
            yield return WaitUntil(() => captured.Count > 0, "a step");
            double end = EditorApplication.timeSinceStartup + 1.0;
            while (EditorApplication.timeSinceStartup < end) yield return null;
        }

        private List<string[]> ChangedPerStep()
        {
            var steps = new List<string[]>();
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(HindsightSceneCapture.GetSceneIdForHistory(scene)))
                for (int i = 0; i < history.Count; i++)
                {
                    Payload payload = JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(history.ReadAt(i).CopyPayload()));
                    var ids = new List<string>();
                    if (payload.objects != null && payload.objects.Length > 0) foreach (Entry c in payload.objects) ids.Add(c.objectId);
                    else ids.Add(payload.objectId);
                    steps.Add(ids.ToArray());
                }
            return steps;
        }

        private static GameObject Cube(string name, Vector3 position, float size)
        {
            GameObject cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
            cube.name = name;
            cube.transform.position = position;
            cube.transform.localScale = Vector3.one * size;
            Undo.RegisterCreatedObjectUndo(cube, "Create " + name);
            return cube;
        }

        private static Bounds Box(float x, float y, float z, float size) => new Bounds(new Vector3(x, y, z), Vector3.one * size);

        private Camera TestCamera()
        {
            cameraObject = EditorUtility.CreateGameObjectWithHideFlags("HS test camera", HideFlags.HideAndDontSave, typeof(Camera));
            Camera camera = cameraObject.GetComponent<Camera>();
            camera.enabled = false;
            camera.fieldOfView = 60f;
            camera.aspect = 16f / 9f;
            return camera;
        }

        private static void AssertInView(Camera camera, Bounds bounds, string what)
        {
            const float slack = 1e-3f;
            for (int corner = 0; corner < 8; corner++)
            {
                Vector3 point = bounds.center + Vector3.Scale(bounds.extents,
                    new Vector3((corner & 1) == 0 ? -1 : 1, (corner & 2) == 0 ? -1 : 1, (corner & 4) == 0 ? -1 : 1));
                Vector3 v = camera.WorldToViewportPoint(point);
                bool inside = v.x >= -slack && v.x <= 1 + slack && v.y >= -slack && v.y <= 1 + slack
                    && v.z >= camera.nearClipPlane && v.z <= camera.farClipPlane;
                Assert.IsTrue(inside, what + ": corner " + point + " is at viewport " + v.ToString("F4")
                    + " (near " + camera.nearClipPlane + ", far " + camera.farClipPlane + ")");
            }
        }

        private static List<T> Rig<T>() where T : Component
        {
            var found = new List<T>();
            foreach (GameObject go in Resources.FindObjectsOfTypeAll<GameObject>())
                if (go.name.StartsWith(HindsightCamrig.NamePrefix, StringComparison.Ordinal) && go.GetComponent<T>() != null)
                    found.Add(go.GetComponent<T>());
            return found;
        }

        private void AssertRigOnlyInPreview(Camera camera)
        {
            Assert.IsTrue(EditorSceneManager.IsPreviewScene(camera.gameObject.scene), "the camera lives in the preview scene");
            foreach (Transform part in Rig<Transform>())
            {
                Assert.AreEqual(camera.gameObject.scene, part.gameObject.scene, part.name + " lives in the preview scene");
                Assert.AreEqual(HideFlags.HideAndDontSave, part.gameObject.hideFlags, part.name + " is never shown or saved");
            }
            foreach (GameObject root in scene.GetRootGameObjects())
                Assert.IsFalse(root.name.StartsWith(HindsightCamrig.NamePrefix, StringComparison.Ordinal), "nothing is added to the user's scene");
        }

        private static void AssertNothingLeft()
            => Assert.AreEqual(0, Rig<Transform>().Count, "the camera and lights are removed after the export");

        /// <summary>Every object of the user's scene with every component's serialized fields, and whether it is dirty.</summary>
        private string SceneDigest()
        {
            var text = new StringBuilder().Append(scene.isDirty).Append('\n');
            foreach (GameObject root in scene.GetRootGameObjects())
                foreach (Transform t in root.GetComponentsInChildren<Transform>(true))
                {
                    text.Append(t.name).Append(' ').Append(t.gameObject.hideFlags).Append(' ').Append(t.gameObject.activeSelf).Append('\n');
                    foreach (Component component in t.GetComponents<Component>())
                        text.Append(component.GetType().FullName).Append(EditorJsonUtility.ToJson(component)).Append('\n');
                }
            return text.ToString();
        }

        /// <summary>The scene's whole RenderSettings and LightmapSettings objects, serialized.</summary>
        private static string LightingDigest()
        {
            return EditorJsonUtility.ToJson(SettingsObject(typeof(RenderSettings), "GetRenderSettings")) + "\n"
                + EditorJsonUtility.ToJson(SettingsObject(typeof(LightmapSettings), "GetLightmapSettings")
                    ?? SettingsObject(typeof(Lightmapping).Assembly.GetType("UnityEditor.LightmapEditorSettings"), "GetLightmapSettings"));
        }

        private static UnityEngine.Object SettingsObject(Type owner, string getter)
        {
            MethodInfo get = owner?.GetMethod(getter, BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Static, null, Type.EmptyTypes, null);
            return get != null ? (UnityEngine.Object)get.Invoke(null, null) : null;
        }

        private static string UndoDigest()
        {
            MethodInfo get = typeof(Undo).GetMethod("GetRecords", BindingFlags.NonPublic | BindingFlags.Static, null,
                new[] { typeof(List<string>), typeof(List<string>) }, null);
            Assert.IsNotNull(get, "Undo.GetRecords");
            var undo = new List<string>();
            var redo = new List<string>();
            get.Invoke(null, new object[] { undo, redo });
            return string.Join("|", undo) + " / " + string.Join("|", redo) + " / " + Undo.GetCurrentGroupName();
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

    /// <summary>#200: a camera or light left by an export that a domain reload cut short is removed by the next load.</summary>
    public class TimelapseCamrigReloadTests
    {
        [UnityTest]
        public IEnumerator ADomainReloadRemovesALeftOverRig()
        {
            HindsightCamrig.Create("Camera", SceneManager.GetActiveScene(), typeof(Camera));
            HindsightCamrig.Create("Key", SceneManager.GetActiveScene(), typeof(Light));
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();
            foreach (GameObject go in Resources.FindObjectsOfTypeAll<GameObject>())
                Assert.IsFalse(go.name.StartsWith(HindsightCamrig.NamePrefix, StringComparison.Ordinal), go.name + " survived the reload");
        }
    }
}
