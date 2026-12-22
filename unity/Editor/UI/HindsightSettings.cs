using System;
using System.IO;
using UnityEditor;
using UnityEditorInternal;
using UnityEngine;
using Object = UnityEngine.Object;

namespace Hindsight.Editor
{
    [InitializeOnLoad]
    public static class HindsightSettings
    {
        /// <summary>Where this project's Hindsight settings are kept, for this user. Not in the package:
        /// a package installed from git is read-only, and an update would replace the choice.</summary>
        public const string StorePath = "UserSettings/Hindsight/Settings.asset";
        // The shipped defaults, and in projects that imported the old .unitypackage the editable asset whose
        // values a fresh store starts from. Found by its .meta GUID, so Packages/com.hindsight works too.
        public static string PreferencesPath => AssetDatabase.GUIDToAssetPath("3501c3359d82474cb54ca6347086ba0f");
        /// <summary>The Record choice's label, the same in the settings window and in Preferences.</summary>
        public static GUIContent RecordLabel => new GUIContent("Record everything",
            "Record changes to your scenes while you edit, not in Play Mode. On by default. Saved in " + StorePath + ", so updating Hindsight keeps your choice.");
        private const string LiveName = "Hindsight Settings (live)";
        private static HindsightPreferences preferences;
        public static event Action Changed;
        public static HindsightPreferences Preferences
        {
            get
            {
                if (preferences == null)
                {
                    preferences = FindLive();
                    if (preferences != null) HindsightSettingsStore.Prepare(preferences);   // an older version may have made it, greyed out (#431)
                    else preferences = HindsightSettingsStore.Load(StorePath, AssetDatabase.LoadAssetAtPath<HindsightPreferences>(PreferencesPath));
                    preferences.name = LiveName;
                }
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
            HindsightSettingsStore.Save(Preferences, StorePath);
            NotifyChanged();
        }

        // The settings object outlives a domain reload (it is DontSave), so take it back rather than load a
        // second copy: Undo steps recorded before the reload keep pointing at the object that is saved.
        private static HindsightPreferences FindLive()
        {
            foreach (HindsightPreferences prefs in Resources.FindObjectsOfTypeAll<HindsightPreferences>())
                if (prefs.name == LiveName && !EditorUtility.IsPersistent(prefs)) return prefs;
            return null;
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

    /// <summary>Reads and writes the settings file the way ScriptableSingleton does (a serialized file outside
    /// the AssetDatabase), with the colours in the same file.</summary>
    public static class HindsightSettingsStore
    {
        /// <summary>The settings stored at <paramref name="path"/>. With no readable file there, they start as a copy
        /// of <paramref name="seed"/> (an old editable DefaultPreferences asset, or the package's shipped one) or
        /// as the defaults (Record everything on), and are written at once so the choice is kept.</summary>
        public static HindsightPreferences Load(string path, HindsightPreferences seed)
        {
            HindsightPreferences prefs = Read(path);
            if (prefs != null) return prefs;

            prefs = seed != null ? Object.Instantiate(seed) : ScriptableObject.CreateInstance<HindsightPreferences>();
            prefs.colours = seed != null && seed.colours != null ? Object.Instantiate(seed.colours) : null;
            Prepare(prefs);
            try { Save(prefs, path); }
            catch (Exception exception)
            {
                // Recording must not stop because the folder can't be written; the next Save tries again.
                Debug.LogWarning("Hindsight: could not write " + path + ". " + exception.Message);
            }
            return prefs;
        }

        public static void Save(HindsightPreferences prefs, string path)
        {
            if (prefs == null) throw new ArgumentNullException(nameof(prefs));
            string folder = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(folder)) Directory.CreateDirectory(folder);
            Object[] objects = prefs.colours != null ? new Object[] { prefs, prefs.colours } : new Object[] { prefs };
            InternalEditorUtility.SaveToSerializedFileAndForget(objects, path, true);
        }

        private static HindsightPreferences Read(string path)
        {
            if (!File.Exists(path)) return null;
            Object[] objects;
            try { objects = InternalEditorUtility.LoadSerializedFileAndForget(path); }
            catch (Exception exception)
            {
                Debug.LogWarning("Hindsight: could not read " + path + ", starting from the defaults. " + exception.Message);
                return null;
            }

            HindsightPreferences prefs = null;
            HindsightColours colours = null;
            foreach (Object loaded in objects ?? Array.Empty<Object>())
            {
                if (prefs == null && loaded is HindsightPreferences p) prefs = p;
                else if (colours == null && loaded is HindsightColours c) colours = c;
                else if (loaded != null) Object.DestroyImmediate(loaded);
            }
            if (prefs == null)
            {
                if (colours != null) Object.DestroyImmediate(colours);
                Debug.LogWarning("Hindsight: " + path + " holds no settings, starting from the defaults.");
                return null;
            }
            if (prefs.colours == null) prefs.colours = colours;
            else if (colours != null && colours != prefs.colours) Object.DestroyImmediate(colours);
            Prepare(prefs);
            return prefs;
        }

        internal static void Prepare(HindsightPreferences prefs)
        {
            if (prefs.colours == null) prefs.colours = ScriptableObject.CreateInstance<HindsightColours>();
            prefs.name = "Hindsight Settings";
            prefs.colours.name = "Hindsight Colours";
            // HideAndDontSave includes NotEditable, which greys out every setting (#431).
            prefs.hideFlags = prefs.colours.hideFlags = HideFlags.HideAndDontSave & ~HideFlags.NotEditable;
        }
    }
}
