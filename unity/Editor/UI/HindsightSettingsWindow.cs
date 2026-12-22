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
        private static readonly string[] TimelapseCodecLabels = { "H.265 (smaller)", "AV1 (smallest; not every player can play it)", "H.264 (plays everywhere; default)" };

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
                EditorGUILayout.HelpBox("Hindsight's default settings are missing (Hindsight/Prefs/DefaultPreferences.asset). Reinstall the package.", MessageType.Warning);
                return;
            }

            scroll = EditorGUILayout.BeginScrollView(scroll);
            EditorGUILayout.Space(6);
            showPreferencesSetup = DrawSectionFoldout(showPreferencesSetup, "General");
            if (showPreferencesSetup) DrawPreferences(prefs);

            EditorGUILayout.Space(4);
            showTimelineExport = DrawSectionFoldout(showTimelineExport, "Time lapse");
            if (showTimelineExport) DrawTimelineExport(prefs);

            EditorGUILayout.Space(4);
            showClearTimeline = DrawSectionFoldout(showClearTimeline, "Clear history");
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
                EditorGUILayout.LabelField("Recording", "Paused");
            else if (HindsightSceneCapture.LastError != null)
                EditorGUILayout.HelpBox("Recording stopped after an error, so new changes aren't recorded: " + HindsightSceneCapture.LastError.Message, MessageType.Error);
            else
                EditorGUILayout.LabelField("Recording", HindsightSceneCapture.IsRecording
                    ? "On" : "Starts when a scene is open in Edit Mode");
            if (HindsightSceneCapture.IsRecording)
                EditorGUILayout.LabelField("Steps, all scenes", HindsightSceneCapture.RecordCount.ToString("N0"));

            using (var serialized = new SerializedObject(prefs))
            {
                serialized.Update();
                EditorGUILayout.PropertyField(serialized.FindProperty("recordingEnabled"), HindsightSettings.RecordLabel);
                foreach (string filter in new[] { "leaveOutTags", "leaveOutLayers", "leaveOutNames", "leaveOutComponents", "leaveOutFolders" })
                    EditorGUILayout.PropertyField(serialized.FindProperty(filter)); // #271
                EditorGUILayout.PropertyField(serialized.FindProperty("showTimeline"), new GUIContent("Show timeline"));
                EditorGUILayout.PropertyField(serialized.FindProperty("showPosition"), new GUIContent("Show current step"));
                if (serialized.ApplyModifiedProperties()) HindsightSettings.Save();
            }

            EditorGUILayout.Space(4);
            showPerformance = EditorGUILayout.Foldout(showPerformance, "Performance", true);
            if (showPerformance)
            {
                EditorGUI.BeginChangeCheck();
                int batchSize = EditorGUILayout.IntSlider(new GUIContent("Drag speed",
                    "How much history is applied in each Editor update while you drag. Higher gets there sooner; lower keeps the Editor smoother."),
                    Mathf.Clamp(prefs.previewOperationsPerUpdate, 16, 4096), 16, 4096);
                if (EditorGUI.EndChangeCheck())
                {
                    Undo.RecordObject(prefs, "Change Hindsight drag speed");
                    prefs.previewOperationsPerUpdate = batchSize;
                    HindsightSettings.Save();
                }

                EditorGUI.BeginChangeCheck();
                int rootsPerUpdate = EditorGUILayout.IntSlider(new GUIContent("Preview loading speed",
                    "How many top-level objects are copied in each Editor update when a preview opens. Higher opens sooner; lower keeps the Editor smoother."),
                    Mathf.Clamp(prefs.previewRootsPerUpdate, 1, 128), 1, 128);
                if (EditorGUI.EndChangeCheck())
                {
                    Undo.RecordObject(prefs, "Change Hindsight preview loading speed");
                    prefs.previewRootsPerUpdate = rootsPerUpdate;
                    HindsightSettings.Save();
                }
            }

            EditorGUILayout.Space(4);
            showColours = EditorGUILayout.Foldout(showColours, "Colours", true);
            if (showColours)
            {
                if (prefs.colours == null) EditorGUILayout.HelpBox("Hindsight's colours are missing, so the timeline uses its built-in ones. Reinstall the package.", MessageType.Warning);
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
                Undo.RecordObject(prefs, "Change Hindsight time lapse format");
                prefs.timelapseFormat = (HindsightTimelapseFormat)formatIndex;
                HindsightSettings.Save();
            }
            if (prefs.timelapseFormat == HindsightTimelapseFormat.MP4)
            {
                EditorGUI.BeginChangeCheck();
                int codec = EditorGUILayout.Popup(new GUIContent("Codec", "H.265 and AV1 need ffmpeg on PATH. Without it the video is H.264."),
                    (int)prefs.timelapseCodec, TimelapseCodecLabels);
                if (EditorGUI.EndChangeCheck())
                {
                    Undo.RecordObject(prefs, "Change Hindsight time lapse codec");
                    prefs.timelapseCodec = (HindsightVideoCodec)codec;
                    HindsightSettings.Save();
                }
            }
            if (prefs.timelapseFormat == HindsightTimelapseFormat.GIF)
                EditorGUILayout.HelpBox("A GIF has 256 colours and loops. It can be much larger and slower to make than an MP4.", MessageType.Info);

            EditorGUI.BeginChangeCheck();
            int frameCount = EditorGUILayout.IntSlider(new GUIContent("Most frames",
                "Every step gets a frame up to this number. A longer history uses evenly spaced steps, so some steps aren't shown."),
                Mathf.Clamp(prefs.timelapseFrameCount, 2, HindsightPreferences.MaxTimelapseFrames), 2, HindsightPreferences.MaxTimelapseFrames);
            if (EditorGUI.EndChangeCheck())
            {
                Undo.RecordObject(prefs, "Change Hindsight time lapse frames");
                prefs.timelapseFrameCount = frameCount;
                HindsightSettings.Save();
            }

            int resolutionIndex = Mathf.Clamp((int)prefs.timelapseResolution, 0, TimelapseResolutionLabels.Length - 1);
            EditorGUI.BeginChangeCheck();
            resolutionIndex = EditorGUILayout.Popup(new GUIContent("Resolution", "The picture size of the MP4 or GIF."),
                resolutionIndex, TimelapseResolutionLabels);
            if (EditorGUI.EndChangeCheck())
            {
                Undo.RecordObject(prefs, "Change Hindsight time lapse resolution");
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
            EditorGUILayout.PrefixLabel("Output folder");
            EditorGUI.BeginChangeCheck();
            string outputFolder = EditorGUILayout.DelayedTextField(prefs.timelapseOutputFolder);
            bool outputFolderEdited = EditorGUI.EndChangeCheck();
            if (outputFolderEdited)
            {
                Undo.RecordObject(prefs, "Change Hindsight time lapse folder");
                prefs.timelapseOutputFolder = outputFolder;
                HindsightSettings.Save();
            }
            if (GUILayout.Button("…", GUILayout.Width(28)))
            {
                string projectRoot = Directory.GetParent(Application.dataPath).FullName;
                string initialFolder = Path.Combine(projectRoot, prefs.timelapseOutputFolder.Replace('/', Path.DirectorySeparatorChar));
                if (!Directory.Exists(initialFolder)) initialFolder = Application.dataPath;
                string selected = EditorUtility.OpenFolderPanel("Choose the time lapse folder", initialFolder, string.Empty);
                if (!string.IsNullOrEmpty(selected))
                {
                    if (HindsightTimelapseExport.TrySetOutputFolder(selected, out string relativeFolder))
                    {
                        Undo.RecordObject(prefs, "Change Hindsight time lapse folder");
                        prefs.timelapseOutputFolder = relativeFolder;
                        HindsightSettings.Save();
                    }
                    else EditorUtility.DisplayDialog("Choose a folder in Assets", "Time lapses are saved inside this project's Assets folder. Choose a folder there.", "OK");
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
            else if (GUILayout.Button("Create time lapse", GUILayout.Width(150), GUILayout.Height(26)))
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
                EditorGUILayout.HelpBox("Open a scene to clear its history.", MessageType.Info);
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
                EditorGUILayout.HelpBox("This scene's history can't be read: " + exception.Message, MessageType.Error);
                return;
            }

            EditorGUILayout.LabelField("Active scene", scene.name);
            EditorGUILayout.LabelField("Steps", recordCount.ToString("N0"));
            HindsightPreferences prefs = HindsightSettings.Preferences;
            int keepLastSteps = prefs.keepLastTimelineSteps;
            if (keepLastSteps <= 0)
            {
                if (keepLastSteps != -1)
                {
                    Undo.RecordObject(prefs, "Change Hindsight steps to keep");
                    prefs.keepLastTimelineSteps = -1;
                    HindsightSettings.Save();
                }
                keepLastSteps = -1;
            }
            EditorGUI.BeginChangeCheck();
            int requestedKeepLastSteps = EditorGUILayout.IntField(
                new GUIContent("Newest steps to keep", "-1 deletes the whole history. A higher number keeps that many of the newest steps and deletes the older ones."),
                keepLastSteps);
            if (EditorGUI.EndChangeCheck())
            {
                keepLastSteps = requestedKeepLastSteps > 0 ? requestedKeepLastSteps : -1;
                Undo.RecordObject(prefs, "Change Hindsight steps to keep");
                prefs.keepLastTimelineSteps = keepLastSteps;
                HindsightSettings.Save();
            }

            int retainedSteps = keepLastSteps > 0 ? Mathf.Min(keepLastSteps, recordCount) : 0;
            int stepsToClear = recordCount - retainedSteps;
            string retentionText = keepLastSteps > 0
                ? "This deletes the older steps of this branch. The newest " + FormatStepCount(retainedSteps) + " stay, and so do every step from where the scene is now and the other branches."
                : "This deletes this scene's whole history, with every branch.";
            EditorGUILayout.HelpBox(retentionText + " The scene stays as it is now, and other scenes keep their history. This can't be undone.", MessageType.Info);

            bool captureError = prefs.recordingEnabled && HindsightSceneCapture.LastError != null;
            string buttonLabel = keepLastSteps > 0
                ? "Clear history (keep " + FormatStepCount(retainedSteps) + ")"
                : "Clear history";
            string buttonTooltip = keepLastSteps > 0
                ? "Delete the older steps and keep the newest " + FormatStepCount(retainedSteps) + "."
                : "Delete the active scene's whole history.";
            using (new EditorGUI.DisabledScope(stepsToClear == 0 || captureError))
            {
                if (GUILayout.Button(new GUIContent(buttonLabel, buttonTooltip), GUILayout.Height(26))
                    && EditorUtility.DisplayDialog("Clear history?",
                        retentionText + " The scene '" + scene.name
                        + "' stays as it is now, and other scenes keep their history."
                        + (keepLastSteps > 0 ? "" : " Copies of this history named \"(yours)\" are deleted too.") + " This can't be undone.",
                        "Clear history", "Cancel"))
                {
                    try
                    {
                        int cleared = HindsightSceneCapture.ClearSceneHistory(sceneId, keepLastSteps);
                        string result = keepLastSteps > 0
                            ? FormatStepCount(cleared) + " deleted from this branch."
                            : "This scene's history was deleted.";
                        EditorUtility.DisplayDialog("History cleared", result + " The scene wasn't changed.", "OK");
                    }
                    catch (Exception exception)
                    {
                        EditorUtility.DisplayDialog("Couldn't clear the history", exception.Message, "OK");
                    }
                }
            }
            if (captureError)
                EditorGUILayout.HelpBox("Recording stopped after an error, so the history can't be cleared yet: " + HindsightSceneCapture.LastError.Message, MessageType.Error);
        }

        private static string FormatStepCount(int count) => count.ToString("N0") + (count == 1 ? " step" : " steps");
    }
}
