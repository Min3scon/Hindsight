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
        /// <summary>The largest array a jump writes: a crafted size must not make Unity allocate it.</summary>
        internal const int MostArrayElements = 1 << 20;

        // Top-level properties kept elsewhere (hierarchy and component list in the object state) or that are
        // bookkeeping rather than something the user set.
        private static readonly HashSet<string> Skipped = new HashSet<string>(StringComparer.Ordinal)
        {
            "m_ObjectHideFlags", "m_CorrespondingSourceObject", "m_PrefabInstance", "m_PrefabAsset",
            "m_GameObject", "m_Component", "m_Children", "m_Father", "m_RootOrder", "m_LocalEulerAnglesHint",
            "m_EditorHideFlags", "m_EditorClassIdentifier"
        };

        /// <summary>For tests: throws for an object that can't be read.</summary>
        internal static Action<UnityEngine.Object> Fault;

        public static Dictionary<string, string> Read(UnityEngine.Object target)
        {
            Fault?.Invoke(target);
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
                    return "ref:" + SessionId.OfReference(property);
                case SerializedPropertyType.ManagedReference:
                    enterChildren = property.hasChildren;
                    return "type:" + property.managedReferenceFullTypename;
                default:
                    // Vectors, colours, quaternions, rects, bounds, arrays and nested structs: their parts.
                    enterChildren = property.hasChildren;
                    return null;
            }
        }

        /// <summary>Sets one value, in the recorded form <see cref="ForHistory"/> writes, on <paramref name="serialized"/>.
        /// Scene references resolve through <paramref name="sceneObject"/> (a history ID to a GameObject). False when
        /// the path is absent, the value doesn't fit its type or its target can't be found. True with
        /// <paramref name="structural"/> set when the change moves other paths (an array size, a managed reference's type),
        /// so the caller applies before writing them.</summary>
        public static bool TryWrite(SerializedObject serialized, string path, string value, Func<string, GameObject> sceneObject, out bool structural)
        {
            structural = false;
            if (path.EndsWith(".Array.size", StringComparison.Ordinal))
            {
                SerializedProperty array = serialized.FindProperty(path.Substring(0, path.Length - ".Array.size".Length));
                if (array == null || !array.isArray || !int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out int size) || size < 0 || size > MostArrayElements) return false;
                array.arraySize = size;
                return structural = true;
            }
            SerializedProperty property = serialized.FindProperty(path);
            if (property == null || value == null) return false;
            switch (property.propertyType)
            {
                case SerializedPropertyType.String:
                    property.stringValue = value;
                    return true;
                case SerializedPropertyType.Boolean:
                    if (value != "0" && value != "1") return false;
                    property.boolValue = value == "1";
                    return true;
                case SerializedPropertyType.Float:
                    if (!double.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out double d)) return false;
                    if (property.type == "double") property.doubleValue = d;
                    else property.floatValue = (float)d;
                    return true;
                case SerializedPropertyType.Integer:
                case SerializedPropertyType.Enum:
                case SerializedPropertyType.ArraySize:
                case SerializedPropertyType.LayerMask:
                case SerializedPropertyType.Character:
                    if (!long.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out long l)) return false;
                    property.longValue = l;
                    return true;
                case SerializedPropertyType.ObjectReference:
                    if (!TryResolve(value, sceneObject, out UnityEngine.Object target)) return false;
                    property.objectReferenceValue = target;
                    return true;
                case SerializedPropertyType.ManagedReference:
                    if (!value.StartsWith("type:", StringComparison.Ordinal)) return false;
                    if (string.Equals("type:" + property.managedReferenceFullTypename, value, StringComparison.Ordinal)) return true;
                    if (!TryCreateManaged(value.Substring(5), property.managedReferenceFieldTypename, out object instance)) return false;
                    property.managedReferenceValue = instance;
                    return structural = true;
                default:
                    return false;
            }
        }

        private static bool TryResolve(string value, Func<string, GameObject> sceneObject, out UnityEngine.Object target)
        {
            target = null;
            if (value == "null") return true;
            if (value.StartsWith("asset:", StringComparison.Ordinal))
            {
                // asset:<guid>:<file ID>:<name>; the name may hold colons.
                string[] parts = value.Split(new[] { ':' }, 4);
                if (parts.Length < 3 || !long.TryParse(parts[2], NumberStyles.Integer, CultureInfo.InvariantCulture, out long fileId)) return false;
                string assetPath = AssetDatabase.GUIDToAssetPath(parts[1]);
                if (string.IsNullOrEmpty(assetPath)) return false;
                foreach (UnityEngine.Object candidate in AssetDatabase.LoadAllAssetsAtPath(assetPath))
                    if (candidate != null && AssetDatabase.TryGetGUIDAndLocalFileIdentifier(candidate, out string _, out long id) && id == fileId)
                    {
                        target = candidate;
                        return true;
                    }
                return false;
            }
            if (sceneObject != null && IsSceneReference(value, out string objectId, out string typeName))
            {
                GameObject owner = sceneObject(objectId);
                if (owner == null) return false;
                if (typeName == null) { target = owner; return true; }
                int hash = typeName.LastIndexOf('#'), index = 0;
                if (hash >= 0 && int.TryParse(typeName.Substring(hash + 1), NumberStyles.None, CultureInfo.InvariantCulture, out index)) typeName = typeName.Substring(0, hash);
                foreach (Component component in owner.GetComponents<Component>())
                    if (component != null && component.GetType().FullName == typeName && index-- == 0) { target = component; return true; }
            }
            return false;
        }

        internal const string ScenePrefix = "scene:";

        /// <summary>Splits scene:&lt;object ID&gt; or scene:&lt;object ID&gt;/&lt;component type&gt;[#index among its type, from the
        /// second on]; <paramref name="component"/> is null for the GameObject itself.</summary>
        internal static bool IsSceneReference(string value, out string objectId, out string component)
        {
            objectId = component = null;
            if (value == null || !value.StartsWith(ScenePrefix, StringComparison.Ordinal)) return false;
            int slash = value.IndexOf('/', ScenePrefix.Length);
            objectId = slash < 0 ? value.Substring(ScenePrefix.Length) : value.Substring(ScenePrefix.Length, slash - ScenePrefix.Length);
            if (slash >= 0) component = value.Substring(slash + 1);
            return true;
        }

        /// <summary>True for a reference to an object that is gone: Unity shows it as Missing, not as None.</summary>
        internal static bool IsMissing(SerializedProperty property)
            => property != null && property.propertyType == SerializedPropertyType.ObjectReference
                && property.objectReferenceValue == null && !SessionId.OfReference(property).IsNone;

        /// <summary>A new instance of a managed reference type, named as Unity names it ("Assembly Namespace.Type",
        /// nested types with '/'); null for an empty name. The name comes from a history: nothing of the type runs unless
        /// the field, whose type is <paramref name="fieldTypename"/>, can hold it.</summary>
        private static bool TryCreateManaged(string fullTypename, string fieldTypename, out object instance)
        {
            instance = null;
            if (fullTypename.Length == 0) return true;
            Type type = LoadedType(fullTypename), field = LoadedType(fieldTypename);
            if (type == null || field == null || !field.IsAssignableFrom(type) || type.IsAbstract
                || !type.IsClass || type.IsArray || type == typeof(string) || type.ContainsGenericParameters
                || typeof(Delegate).IsAssignableFrom(type) || typeof(UnityEngine.Object).IsAssignableFrom(type)) return false;
            try { instance = Activator.CreateInstance(type, true); return true; }
            catch (System.Reflection.TargetInvocationException) { return false; } // its constructor failed
            catch (MissingMethodException) { instance = System.Runtime.Serialization.FormatterServices.GetUninitializedObject(type); return true; }
        }

        /// <summary>The type Unity names "Assembly Namespace.Type", from the assemblies already loaded; null when there is none.</summary>
        private static Type LoadedType(string fullTypename)
        {
            int space = fullTypename.IndexOf(' ');
            if (space < 0) return null;
            return Type.GetType(fullTypename.Substring(space + 1).Replace('/', '+') + ", " + fullTypename.Substring(0, space),
                name => Array.Find(AppDomain.CurrentDomain.GetAssemblies(), a => a.GetName().Name == name.Name), null, false);
        }

        private static string Reference(UnityEngine.Object target)
            => "ref:" + (ReferenceEquals(target, null) ? default : SessionId.Of(target));

        public static bool IsReference(string value) => value != null && value.StartsWith("ref:", StringComparison.Ordinal);

        /// <summary>The recorded form of a value: references become stable IDs (asset GUID and file ID, or the
        /// scene object's history ID) with the target's name; other values stay as they are.</summary>
        public static string ForHistory(string value, Func<GameObject, string> sceneObjectId)
        {
            if (!IsReference(value)) return value ?? string.Empty;
            if (!SessionId.TryParse(value.Substring(4), out SessionId id) || id.IsNone) return "null";
            UnityEngine.Object target = SessionId.Find(id);
            if (target == null) return "missing";
            if (EditorUtility.IsPersistent(target) && AssetDatabase.TryGetGUIDAndLocalFileIdentifier(target, out string guid, out long fileId))
                return "asset:" + guid + ":" + fileId.ToString(CultureInfo.InvariantCulture) + ":" + target.name;
            GameObject owner = target as GameObject ?? (target as Component)?.gameObject;
            if (owner != null && owner.scene.IsValid())
                return ScenePrefix + sceneObjectId(owner) + (target is Component part ? "/" + part.GetType().FullName + IndexSuffix(owner, part) : string.Empty);
            return "object:" + target.name;
        }

        // "#1" for the second component of its type; none for the first, as every history before #419 has it.
        private static string IndexSuffix(GameObject owner, Component part)
        {
            int index = 0;
            foreach (Component component in owner.GetComponents(part.GetType()))
            {
                if (component == part) break;
                if (component.GetType() == part.GetType()) index++;
            }
            return index == 0 ? string.Empty : "#" + index.ToString(CultureInfo.InvariantCulture);
        }
    }
}
