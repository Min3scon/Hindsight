using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using static Hindsight.Editor.Tests.CheckpointTests;
using Group = Hindsight.Tests.Fixtures.HindsightListFixture.Group;
using Node = Hindsight.Tests.Fixtures.HindsightReferenceFixture.Node;

namespace Hindsight.Editor.Tests
{
    /// <summary>Lists in lists, of objects, on a prefab and on two branches, and records with impossible sizes (#822, #784).</summary>
    public class ListEdgeTests
    {
        private const string Folder = "Assets/HsListEdge";
        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private static EngineStepWriter Own => (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        private static string Id => HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());
        private static HindsightListFixture F => SceneManager.GetActiveScene().GetRootGameObjects().Select(g => g.GetComponent<HindsightListFixture>()).FirstOrDefault(c => c != null);

        [SetUp] public void MakeFolder() { if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HsListEdge"); }
        [TearDown] public void RemoveFolder()
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Folder);
        }

        private static string State() => F == null ? "none" : string.Join("\n", HindsightPropertyValues.Read(F).Where(p => !p.Key.StartsWith("m_"))
            .Select(p => p.Key + "=" + p.Value).OrderBy(l => l, StringComparer.Ordinal));

        private static void Edit(string path, Action<SerializedProperty> set)
        {
            Undo.IncrementCurrentGroup();
            using (var serialized = new SerializedObject(F)) { set(serialized.FindProperty(path)); serialized.ApplyModifiedProperties(); }
        }

        private static List<string> Five() => new List<string> { "a", "b", "b", "", "e" };

        private static void Fill(HindsightListFixture f)
        {
            f.texts = Five();
            f.lines = new List<string> { "a", "" };
            f.groups = new List<Group> { new Group { name = "one", words = Five() }, new Group { name = "", words = Five() }, new Group { name = "three", words = Five() } };
            f.nodes = Enumerable.Range(0, 5).Select(n => new Node { s = n == 3 ? "" : "node" + n, f = n, numbers = Enumerable.Range(n, n).ToArray() }).ToList();
            f.odd.Array.size = 5;
        }

        private static IEnumerator Open(Action<HindsightListFixture> fill, string file)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording");
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            fill(new GameObject("HS_list").AddComponent<HindsightListFixture>());
            EditorSceneManager.SaveScene(scene, file);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.OpenScene(file);
            yield return Quiet(Own, Id);
        }

        private static IEnumerator Settle(int from)
        {
            double end = EditorApplication.timeSinceStartup + 6;
            while (Jumps.Position(Id) == from && EditorApplication.timeSinceStartup < end) yield return null;
            yield return Quiet(Own, Id);
        }

        /// <summary>Each edit is one step; the slider goes to every place, near and far; Unity's Undo and Redo of the slider move.</summary>
        private static IEnumerator Check(Action<HindsightListFixture> fill, params Action[] edits)
        {
            yield return Open(fill, Folder + "/check.unity");
            string id = Id;
            int from = Jumps.Position(id), n = edits.Length;
            var states = new List<string> { State() };
            for (int i = 0; i < n; i++)
            {
                edits[i]();
                states.Add(State());
                Assert.AreNotEqual(states[i], states[i + 1], "the edit itself");
                yield return Settle(from + i);
                Assert.AreEqual(from + i + 1, Jumps.Position(id), "edit " + i + " is one step");
            }
            void Go(int i, string how) { Jumps.JumpTo(id, from + i); Assert.AreEqual(states[i], State(), how + " " + i); }
            for (int i = n - 1; i >= 0; i--) Go(i, "back to");
            for (int i = 1; i <= n; i++) Go(i, "forward to");
            Go(0, "far back to"); Go(n, "far forward to"); Go(n - 1, "back again to");
            yield return Quiet(Own, id);
            Undo.PerformUndo(); yield return Quiet(Own, id);
            Assert.AreEqual(states[n], State(), "Unity's Undo of the slider move");
            Undo.PerformRedo(); yield return Quiet(Own, id);
            Assert.AreEqual(states[n - 1], State(), "Unity's Redo of the slider move");
            Assert.AreEqual(from + n, Jumps.Length(id), "no step nobody made");
        }

        [UnityTest] public IEnumerator TwoDeletes([Values("texts", "groups", "nodes")] string path)
        { yield return Check(Fill, () => Edit(path, p => p.DeleteArrayElementAtIndex(1)), () => Edit(path, p => p.DeleteArrayElementAtIndex(1))); }

        /// <summary>More than 32 values are written back in one walk.</summary>
        [UnityTest] public IEnumerator FortyToOne([Values("texts", "groups", "nodes")] string path)
        { yield return Check(Fill, () => Edit(path, p => p.arraySize = 40), () => Edit(path, p => p.arraySize = 1)); }

        /// <summary>Lost elements too large for one step: the smaller array is a step, and so is what comes after it.</summary>
        [UnityTest] public IEnumerator TooLongForOneStep()
        {
            const string file = Folder + "/check.unity";
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording");
            HindsightSceneCapture.Suspended = true; // the new object would not fit in a step either: only the edit is looked at here
            try
            {
                Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                new GameObject("HS_list").AddComponent<HindsightListFixture>().texts = Enumerable.Range(0, 50000).Select(i => "t" + i).ToList();
                EditorSceneManager.SaveScene(scene, file);
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                yield return null; // what Unity still reports about the making
                yield return null;
            }
            finally { HindsightSceneCapture.Suspended = false; }
            EditorSceneManager.OpenScene(file);
            yield return Quiet(Own, Id);
            string id = Id;
            int at = Jumps.Position(id);
            Edit("texts", p => p.arraySize = 10); string shorter = State(); yield return Settle(at);
            Edit("text", p => p.stringValue = "after"); string after = State(); yield return Settle(at + 1);
            Assert.AreEqual(at + 2, Jumps.Position(id));
            Jumps.JumpTo(id, at + 1); Assert.AreEqual(shorter, State(), "back");
            Jumps.JumpTo(id, at + 2); Assert.AreEqual(after, State(), "forward");
            Jumps.JumpTo(id, at); Assert.AreEqual(50000, F.texts.Count, "the length comes back");
        }

        /// <summary>A new component's list starts with the script's element, and a place it grows by is a copy of that: an empty text is written.</summary>
        [UnityTest] public IEnumerator AnObjectMadeAndDeletedComesBack()
        {
            yield return Open(Fill, Folder + "/check.unity");
            string id = Id;
            int at = Jumps.Position(id);
            Undo.IncrementCurrentGroup();
            var made = new GameObject("HS_made");
            made.AddComponent<HindsightListFixture>().lines = new List<string> { "a", "" };
            Undo.RegisterCreatedObjectUndo(made, "make");
            yield return Settle(at);
            Undo.IncrementCurrentGroup();
            Undo.DestroyObjectImmediate(made);
            yield return Settle(at + 1);
            Assert.AreEqual(at + 2, Jumps.Position(id), "two steps");
            for (int i = 0; i < 2; i++)
            {
                Jumps.JumpTo(id, at + 1);
                CollectionAssert.AreEqual(new[] { "a", "" }, GameObject.Find("HS_made").GetComponent<HindsightListFixture>().lines, i == 0 ? "back" : "forward");
                Jumps.JumpTo(id, at);
                Assert.IsNull(GameObject.Find("HS_made"));
            }
            yield return Quiet(Own, id);
        }

        [UnityTest] public IEnumerator InsideAnElement()
        {
            yield return Check(Fill, () => Edit("groups", p => p.arraySize = 2), () => Edit("groups.Array.data[1].words", p => p.arraySize = 3),
                () => Edit("groups", p => p.arraySize = 1));
        }

        [UnityTest] public IEnumerator PrefabOverrideReverted()
        {
            yield return Check(f =>
            {
                f.texts = new List<string> { "a", "b" };
                PrefabUtility.SaveAsPrefabAssetAndConnect(f.gameObject, Folder + "/check.prefab", InteractionMode.AutomatedAction);
                f.texts = Five();
                PrefabUtility.RecordPrefabInstancePropertyModifications(f);
            }, () =>
            {
                Undo.IncrementCurrentGroup();
                using (var serialized = new SerializedObject(F)) PrefabUtility.RevertPropertyOverride(serialized.FindProperty("texts"), InteractionMode.UserAction);
            });
        }

        [UnityTest] public IEnumerator AnotherBranch()
        {
            yield return Open(Fill, Folder + "/check.unity");
            string id = Id, first = Jumps.Branch(id);
            int from = Jumps.Position(id);
            Edit("texts", p => p.arraySize = 2); string a = State(); yield return Settle(from);
            Jumps.JumpTo(id, from); yield return Quiet(Own, id);
            Edit("texts", p => p.arraySize = 4); string b = State(); yield return Settle(from);
            string second = Jumps.Branch(id);
            Assert.AreNotEqual(first, second, "a branch of its own");
            for (int i = 0; i < 2; i++)
            {
                Jumps.JumpTo(id, from + 1, first); Assert.AreEqual(a, State(), "to the first branch " + i);
                Jumps.JumpTo(id, from + 1, second); Assert.AreEqual(b, State(), "to the second branch " + i);
            }
            yield return Quiet(Own, id);
        }

        /// <summary>A field called size in a field called Array is no array's size: the step is made and recording goes on.</summary>
        [UnityTest] public IEnumerator AFieldNamedArraySize()
        {
            yield return Open(Fill, Folder + "/check.unity");
            int at = Jumps.Position(Id);
            Edit("odd.Array.size", p => p.floatValue = 2.5f);
            yield return Settle(at);
            Assert.AreEqual(at + 1, Jumps.Position(Id), "one step");
            Assert.IsTrue(HindsightSceneCapture.IsRecording, "still recording");
        }

        [Test] public void AMadeUpRecord([Values("2000000000", "-5", "abc", "")] string size, [Values("3", "99999999999")] string index)
        {
            string type = typeof(HindsightListFixture).FullName;
            SceneStep Step(ObjectChangeType kind, string text)
            {
                var step = new SceneStep { SceneId = "s" };
                var change = new ObjectChange { ObjectId = "r", Type = kind, AssetGuids = new string[0],
                    After = new SceneObjectState { name = "r", localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform", type } } };
                foreach ((string path, string value) in new[] { ("texts.Array.size", kind == ObjectChangeType.Created ? "2" : size), ("texts.Array.data[" + index + "]", ""), ("text", text) })
                    change.Properties.Add(new PropertyChange { Component = type + "#0", Path = path, Before = "", After = value });
                step.Objects.Add(change);
                return step;
            }
            var state = new SceneState();
            state.Apply(Step(ObjectChangeType.Created, "one"));
            var watch = System.Diagnostics.Stopwatch.StartNew();
            using (var rebuild = new SceneRebuild())
            {
                rebuild.SyncTo(state);
                Assert.AreEqual("one", rebuild.Find("r").GetComponent<HindsightListFixture>().text);
                state = state.Clone();
                state.Apply(Step(ObjectChangeType.Changed, "two"));
                Assert.DoesNotThrow(() => rebuild.SyncTo(state));
                Assert.AreEqual("two", rebuild.Find("r").GetComponent<HindsightListFixture>().text, "the rest of the step is written");
                Assert.LessOrEqual(rebuild.Find("r").GetComponent<HindsightListFixture>().texts.Count, 2);
            }
            Assert.Less(watch.ElapsedMilliseconds, 5000);
        }
    }
}
