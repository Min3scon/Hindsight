using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEditor;
using UnityEditor.Media;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.SceneManagement;
using Stopwatch = System.Diagnostics.Stopwatch;
namespace Hindsight.Editor
{
    /// <summary>Captures sampled replay states as MP4 video or an animated GIF.</summary>
    internal static class HindsightTimelapseExport
    {
        private const int BaseWidth = 1280;
        private const int BaseHeight = 720;
        private const int FramesPerSecond = HindsightTimelapseVideo.FramesPerSecond;
        private const string Mp4FileName = "timelapse.mp4";
        private const string PartialMp4FileName = "timelapse.partial.mp4";
        private const string GifFileName = "timelapse.gif";
        private const string PartialGifFileName = "timelapse.partial.gif";

        private static Camera exportCamera;
        private static RenderTexture renderTarget;
        private static Texture2D readback;
        private static HindsightTimelapseVideo video;
        private static GifAnimationEncoder gifEncoder;
        private static string outputPath;
        private static string outputAssetPath;
        private static string videoPath;
        private static string partialVideoPath;
        private static int totalSteps;
        private static int frameCount;
        private static int frameIndex;
        private static int currentStep;
        private static int frameWidth;
        private static int frameHeight;
        private static HindsightTimelapseFormat captureFormat;
        private static HindsightVideoCodec captureCodec;
        private static HindsightCaptureCamera captureCameraPreset;
        private static bool startedPreview;
        private static bool restorePreview;
        private static int previousStep;
        private static string sceneName;
        private static string centerPointId;
        private static string centerPointName;
        private static Vector3 centerPointFallbackPosition;
        private static float captureViewSize;
        private static Vector3 cameraOffsetFromViewPivot;
        private static string cachedCenterPointId;
        private static GameObject cachedCenterPoint;
        private static bool centerPointResolutionAttempted;
        private static Bounds?[] shots;
        private static HindsightCamrig.Pose[] path;
        private static Light[] rigLights;
        private static int measureIndex;
        // Frames the graphics card still copies back, oldest first, so drawing, copying and encoding overlap.
        private const int MaxReading = 3;
        private static readonly Queue<Reading> reading = new Queue<Reading>();
        private static bool overlaps;
        /// <summary>True draws, reads back and encodes one frame after the other, as without ffmpeg (tests).</summary>
        internal static bool OneAtATime;
        private static (int Version, Matrix4x4 View, Matrix4x4 Projection)? drawn;   // what the last drawn frame showed

        static HindsightTimelapseExport()
        {
            AssemblyReloadEvents.beforeAssemblyReload += Cancel;
            EditorApplication.hierarchyChanged += InvalidateCenterPointCache;
            EditorSceneManager.sceneOpened += OnSceneOpened;
            SceneManager.sceneUnloaded += OnSceneUnloaded;
        }

        private static void OnSceneOpened(Scene scene, OpenSceneMode mode) => InvalidateCenterPointCache();
        private static void OnSceneUnloaded(Scene scene) => InvalidateCenterPointCache();
        private static void InvalidateCenterPointCache()
        {
            if (HindsightTimelineReplay.IsPreviewing) return;
            cachedCenterPointId = null;
            cachedCenterPoint = null;
            centerPointResolutionAttempted = false;
        }

        internal static GameObject ResolveCenterPoint(string objectId)
        {
            if (string.IsNullOrEmpty(objectId)) return null;
            if (centerPointResolutionAttempted
                && string.Equals(cachedCenterPointId, objectId, StringComparison.Ordinal))
                return cachedCenterPoint;

            cachedCenterPointId = objectId;
            cachedCenterPoint = null;
            centerPointResolutionAttempted = true;
            for (int sceneIndex = 0; sceneIndex < SceneManager.sceneCount; sceneIndex++)
            {
                Scene scene = SceneManager.GetSceneAt(sceneIndex);
                if (!scene.IsValid() || !scene.isLoaded || EditorSceneManager.IsPreviewScene(scene)) continue;
                GameObject match = FindObjectInScene(scene, objectId);
                if (match == null) continue;
                cachedCenterPoint = match;
                break;
            }
            return cachedCenterPoint;
        }

        private static GameObject FindObjectInScene(Scene scene, string objectId)
        {
            GameObject[] roots = scene.GetRootGameObjects();
            var pending = new System.Collections.Generic.Stack<Transform>();
            foreach (GameObject root in roots)
                if (root != null) pending.Push(root.transform);

            while (pending.Count > 0)
            {
                Transform current = pending.Pop();
                GameObject candidate = current.gameObject;
                if (string.Equals(HindsightSceneCapture.GetObjectIdForHistory(candidate), objectId, StringComparison.Ordinal))
                    return candidate;
                for (int i = current.childCount - 1; i >= 0; i--)
                    pending.Push(current.GetChild(i));
            }
            return null;
        }

        internal static bool TrySetCenterPoint(HindsightPreferences prefs, GameObject target, out string error)
        {
            error = null;
            if (prefs == null) { error = "Hindsight preferences are missing."; return false; }
            if (target != null && (EditorUtility.IsPersistent(target) || !target.scene.IsValid()
                || !target.scene.isLoaded || EditorSceneManager.IsPreviewScene(target.scene)))
            {
                error = "Center Point must be a GameObject in a loaded Scene, not a project asset or preview object.";
                return false;
            }

            string objectId = target != null ? HindsightSceneCapture.GetObjectIdForHistory(target) : string.Empty;
            if (target != null && string.IsNullOrEmpty(objectId))
            {
                error = "Hindsight could not identify that Scene object.";
                return false;
            }

            Undo.RecordObject(prefs, "Change Hindsight Center Point");
            prefs.timelapseCenterPointId = objectId;
            cachedCenterPointId = objectId;
            cachedCenterPoint = target;
            centerPointResolutionAttempted = true;
            return true;
        }
        public static bool IsRunning { get; private set; }
        public static string Status { get; private set; }
        public static string LastOutputPath { get; private set; }
        public static event Action StatusChanged;
        /// <summary>Called before each frame renders, with the frame's index; tests check the framing here and can fail an export.</summary>
        internal static event Action<Camera, int> FrameRendering;

        /// <summary>After an MP4 frame went to the encoder, or was dropped as a near-duplicate (false): the bench.</summary>
        internal static event Action<Texture2D, bool> FrameAdded;

        public static bool TrySetOutputFolder(string absolutePath, out string projectRelativePath)
        {
            projectRelativePath = null;
            if (string.IsNullOrEmpty(absolutePath)) return false;

            string projectRoot = Directory.GetParent(Application.dataPath).FullName;
            string assetsRoot = Path.GetFullPath(Application.dataPath).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            string selectedPath = Path.GetFullPath(absolutePath).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            if (!selectedPath.StartsWith(assetsRoot, StringComparison.OrdinalIgnoreCase)) return false;

            projectRelativePath = selectedPath.Substring(projectRoot.TrimEnd(Path.DirectorySeparatorChar).Length + 1)
                .TrimEnd(Path.DirectorySeparatorChar).Replace('\\', '/');
            return projectRelativePath.Equals("Assets", StringComparison.OrdinalIgnoreCase)
                || projectRelativePath.StartsWith("Assets/", StringComparison.OrdinalIgnoreCase);
        }

        public static void Start()
        {
            if (IsRunning) return;
            HindsightExportClock.Reset();
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (prefs == null) { Fail("The Hindsight preferences asset is missing."); return; }
            if (EditorApplication.isPlayingOrWillChangePlaymode) { Fail("Timelapse capture is available in Edit Mode only."); return; }

            Scene sourceScene = HindsightTimelineReplay.IsPreviewing
                ? HindsightTimelineReplay.SourceScene : EditorSceneManager.GetActiveScene();
            if (!sourceScene.IsValid() || !sourceScene.isLoaded) { Fail("There is no loaded active Scene to capture."); return; }
            string sourceSceneId = HindsightSceneCapture.GetSceneIdForHistory(sourceScene);
            centerPointId = prefs.timelapseCenterPointId ?? string.Empty;
            GameObject selectedCenterPoint = ResolveCenterPoint(centerPointId);
            if (!string.IsNullOrEmpty(centerPointId) && selectedCenterPoint == null)
            { Fail("The saved Center Point is not loaded. Load its Scene or assign another object."); return; }
            if (selectedCenterPoint != null && selectedCenterPoint.scene != sourceScene)
            { Fail("Center Point must belong to the Scene being captured."); return; }
            centerPointName = selectedCenterPoint != null ? selectedCenterPoint.name : string.Empty;
            centerPointFallbackPosition = selectedCenterPoint != null ? selectedCenterPoint.transform.position : Vector3.zero;
            bool wasPreviewing = HindsightTimelineReplay.IsPreviewing;
            int savedPreviewStep = wasPreviewing ? HindsightTimelineReplay.SelectedStep : 0;
            if (wasPreviewing)
            {
                if (!string.Equals(sourceSceneId, HindsightTimelineReplay.PreviewSceneId, StringComparison.Ordinal))
                { Fail("Exit the current preview before capturing a different Scene."); return; }
            }

            string relativeFolder;
            if (!TryNormalizeProjectFolder(prefs.timelapseOutputFolder, out relativeFolder, out outputPath))
            { Fail("Choose an output folder inside this Unity project's Assets folder."); return; }
            outputAssetPath = relativeFolder;

            try
            {
                using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sourceSceneId))
                    totalSteps = history.Count;
            }
            catch (Exception exception)
            {
                Fail("Could not read scene history: " + exception.Message);
                return;
            }
            if (totalSteps < 1) { Fail("There are no recorded scene changes to capture yet."); return; }

            frameCount = FrameCount(prefs.timelapseFrameCount, totalSteps);
            GetResolution(prefs.timelapseResolution, out frameWidth, out frameHeight);
            captureFormat = prefs.timelapseFormat == HindsightTimelapseFormat.GIF
                ? HindsightTimelapseFormat.GIF : HindsightTimelapseFormat.MP4;
            captureCodec = prefs.timelapseCodec;
            captureCameraPreset = prefs.captureCamera;
            restorePreview = wasPreviewing;
            previousStep = savedPreviewStep;
            startedPreview = false;
            if (!wasPreviewing)
            {
                if (!HindsightTimelineReplay.BeginPreview(sourceScene, totalSteps))
                { Fail("Hindsight could not open the recorded Scene preview."); return; }
                startedPreview = true;
            }
            else HindsightTimelineReplay.SetSelectedStep(totalSteps);

            try
            {
                string projectRoot = Directory.GetParent(Application.dataPath).FullName;
                string stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss");
                string safeSceneName = SanitizeFileName(sourceScene.name);
                outputPath = Path.Combine(projectRoot, outputAssetPath, safeSceneName + "-" + stamp + "-" + Guid.NewGuid().ToString("N").Substring(0, 8));
                Directory.CreateDirectory(outputPath);
                videoPath = Path.Combine(outputPath, GetOutputFileName());
                partialVideoPath = Path.Combine(outputPath, GetPartialOutputFileName());
                CreateRenderResources(sourceScene.name, captureCameraPreset);
                if (captureFormat == HindsightTimelapseFormat.GIF)
                    gifEncoder = new GifAnimationEncoder(partialVideoPath, frameWidth, frameHeight, FramesPerSecond);
                else
                    video = new HindsightTimelapseVideo(partialVideoPath, frameWidth, frameHeight, captureCodec);
                overlaps = !OneAtATime && video != null && video.CanQueue && SystemInfo.supportsAsyncGPUReadback
                    && SystemInfo.graphicsDeviceType != GraphicsDeviceType.Null;

                // #200: the shots are measured from the last frame back to the first, on the preview's way to step 0.
                shots = new Bounds?[frameCount];
                path = null;
                measureIndex = frameCount - 1;
                drawn = null;
                frameIndex = 0;
                currentStep = -1;
                IsRunning = true;
                Status = "Preparing timelapse...";
                EditorApplication.update += Update;
                NotifyStatusChanged();
                HindsightExportClock.Lap(ExportStage.Open);
            }
            catch (Exception exception)
            {
                Finish("Timelapse capture failed: " + exception.Message, false);
            }
        }

        public static void Cancel()
        {
            if (IsRunning) Finish("Timelapse capture cancelled.", false);
        }

        private static bool TryNormalizeProjectFolder(string configuredPath, out string relativePath, out string absolutePath)
        {
            relativePath = null;
            absolutePath = null;
            if (string.IsNullOrWhiteSpace(configuredPath)) return false;

            string normalized = configuredPath.Replace('\\', '/').TrimEnd('/');
            if ((!normalized.Equals("Assets", StringComparison.OrdinalIgnoreCase)
                    && !normalized.StartsWith("Assets/", StringComparison.OrdinalIgnoreCase))
                || normalized.IndexOf("..", StringComparison.Ordinal) >= 0) return false;
            foreach (char c in normalized) if (c < 32 || ":*?\"<>|".IndexOf(c) >= 0) return false; // no name Unity or Windows takes
            string projectRoot = Directory.GetParent(Application.dataPath).FullName;
            string full;
            try { full = Path.GetFullPath(Path.Combine(projectRoot, normalized.Replace('/', Path.DirectorySeparatorChar))); }
            catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is IOException) { return false; }
            if (full.Length > 259) return false; // past Windows' MAX_PATH, where Unity's file calls fail
            string assetsRoot = Path.GetFullPath(Application.dataPath).TrimEnd(Path.DirectorySeparatorChar);
            if (!full.Equals(assetsRoot, StringComparison.OrdinalIgnoreCase)
                && !full.StartsWith(assetsRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) return false;

            relativePath = normalized;
            absolutePath = full;
            return true;
        }

        private static void CreateRenderResources(string sourceSceneName, HindsightCaptureCamera cameraPreset)
        {
            // #200: the camera frames the changes itself, so a Scene View only lends its view direction and settings.
            SceneView view = SceneView.lastActiveSceneView;
            if (view != null && view.camera == null) view = null;

            Scene previewScene = HindsightTimelineReplay.PreviewScene;
            if (!previewScene.IsValid()) throw new InvalidOperationException("The replay Preview Scene is not ready.");

            exportCamera = HindsightCamrig.Create("Camera", previewScene, typeof(Camera)).GetComponent<Camera>();
            if (view != null)
            {
                exportCamera.CopyFrom(view.camera);
                exportCamera.transform.SetPositionAndRotation(view.camera.transform.position, view.camera.transform.rotation);
            }
            else exportCamera.transform.rotation = Quaternion.Euler(30f, -40f, 0f);
            exportCamera.cullingMask = ~0;
            exportCamera.overrideSceneCullingMask = EditorSceneManager.GetSceneCullingMask(previewScene);
            exportCamera.enabled = false;
            exportCamera.aspect = (float)frameWidth / frameHeight;
            captureViewSize = view != null ? GetSafeSceneViewSize(view) : 10f;
            Vector3 pivot = view != null ? view.pivot : Vector3.zero;
            cameraOffsetFromViewPivot = exportCamera.transform.position - pivot;
            if (cameraOffsetFromViewPivot.sqrMagnitude < 0.000001f)
                cameraOffsetFromViewPivot = -exportCamera.transform.forward
                    * Mathf.Max(captureViewSize * 2f, exportCamera.nearClipPlane * 2f + 0.01f);
            Vector3 initialCenter = string.IsNullOrEmpty(centerPointId) ? pivot : centerPointFallbackPosition;
            ApplyCameraPreset(pivot, cameraPreset, initialCenter);
            rigLights = HindsightCamrig.CreateLights(previewScene, exportCamera.transform.rotation);

            renderTarget = new RenderTexture(frameWidth, frameHeight, 24, RenderTextureFormat.ARGB32)
            { hideFlags = HideFlags.HideAndDontSave, antiAliasing = 1 };
            renderTarget.Create();
            readback = new Texture2D(frameWidth, frameHeight, TextureFormat.RGBA32, false)
            { hideFlags = HideFlags.HideAndDontSave };
            exportCamera.targetTexture = renderTarget;
            sceneName = sourceSceneName;
        }

        private static void ApplyCameraPreset(Vector3 pivot, HindsightCaptureCamera cameraPreset, Vector3 center)
        {
            switch (cameraPreset)
            {
                case HindsightCaptureCamera.Perspective:
                    exportCamera.orthographic = false;
                    if (!string.IsNullOrEmpty(centerPointId)) CenterCameraAt(center);
                    break;
                case HindsightCaptureCamera.Orthographic:
                    exportCamera.orthographic = true;
                    exportCamera.orthographicSize = captureViewSize;
                    if (!string.IsNullOrEmpty(centerPointId)) CenterCameraAt(center);
                    break;
                case HindsightCaptureCamera.TopDown:
                    SetOrthographicView(string.IsNullOrEmpty(centerPointId) ? pivot : center, Vector3.down, Vector3.forward);
                    break;
                case HindsightCaptureCamera.Front:
                    SetOrthographicView(string.IsNullOrEmpty(centerPointId) ? pivot : center, Vector3.forward, Vector3.up);
                    break;
                case HindsightCaptureCamera.Side:
                    SetOrthographicView(string.IsNullOrEmpty(centerPointId) ? pivot : center, Vector3.right, Vector3.up);
                    break;
                default:
                    if (!string.IsNullOrEmpty(centerPointId)) CenterCameraAt(center);
                    break;
            }
        }

        private static void SetOrthographicView(Vector3 center, Vector3 forward, Vector3 up)
        {
            float cameraDistance = Mathf.Max(captureViewSize * 2f, exportCamera.nearClipPlane * 2f + 0.01f);
            exportCamera.transform.SetPositionAndRotation(center - forward * cameraDistance,
                Quaternion.LookRotation(forward, up));
            exportCamera.orthographic = true;
            exportCamera.orthographicSize = captureViewSize;
        }

        private static void CenterCameraAt(Vector3 target)
        {
            exportCamera.transform.position = target + cameraOffsetFromViewPivot;
            AimCameraAt(target);
        }

        private static void AimCameraAt(Vector3 target)
        {
            Vector3 direction = target - exportCamera.transform.position;
            if (direction.sqrMagnitude < 0.000001f) return;
            direction.Normalize();
            Vector3 up = Mathf.Abs(Vector3.Dot(direction, Vector3.up)) > 0.999f
                ? exportCamera.transform.up : Vector3.up;
            if (Mathf.Abs(Vector3.Dot(direction, up.normalized)) > 0.999f) up = Vector3.right;
            exportCamera.transform.rotation = Quaternion.LookRotation(direction, up);
        }

        private static void UpdateCameraCenterPoint()
        {
            if (string.IsNullOrEmpty(centerPointId) || exportCamera == null) return;
            Vector3 target = centerPointFallbackPosition;
            if (HindsightTimelineReplay.TryGetPreviewObject(centerPointId, out GameObject previewObject))
                target = previewObject.transform.position;

            switch (captureCameraPreset)
            {
                case HindsightCaptureCamera.TopDown:
                    SetOrthographicView(target, Vector3.down, Vector3.forward);
                    break;
                case HindsightCaptureCamera.Front:
                    SetOrthographicView(target, Vector3.forward, Vector3.up);
                    break;
                case HindsightCaptureCamera.Side:
                    SetOrthographicView(target, Vector3.right, Vector3.up);
                    break;
                default:
                    CenterCameraAt(target);
                    break;
            }
        }
        private static float GetSafeSceneViewSize(SceneView view)
        {
            float viewSize = view.size;
            return float.IsNaN(viewSize) || float.IsInfinity(viewSize) ? 10f : Mathf.Max(0.01f, viewSize);
        }

        private static string GetOutputFileName()
            => captureFormat == HindsightTimelapseFormat.GIF ? GifFileName : Mp4FileName;

        private static string GetPartialOutputFileName()
            => captureFormat == HindsightTimelapseFormat.GIF ? PartialGifFileName : PartialMp4FileName;

        private static void Update()
        {
            if (!IsRunning) { EditorApplication.update -= Update; return; }
            HindsightExportClock.Lap(ExportStage.Wait);
            // As many frames as fit in half a second, then the editor gets a turn; the Cancel button is read ten times a second.
            long deadline = Stopwatch.GetTimestamp() + Stopwatch.Frequency / 2, nextProgress = 0;
            do
            {
                if (!HindsightTimelineReplay.IsPreviewing)
                {
                    Finish("Timelapse capture stopped because its replay preview was closed.", false);
                    return;
                }
                if (Stopwatch.GetTimestamp() >= nextProgress)
                {
                    if (EditorUtility.DisplayCancelableProgressBar("Hindsight Timelapse",
                            "Capturing frame " + Mathf.Min(frameIndex + 1, frameCount) + " of " + frameCount,
                            frameIndex / (float)frameCount))
                    { Cancel(); return; }
                    nextProgress = Stopwatch.GetTimestamp() + Stopwatch.Frequency / 10;
                    HindsightExportClock.Lap(ExportStage.Progress);
                }
                if (!Advance(Math.Min(deadline, nextProgress)) && !HindsightTimelineReplay.IsCopied) return;
            }
            while (IsRunning && Stopwatch.GetTimestamp() < deadline);
        }

        /// <summary>The next piece of work; false when the preview is not at its step yet.</summary>
        private static bool Advance(long deadline)
        {
            try
            {
                if (!HindsightTimelineReplay.Settle(deadline)) return false;
                if (measureIndex >= 0)
                {
                    MeasureShot();
                    HindsightExportClock.Lap(ExportStage.Plan);
                    return true;
                }
                if (frameIndex >= frameCount)
                {
                    if (captureFormat == HindsightTimelapseFormat.GIF)
                        gifEncoder.Complete();
                    else
                    {
                        if (overlaps)
                        {
                            CollectReadings(0);
                            video.CloseQueue();
                            while (video.Take(true, RaiseAdded)) { }
                        }
                        video.Complete();
                    }
                    HindsightExportClock.Lap(ExportStage.Drain);
                    if (!File.Exists(partialVideoPath) || new FileInfo(partialVideoPath).Length == 0)
                        throw new IOException(captureFormat == HindsightTimelapseFormat.GIF
                            ? "The GIF encoder did not produce an output file."
                            : "Unity did not produce an MP4 file.");
                    File.Move(partialVideoPath, videoPath);
                    WriteManifest();
                    AssetDatabase.Refresh();
                    LastOutputPath = outputAssetPath + "/" + Path.GetFileName(outputPath) + "/" + GetOutputFileName();
                    Finish("Timelapse saved to " + LastOutputPath + (video?.SizeNotice != null ? ". " + video.SizeNotice : ""), true);
                    HindsightExportClock.Lap(ExportStage.Close);
                    return true;
                }

                int targetStep = FrameStep(frameIndex);
                if (currentStep != targetStep)
                {
                    currentStep = targetStep;
                    HindsightTimelineReplay.SetSelectedStep(currentStep);
                    return true;
                }
                if (path != null) HindsightCamrig.Apply(exportCamera, path[frameIndex]);
                else UpdateCameraCenterPoint();
                HindsightCamrig.UseLights(rigLights, HindsightTimelineReplay.PreviewScene);
                FrameRendering?.Invoke(exportCamera, frameIndex);
                if (!IsRunning) return true;   // cancelled by a listener
                var shown = (HindsightTimelineReplay.PictureVersion, exportCamera.worldToCameraMatrix, exportCamera.projectionMatrix);
                if (frameIndex < frameCount - 1 && drawn.HasValue && drawn.Value.Equals(shown)) RepeatFrame();
                else { RenderFrame(frameIndex); drawn = shown; }
                frameIndex++;
                Status = "Captured " + frameIndex + " / " + frameCount + " frames at "
                    + frameWidth + " x " + frameHeight;
                NotifyStatusChanged();
            }
            catch (Exception exception)
            {
                Finish("Timelapse capture failed: " + exception.Message, false);
            }
            return true;
        }

        private static int FrameStep(int frame) => FrameStep(frame, frameCount, totalSteps);

        /// <summary>#185: a frame for the start and for every step, up to the frame limit; past it, steps are sampled evenly.</summary>
        internal static int FrameCount(int limit, int steps)
            => Mathf.Min(Mathf.Clamp(limit, 2, HindsightPreferences.MaxTimelapseFrames), steps + 1);

        internal static int FrameStep(int frame, int frames, int steps) => frames == 1 ? steps
            : Mathf.RoundToInt(frame * (steps / (float)(frames - 1)));

        /// <summary>#200: one frame's shot, the bounds of what the steps since the frame before changed. After the first
        /// frame's, the camera path; none when a Center Point is chosen, which the camera follows instead.</summary>
        private static void MeasureShot()
        {
            int step = FrameStep(measureIndex);
            if (HindsightTimelineReplay.SelectedStep != step) { HindsightTimelineReplay.SetSelectedStep(step); return; }
            shots[measureIndex] = HindsightTimelineReplay.ChangedBounds(measureIndex > 0 ? FrameStep(measureIndex - 1) : 0, step);
            if (--measureIndex >= 0 || !string.IsNullOrEmpty(centerPointId)) return;
            path = HindsightCamrig.Plan(shots, exportCamera.transform.rotation, exportCamera.fieldOfView, exportCamera.aspect,
                exportCamera.orthographic, FramesPerSecond / 2);
        }

        /// <summary>One frame's copy from the graphics card into <see cref="Pixels"/>; null Pixels: the frame before again.</summary>
        private sealed class Reading
        {
            internal AsyncGPUReadbackRequest Request;
            internal uint[] Pixels;
            internal bool MustKeep, Copied;

            /// <summary>Unity calls this when the copy is there, whose data lasts one editor frame; a wait may call it first.</summary>
            internal void Copy(AsyncGPUReadbackRequest request)
            {
                if (Copied || request.hasError) return;
                request.GetData<uint>().CopyTo(Pixels);
                Copied = true;
            }
        }

        /// <summary>Hands the frames that are back to the encoder, in order, and waits until <paramref name="most"/> are left.</summary>
        private static void CollectReadings(int most)
        {
            while (reading.Count > 0)
            {
                Reading next = reading.Peek();
                if (!next.Copied)
                {
                    if (reading.Count > most) next.Request.WaitForCompletion();
                    else next.Request.Update();
                    if (!next.Copied && !next.Request.done) break;
                    next.Copy(next.Request);
                    if (!next.Copied) throw new IOException("The graphics card did not give a frame back.");
                }
                reading.Dequeue();
                video.Enqueue(next.Pixels, next.MustKeep);
            }
            HindsightExportClock.Lap(ExportStage.ReadBack);
        }

        private static void RaiseAdded(uint[] pixels, bool kept)
        {
            HindsightExportClock.Lap(ExportStage.Encode);
            if (FrameAdded == null) return;
            if (pixels != null) { readback.SetPixelData(pixels, 0); readback.Apply(false, false); }
            FrameAdded(readback, kept);
        }

        private static void RenderOverlapped(int index)
        {
            CollectReadings(MaxReading - 1);
            while (video.Take(false, RaiseAdded)) { }
            uint[] pixels;
            while ((pixels = video.Rent()) == null)
            {
                // Every buffer is out: at most two are being read back and one is the last kept, so the encoder has the rest.
                if (!video.Take(true, RaiseAdded)) throw new InvalidOperationException("The time-lapse encoder stopped early.");
            }
            HindsightExportClock.Lap(ExportStage.Encode);
            exportCamera.Render();
            var next = new Reading { Pixels = pixels, MustKeep = index == 0 || index == frameCount - 1 };
            next.Request = AsyncGPUReadback.Request(renderTarget, 0, TextureFormat.RGBA32, next.Copy);
            reading.Enqueue(next);
            HindsightExportClock.Lap(ExportStage.Draw);
        }

        private static void RenderFrame(int index)
        {
            if (overlaps) { RenderOverlapped(index); return; }
            RenderTexture previousTarget = RenderTexture.active;
            try
            {
                // Without a graphics device (batchmode -nographics) Camera.Render crashes the editor: the frame stays blank.
                if (SystemInfo.graphicsDeviceType != GraphicsDeviceType.Null)
                {
                    HindsightExportClock.Lap(ExportStage.Other);
                    exportCamera.Render();
                    HindsightExportClock.Lap(ExportStage.Draw);
                    RenderTexture.active = renderTarget;
                    readback.ReadPixels(new Rect(0, 0, frameWidth, frameHeight), 0, 0, false);
                    readback.Apply(false, false);
                    HindsightExportClock.Lap(ExportStage.ReadBack);
                }
                if (captureFormat == HindsightTimelapseFormat.GIF)
                    gifEncoder.AddFrame(readback);
                else
                {
                    bool kept = video.AddFrame(readback, index == 0 || index == frameCount - 1);
                    HindsightExportClock.Lap(ExportStage.Encode);
                    FrameAdded?.Invoke(readback, kept);
                }
            }
            finally { RenderTexture.active = previousTarget; }
        }

        /// <summary>The scene and the camera are as in the last drawn frame: nothing is drawn. A GIF keeps every frame; a
        /// video drops one that equals the frame before it, as it always did.</summary>
        private static void RepeatFrame()
        {
            if (captureFormat == HindsightTimelapseFormat.GIF) gifEncoder.AddFrame(readback);
            else if (overlaps) reading.Enqueue(new Reading { Copied = true });
            else FrameAdded?.Invoke(readback, false);
        }

        private static void WriteManifest()
        {
            var manifest = new TimelapseManifest
            {
                scene = sceneName,
                frameWidth = frameWidth,
                frameHeight = frameHeight,
                frameCount = frameCount,
                recordedChanges = totalSteps,
                firstStep = 0,
                lastStep = totalSteps,
                frameRate = FramesPerSecond,
                targetBitRate = captureFormat == HindsightTimelapseFormat.MP4 ? (int)HindsightTimelapseVideo.TargetBitRate(frameWidth, frameHeight) : 0,
                cameraView = captureCameraPreset.ToString(),
                cameraCenterPoint = centerPointName,
                videoFile = GetOutputFileName(),
                encoder = video != null ? video.Encoder : "GIF89a",
                encodedFrames = video != null ? video.EncodedFrames : frameCount,
                format = captureFormat == HindsightTimelapseFormat.GIF ? "GIF (256-color, looping)" : "MP4"
            };
            File.WriteAllText(Path.Combine(outputPath, "timelapse.json"), JsonUtility.ToJson(manifest, true), new UTF8Encoding(false));
        }

        private static void Finish(string status, bool success)
        {
            EditorApplication.update -= Update;
            EditorUtility.ClearProgressBar();
            if (reading.Count > 0) AsyncGPUReadback.WaitAllRequests();   // they read the render texture
            reading.Clear();
            try { video?.Dispose(); }
            catch (Exception exception)
            {
                if (success)
                {
                    success = false;
                    status = "Timelapse capture failed while finalizing the "
                        + (captureFormat == HindsightTimelapseFormat.GIF ? "GIF: " : "MP4: ") + exception.Message;
                }
                else Debug.LogWarning("Hindsight could not close the cancelled timelapse cleanly: " + exception.Message);
            }
            try { gifEncoder?.Dispose(); }
            catch (Exception exception)
            {
                if (success)
                {
                    success = false;
                    status = "Timelapse capture failed while finalizing the GIF: " + exception.Message;
                }
                else Debug.LogWarning("Hindsight could not close the cancelled GIF cleanly: " + exception.Message);
            }
            gifEncoder = null;
            video = null;
            HindsightCamrig.RemoveAll();
            exportCamera = null;
            rigLights = null;
            path = null;
            shots = null;
            if (renderTarget != null) { renderTarget.Release(); UnityEngine.Object.DestroyImmediate(renderTarget); }
            renderTarget = null;
            if (readback != null) UnityEngine.Object.DestroyImmediate(readback);
            readback = null;
            if (!success && !string.IsNullOrEmpty(partialVideoPath))
            {
                try
                {
                    if (File.Exists(partialVideoPath)) File.Delete(partialVideoPath);
                    // #185: the export's own folder goes too, once nothing else is in it.
                    if (Directory.Exists(outputPath) && Directory.GetFileSystemEntries(outputPath).Length == 0)
                    {
                        Directory.Delete(outputPath);
                        if (File.Exists(outputPath + ".meta")) File.Delete(outputPath + ".meta");
                    }
                }
                catch (Exception exception) { Debug.LogWarning("Hindsight could not remove the incomplete timelapse: " + exception.Message); }
            }

            IsRunning = false;
            Status = status;
            if (startedPreview) HindsightTimelineReplay.EndPreview();
            else if (restorePreview && HindsightTimelineReplay.IsPreviewing)
                HindsightTimelineReplay.SetSelectedStep(previousStep);
            centerPointId = null;
            centerPointName = null;
            startedPreview = false;
            restorePreview = false;
            if (success && !Application.isBatchMode) EditorUtility.RevealInFinder(outputPath);
            videoPath = null;
            partialVideoPath = null;
            NotifyStatusChanged();
        }

        private static void GetResolution(HindsightTimelapseResolution resolution, out int width, out int height)
        {
            switch (resolution)
            {
                case HindsightTimelapseResolution.FullHD1080:
                    width = 1920;
                    height = 1080;
                    break;
                case HindsightTimelapseResolution.QHD1440:
                    width = 2560;
                    height = 1440;
                    break;
                case HindsightTimelapseResolution.UHD4K:
                    width = 3840;
                    height = 2160;
                    break;
                default:
                    width = BaseWidth;
                    height = BaseHeight;
                    break;
            }
        }

        private static void Fail(string message)
        {
            Status = message;
            NotifyStatusChanged();
            Debug.LogWarning("Hindsight: " + message);
        }

        private static void NotifyStatusChanged() => StatusChanged?.Invoke();

        private static string SanitizeFileName(string value)
        {
            foreach (char invalid in Path.GetInvalidFileNameChars()) value = value.Replace(invalid, '_');
            foreach (char invalid in "<>:\"/\\|?*") value = value.Replace(invalid, '_');
            for (int i = 0; i < value.Length; i++)
                if (char.IsControl(value[i])) value = value.Replace(value[i], '_');
            return string.IsNullOrWhiteSpace(value) ? "Scene" : value;
        }

        /// <summary>Small dependency-free GIF89a writer using a fixed 3-3-2 color palette.</summary>
        private sealed class GifAnimationEncoder : IDisposable
        {
            private const int MinimumCodeSize = 8;
            private const int ClearCode = 1 << MinimumCodeSize;
            private const int EndCode = ClearCode + 1;
            private const int FirstAvailableCode = EndCode + 1;
            private const int MaximumCode = 4096;

            private readonly int width;
            private readonly int height;
            private readonly int framesPerSecond;
            private Color32[] pixels;
            private FileStream stream;
            private BinaryWriter writer;
            private bool completed;
            private bool disposed;
            private int writtenFrames;

            public GifAnimationEncoder(string path, int width, int height, int framesPerSecond)
            {
                if (width < 1 || width > ushort.MaxValue) throw new ArgumentOutOfRangeException(nameof(width));
                if (height < 1 || height > ushort.MaxValue) throw new ArgumentOutOfRangeException(nameof(height));
                if (framesPerSecond < 1) throw new ArgumentOutOfRangeException(nameof(framesPerSecond));

                this.width = width;
                this.height = height;
                this.framesPerSecond = framesPerSecond;
                stream = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.None);
                try
                {
                    writer = new BinaryWriter(stream, Encoding.ASCII, true);
                    WriteHeader();
                }
                catch
                {
                    writer?.Dispose();
                    stream.Dispose();
                    stream = null;
                    throw;
                }
            }

            public void AddFrame(Texture2D texture)
            {
                if (disposed) throw new ObjectDisposedException(nameof(GifAnimationEncoder));
                if (completed) throw new InvalidOperationException("The GIF is already complete.");
                if (texture == null || texture.width != width || texture.height != height)
                    throw new ArgumentException("GIF frame dimensions do not match the encoder.", nameof(texture));

                pixels = texture.GetPixels32(0);
                if (pixels == null || pixels.Length != checked(width * height))
                    throw new IOException("Unity returned an invalid GIF frame buffer.");
                writer.Write((byte)0x21);
                writer.Write((byte)0xF9);
                writer.Write((byte)4);
                writer.Write((byte)0x08); // Restore the background between full-frame images.
                writer.Write((ushort)GetFrameDelayCentiseconds());
                writer.Write((byte)0); // Transparent color index (transparency is disabled).
                writer.Write((byte)0);

                writer.Write((byte)0x2C);
                writer.Write((ushort)0);
                writer.Write((ushort)0);
                writer.Write((ushort)width);
                writer.Write((ushort)height);
                writer.Write((byte)0); // Use the global palette.
                writer.Write((byte)MinimumCodeSize);
                WriteImageData();
                writtenFrames++;
            }

            public void Complete()
            {
                if (disposed) throw new ObjectDisposedException(nameof(GifAnimationEncoder));
                if (completed) return;
                if (writtenFrames == 0) throw new InvalidOperationException("The GIF contains no frames.");
                writer.Write((byte)0x3B);
                writer.Flush();
                stream.Flush(true);
                completed = true;
                Dispose();
            }

            private int GetFrameDelayCentiseconds()
            {
                long previousCentisecond = ((long)writtenFrames * 100 + framesPerSecond - 1) / framesPerSecond;
                long nextCentisecond = ((long)(writtenFrames + 1) * 100 + framesPerSecond - 1) / framesPerSecond;
                return (int)Math.Max(1, nextCentisecond - previousCentisecond);
            }
            private void WriteHeader()
            {
                writer.Write(Encoding.ASCII.GetBytes("GIF89a"));
                writer.Write((ushort)width);
                writer.Write((ushort)height);
                writer.Write((byte)0xF7); // Global 256-color table, 8-bit color resolution.
                writer.Write((byte)0);
                writer.Write((byte)0);

                for (int color = 0; color < 256; color++)
                {
                    writer.Write((byte)(((color >> 5) & 7) * 255 / 7));
                    writer.Write((byte)(((color >> 2) & 7) * 255 / 7));
                    writer.Write((byte)((color & 3) * 255 / 3));
                }

                // Netscape loop extension: zero repeats forever.
                writer.Write((byte)0x21);
                writer.Write((byte)0xFF);
                writer.Write((byte)11);
                writer.Write(Encoding.ASCII.GetBytes("NETSCAPE2.0"));
                writer.Write((byte)3);
                writer.Write((byte)1);
                writer.Write((ushort)0);
                writer.Write((byte)0);
            }

            private void WriteImageData()
            {
                var codes = new GifSubBlockWriter(writer);
                var dictionary = new Dictionary<int, int>();
                int codeSize = MinimumCodeSize + 1;
                int nextCode = FirstAvailableCode;
                codes.WriteCode(ClearCode, codeSize);

                int prefix = GetPaletteIndex(0);
                int pixelCount = pixels.Length;
                for (int pixelIndex = 1; pixelIndex < pixelCount; pixelIndex++)
                {
                    int symbol = GetPaletteIndex(pixelIndex);
                    int key = (prefix << 8) | symbol;
                    if (dictionary.TryGetValue(key, out int combinedCode))
                    {
                        prefix = combinedCode;
                        continue;
                    }

                    codes.WriteCode(prefix, codeSize);
                    if (nextCode < MaximumCode)
                    {
                        dictionary.Add(key, nextCode++);
                        if (nextCode > (1 << codeSize) && codeSize < 12) codeSize++;
                    }
                    else
                    {
                        codes.WriteCode(ClearCode, codeSize);
                        dictionary.Clear();
                        nextCode = FirstAvailableCode;
                        codeSize = MinimumCodeSize + 1;
                    }
                    prefix = symbol;
                }

                codes.WriteCode(prefix, codeSize);
                codes.WriteCode(EndCode, codeSize);
                codes.Finish();
            }

            private int GetPaletteIndex(int topDownPixelIndex)
            {
                int row = topDownPixelIndex / width;
                int column = topDownPixelIndex - row * width;
                Color32 color = pixels[(height - 1 - row) * width + column];
                return (color.r & 0xE0) | ((color.g & 0xE0) >> 3) | ((color.b & 0xC0) >> 6);
            }

            public void Dispose()
            {
                if (disposed) return;
                disposed = true;
                writer?.Dispose();
                writer = null;
                stream?.Dispose();
                stream = null;
            }

            private sealed class GifSubBlockWriter
            {
                private readonly BinaryWriter writer;
                private readonly byte[] block = new byte[255];
                private uint bitBuffer;
                private int bitCount;
                private int blockCount;
                private bool finished;

                public GifSubBlockWriter(BinaryWriter writer) { this.writer = writer; }

                public void WriteCode(int code, int codeSize)
                {
                    bitBuffer |= (uint)code << bitCount;
                    bitCount += codeSize;
                    while (bitCount >= 8)
                    {
                        WriteByte((byte)(bitBuffer & 0xFF));
                        bitBuffer >>= 8;
                        bitCount -= 8;
                    }
                }

                public void Finish()
                {
                    if (finished) return;
                    if (bitCount > 0) WriteByte((byte)(bitBuffer & 0xFF));
                    FlushBlock();
                    writer.Write((byte)0);
                    finished = true;
                }

                private void WriteByte(byte value)
                {
                    if (blockCount == block.Length) FlushBlock();
                    block[blockCount++] = value;
                }

                private void FlushBlock()
                {
                    if (blockCount == 0) return;
                    writer.Write((byte)blockCount);
                    writer.Write(block, 0, blockCount);
                    blockCount = 0;
                }
            }
        }

        [Serializable]
        private sealed class TimelapseManifest
        {
            public string scene;
            public string format;
            public string videoFile;
            public int frameWidth;
            public int frameHeight;
            public int frameCount;
            public int encodedFrames;
            public string encoder;
            public int frameRate;
            public int targetBitRate;
            public string cameraView;
            public string cameraCenterPoint;
            public int recordedChanges;
            public int firstStep;
            public int lastStep;
        }
    }
}
