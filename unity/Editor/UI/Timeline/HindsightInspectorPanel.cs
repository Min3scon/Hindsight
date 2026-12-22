using System.Collections.Generic;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace Hindsight.Editor.Timeline
{
    /// <summary>The Hindsight panel under a scene object's Inspector header (Blender's Undo History panel): where the
    /// object is in its own history and the step it shows, or why it has none, with the step buttons and a way to the
    /// timeline. It reads the timeline's source through the same view model, so it says what the timeline says.</summary>
    [InitializeOnLoad]
    public static class HindsightInspectorPanel
    {
        public const string OpenTimeline = "Timeline";
        public static readonly GUIContent RecordThis = new GUIContent("Record this object",
            "Turn off to stop recording this object and everything below it. Jumps then leave them alone, and their history is kept. Turned on again, what changed in between is recorded as one step.");
        public const string LeftOutByFilter = "Not recorded: this object or one above it is switched off, or matches a filter in Hindsight Settings.";
        private static TimelineViewModel vm;
        private static UnityEditor.Editor shownIn;
        private static SessionId shownId;

        static HindsightInspectorPanel()
        {
            UnityEditor.Editor.finishedDefaultHeaderGUI += OnHeaderGUI;
            TimelineSources.CurrentChanged += Reset;
        }

        /// <summary>The panel is on the Inspector of one object in an open Scene.</summary>
        public static bool ShowsFor(Object target)
            => target is GameObject go && !EditorUtility.IsPersistent(go) && go.scene.IsValid() && !EditorSceneManager.IsPreviewScene(go.scene);

        /// <summary>What the panel says: the view model's messages, then the step line and the step it shows
        /// (<see cref="MessageType.None"/> for plain lines).</summary>
        public static List<(MessageType, string)> Lines(TimelineViewModel model)
        {
            var lines = new List<(MessageType, string)>();
            foreach (TimelineMessage message in model.Messages) lines.Add((Type(message.Kind), message.Text));
            if (!model.ShowTrack) return lines;
            lines.Add((MessageType.None, model.StepLine));
            foreach (StepRow row in model.StepRows(0)) lines.Add((MessageType.None, row.Text));
            return lines;
        }

        private static MessageType Type(TimelineMessageKind kind)
            => kind == TimelineMessageKind.Error ? MessageType.Error : kind == TimelineMessageKind.Warning ? MessageType.Warning : MessageType.Info;

        private static void OnHeaderGUI(UnityEditor.Editor editor)
        {
            if (editor.targets.Length != 1 || !ShowsFor(editor.target)) return;
            var go = (GameObject)editor.target;
            if (vm == null)
            {
                vm = new TimelineViewModel(TimelineSources.Current);
                vm.Changed += () => { if (shownIn != null) shownIn.Repaint(); };
                shownId = default;
            }
            shownIn = editor;
            HindsightPreferences prefs = HindsightSettings.Preferences;
            vm.RecordingEnabled = prefs == null || prefs.recordingEnabled;
            if (shownId != SessionId.Of(go))
            {
                shownId = SessionId.Of(go);
                vm.SelectObject(HindsightSceneCapture.GetObjectIdForHistory(go), go.name);
            }

            EditorGUILayout.BeginVertical(EditorStyles.helpBox);
            EditorGUILayout.LabelField("Hindsight", EditorStyles.boldLabel);
            bool record = HindsightRecordFilter.Records(go);
            if (EditorGUILayout.ToggleLeft(RecordThis, record) != record) HindsightRecordFilter.SetRecorded(go, !record);
            else if (record && HindsightRecordFilter.Excludes(go)) EditorGUILayout.HelpBox(LeftOutByFilter, MessageType.Info);
            foreach ((MessageType type, string text) in Lines(vm))
            {
                if (type == MessageType.None) EditorGUILayout.LabelField(text);
                else EditorGUILayout.HelpBox(text, type);
            }
            using (new EditorGUILayout.HorizontalScope())
            {
                using (new EditorGUI.DisabledScope(!vm.CanStepBack))
                    if (GUILayout.Button(TimelineTexts.StepBack)) vm.StepBack();
                using (new EditorGUI.DisabledScope(!vm.CanStepForward))
                    if (GUILayout.Button(TimelineTexts.StepForward)) vm.StepForward();
                if (GUILayout.Button(OpenTimeline)) HindsightTimelineWindow.Open();
            }
            EditorGUILayout.EndVertical();
        }

        private static void Reset()
        {
            vm?.Dispose();
            vm = null;
            shownIn = null;
        }
    }
}
