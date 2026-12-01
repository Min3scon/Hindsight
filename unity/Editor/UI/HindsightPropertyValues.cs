using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>Reads every serialized value of one object or component, one entry per value, keyed by its
    /// property path. Values are exact strings (floats round-trip), so equal strings mean equal values and a
    /// different string is a real change. Object references hold the instance ID until they are recorded.</summary>
    internal static class HindsightPropertyValues
    {
        public const string GameObjectKey = "UnityEngine.GameObject";

        // Top-level properties kept elsewhere (hierarchy and component list in the object state) or that are
        // bookkeeping rather than something the user set.
        private static readonly HashSet<string> Skipped = new HashSet<string>(StringComparer.Ordinal)
        {
            "m_ObjectHideFlags", "m_CorrespondingSourceObject", "m_PrefabInstance", "m_PrefabAsset",
            "m_GameObject", "m_Component", "m_Children", "m_Father", "m_RootOrder", "m_LocalEulerAnglesHint",
            "m_EditorHideFlags", "m_EditorClassIdentifier"
        };

        public static Dictionary<string, string> Read(UnityEngine.Object target)
        {
            var values = new Dictionary<string, string>(StringComparer.Ordinal);
            using (var serialized = new SerializedObject(target))
            {
                SerializedProperty property = serialized.GetIterator();
                bool enter = true;
                while (property.Next(enter))
                {
                    enter = false;
                    if (property.depth == 0 && Skipped.Contains(property.name)) continue;
                    string value = ValueOf(property, out enter);
                    if (value != null) values[property.propertyPath] = value;
                }
            }
            return values;
        }

        /// <summary>The value a property had before a change, from Unity's record of the change, in the
        /// format <see cref="Read"/> uses. False when the path or its type isn't one Read records.</summary>
        public static bool TryReadPrevious(SerializedObject serialized, PropertyModification previous, out string value)
        {
            value = null;
            SerializedProperty property = serialized.FindProperty(previous.propertyPath);
            if (property == null) return false;
            string text = previous.value ?? string.Empty;
            switch (property.propertyType)
            {
                case SerializedPropertyType.ObjectReference:
                    value = Reference(previous.objectReference);
                    return true;
                case SerializedPropertyType.Boolean:
                    value = text == "1" || string.Equals(text, "true", StringComparison.OrdinalIgnoreCase) ? "1" : "0";
                    return true;
                case SerializedPropertyType.String:
                    value = text;
                    return true;
                case SerializedPropertyType.Float:
                    if (property.type == "double")
                    {
                        if (!double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out double d)) return false;
                        value = d.ToString("R", CultureInfo.InvariantCulture);
                    }
                    else
                    {
                        if (!float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out float f)) return false;
                        value = f.ToString("R", CultureInfo.InvariantCulture);
                    }
                    return true;
                case SerializedPropertyType.Integer:
                case SerializedPropertyType.Enum:
                case SerializedPropertyType.ArraySize:
                case SerializedPropertyType.LayerMask:
                case SerializedPropertyType.Character:
                    if (!long.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out long l)) return false;
                    value = l.ToString(CultureInfo.InvariantCulture);
                    return true;
                default:
                    return false;
            }
        }

        private static string ValueOf(SerializedProperty property, out bool enterChildren)
        {
            enterChildren = false;
            switch (property.propertyType)
            {
                case SerializedPropertyType.String: return property.stringValue;
                case SerializedPropertyType.Boolean: return property.boolValue ? "1" : "0";
                case SerializedPropertyType.Float:
                    return property.type == "double"
                        ? property.doubleValue.ToString("R", CultureInfo.InvariantCulture)
                        : property.floatValue.ToString("R", CultureInfo.InvariantCulture);
                case SerializedPropertyType.Integer:
                case SerializedPropertyType.Enum:
                case SerializedPropertyType.ArraySize:
                case SerializedPropertyType.LayerMask:
                case SerializedPropertyType.Character:
                    return property.longValue.ToString(CultureInfo.InvariantCulture);
                case SerializedPropertyType.ObjectReference:
                    return "ref:" + property.objectReferenceInstanceIDValue.ToString(CultureInfo.InvariantCulture);
                case SerializedPropertyType.ManagedReference:
                    enterChildren = property.hasChildren;
                    return "type:" + property.managedReferenceFullTypename;
                default:
                    // Vectors, colours, quaternions, rects, bounds, arrays and nested structs: their parts.
                    enterChildren = property.hasChildren;
                    return null;
            }
        }

        private static string Reference(UnityEngine.Object target)
            => "ref:" + (ReferenceEquals(target, null) ? 0 : target.GetInstanceID()).ToString(CultureInfo.InvariantCulture);

        public static bool IsReference(string value) => value != null && value.StartsWith("ref:", StringComparison.Ordinal);

        /// <summary>The recorded form of a value: references become stable IDs (asset GUID and file ID, or the
        /// scene object's history ID) with the target's name; other values stay as they are.</summary>
        public static string ForHistory(string value, Func<GameObject, string> sceneObjectId)
        {
            if (!IsReference(value)) return value ?? string.Empty;
            if (!int.TryParse(value.Substring(4), NumberStyles.Integer, CultureInfo.InvariantCulture, out int id) || id == 0) return "null";
            UnityEngine.Object target = EditorUtility.InstanceIDToObject(id);
            if (target == null) return "missing";
            if (EditorUtility.IsPersistent(target) && AssetDatabase.TryGetGUIDAndLocalFileIdentifier(target, out string guid, out long fileId))
                return "asset:" + guid + ":" + fileId.ToString(CultureInfo.InvariantCulture) + ":" + target.name;
            GameObject owner = target as GameObject ?? (target as Component)?.gameObject;
            if (owner != null && owner.scene.IsValid())
                return "scene:" + sceneObjectId(owner) + (target is Component ? "/" + target.GetType().FullName : string.Empty);
            return "object:" + target.name;
        }
    }
}
