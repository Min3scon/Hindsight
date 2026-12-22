using System;
using System.Collections;
using System.Collections.Generic;
using System.Text;
using Hindsight.Editor;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace Hindsight.Packages.Tests
{
    /// <summary>One package under the harness: what it makes, the common edits a user makes with it (each through the
    /// package's own API, recorded for Undo the way its editor tools record them), and a check of the package's own
    /// state that its serialized data does not show (a rebuilt mesh, a registry). Null from <see cref="Problem"/> when intact.</summary>
    internal sealed class PackageCase
    {
        public string Name;
        public Action Setup;
        public readonly List<(string what, Action edit)> Edits = new List<(string, Action)>();
        public Func<string> Problem = () => null;
        /// <summary>Snapshot keys of values the package sets itself on every editor update, from other objects, without
        /// Undo and without marking them changed (Cinemachine's brain on the Unity camera), each with what it is and why:
        /// Hindsight cannot see those writes, and they are the package's job (#283, decision 38), so they are left out of
        /// the comparison (unity/PARITY.md, Packages).</summary>
        public readonly Dictionary<string, string> Driven = new Dictionary<string, string>();
        /// <summary>Null, or the derived state the package refreshes only from its own editor callbacks, after Unity's own
        /// Undo as after a jump, and why it stays stale: refreshing it is the package's job (#283, decision 38;
        /// unity/PARITY.md, Packages), so <see cref="Problem"/> is checked after the setup, each edit and reopening, not
        /// after a jump.</summary>
        public string StaleAfterUndo;

        public PackageCase Edit(string what, Action edit) { Edits.Add((what, edit)); return this; }
    }

    /// <summary>#187, as the Blender add-on harness (#15): for each package, its common edits are recorded one step
    /// each, walk back and forward exactly, and save and reopen exactly, with no errors and the package's own state
    /// intact. "Exactly" is every serialized value of every object and component in the scene, and of the assets the
    /// case made, read with <see cref="EditorJsonUtility"/> (not with Hindsight's own reader).</summary>
    internal static class PackageHarness
    {
        public const string Folder = "Assets/HS187";
        private const double TimeoutSeconds = 30;
        private const double QuietSeconds = 1.0;

        private static IHistoryJumps Jumps => HindsightRestore.Instance;

        public static IEnumerator Run(PackageCase c)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HS187");
            c.Setup();
            string path = Folder + "/" + c.Name + ".unity";
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, path), "save the new scene");
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Quiet(sceneId);
            Assert.IsNull(c.Problem(), c.Name + " after its setup");

            var steps = new List<int> { Jumps.Length(sceneId) };
            var states = new Dictionary<int, Dictionary<string, string>> { [steps[0]] = Snapshot(scene, c) };
            foreach (var (what, edit) in c.Edits)
            {
                int before = Jumps.Length(sceneId);
                Undo.IncrementCurrentGroup();
                Undo.SetCurrentGroupName(what);
                edit();
                Undo.FlushUndoRecordObjects();
                yield return WaitUntil(() => Jumps.Length(sceneId) > before, c.Name + ": a step for " + what);
                yield return Quiet(sceneId);
                Assert.AreEqual(before + 1, Jumps.Length(sceneId), c.Name + ": one step for " + what);
                Assert.IsNull(c.Problem(), c.Name + " after " + what);
                int at = Jumps.Length(sceneId);
                steps.Add(at);
                states[at] = Snapshot(scene, c);
                Assert.AreNotEqual(Describe(states[steps[steps.Count - 2]]), Describe(states[at]), c.Name + ": " + what + " changed nothing the harness can see");
            }
            int head = steps[steps.Count - 1];

            for (int i = steps.Count - 2; i >= 0; i--) yield return Visit(c, sceneId, steps[i], states, "walking back");
            for (int i = 1; i < steps.Count; i++) yield return Visit(c, sceneId, steps[i], states, "walking forward");
            yield return Quiet(sceneId);
            Assert.AreEqual(head, Jumps.Length(sceneId), c.Name + ": walking records nothing");
            Assert.AreEqual(1, Jumps.Branches(sceneId).Count, c.Name + ": walking starts no branch");

            Assert.IsTrue(EditorSceneManager.SaveScene(scene), "save");
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            scene = EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
            yield return null;
            Assert.AreEqual(sceneId, HindsightSceneCapture.GetSceneIdForHistory(scene), c.Name + ": the reopened scene's history");
            // Closing and opening a scene at its newest step are steps of its own (#183) that change nothing in it.
            int end = Jumps.Length(sceneId);
            Assert.AreEqual(end, Jumps.Position(sceneId), c.Name + ": the position after reopening");
            var history = new HindsightSceneHistory((EngineStepWriter)HindsightSceneCapture.DefaultWriter, sceneId);
            for (int i = head; i < end; i++) StringAssert.StartsWith("scene-", history.ReadAt(i).Kind, c.Name + ": step " + (i + 1) + " after reopening; its assets: " + string.Join(", ", System.Linq.Enumerable.Select(history.ReadAt(i).AssetGuids, AssetDatabase.GUIDToAssetPath)));
            states[end] = states[head];
            string reopened = c.Problem();
            AssertSame(states[head], Snapshot(scene, c), c.Name + " reopened");
            Assert.IsNull(reopened, c.Name + " reopened");
            yield return Visit(c, sceneId, steps[0], states, "after reopening, back to the start");
            yield return Visit(c, sceneId, head, states, "after reopening, forward to the last edit");
            yield return Visit(c, sceneId, end, states, "after reopening, forward to the end");
            yield return Quiet(sceneId);
            Assert.AreEqual(end, Jumps.Length(sceneId), c.Name + ": walking after reopening records nothing");
            Assert.IsTrue(HindsightSceneCapture.IsRecording, c.Name + ": still recording: " + HindsightSceneCapture.LastError);
        }

        public static void CleanUp()
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Folder);
        }

        private static IEnumerator Visit(PackageCase c, string sceneId, int step, Dictionary<int, Dictionary<string, string>> states, string when)
        {
            Jumps.JumpTo(sceneId, step);
            Assert.AreEqual(step, Jumps.Position(sceneId), c.Name + " " + when + ": the position");
            yield return null; // a frame for the package's own callbacks
            // The check first, as before each snapshot of the walk: it can make the package fill what it builds lazily
            // (Splines measuring a spline fills its tangent modes), and the snapshots compared must both have that.
            string problem = c.Problem();
            AssertSame(states[step], Snapshot(SceneManager.GetActiveScene(), c), c.Name + " " + when + " to step " + step);
            if (c.StaleAfterUndo == null) Assert.IsNull(problem, c.Name + " " + when + " to step " + step);
        }

        // ---- The snapshot: what a save writes, with references as stable names instead of instance IDs.

        private static Dictionary<string, string> Snapshot(Scene scene, PackageCase c)
        {
            Dictionary<string, string> state = Snapshot(scene);
            foreach (string key in c.Driven.Keys) state.Remove(key);
            return state;
        }

        public static Dictionary<string, string> Snapshot(Scene scene)
        {
            var into = new Dictionary<string, string>(StringComparer.Ordinal);
            GameObject[] roots = scene.GetRootGameObjects();
            for (int i = 0; i < roots.Length; i++) Walk(roots[i], roots[i].name + "@" + i, into);
            foreach (string guid in AssetDatabase.FindAssets("", new[] { Folder }))
            {
                string path = AssetDatabase.GUIDToAssetPath(guid);
                if (path.EndsWith(".unity") || path.EndsWith(".hindsight") || AssetDatabase.IsValidFolder(path)) continue;
                foreach (Object asset in AssetDatabase.LoadAllAssetsAtPath(path))
                    // A compute shader an importer makes (VFX Graph's) holds GPU code compiled in memory: whether it is there
                    // depends on how the package imported, and reloading drops it (unity/PARITY.md, Packages).
                    if (asset != null && (asset.hideFlags & HideFlags.DontSaveInEditor) == 0 && !(asset is ComputeShader && !AssetDatabase.IsMainAsset(asset)))
                        into[Name(asset)] = Json(asset);
            }
            return into;
        }

        private static void Walk(GameObject go, string path, Dictionary<string, string> into)
        {
            if ((go.hideFlags & HideFlags.DontSaveInEditor) != 0) return;
            into[path] = Json(go);
            foreach (Component component in go.GetComponents<Component>())
                if (component != null && (component.hideFlags & HideFlags.DontSaveInEditor) == 0) into[Name(component)] = Json(component);
            for (int i = 0; i < go.transform.childCount; i++)
            {
                GameObject child = go.transform.GetChild(i).gameObject;
                Walk(child, path + "/" + child.name + "@" + i, into);
            }
        }

        // EditorJsonUtility writes a scene reference as instanceID 0, so references are read with SerializedObject.
        private static string Json(Object o)
        {
            var text = new StringBuilder(EditorJsonUtility.ToJson(o));
            SerializedProperty property = new SerializedObject(o).GetIterator();
            while (property.Next(true))
                if (property.propertyType == SerializedPropertyType.ObjectReference)
                    text.Append(' ').Append(property.propertyPath).Append('=').Append(Name(property.objectReferenceValue));
            return text.ToString();
        }

        private static string Name(Object o)
        {
            if (o == null) return "null";
            if (o is GameObject go && go.scene.IsValid()) return PathOf(go);
            if (o is Component component && component.gameObject.scene.IsValid())
            {
                Component[] same = component.GetComponents(component.GetType());
                return PathOf(component.gameObject) + ":" + component.GetType().FullName + "#" + Array.IndexOf(same, component);
            }
            string asset = AssetDatabase.GetAssetPath(o);
            if (asset.Length > 0) return asset + "#" + o.GetType().Name + "#" + o.name;
            // Scene-owned data a package regenerates (a ProBuilder mesh): its contents are its case's Problem check.
            return "(" + o.GetType().Name + ")";
        }

        private static string PathOf(GameObject go)
        {
            Transform t = go.transform;
            string path = t.name + "@" + t.GetSiblingIndex();
            for (t = t.parent; t != null; t = t.parent) path = t.name + "@" + t.GetSiblingIndex() + "/" + path;
            return path;
        }

        public static void AssertSame(Dictionary<string, string> expected, Dictionary<string, string> actual, string what)
        {
            var differences = new List<string>();
            foreach (var pair in expected)
            {
                if (!actual.TryGetValue(pair.Key, out string value)) differences.Add("missing " + pair.Key);
                else if (value != pair.Value) differences.Add(pair.Key + ": " + FirstDifference(pair.Value, value));
            }
            foreach (string key in actual.Keys) if (!expected.ContainsKey(key)) differences.Add("extra " + key);
            if (differences.Count > 6) differences.RemoveRange(6, differences.Count - 6);
            Assert.IsEmpty(differences, what + " differs:\n" + string.Join("\n", differences));
        }

        private static string FirstDifference(string was, string now)
        {
            int at = 0;
            while (at < was.Length && at < now.Length && was[at] == now[at]) at++;
            int from = Math.Max(0, at - 60);
            string Cut(string s) => s.Substring(from, Math.Min(s.Length - from, 140));
            return "\n  was ..." + Cut(was) + "\n  now ..." + Cut(now);
        }

        private static string Describe(Dictionary<string, string> state)
        {
            var keys = new List<string>(state.Keys);
            keys.Sort(StringComparer.Ordinal);
            var parts = new List<string>();
            foreach (string key in keys) parts.Add(key + "=" + state[key]);
            return string.Join("\n", parts);
        }

        // ---- Waiting

        private static IEnumerator Quiet(string sceneId)
        {
            int count = Jumps.Length(sceneId);
            double until = EditorApplication.timeSinceStartup + QuietSeconds;
            while (EditorApplication.timeSinceStartup < until)
            {
                if (Jumps.Length(sceneId) != count) { count = Jumps.Length(sceneId); until = EditorApplication.timeSinceStartup + QuietSeconds; }
                yield return null;
            }
        }

        private static IEnumerator WaitUntil(Func<bool> condition, string what)
        {
            double end = EditorApplication.timeSinceStartup + TimeoutSeconds;
            while (!condition())
            {
                if (EditorApplication.timeSinceStartup > end) Assert.Fail("Timed out waiting for " + what);
                yield return null;
            }
        }

        // ---- Edits as a package's editor tool makes them

        /// <summary>Records <paramref name="targets"/> for Undo, then changes them, as most packages' tools do.</summary>
        public static void Recorded(Object[] targets, Action change)
        {
            Undo.RecordObjects(targets, "Edit");
            change();
            foreach (Object target in targets) EditorUtility.SetDirty(target);
        }

        public static void Recorded(Object target, Action change) => Recorded(new[] { target }, change);

        /// <summary>A serialized field changed as the Inspector changes it.</summary>
        public static void Inspector(Object target, string path, Action<SerializedProperty> set)
        {
            var so = new SerializedObject(target);
            SerializedProperty property = so.FindProperty(path);
            Assert.IsNotNull(property, target.GetType().Name + " has no " + path);
            set(property);
            so.ApplyModifiedProperties();
        }
    }
}
