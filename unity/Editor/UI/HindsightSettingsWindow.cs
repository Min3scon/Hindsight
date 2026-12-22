using System;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor
{
    public sealed class HindsightSettingsWindow : EditorWindow
    {
        private static readonly string[] TimelapseResolutionLabels =
        {
            "720p (1280 x 720)",
            "1080p (1920 x 1080)",
            "1440p (2560 x 1440)",
            "4K (3840 x 2160)"
        };
        private static readonly string[] CaptureCameraLabels =
        {
            "Scene View",
            "Perspective",
            "Orthographic",
            "Top Down (Orthographic)",
            "Front (Orthographic)",
            "Side (Orthographic)"
        };
        private static readonly string[] TimelapseFormatLabels = { "MP4", "GIF" };
        private static readonly string[] TimelapseCodecLabels = { "H.265 (smaller)", "AV1 (smallest; not every player)", "H.264 (plays everywhere; default)" };

        private Vector2 scroll;
        private bool showPreferencesSetup = true;
        private bool showTimelineExport;
        private bool showClearTimeline;
        private bool showColours;
        private bool showPerformance;
        private GUIStyle sectionFoldoutStyle;

        [MenuItem("Window/Hindsight Settings")]
        public static void Open()
        {
            var window = GetWindow<HindsightSettingsWindow>();
            window.titleContent = new GUIContent("Hindsight Settings");
            window.minSize = new Vector2(300, 240);
            window.Show();
        }

        private void OnEnable()
        {
            HindsightSettings.Changed += Repaint;
            HindsightSceneCapture.StatusChanged += Repaint;
            HindsightSceneCapture.HistoryChanged += Repaint;
            HindsightTimelapseExport.StatusChanged += Repaint;
        }

        private void OnDisable()
        {
            HindsightSettings.Changed -= Repaint;
            HindsightSceneCapture.StatusChanged -= Repaint;
            HindsightSceneCapture.HistoryChanged -= Repaint;
            HindsightTimelapseExport.StatusChanged -= Repaint;
        }

        private void OnGUI()
        {
            var prefs = HindsightSettings.Preferences;
            if (prefs == null)
            {
                EditorGUILayout.HelpBox("Missing Hindsight/Prefs/DefaultPreferences.asset. Restore the supplied preference asset.", MessageType.Warning);
                return;
            }

            scroll = EditorGUILayout.BeginScrollView(scroll);
            EditorGUILayout.Space(6);
            showPreferencesSetup = DrawSectionFoldout(showPreferencesSetup, "Preferences Setup");
            if (showPreferencesSetup) DrawPreferences(prefs);

            EditorGUILayout.Space(4);
            showTimelineExport = DrawSectionFoldout(showTimelineExport, "Timeline Export");
            if (showTimelineExport) DrawTimelineExport(prefs);

            EditorGUILayout.Space(4);
            showClearTimeline = DrawSectionFoldout(showClearTimeline, "Clear Timeline");
            if (showClearTimeline) DrawClearTimeline();
            EditorGUILayout.EndScrollView();
        }

        private bool DrawSectionFoldout(bool expanded, string title)
        {
            if (sectionFoldoutStyle == null)
            {
                sectionFoldoutStyle = new GUIStyle(EditorStyles.foldout)
                {
                    fontSize = 16,
                    fontStyle = FontStyle.Bold,
                    fixedHeight = 24
                };
            }

            return EditorGUILayout.Foldout(expanded, title, true, sectionFoldoutStyle);
        }

        private void DrawPreferences(HindsightPreferences prefs)
        {
            if (!prefs.recordingEnabled)
                EditorGUILayout.LabelField("Capture", "Paused");
            else if (HindsightSceneCapture.LastError != null)
                EditorGUILayout.HelpBox("Capture stopped: " + HindsightSceneCapture.LastError.Message, MessageType.Error);
            else
                EditorGUILayout.LabelField("Capture", HindsightSceneCapture.IsRecording
                    ? "Recording Edit Mode scene changes" : "Starting capture...");
            if (HindsightSceneCapture.IsRecording)
                EditorGUILayout.LabelField("Captured Changes", HindsightSceneCapture.RecordCount.ToString("N0"));

            using (var serialized = new SerializedObject(prefs))
            {
                serialized.Update();
                EditorGUILayout.PropertyField(serialized.FindProperty("recordingEnabled"), HindsightSettings.RecordLabel);
                foreach (string filter in new[] { "leaveOutTags", "leaveOutLayers", "leaveOutNames", "leaveOutComponents", "leaveOutFolders" })
                    EditorGUILayout.PropertyField(serialized.FindProperty(filter)); // #271
                EditorGUILayout.PropertyField(serialized.FindProperty("showTimeline"), new GUIContent("Show Timeline"));
                EditorGUILayout.PropertyField(serialized.FindProperty("showPosition"), new GUIContent("Show Position"));
                if (serialized.ApplyModifiedProperties()) HindsightSettings.Save();
            }

            EditorGUILayout.Space(4);
            showPerformance = EditorGUILayout.Foldout(showPerformance, "Performance", true);
            if (showPerformance)
            {
                EditorGUI.BeginChangeCheck();
                int batchSize = EditorGUILayout.IntSlider(new GUIContent("Preview Batch Size",
                    "History operations applied per Editor update while scrubbing. Larger values finish faster; smaller values keep the Editor more responsive."),
                    Mathf.Clamp(prefs.previewOperationsPerUpdate, 16, 4096), 16, 4096);
                if (EditorGUI.EndChangeCheck())
                {
                    Undo.RecordObject(prefs, "Change Hindsight Preview Batch Size");
                    prefs.previewOperationsPerUpdate = batchSize;
                    HindsightSettings.Save();
                }

                EditorGUI.BeginChangeCheck();
                int rootsPerUpdate = EditorGUILayout.IntSlider(new GUIContent("Preview Roots Per Update",
                    "Maximum root objects cloned per Editor update when preparing a scene preview."),
                    Mathf.Clamp(prefs.previewRootsPerUpdate, 1, 128), 1, 128);
                if (EditorGUI.EndChangeCheck())
                {
                    Undo.RecordObject(prefs, "Change Hindsight Preview Clone Batch Size");
                    prefs.previewRootsPerUpdate = rootsPerUpdate;
                    HindsightSettings.Save();
                }
            }

            EditorGUILayout.Space(4);
            showColours = EditorGUILayout.Foldout(showColours, "Colours", true);
            if (showColours)
            {
                if (prefs.colours == null) EditorGUILayout.HelpBox("Assign the Colours asset on DefaultPreferences.", MessageType.Warning);
                else
                {
                    using (var serialized = new SerializedObject(prefs.colours))
                    {
                        serialized.Update();
                        EditorGUILayout.PropertyField(serialized.FindProperty("elapsed"), new GUIContent("Elapsed"));
                        EditorGUILayout.PropertyField(serialized.FindProperty("remaining"), new GUIContent("Remaining"));
                        EditorGUILayout.PropertyField(serialized.FindProperty("playhead"), new GUIContent("Playhead"));
                        if (serialized.ApplyModifiedProperties()) HindsightSettings.Save();
                    }
                }
            }
        }

        private void DrawTimelineExport(HindsightPreferences prefs)
        {
            int formatIndex = prefs.timelapseFormat == HindsightTimelapseFormat.GIF ? 1 : 0;
            EditorGUI.BeginChangeCheck();
            formatIndex = EditorGUILayout.Popup(new GUIContent("Format", "Choose MP4 video or an animated GIF."),
                formatIndex, TimelapseFormatLabels);
            if (EditorGUI.EndChangeCheck())
            {
                Undo.RecordObject(prefs, "Change Hindsight Timelapse Format");
                prefs.timelapseFormat = (HindsightTimelapseFormat)formatIndex;
                HindsightSettings.Save();
            }
            if (prefs.timelapseFormat == HindsightTimelapseFormat.MP4)
            {
                EditorGUI.BeginChangeCheck();
                int codec = EditorGUILayout.Popup(new GUIContent("Codec", "Through an ffmpeg on PATH; without one Unity writes H.264."),
                    (int)prefs.timelapseCodec, TimelapseCodecLabels);
                if (EditorGUI.EndChangeCheck())
                {
                    Undo.RecordObject(prefs, "Change Hindsight Timelapse Codec");
                    prefs.timelapseCodec = (HindsightVideoCodec)codec;
                    HindsightSettings.Save();
                }
            }
            if (prefs.timelapseFormat == HindsightTimelapseFormat.GIF)
                EditorGUILayout.HelpBox("GIF exports use 256 colours, loop continuously, and can be much larger and slower to export than MP4.", MessageType.Info);

            EditorGUI.BeginChangeCheck();
            int frameCount = EditorGUILayout.IntSlider(new GUIContent("Timelapse Frames",
                "Every step is a frame up to this limit; past it, steps are sampled evenly across the scene history."),
                Mathf.Clamp(prefs.timelapseFrameCount, 2, HindsightPreferences.MaxTimelapseFrames), 2, HindsightPreferences.MaxTimelapseFrames);
            if (EditorGUI.EndChangeCheck())
            {
                Undo.RecordObject(prefs, "Change Hindsight Timelapse Frame Limit");
                prefs.timelapseFrameCount = frameCount;
                HindsightSettings.Save();
            }

            int resolutionIndex = Mathf.Clamp((int)prefs.timelapseResolution, 0, TimelapseResolutionLabels.Length - 1);
            EditorGUI.BeginChangeCheck();
            resolutionIndex = EditorGUILayout.Popup(new GUIContent("Resolution", "Resolution used for the exported MP4 or GIF."),
                resolutionIndex, TimelapseResolutionLabels);
            if (EditorGUI.EndChangeCheck())
            {
                Undo.RecordObject(prefs, "Change Hindsight Timelapse Resolution");
                prefs.timelapseResolution = (HindsightTimelapseResolution)resolutionIndex;
                HindsightSettings.Save();
            }

            int cameraIndex = Mathf.Clamp((int)prefs.captureCamera, 0, CaptureCameraLabels.Length - 1);
            EditorGUI.BeginChangeCheck();
            cameraIndex = EditorGUILayout.Popup(new GUIContent("Capture Camera",
                "Scene View keeps the current angle. Top Down, Front and Side are orthographic and centered on the Scene View pivot."),
                cameraIndex, CaptureCameraLabels);
            if (EditorGUI.EndChangeCheck())
            {
                Undo.RecordObject(prefs, "Change Hindsight Capture Camera");
                prefs.captureCamera = (HindsightCaptureCamera)cameraIndex;
                HindsightSettings.Save();
            }

            GameObject centerPoint = HindsightTimelapseExport.ResolveCenterPoint(prefs.timelapseCenterPointId);
            EditorGUI.BeginChangeCheck();
            GameObject selectedCenterPoint = (GameObject)EditorGUILayout.ObjectField(
                new GUIContent("Center Point (Optional)", "Drag a scene object here. The capture camera will point at its position and follow it during replay."),
                centerPoint, typeof(GameObject), true);
            if (EditorGUI.EndChangeCheck())
            {
                if (HindsightTimelapseExport.TrySetCenterPoint(prefs, selectedCenterPoint, out string centerPointError))
                    HindsightSettings.Save();
                else
                    EditorUtility.DisplayDialog("Cannot set Center Point", centerPointError, "OK");
            }
            if (!string.IsNullOrEmpty(prefs.timelapseCenterPointId) && centerPoint == null)
                EditorGUILayout.HelpBox("The saved Center Point is not loaded. Load its Scene or assign another object.", MessageType.Warning);
            else if (centerPoint != null && string.IsNullOrEmpty(centerPoint.scene.path))
                EditorGUILayout.HelpBox("This Scene is unsaved. Reassign Center Point after saving the Scene because its ID is session-scoped.", MessageType.Info);

            EditorGUILayout.BeginHorizontal();
            EditorGUILayout.PrefixLabel("Output Folder");
            EditorGUI.BeginChangeCheck();
            string outputFolder = EditorGUILayout.DelayedTextField(prefs.timelapseOutputFolder);
            bool outputFolderEdited = EditorGUI.EndChangeCheck();
            if (outputFolderEdited)
            {
                Undo.RecordObject(prefs, "Change Hindsight Timelapse Folder");
                prefs.timelapseOutputFolder = outputFolder;
                HindsightSettings.Save();
            }
            if (GUILayout.Button("…", GUILayout.Width(28)))
            {
                string projectRoot = Directory.GetParent(Application.dataPath).FullName;
                string initialFolder = Path.Combine(projectRoot, prefs.timelapseOutputFolder.Replace('/', Path.DirectorySeparatorChar));
                if (!Directory.Exists(initialFolder)) initialFolder = Application.dataPath;
                string selected = EditorUtility.OpenFolderPanel("Choose Hindsight Timelapse Folder", initialFolder, string.Empty);
                if (!string.IsNullOrEmpty(selected))
                {
                    if (HindsightTimelapseExport.TrySetOutputFolder(selected, out string relativeFolder))
                    {
                        Undo.RecordObject(prefs, "Set Hindsight Timelapse Folder");
                        prefs.timelapseOutputFolder = relativeFolder;
                        HindsightSettings.Save();
                    }
                    else EditorUtility.DisplayDialog("Choose a folder in Assets", "Hindsight exports into this Unity project's Assets folder so the output is easy to find and remains project-contained.", "OK");
                }
            }
            EditorGUILayout.EndHorizontal();

            EditorGUILayout.BeginHorizontal();
            GUILayout.FlexibleSpace();
            if (HindsightTimelapseExport.IsRunning)
            {
                EditorGUILayout.LabelField(HindsightTimelapseExport.Status ?? "Capturing...", EditorStyles.miniLabel);
                if (GUILayout.Button("Cancel", GUILayout.Width(72), GUILayout.Height(24))) HindsightTimelapseExport.Cancel();
            }
            else if (GUILayout.Button("Capture Timelapse", GUILayout.Width(150), GUILayout.Height(26)))
                HindsightTimelapseExport.Start();
            EditorGUILayout.EndHorizontal();
            if (!HindsightTimelapseExport.IsRunning && !string.IsNullOrEmpty(HindsightTimelapseExport.Status))
                EditorGUILayout.LabelField(HindsightTimelapseExport.Status, EditorStyles.miniLabel, GUILayout.MinHeight(18));
        }

        private void DrawClearTimeline()
        {
            Scene scene = EditorSceneManager.GetActiveScene();
            if (!scene.IsValid() || !scene.isLoaded)
            {
                EditorGUILayout.HelpBox("Open a Scene to view or clear its timeline.", MessageType.Info);
                return;
            }

            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int recordCount;
            try
            {
                using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                    recordCount = history.Count;
            }
            catch (Exception exception)
            {
                EditorGUILayout.HelpBox("Could not read this Scene's history: " + exception.Message, MessageType.Error);
                return;
            }

            EditorGUILayout.LabelField("Active Scene", scene.name);
            EditorGUILayout.LabelField("Captured Changes", recordCount.ToString("N0"));
            HindsightPreferences prefs = HindsightSettings.Preferences;
            int keepLastSteps = prefs.keepLastTimelineSteps;
            if (keepLastSteps <= 0)
            {
                if (keepLastSteps != -1)
                {
                    Undo.RecordObject(prefs, "Set Hindsight Timeline Retention Default");
                    prefs.keepLastTimelineSteps = -1;
                    HindsightSettings.Save();
                }
                keepLastSteps = -1;
            }
            EditorGUI.BeginChangeCheck();
            int requestedKeepLastSteps = EditorGUILayout.IntField(
                new GUIContent("Keep Last Steps (optional)", "-1 clears the complete timeline. A positive number keeps that many newest steps."),
                keepLastSteps);
            if (EditorGUI.EndChangeCheck())
            {
                keepLastSteps = requestedKeepLastSteps > 0 ? requestedKeepLastSteps : -1;
                Undo.RecordObject(prefs, "Change Hindsight Timeline Retention");
                prefs.keepLastTimelineSteps = keepLastSteps;
                HindsightSettings.Save();
            }

            int retainedSteps = keepLastSteps > 0 ? Mathf.Min(keepLastSteps, recordCount) : 0;
            int stepsToClear = recordCount - retainedSteps;
            string retentionText = keepLastSteps > 0
                ? "The newest " + FormatStepCount(retainedSteps) + " will be kept, and so will every step from where the Scene is now and every other branch; older Hindsight timeline steps of this branch will be cleared."
                : "All Hindsight timeline steps for this Scene, on every branch, will be cleared.";
            EditorGUILayout.HelpBox(retentionText + " The Scene, its objects, edits, and current progress will not be changed. Other Scenes' timelines are kept.", MessageType.Info);

            bool captureError = prefs.recordingEnabled && HindsightSceneCapture.LastError != null;
            string buttonLabel = keepLastSteps > 0
                ? "Clear Recorded Timeline (" + FormatStepCount(retainedSteps) + ")"
                : "Clear Recorded Timeline";
            string buttonTooltip = keepLastSteps > 0
                ? "Clear older timeline steps and keep the newest " + FormatStepCount(retainedSteps) + "."
                : "Clear all Hindsight timeline steps for the active Scene.";
            using (new EditorGUI.DisabledScope(stepsToClear == 0 || captureError))
            {
                if (GUILayout.Button(new GUIContent(buttonLabel, buttonTooltip), GUILayout.Height(26))
                    && EditorUtility.DisplayDialog("Clear Scene Timeline?",
                        retentionText + " This affects only Hindsight's timeline data for '" + scene.name
                        + "'. The Scene itself and its current progress will not be changed.",
                        "Clear Timeline", "Cancel"))
                {
                    try
                    {
                        int cleared = HindsightSceneCapture.ClearSceneHistory(sceneId, keepLastSteps);
                        string result = keepLastSteps > 0
                            ? FormatStepCount(cleared) + " cleared from this branch."
                            : "All Hindsight timeline steps were cleared.";
                        EditorUtility.DisplayDialog("Timeline Cleared", result + " The Scene and its current progress were not changed.", "OK");
                    }
                    catch (Exception exception)
                    {
                        EditorUtility.DisplayDialog("Could Not Clear Timeline", exception.Message, "OK");
                    }
                }
            }
            if (captureError)
                EditorGUILayout.HelpBox("Resolve the capture error before clearing history: " + HindsightSceneCapture.LastError.Message, MessageType.Error);
        }

        private static string FormatStepCount(int count) => count.ToString("N0") + (count == 1 ? " step" : " steps");
    }
}
