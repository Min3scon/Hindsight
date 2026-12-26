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
using static Hindsight.Editor.Tests.ManagedReferenceTests;
using Node = Hindsight.Tests.Fixtures.HindsightReferenceFixture.Node;
using Item = Hindsight.Tests.Fixtures.HindsightReferenceFixture.Item;
using Leaf = Hindsight.Tests.Fixtures.HindsightReferenceFixture.Leaf;

namespace Hindsight.Editor.Tests
{
    /// <summary>An array or a list that gets shorter or longer is one step, and the slider brings every element back as it was (#822, #784).</summary>
    public class ListStepTests
    {
        [SetUp] public void MakeFolder() => new ManagedReferenceTests().MakeFolder();
        [TearDown] public void RemoveFolder() => new ManagedReferenceTests().RemoveFolder();

        private static int[] Count(int n) => Enumerable.Range(n, n / 2).ToArray();

        private static void Fill(HindsightReferenceFixture fixture, GameObject other)
        {
            // The third is as the second, the last one left after "5 to 2"; the fourth is as a new element.
            int[] numbers = { 3, 4, 4, 0, 8 };
            fixture.numbers = numbers;
            fixture.texts = new List<string> { "a", "b", "b", "", "e" };
            fixture.items = numbers.Select(n => new Item { s = "item" + n, numbers = Count(n) }).ToList();
            fixture.objects = new List<GameObject> { fixture.gameObject, other, other, null, fixture.gameObject };
            fixture.list = numbers.Select(n => n == 0 ? new Node() : n == 8 ? new Leaf { s = "leaf", extra = 8, inner = new Node { s = "within" } }
                : new Node { s = "node" + n, f = n, numbers = Count(n) }).ToList();
            fixture.a = new Node { s = "a", numbers = new[] { 3, 4, 4, 0, 8 } };
            fixture.b = new Node { s = "b" };
        }

        [UnityTest]
        public IEnumerator EveryElementComesBack([Values("numbers", "texts", "items", "objects", "list", "a.numbers")] string path,
            [Values("to 0", "5 to 2", "middle removed", "insert", "grow again", "5 to 2 later", "5 to 2 at once", "5 to 2 override", "5 to 2 prefab")] string act)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording");
            string file = Folder + "/lists.unity", id = null;
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var fixture = new GameObject("HS_holder").AddComponent<HindsightReferenceFixture>();
            var other = new GameObject("HS_other");
            if (act != "5 to 2 override") Fill(fixture, other);
            if (act.EndsWith("override") || act.EndsWith("prefab")) PrefabUtility.SaveAsPrefabAssetAndConnect(fixture.gameObject, Folder + "/lists.prefab", InteractionMode.AutomatedAction);
            if (act == "5 to 2 override") { Fill(fixture, other); PrefabUtility.RecordPrefabInstancePropertyModifications(fixture); }
            EditorSceneManager.SaveScene(scene, file);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.OpenScene(file); // nothing has read the object yet
            yield return Quiet(Own, id = Id);

            int from = Jumps.Position(id);
            string start = State();
            bool atOnce = act == "5 to 2 at once", second = atOnce || act == "grow again" || act == "5 to 2 later";
            if (act == "grow again") Edit(path, p => p.arraySize = 2);
            else if (second) Edit("b.s", p => p.stringValue = "earlier");
            if (second && !atOnce) yield return Settle(from);

            int at = atOnce ? from + 1 : Jumps.Position(id);
            string before = State();
            Edit(path, p =>
            {
                if (act == "middle removed") p.DeleteArrayElementAtIndex(2);
                else if (act == "insert") p.InsertArrayElementAtIndex(1);
                else p.arraySize = act == "to 0" ? 0 : act == "grow again" ? 4 : 2;
            });
            string after = State();
            Assert.AreNotEqual(before, after, "the edit itself");
            yield return Settle(atOnce ? from : at);
            Assert.AreEqual(at + 1, Jumps.Position(id), "the change is one step");
            Slide(id, at, before, after, "slider");
            yield return Quiet(Own, id);
            Undo.PerformUndo(); yield return Quiet(Own, id);
            Assert.AreEqual(before, State(), "Undo");
            Undo.PerformRedo(); yield return Quiet(Own, id);
            Assert.AreEqual(after, State(), "Redo");
            Slide(id, at, before, after, "slider after Undo");
            if (second) { Jumps.JumpTo(id, from); Assert.AreEqual(start, State(), "slider to the start"); }
            yield return Quiet(Own, id);
            Assert.AreEqual(at + 1, Jumps.Length(id), "no step nobody made");
        }

        [UnityTest]
        public IEnumerator AnEmptyTextAddedLastComesForward()
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording");
            string file = Folder + "/added.unity", id = null;
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            Fill(new GameObject("HS_holder").AddComponent<HindsightReferenceFixture>(), new GameObject("HS_other"));
            EditorSceneManager.SaveScene(scene, file);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.OpenScene(file);
            yield return Quiet(Own, id = Id);
            int at = Jumps.Position(id);
            string before = State();
            Edit("texts", p => { p.arraySize = 6; p.GetArrayElementAtIndex(5).stringValue = ""; });
            string after = State();
            yield return Settle(at);
            Assert.AreEqual(at + 1, Jumps.Position(id), "the change is one step");
            Slide(id, at, before, after, "slider");
        }

        /// <summary>The values are kept where one object was at two places. That it was one object is not recorded.</summary>
        [UnityTest]
        public IEnumerator OneObjectAtTwoPlaces([Values("added", "held twice", "equal, then changed")] string way)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording");
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var fixture = new GameObject("HS_holder").AddComponent<HindsightReferenceFixture>();
            fixture.list = new List<Node> { new Node { s = "zero" }, new Node { s = "one" } };
            if (way == "held twice") fixture.list.Add(fixture.list[1]);
            if (way == "equal, then changed") fixture.list.Add(new Node { s = "one" });
            EditorSceneManager.SaveScene(scene, Folder + "/twice.unity");
            string id = Id;
            yield return Quiet(Own, id);
            int from = Jumps.Position(id);
            string start = State(), changed = start;
            if (way == "equal, then changed")
            {
                Edit("list.Array.data[2].s", p => p.stringValue = "changed");
                changed = State();
                yield return Settle(from);
            }
            int at = Jumps.Position(id);
            Edit("list", p => p.arraySize = way == "added" ? 3 : 2);
            string after = State();
            yield return Settle(at);
            Slide(id, at, changed, after, "slider");
            Jumps.JumpTo(id, from);
            Assert.AreEqual(start, State(), "slider to the start");
            Slide(id, at, changed, after, "slider from the start");
            yield return Quiet(Own, id);
        }
    }
}
