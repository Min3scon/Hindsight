using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>What Hindsight leaves out (#271; Blender's Record this object and Collection Filtering): an object switched
    /// off in its Inspector's Hindsight panel, and objects whose tag, layer, name or component type a filter in the
    /// settings names, each with everything below it; and assets in a left-out folder. A left-out object makes no step
    /// and jumps leave it alone. Its history is kept, and when it is included again what changed meanwhile becomes one
    /// step (<see cref="HindsightSceneCapture.ChangesWhileExcluded"/>). Kept in the settings file, as #176 keeps them.</summary>
    [InitializeOnLoad]
    public static class HindsightRecordFilter
    {
        private static bool built, any;
        private static readonly HashSet<string> tags = new HashSet<string>(StringComparer.Ordinal);
        private static readonly HashSet<string> objects = new HashSet<string>(StringComparer.Ordinal);
        private static readonly List<Type> components = new List<Type>();
        private static readonly List<string> folders = new List<string>();
        private static int layers;
        private static Regex names;

        static HindsightRecordFilter()
        {
            HindsightSettings.Changed += () =>
            {
                built = false;
                HindsightSceneCapture.IncludeAgain();
            };
        }

        /// <summary>The object's own Record switch: on unless switched off in its Inspector's Hindsight panel.</summary>
        public static bool Records(GameObject gameObject)
            => !HindsightSettings.Preferences.leftOutObjects.Contains(HindsightSceneCapture.GetObjectIdForHistory(gameObject));

        /// <summary>Switches the object's recording on or off (one Undo step); on again records what changed meanwhile.</summary>
        public static void SetRecorded(GameObject gameObject, bool record)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            string id = HindsightSceneCapture.GetObjectIdForHistory(gameObject);
            if (record != prefs.leftOutObjects.Contains(id)) return;
            Undo.RecordObject(prefs, record ? "Record " + gameObject.name : "Leave out " + gameObject.name);
            if (record) prefs.leftOutObjects.Remove(id);
            else prefs.leftOutObjects.Add(id);
            HindsightSettings.Save();
        }

        /// <summary>The object is left out: it or an object above it is switched off or matches a filter.</summary>
        public static bool Excludes(GameObject gameObject)
        {
            if (!built) Build();
            if (!any) return false;
            for (Transform t = gameObject.transform; t != null; t = t.parent)
            {
                GameObject g = t.gameObject;
                if ((layers & (1 << g.layer)) != 0) return true;
                if (tags.Count > 0 && tags.Contains(g.tag)) return true;
                if (names != null && names.IsMatch(g.name)) return true;
                foreach (Type type in components) if (g.TryGetComponent(type, out _)) return true;
                if (objects.Count > 0 && objects.Contains(HindsightSceneCapture.IdOf(g))) return true;
            }
            return false;
        }

        /// <summary>The asset (a project path) is in a left-out folder.</summary>
        public static bool ExcludesAsset(string path)
        {
            if (!built) Build();
            foreach (string folder in folders)
                if (path.StartsWith(folder, StringComparison.Ordinal) && path.Length > folder.Length && path[folder.Length] == '/') return true;
            return false;
        }

        private static void Build()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            tags.Clear();
            objects.Clear();
            components.Clear();
            folders.Clear();
            foreach (string tag in prefs.leaveOutTags) if (!string.IsNullOrWhiteSpace(tag)) tags.Add(tag.Trim());
            objects.UnionWith(prefs.leftOutObjects);
            layers = prefs.leaveOutLayers.value;
            var patterns = new List<string>();
            foreach (string name in prefs.leaveOutNames)
                if (!string.IsNullOrWhiteSpace(name)) patterns.Add(Regex.Escape(name.Trim()).Replace(@"\*", ".*").Replace(@"\?", "."));
            names = patterns.Count > 0
                ? new Regex("^(?:" + string.Join("|", patterns) + ")$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)
                : null;
            foreach (string name in prefs.leaveOutComponents)
            {
                if (string.IsNullOrWhiteSpace(name)) continue;
                string wanted = name.Trim();
                foreach (Type type in TypeCache.GetTypesDerivedFrom<Component>())
                    if (type.Name == wanted || type.FullName == wanted) components.Add(type);
            }
            foreach (string folder in prefs.leaveOutFolders)
                if (!string.IsNullOrWhiteSpace(folder)) folders.Add(folder.Trim().TrimEnd('/'));
            any = tags.Count > 0 || objects.Count > 0 || layers != 0 || names != null || components.Count > 0;
            built = true;
        }
    }
}
