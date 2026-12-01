using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>Edit > Preferences > Hindsight: the Record choice where Unity users look for settings. It edits the
    /// same settings as Window > Hindsight Settings, kept for this project in <see cref="HindsightSettings.StorePath"/>.</summary>
    public static class HindsightSettingsProvider
    {
        [SettingsProvider]
        public static SettingsProvider Create()
        {
            return new SettingsProvider("Preferences/Hindsight", SettingsScope.User,
                new[] { "Hindsight", "Record Everything", "Record", "History", "Timeline", "Timelapse" })
            {
                guiHandler = _ => Draw()
            };
        }

        private static void Draw()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            using (var serialized = new SerializedObject(prefs))
            {
                serialized.Update();
                EditorGUILayout.PropertyField(serialized.FindProperty("recordingEnabled"), HindsightSettings.RecordLabel);
                EditorGUILayout.PropertyField(serialized.FindProperty("showTimeline"), new GUIContent("Show Timeline"));
                EditorGUILayout.PropertyField(serialized.FindProperty("showPosition"), new GUIContent("Show Position"));
                if (serialized.ApplyModifiedProperties()) HindsightSettings.Save();
            }
            EditorGUILayout.Space(4);
            EditorGUILayout.LabelField("Kept for this project in " + HindsightSettings.StorePath + ".", EditorStyles.miniLabel);
            if (GUILayout.Button("Open Hindsight Settings", GUILayout.Width(180))) HindsightSettingsWindow.Open();
        }
    }
}
