using System;
using System.Collections;
using System.Linq;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using static Hindsight.Editor.Tests.CheckpointTests;
using Node = Hindsight.Tests.Fixtures.HindsightReferenceFixture.Node;
using Item = Hindsight.Tests.Fixtures.HindsightReferenceFixture.Item;
using Leaf = Hindsight.Tests.Fixtures.HindsightReferenceFixture.Leaf;

namespace Hindsight.Editor.Tests
{
    /// <summary>A change inside an object a [SerializeReference] field holds is one step, with the values it had.</summary>
    public class ManagedReferenceTests
    {
        private const string Folder = "Assets/HsManagedReferences";
        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private static EngineStepWriter Own => (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        private static string Id => HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());
        private static HindsightReferenceFixture Holder => SceneManager.GetActiveScene().GetRootGameObjects()
            .Select(g => g.GetComponent<HindsightReferenceFixture>()).First(c => c != null);

        [SetUp] public void MakeFolder() { if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HsManagedReferences"); }

        [TearDown] public void RemoveFolder()
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Folder);
        }

        private static string State() => string.Join("\n", HindsightPropertyValues.Read(Holder)
            .Where(p => p.Key == "a" || p.Key == "b" || p.Key.StartsWith("a.") || p.Key.StartsWith("b.") || p.Key.StartsWith("list"))
            .Select(p => p.Key + "=" + (p.Value.StartsWith("ref:") ? Named(p.Key) : p.Value)).OrderBy(l => l, StringComparer.Ordinal));

        // Session IDs change when the scene is opened again, names don't.
        private static string Named(string path)
        {
            using (var serialized = new SerializedObject(Holder)) { UnityEngine.Object to = serialized.FindProperty(path).objectReferenceValue; return to == null ? "none" : to.name; }
        }

        private static string Kind(int step) { using (var history = new HindsightSceneHistory(Own, Id)) return history.ReadAt(step).Kind; }

        /// <summary>One edit as the Inspector makes it, in an Undo group of its own.</summary>
        private static void Edit(string path, Action<SerializedProperty> set)
        {
            Undo.IncrementCurrentGroup();
            using (var serialized = new SerializedObject(Holder)) { set(serialized.FindProperty(path)); serialized.ApplyModifiedProperties(); }
        }

        private static IEnumerator Settle(int from)
        {
            double end = EditorApplication.timeSinceStartup + 6;
            while (Jumps.Position(Id) == from && EditorApplication.timeSinceStartup < end) yield return null;
            yield return Quiet(Own, Id);
        }

        [UnityTest]
        public IEnumerator AChangeInsideAManagedReferenceIsAStep([Values("first edit", "number", "second edit", "at once after another", "after the slider",
            "after Undo", "after Redo", "list", "nested", "held twice", "null to A", "A to null", "A to B", "prefab instance",
            "A to null 0", "A to null 1", "A to null 5", "A to B 0", "A to B 1", "A to B 5",
            "numbers to 0", "list to 0", "list from 0", "held twice A to B",
            "list A to B", "changed then A to null", "changed then held twice A to B", "to null then A")] string way)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording");
            string file = Folder + "/" + way.Replace(" ", "") + ".unity";
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            // The number says how long the lists are; its B has A's values, which are not those of a new object.
            bool counted = way.StartsWith("A to ") && char.IsDigit(way[way.Length - 1]);
            int[] numbers = Enumerable.Range(3, counted ? way[way.Length - 1] - '0' : 2).ToArray();
            var fixture = new GameObject("HS_holder").AddComponent<HindsightReferenceFixture>();
            if (way != "null to A") fixture.a = new Node { s = "start", f = 1.1f, numbers = numbers, items = numbers.Select(i => new Item { s = "item" + i, numbers = numbers }).ToList(), to = fixture.gameObject, inner = new Node { s = "within", numbers = new int[0], to = fixture.gameObject } };
            fixture.b = way.Contains("held twice") ? fixture.a : new Node { s = "other" };
            if (way != "list from 0") { fixture.list.Add(new Node { s = "zero" }); fixture.list.Add(new Node { s = "one" }); }
            if (way == "prefab instance") PrefabUtility.SaveAsPrefabAssetAndConnect(fixture.gameObject, Folder + "/holder.prefab", InteractionMode.AutomatedAction);
            EditorSceneManager.SaveScene(scene, file);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.OpenScene(file); // nothing has read the object yet
            string id = Id;
            yield return Quiet(Own, id);

            bool atOnce = way == "at once after another";
            int from = Jumps.Position(id);
            string start = State();
            bool then = way.Contains(" then ");
            if (way == "second edit" || way == "after the slider" || way == "after Undo" || way == "after Redo" || atOnce || then)
            {
                if (way == "to null then A") Edit("a", p => p.managedReferenceValue = null);
                else if (then) Edit("a", p =>
                {
                    p.FindPropertyRelative("s").stringValue = p.FindPropertyRelative("inner.s").stringValue = "earlier";
                    p.FindPropertyRelative("numbers").GetArrayElementAtIndex(0).intValue = 9;
                });
                else Edit("a.s", p => p.stringValue = "earlier");
                if (!atOnce) yield return Settle(from);
            }
            if (way == "after the slider") { int end = Jumps.Position(id); Jumps.JumpTo(id, from); yield return Quiet(Own, id); Jumps.JumpTo(id, end); yield return Quiet(Own, id); }
            if (way == "after Undo" || way == "after Redo") { Undo.PerformUndo(); yield return Quiet(Own, id); }
            if (way == "after Redo") { Undo.PerformRedo(); yield return Quiet(Own, id); }

            int at = atOnce ? from + 1 : Jumps.Position(id);
            string before = State();
            switch (way)
            {
                case "number": Edit("a.f", p => p.floatValue = 2.5f); break;
                case "list": Edit("list.Array.data[1].s", p => p.stringValue = "changed"); break;
                case "nested": Edit("a.inner.s", p => p.stringValue = "changed"); break;
                case "changed then A to null":
                case "A to null": case "A to null 0": case "A to null 1": case "A to null 5": Edit("a", p => p.managedReferenceValue = null); break;
                case "numbers to 0": Edit("a.numbers", p => p.arraySize = 0); break;
                case "list to 0": Edit("list", p => p.ClearArray()); break;
                case "list from 0": Edit("list", p => p.arraySize = 2); break;
                case "list A to B": Edit("list.Array.data[1]", p => p.managedReferenceValue = new Leaf { s = "one", extra = 7 }); break;
                case "null to A": case "held twice A to B": case "changed then held twice A to B": case "to null then A":
                case "A to B": Edit("a", p => p.managedReferenceValue = new Leaf { s = "leaf", extra = 7 }); break;
                case "A to B 0": case "A to B 1": case "A to B 5": Edit("a", p => p.managedReferenceValue = new Leaf { s = "start", f = 1.1f, numbers = numbers, extra = 7 }); break;
                default: Edit("a.s", p => p.stringValue = "changed"); break;
            }
            string after = State();
            Assert.AreNotEqual(before, after, "the edit itself");
            yield return Settle(atOnce ? from : at);
            Assert.AreEqual(at + 1, Jumps.Position(id), "the change is one step");

            Undo.PerformUndo(); yield return Quiet(Own, id);
            Assert.AreEqual(before, State(), "Undo");
            Assert.AreEqual(at, Jumps.Position(id), "Undo goes one step back");
            Undo.PerformRedo(); yield return Quiet(Own, id);
            Assert.AreEqual(after, State(), "Redo");
            Slide(id, at, before, after, "slider");
            yield return Quiet(Own, id);
            Assert.AreEqual(at + 1, Jumps.Length(id), "no step nobody made");

            EditorSceneManager.SaveScene(SceneManager.GetActiveScene());
            yield return Quiet(Own, id);
            int length = Jumps.Length(id);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.OpenScene(file);
            yield return Quiet(Own, id);
            Assert.AreEqual(length + 2, Jumps.Length(id), "that it was closed and opened, no more");
            for (int i = length; i < length + 2; i++) StringAssert.StartsWith("scene-", Kind(i), "opening it is no change");
            Assert.AreEqual(after, State(), "saved and opened");
            Slide(id, at, before, after, "slider, opened again");
            if (then) { Jumps.JumpTo(id, from); Assert.AreEqual(start, State(), "slider to the start"); }
        }

        private static void Slide(string id, int at, string before, string after, string what)
        {
            Jumps.JumpTo(id, at);
            Assert.AreEqual(before, State(), what + " back");
            Jumps.JumpTo(id, at + 1);
            Assert.AreEqual(after, State(), what + " forward");
        }
    }
}
