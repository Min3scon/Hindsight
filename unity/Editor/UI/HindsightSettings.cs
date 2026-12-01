using System;
using UnityEditor;

namespace Hindsight.Editor
{
    [InitializeOnLoad]
    public static class HindsightSettings
    {
        public const string PreferencesPath = "Assets/Plugins/Hindsight/Prefs/DefaultPreferences.asset";
        private static HindsightPreferences preferences;
        public static event Action Changed;
        public static HindsightPreferences Preferences
        {
            get
            {
                if (preferences == null) preferences = AssetDatabase.LoadAssetAtPath<HindsightPreferences>(PreferencesPath);
                return preferences;
            }
        }

        static HindsightSettings()
        {
            Undo.undoRedoPerformed += OnUndoRedo;
            EditorApplication.projectChanged += NotifyChanged;
        }

        public static void Save()
        {
            var prefs = Preferences;
            if (prefs == null) return;
            AssetDatabase.SaveAssetIfDirty(prefs);
            if (prefs.colours != null) AssetDatabase.SaveAssetIfDirty(prefs.colours);
            NotifyChanged();
        }

        private static void OnUndoRedo()
        {
            EditorApplication.delayCall -= Save;
            EditorApplication.delayCall += Save;
        }

        private static void NotifyChanged()
        {
            Changed?.Invoke();
            SceneView.RepaintAll();
        }
    }
}
