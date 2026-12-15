using System;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>The first-run notice (Blender's status-bar line): the first time Hindsight runs in a project, one line
    /// in the Scene View for 12 seconds and in the Console.</summary>
    [InitializeOnLoad]
    public static class HindsightWelcome
    {
        public const string Text = "Hindsight is on. Open Window > Hindsight > Timeline, or change something in the Scene.";
        public const double Seconds = 12;

        static HindsightWelcome()
        {
            EditorApplication.delayCall += () =>
            {
                if (ShowOnce(HindsightSettings.Preferences, Show)) HindsightSettings.Save();
            };
        }

        /// <summary>Shows the notice unless this project's settings say it was; true when it was shown now.</summary>
        public static bool ShowOnce(HindsightPreferences prefs, Action<string> show)
        {
            if (prefs == null || prefs.welcomed) return false;
            prefs.welcomed = true;
            show(Text);
            return true;
        }

        private static void Show(string text)
        {
            Debug.Log(text);
            SceneView view = SceneView.lastActiveSceneView;
            if (view != null) view.ShowNotification(new GUIContent(text), Seconds);
        }
    }
}
