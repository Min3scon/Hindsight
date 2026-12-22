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
                    HindsightCamrig.Pose[] path = HindsightCamrig.Plan(shots, null, rotation, 60f, 16f / 9f, orthographic, 0f, 30);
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
            HindsightCamrig.Pose[] path = HindsightCamrig.Plan(shots, null, ThreeQuarter, 60f, 16f / 9f, false, 0f, 30);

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
                HindsightCamrig.Pose[] path = HindsightCamrig.Plan(shots, null, ThreeQuarter, 60f, 16f / 9f, orthographic, 0f, 30);
                camera.orthographic = orthographic;
                camera.transform.rotation = ThreeQuarter;
                HindsightCamrig.Apply(camera, path[10]);
                float depth = camera.WorldToViewportPoint(Vector3.zero).z;
                float height = orthographic ? camera.orthographicSize * 2f
                    : 2f * depth * Mathf.Tan(camera.fieldOfView * 0.5f * Mathf.Deg2Rad);
                Assert.GreaterOrEqual(height, 2f * HindsightCamrig.MinHalfSize, "a 1 mm model still shows at least a 4 cm view");
            }
        }

        [Test]
        public void EveryFrameHoldsTheWholeModel([Values("tiny", "huge", "flat", "growing", "spread")] string shape, [Values(false, true)] bool orthographic,
            [Values(false, true)] bool centerPoint)
        {
            var frames = new List<Dictionary<string, Bounds>>();
            for (int i = 0; i < 60; i++)
            {
                var visible = new Dictionary<string, Bounds>();
                for (int k = 0; k <= i / 6; k++)
                    visible["part" + k] = shape == "tiny" ? Box(k * 0.001f, 0, 0, 0.001f)
                        : shape == "huge" ? Box(k * 200, 0, -k * 50, 200)
                        : shape == "flat" ? new Bounds(new Vector3(k, 0, 0), new Vector3(3, 0, 3))
                        : shape == "growing" ? Box(0, 0, 0, i < 30 ? 1 + i * i : 1 + (59 - i))
                        : Box(k * 70, k % 2 * 90, k % 3 * -80, 1);
                frames.Add(visible);
            }
            Camera camera = TestCamera();
            camera.orthographic = orthographic;
            camera.transform.rotation = ThreeQuarter;
            Vector3[] aims = null;
            if (centerPoint) { aims = new Vector3[60]; for (int i = 0; i < 60; i++) aims[i] = new Vector3(2, 1, 0) + ThreeQuarter * Vector3.back * 5f; }
            HindsightCamrig.Pose[] path = PlanOf(frames, aims, orthographic);
            Assert.AreEqual(60, path.Length, "the camera adds no frames");
            for (int i = 0; i < 60; i++)
            {
                HindsightCamrig.Apply(camera, path[i]);
                foreach (KeyValuePair<string, Bounds> part in frames[i]) AssertInView(camera, part.Value, shape + " " + part.Key + ", frame " + i, 0.04f);
                if (!centerPoint) continue;
                Vector3 aim = camera.WorldToViewportPoint(new Vector3(2, 1, 0));
                Assert.Less(Mathf.Abs(aim.x - 0.5f) + Mathf.Abs(aim.y - 0.5f), 2e-3f, "the Center Point stays the aim, frame " + i);
            }
        }

        [Test]
        public void AHugeFloorIsShownWholeWhenItChangesThenTheCameraEasesToTheModel()
        {
            const int count = 120, moved = 80;
            var frames = new List<Dictionary<string, Bounds>>();
            for (int i = 0; i < count; i++)
            {
                var visible = new Dictionary<string, Bounds>();
                if (i > 0) visible["floor"] = new Bounds(new Vector3(i < moved ? 0 : 20, -0.05f, 0), new Vector3(100, 0.1f, 100));
                for (int k = 0; k < 10 && k < i - 1; k++) visible["part" + k] = new Bounds(new Vector3(0, 0.1f + 0.2f * k, 0), new Vector3(1, 0.2f, 1));
                frames.Add(visible);
            }
            Camera camera = TestCamera();
            camera.transform.rotation = ThreeQuarter;
            HindsightCamrig.Pose[] path = PlanOf(frames, null, false);
            for (int i = 0; i < count; i++)
            {
                HindsightCamrig.Apply(camera, path[i]);
                foreach (KeyValuePair<string, Bounds> part in frames[i])
                    if (part.Key != "floor" || i == 1 || i == moved) AssertInView(camera, part.Value, part.Key + ", frame " + i, 0.04f);
                float distance = camera.WorldToViewportPoint(new Vector3(0, 1, 0)).z;
                if (i == 50 || i == count - 1) Assert.Less(distance, 5f, "the 2 m model fills a good part of the frame, frame " + i);
                if (i == 0) continue;
                HindsightCamrig.Apply(camera, path[i - 1]);
                float before = camera.WorldToViewportPoint(new Vector3(0, 1, 0)).z;
                Assert.Less(Mathf.Max(distance / before, before / distance), 1.4f, "no jump into frame " + i);
            }
        }

        [Test]
        public void TheCameraStandsPerfectlyStillWhileTheSizeChangesLessThanThreeTimes([Values("grows", "shrinks", "parts")] string change,
            [Values(false, true)] bool orthographic)
        {
            var frames = new List<Dictionary<string, Bounds>>();
            for (int i = 0; i < 120; i++)
            {
                var visible = new Dictionary<string, Bounds>
                    { ["a"] = Box(0, 0, 0, change == "grows" ? 1f + 1.8f * i / 119 : change == "shrinks" ? 2.8f - 1.8f * i / 119 : 1f) };
                if (change == "parts" && i > 30) visible["b"] = Box(1, 0, 0, 1);
                if (change == "parts" && i > 70) visible["c"] = Box(0, 1, 1, 1);
                frames.Add(visible);
            }
            HindsightCamrig.Pose[] path = PlanOf(frames, null, orthographic);
            for (int i = 1; i < path.Length; i++) Assert.AreEqual(path[0], path[i], "the camera moved into frame " + i);
        }

        private static HindsightCamrig.Pose[] PlanOf(List<Dictionary<string, Bounds>> frames, Vector3[] aims, bool orthographic)
        {
            var tracks = new Dictionary<string, List<(int from, Bounds? bounds)>>();
            for (int i = frames.Count - 1; i >= 0; i--) HindsightCamrig.Measure(tracks, i, frames.Count, frames[i]);
            return HindsightCamrig.Plan(HindsightCamrig.Shots(tracks, frames.Count), aims, ThreeQuarter, 60f, 16f / 9f, orthographic, 1f, 30);
        }

        // ---- The export

        /// <summary>The user's scene has its own camera, a strong red light and black ambient light. The video shows the whole
        /// model in Hindsight's light, and the scene saves to the same bytes however the export ends. Pictures of the frames
        /// go to the project's Logs/HS_camera.</summary>
        [UnityTest]
        public IEnumerator TheUsersSceneSavesTheSameHoweverTheExportEnds([Values("finish", "fail", "cancel", "reload")] string end)
        {
            yield return OpenScene();
            yield return Change(() =>
            {
                Undo.RegisterCreatedObjectUndo(new GameObject("HS_UserCamera", typeof(Camera)) { tag = "MainCamera" }, "Create camera");
                var red = new GameObject("HS_UserRed", typeof(Light));
                red.GetComponent<Light>().type = LightType.Directional;
                red.GetComponent<Light>().color = Color.red;
                red.GetComponent<Light>().intensity = 8f;
                Undo.RegisterCreatedObjectUndo(red, "Create light");
                var settings = new SerializedObject(SettingsObject(typeof(RenderSettings), "GetRenderSettings"));
                settings.FindProperty("m_AmbientMode").intValue = (int)UnityEngine.Rendering.AmbientMode.Flat;
                settings.FindProperty("m_AmbientSkyColor").colorValue = Color.black;
                settings.ApplyModifiedProperties();
            });
            var parts = new List<string>();
            for (int k = 0; k < 6; k++)
            {
                int n = k;
                parts.Add("HS_Part" + n);
                yield return Change(() => Cube("HS_Part" + n, new Vector3(n * 1.5f, n % 2, 0), 1f));
            }
            Assert.AreEqual(SceneBytes(), SceneBytes(), "an untouched scene saves the same twice");
            SessionState.SetString("HS_SceneBytes", SceneBytes());

            int seen = 0;
            hook = (camera, frame) =>
            {
                AssertRigOnlyInPreview(camera);
                foreach (GameObject root in camera.gameObject.scene.GetRootGameObjects())
                    foreach (Renderer renderer in root.GetComponentsInChildren<Renderer>())
                        AssertInView(camera, renderer.bounds, renderer.name + ", frame " + frame);
                if (end == "finish" && frame >= 2) Picture(camera, frame);
                seen++;
                if (end == "fail" && frame == 3) throw new InvalidOperationException("forced failure");
            };
            if (end == "finish" || end == "fail")
            {
                yield return Export();
                StringAssert.Contains(end == "fail" ? "forced failure" : "Time lapse saved", HindsightTimelapseExport.Status);
                Assert.Greater(seen, 3, "frames were checked");
            }
            else
            {
                HindsightTimelapseExport.FrameRendering += hook;
                HindsightTimelapseExport.Start();
                yield return WaitUntil(() => seen > 1, "two frames");
                Assert.IsTrue(HindsightTimelapseExport.IsRunning, "the export is cut short: " + HindsightTimelapseExport.Status);
                if (end == "cancel") HindsightTimelapseExport.Cancel();
                else
                {
                    EditorUtility.RequestScriptReload();
                    yield return new WaitForDomainReload();
                }
                yield return WaitUntil(() => !HindsightTimelapseExport.IsRunning && !HindsightTimelineReplay.IsPreviewing, "the export to stop");
            }
            AssertNothingLeft();
            Assert.AreEqual(SessionState.GetString("HS_SceneBytes", ""), SceneBytes(), "the user's scene saves to the same bytes");
        }

        [UnityTest]
        public IEnumerator TheWindowsButtonStartsATimeLapse()   // #431: it was greyed out with the settings above it
        {
            yield return OpenScene();
            yield return Change(() => Cube("HS_Part", Vector3.zero, 1f));
            HindsightPreferences prefs = HindsightSettings.Preferences;
            HindsightTimelapseResolution savedResolution = prefs.timelapseResolution;
            prefs.timelapseResolution = 0;      // the smallest video: 720p, two frames
            prefs.timelapseFrameCount = 2;
            prefs.timelapseFormat = HindsightTimelapseFormat.MP4;
            int seen = 0;
            HindsightTimelapseExport.FrameRendering += hook = (camera, frame) => seen++;
            var window = ScriptableObject.CreateInstance<HindsightSettingsWindow>();
            try
            {
                typeof(HindsightSettingsWindow).GetField("showTimelineExport", BindingFlags.NonPublic | BindingFlags.Instance).SetValue(window, true);
                window.ShowPopup();     // no tab, so the window's own coordinates
                window.position = new Rect(50, 50, 420, 300);
                yield return null;
                yield return null;
                window.SendEvent(new Event { type = EventType.ScrollWheel, mousePosition = new Vector2(200, 150), delta = new Vector2(0, 1000) });
                yield return null;
                // The button is the last thing above the closed "Clear history" heading; how far depends on the last export's message.
                for (float y = window.position.height - 34; y > window.position.height - 90 && !HindsightTimelapseExport.IsRunning; y -= 6)
                    foreach (EventType type in new[] { EventType.MouseDown, EventType.MouseUp })
                        window.SendEvent(new Event { type = type, mousePosition = new Vector2(320, y), button = 0, clickCount = 1 });
                Assert.IsTrue(HindsightTimelapseExport.IsRunning, "a click on Create time lapse starts it: " + HindsightTimelapseExport.Status);
                // Stopped after its first frame: a finished one opens its folder on the desktop, and other tests finish exports.
                yield return WaitUntil(() => seen > 0 || !HindsightTimelapseExport.IsRunning, "a frame");
                Assert.Greater(seen, 0, "a frame is rendered: " + HindsightTimelapseExport.Status);
            }
            finally
            {
                window.Close();
                prefs.timelapseResolution = savedResolution;
            }
        }

        private static string SceneBytes()
        {
            System.IO.Directory.CreateDirectory(OutputFolder);
            const string copy = OutputFolder + "/Copy.unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(SceneManager.GetActiveScene(), copy, true), "the copy saves");
            return System.IO.File.ReadAllText(copy);
        }

        /// <summary>Saves what the frame shows and checks the first cube's lighting: neither black, blown out nor red.</summary>
        private static void Picture(Camera camera, int frame, string name = null)
        {
            HindsightCamrig.Render(camera, camera.gameObject.scene);
            RenderTexture target = camera.targetTexture, previous = RenderTexture.active;
            var image = new Texture2D(target.width, target.height, TextureFormat.RGBA32, false);
            RenderTexture.active = target;
            image.ReadPixels(new Rect(0, 0, target.width, target.height), 0, 0);
            RenderTexture.active = previous;
            System.IO.Directory.CreateDirectory("Logs/HS_camera");
            System.IO.File.WriteAllBytes("Logs/HS_camera/" + (name ?? "frame" + frame) + ".png", image.EncodeToPNG());
            Vector3 at = camera.WorldToViewportPoint(Vector3.zero);
            Color cube = image.GetPixel((int)(at.x * target.width), (int)(at.y * target.height));
            UnityEngine.Object.DestroyImmediate(image);
            Debug.Log("HS_camera frame " + frame + " cube " + cube);
            Assert.That(cube.grayscale, Is.InRange(0.15f, 0.95f), "the cube is lit, frame " + frame + ": " + cube);
            Assert.Less(cube.r, cube.g * 1.5f + 0.02f, "the user's red light doesn't reach the video, frame " + frame + ": " + cube);
        }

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
                foreach (Light light in Rig<Light>()) Assert.IsTrue(light.isActiveAndEnabled, "Hindsight's lights are on, whatever lights the user has");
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

            StringAssert.StartsWith("Time lapse saved", HindsightTimelapseExport.Status);
            Assert.AreEqual(changedPerStep.Count, framesChecked, "every step's frame was checked");
            AssertNothingLeft();
            Assert.AreEqual(sceneBefore, SceneDigest(), "the user's scene is untouched");
            Assert.AreEqual(lightingBefore, LightingDigest(), "the user's lighting and render settings are untouched");
            Assert.AreEqual(undoBefore, UndoDigest(), "nothing lands on Undo");
            Assert.AreEqual(changedPerStep.Count, ChangedPerStep().Count, "nothing lands in the history");
        }

        /// <summary>Eight moments of one export as pictures to look at (the project's Logs/HS_camera): a small model, growing,
        /// a 100 m floor added, built on, edited later, and a part far away.</summary>
        [UnityTest, Timeout(180000)]
        public IEnumerator EveryMomentShowsTheWholeModel()
        {
            TimelapseVideoTests.RequireGraphics();
            yield return OpenScene();
            GameObject floor = null;
            yield return Change(() => Cube("HS_A", Vector3.zero, 1f));
            yield return Change(() => Cube("HS_B", new Vector3(1.2f, 0, 0), 1f));
            yield return Change(() => Cube("HS_C", new Vector3(-3f, 1f, 1f), 3f));
            yield return Change(() =>
            {
                floor = Cube("HS_Floor", new Vector3(0, -0.55f, 0), 1f);
                floor.transform.localScale = new Vector3(100, 0.1f, 100);
            });
            yield return Change(() => Cube("HS_D", new Vector3(1.2f, 1.1f, 0), 1f));
            yield return Change(() => Cube("HS_E", new Vector3(1.2f, 2.2f, 0), 1f));
            yield return Change(() => { Undo.RecordObject(floor.transform, "Move floor"); floor.transform.position = new Vector3(20, -0.55f, 0); });
            yield return Change(() => Cube("HS_Far", new Vector3(60, 0, 0), 3f));
            string[] moments = { null, "1-small", "2-growing", "3-grown", "4-floor-added", "5-built-on", "6-built-on", "7-floor-edited", "8-far-away" };
            int pictures = 0;
            hook = (camera, frame) =>
            {
                if (frame == 0) return;
                foreach (Bounds shown in HindsightTimelineReplay.VisibleBounds().Values)
                    if (shown.size.x < 99f || frame == 4 || frame == 7) AssertInView(camera, shown, shown + " in " + moments[frame], 0.04f);
                Picture(camera, frame, moments[frame]);
                pictures++;
            };
            yield return Export();
            StringAssert.StartsWith("Timelapse saved", HindsightTimelapseExport.Status);
            Assert.AreEqual(8, pictures, "every moment has its picture");
            AssertNothingLeft();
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

            StringAssert.StartsWith("Time lapse saved", HindsightTimelapseExport.Status);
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

        private static void AssertInView(Camera camera, Bounds bounds, string what, float margin = 0f)
        {
            float slack = 1e-3f - margin;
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
