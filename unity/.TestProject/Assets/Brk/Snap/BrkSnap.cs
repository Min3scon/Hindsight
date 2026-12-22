using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace Brk
{
    /// <summary>Every serialized value of a scene, read with Unity's SerializedObject only (no Hindsight code). Objects are named by
    /// their place in the hierarchy, because a restore may make an object again under a new file ID.</summary>
    public static class Snap
    {
        // Identity and editor hints, not content: they differ on an object made again.
        private static readonly HashSet<string> Skip = new HashSet<string> { "m_ObjectHideFlags", "m_CorrespondingSourceObject", "m_PrefabInstance", "m_PrefabAsset", "m_GameObject", "m_Father", "m_Children", "m_Component", "m_LocalEulerAnglesHint", "m_RootOrder", "m_EditorClassIdentifier" };

        public static SortedDictionary<string, string> Take(Scene scene)
        {
            var o = new SortedDictionary<string, string>(StringComparer.Ordinal);
            var paths = new Dictionary<int, string>();
            var all = new List<(GameObject go, string path)>();
            GameObject[] roots = scene.GetRootGameObjects();
            for (int i = 0; i < roots.Length; i++) Walk(roots[i], "/" + i + ":" + roots[i].name, paths, all);
            foreach (var (go, path) in all)
            {
                o[path + " prefab"] = PrefabUtility.IsAnyPrefabInstanceRoot(go) ? PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(go) : "";
                Read(go, path + " GameObject", o, paths);
                Component[] parts = go.GetComponents<Component>();
                for (int i = 0; i < parts.Length; i++)
                    if (parts[i] == null) o[path + " #" + i] = "<missing script>";
                    else Read(parts[i], path + " #" + i + parts[i].GetType().Name, o, paths);
            }
            if (scene == SceneManager.GetActiveScene())
                foreach (var (type, get) in new[] { (typeof(RenderSettings), "GetRenderSettings"), (typeof(LightmapSettings), "GetLightmapSettings"), (typeof(LightmapEditorSettings), "GetLightmapSettings") })
                    if (type.GetMethod(get, BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public)?.Invoke(null, null) is Object settings && settings != null) Read(settings, "~" + type.Name, o, paths);
            return o;
        }

        private static void Walk(GameObject go, string path, Dictionary<int, string> paths, List<(GameObject, string)> all)
        {
            all.Add((go, path));
            paths[go.GetInstanceID()] = path;
            Component[] parts = go.GetComponents<Component>();
            for (int i = 0; i < parts.Length; i++) if (parts[i] != null) paths[parts[i].GetInstanceID()] = path + " #" + i;
            Transform t = go.transform;
            for (int i = 0; i < t.childCount; i++) Walk(t.GetChild(i).gameObject, path + "/" + i + ":" + t.GetChild(i).name, paths, all);
        }

        private static void Read(Object target, string key, SortedDictionary<string, string> o, Dictionary<int, string> paths)
        {
            using (var so = new SerializedObject(target))
            {
                SerializedProperty p = so.GetIterator();
                bool enter = true;
                while (p.Next(enter))
                {
                    enter = p.propertyType == SerializedPropertyType.Generic || p.propertyType == SerializedPropertyType.ManagedReference;
                    if (p.depth == 0 && Skip.Contains(p.name)) { enter = false; continue; }
                    if (p.propertyType != SerializedPropertyType.Generic) o[key + "." + p.propertyPath] = Value(p, paths);
                }
            }
        }

        private static string F(double d) => d == 0 ? "0" : d.ToString("R", CultureInfo.InvariantCulture);
        private static string F(params float[] v) => string.Join(",", v.Select(x => x == 0 ? "0" : x.ToString("R", CultureInfo.InvariantCulture)));

        private static string Value(SerializedProperty p, Dictionary<int, string> paths)
        {
            switch (p.propertyType)
            {
                case SerializedPropertyType.Integer: case SerializedPropertyType.LayerMask: case SerializedPropertyType.ArraySize: case SerializedPropertyType.Character: case SerializedPropertyType.Enum: return p.longValue.ToString();
                case SerializedPropertyType.Boolean: return p.boolValue ? "1" : "0";
                case SerializedPropertyType.Float: return p.type == "double" ? F(p.doubleValue) : F(new[] { p.floatValue });
                case SerializedPropertyType.String: return p.stringValue;
                case SerializedPropertyType.Color: Color c = p.colorValue; return F(c.r, c.g, c.b, c.a);
                case SerializedPropertyType.Vector2: return F(p.vector2Value.x, p.vector2Value.y);
                case SerializedPropertyType.Vector3: return F(p.vector3Value.x, p.vector3Value.y, p.vector3Value.z);
                case SerializedPropertyType.Vector4: return F(p.vector4Value.x, p.vector4Value.y, p.vector4Value.z, p.vector4Value.w);
                case SerializedPropertyType.Quaternion: Quaternion q = p.quaternionValue; return F(q.x, q.y, q.z, q.w);
                case SerializedPropertyType.Rect: return F(p.rectValue.x, p.rectValue.y, p.rectValue.width, p.rectValue.height);
                case SerializedPropertyType.Bounds: return p.boundsValue.ToString("R");
                case SerializedPropertyType.Vector2Int: return p.vector2IntValue.ToString();
                case SerializedPropertyType.Vector3Int: return p.vector3IntValue.ToString();
                case SerializedPropertyType.RectInt: return p.rectIntValue.ToString();
                case SerializedPropertyType.BoundsInt: return p.boundsIntValue.ToString();
                case SerializedPropertyType.Hash128: return p.hash128Value.ToString();
                case SerializedPropertyType.AnimationCurve: return string.Join(";", p.animationCurveValue.keys.Select(k => F(k.time, k.value, k.inTangent, k.outTangent)));
                case SerializedPropertyType.Gradient: return string.Join(";", p.gradientValue.colorKeys.Select(k => F(k.time, k.color.r, k.color.g, k.color.b))) + "|" + string.Join(";", p.gradientValue.alphaKeys.Select(k => F(k.time, k.alpha)));
                case SerializedPropertyType.ManagedReference: return p.managedReferenceFullTypename;
                case SerializedPropertyType.ObjectReference:
                    Object r = p.objectReferenceValue;
                    if (r == null) return p.objectReferenceInstanceIDValue != 0 ? "<missing>" : "none";
                    if (paths.TryGetValue(r.GetInstanceID(), out string at)) return "scene " + at;
                    return AssetDatabase.TryGetGUIDAndLocalFileIdentifier(r, out string guid, out long id) ? guid + ":" + id : r.GetType().Name + " " + r.name;
                default: return p.propertyType.ToString();
            }
        }

        public static List<string> Diff(SortedDictionary<string, string> want, SortedDictionary<string, string> got)
        {
            var d = new List<string>();
            // The lighting settings are only in a snapshot taken while its scene was the active one.
            bool lit = want.Keys.Any(k => k[0] == '~') && got.Keys.Any(k => k[0] == '~');
            foreach (var p in want) if (p.Key[0] == '~' && !lit) continue; else if (!got.TryGetValue(p.Key, out string v)) d.Add(p.Key + ": want " + Cut(p.Value) + ", gone"); else if (v != p.Value && !Alike(p.Key, p.Value, v)) d.Add(p.Key + ": want " + Cut(p.Value) + ", got " + Cut(v));
            foreach (var p in got) if (p.Key[0] == '~' && !lit) continue; else if (!want.ContainsKey(p.Key)) d.Add(p.Key + ": extra " + Cut(p.Value));
            return d;
        }
        /// <summary>A reference to a deleted object that comes back as None, and a rotation Unity normalised again (one float step), lose nothing.</summary>
        private static bool Alike(string key, string want, string got)
        {
            if (want == "<missing>" && got == "none") return true;
            if (!key.EndsWith("m_LocalRotation")) return false;
            string[] a = want.Split(','), b = got.Split(',');
            var c = System.Globalization.CultureInfo.InvariantCulture;
            return a.Length == b.Length && !a.Where((x, i) => Math.Abs(double.Parse(x, c) - double.Parse(b[i], c)) > 1e-6).Any();
        }
        private static string Cut(string s) => s.Length > 90 ? s.Substring(0, 90) + "..." : s;

        public static void Write(string file, SortedDictionary<string, string> s)
        {
            using (var w = new BinaryWriter(File.Create(file))) { w.Write(s.Count); foreach (var p in s) { w.Write(p.Key); w.Write(p.Value); } }
        }
        public static SortedDictionary<string, string> Load(string file)
        {
            var s = new SortedDictionary<string, string>(StringComparer.Ordinal);
            using (var r = new BinaryReader(File.OpenRead(file))) for (int n = r.ReadInt32(); n > 0; n--) { string k = r.ReadString(); s[k] = r.ReadString(); }
            return s;
        }
    }

    /// <summary>Run with -executeMethod Brk.Plain.EditAll while the Hindsight package is not in the project.</summary>
    public static class Plain
    {
        public static string Out => Environment.GetEnvironmentVariable("HS_BRK_OUT") ?? "Logs/brk";
        public static void EditAll()
        {
            int bad = 0;
            foreach (string file in Directory.GetFiles("Assets/BrkKeep", "S*.unity"))
            {
                string name = Path.GetFileNameWithoutExtension(file), line;
                try
                {
                    Scene scene = EditorSceneManager.OpenScene(file.Replace('\\', '/'));
                    List<string> d = Snap.Diff(Snap.Load(Out + "/keep/" + name + ".snap"), Snap.Take(scene));
                    GameObject.CreatePrimitive(PrimitiveType.Capsule).name = "HS_while_removed";
                    foreach (GameObject root in scene.GetRootGameObjects()) root.transform.position += Vector3.up;
                    EditorSceneManager.MarkSceneDirty(scene);
                    EditorSceneManager.SaveScene(scene);
                    Snap.Write(Out + "/keep/" + name + ".snap", Snap.Take(scene));
                    line = d.Count == 0 ? "PASS" : "FAIL " + d.Count + " differences without the package: " + string.Join(" || ", d.Take(6));
                }
                catch (Exception e) { line = "FAIL " + e.ToString().Replace('\n', ' '); }
                if (line != "PASS") bad++;
                File.AppendAllText(Out + "/results.tsv", "PackageRemoved_2_Without\t" + name + "\t" + line + "\n");
            }
            EditorApplication.Exit(bad == 0 ? 0 : 1);
        }
    }
}
