using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using Hindsight.Data;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>#858, #545: a change that is too big for a step is said, every place keeps its values, and recording goes on.</summary>
    public class RefusedStepTests
    {
        private const string ScenePath = "Assets/HS858_Refused.unity", CopyPath = "Assets/HS858_Copy.unity";
        private static readonly Regex NotRecorded = new Regex("(?s)could not record .*not on the timeline.*going to another step .*only Undo brings it back"); // LogAssert keeps the pattern, not its RegexOptions
        private static readonly string Huge = new string('x', 5 * 1024 * 1024); // a step holds 4 MiB
        private Scene scene;
        private string id;
        private HindsightFieldFixture big;
        private Transform other;

        private static EngineStepWriter Writer => (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        private int Steps => Writer.StepCount(id);

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            if (!HindsightSceneCapture.IsRecording) // a red test before this one stopped it
            {
                foreach (bool on in new[] { false, true })
                {
                    HindsightSettings.Preferences.recordingEnabled = on;
                    HindsightSettings.Save();
                    yield return null;
                }
            }
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            double end = EditorApplication.timeSinceStartup + 15;
            while (!HindsightSceneCapture.IsRecording && EditorApplication.timeSinceStartup < end) yield return null;
            Assert.IsTrue(HindsightSceneCapture.IsRecording, "recording starts");
            big = Made("HS_Big");
            other = Made("HS_Other").transform;
            id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Quiet();
        }

        [TearDown]
        public void TearDown()
        {
            LogAssert.ignoreFailingMessages = false;
            HindsightSceneCapture.StepWriter = null; // first: closing the scene is a step too, and a test's writer may refuse it
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(ScenePath);
            AssetDatabase.DeleteAsset(CopyPath);
            for (int i = 0; i < 2; i++) AssetDatabase.DeleteAsset(MaterialPath(i));
        }

        [UnityTest]
        public IEnumerator AStepTooBigIsSaidAndTheNextChangeIsRecorded()
        {
            yield return Refused(() => Label(big, Huge));
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator TwoEditsTooBigTogetherAreSaidOnce()
        {
            var second = other.GetComponent<HindsightFieldFixture>();
            string half = Huge.Substring(Huge.Length / 2);
            yield return Refused(() =>
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObjects(new UnityEngine.Object[] { big, second }, "Edit");
                big.waypoints[0].label = second.waypoints[0].label = half;
                Undo.FlushUndoRecordObjects();
            });
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator AnObjectThatCannotBeReadIsSaidAndTheNextChangeIsRecorded()
        {
            MethodInfo take = typeof(HindsightSceneCapture).GetMethod("Take", BindingFlags.NonPublic | BindingFlags.Static);
            Assert.NotNull(take, "one object's reading is guarded by itself");
            yield return Refused(() => take.Invoke(null, new object[] { big.gameObject, (Action)(() => throw new IOException("planted")) }));
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator ACreatedObjectTooBigIsWholeInItsNextStep()
        {
            HindsightFieldFixture made = null;
            yield return Refused(() => { made = Made("HS_Made"); made.waypoints[0].label = Huge; });
            yield return Recorded(() => Move(made.transform, 3));
        }

        [UnityTest]
        public IEnumerator AChangeOutsideTooBigIsSaidAndRecordingStarts()
        {
            Label(big, "HS_Outside");
            yield return Quiet();
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath));
            yield return Quiet();
            id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            string text = File.ReadAllText(ScenePath);
            StringAssert.Contains("label: HS_Outside", text);
            yield return Refused(() =>
            {
                File.WriteAllText(ScenePath, text.Replace("label: HS_Outside", "label: " + Huge));
                AssetDatabase.ImportAsset(ScenePath, ImportAssetOptions.ForceUpdate);
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                scene = EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
            }, 2); // closed and opened are steps that change no object
            big = GameObject.Find("HS_Big").GetComponent<HindsightFieldFixture>();
            other = GameObject.Find("HS_Other").transform;
            Assert.AreEqual(Huge.Length, big.waypoints[0].label.Length, "the scene is the file's");
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator ASceneSavedWithARefusedChangeSaysSoWhenItIsOpenedAgain()
        {
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath));
            yield return Quiet();
            id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Refused(() => Label(big, Huge));
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            yield return Quiet();
            yield return Refused(() =>
            {
                EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                scene = EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
            }, 2); // closed and opened are steps that change no object
            big = GameObject.Find("HS_Big").GetComponent<HindsightFieldFixture>();
            other = GameObject.Find("HS_Other").transform;
            Assert.AreEqual(Huge.Length, big.waypoints[0].label.Length, "the scene is the file's");
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator BehindTheNewestStepEveryPlaceAheadKeepsItsValues()
        {
            for (int x = 1; x <= 3; x++) { Move(other, x); yield return Quiet(); }
            HindsightRestore.Instance.JumpTo(id, Steps - 2);
            yield return Quiet();
            string line = Writer.BranchOf(id);
            List<string> before = Places(line);
            yield return Refused(() => Label(big, Huge));
            Move(other, 9);
            yield return Quiet();
            Assert.AreNotEqual(line, Writer.BranchOf(id), "the next step is on its own branch");
            CollectionAssert.AreEqual(before, Places(line), "the places of the first branch");
            CheckpointTests.AssertSame(CheckpointTests.Live(scene), Here(), "the next step holds the refused change too");
        }

        [UnityTest]
        public IEnumerator AfterARefusedChangeEveryPlaceShowsItsOwnValues([Values(false, true)] bool saveAs)
        {
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath));
            yield return Quiet();
            id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            for (int x = 1; x <= 3; x++) { Move(other, x); yield return Quiet(); }
            HindsightRestore.Instance.JumpTo(id, Steps - 2);
            yield return Quiet();
            int at = Writer.Position(id);
            yield return Refused(() => Label(big, Huge));
            if (saveAs)
            {
                Assert.IsTrue(EditorSceneManager.SaveScene(scene, CopyPath));
                yield return Quiet();
                Assert.AreNotEqual(id, id = HindsightSceneCapture.GetSceneIdForHistory(scene), "the copy has its own history");
            }
            foreach (int step in new[] { at + 1, at, at + 2 })
            {
                HindsightRestore.Instance.JumpTo(id, step);
                yield return Quiet();
                Assert.AreEqual(step, Writer.Position(id), "the position");
                Assert.AreEqual(1, big.waypoints[0].label.Length, "the text at place " + (step - at));
                Assert.AreEqual(step - at + 1, other.localPosition.x, "the other object at that place");
                CheckpointTests.AssertSame(CheckpointTests.Live(scene), Here(), "the scene is that place's state");
            }
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator UndoOfAClickOnAnotherStepBringsTheRefusedChangeBack()
        {
            Move(other, 1);
            yield return Quiet();
            int at = Writer.Position(id), count = Steps;
            yield return Refused(() => Label(big, Huge));
            HindsightRestore.Instance.JumpTo(id, at - 1);
            yield return Quiet();
            Assert.AreEqual(1, big.waypoints[0].label.Length, "the text at the step before");
            LogAssert.ignoreFailingMessages = true; // it may be said again
            Undo.PerformUndo();
            yield return Quiet();
            LogAssert.ignoreFailingMessages = false;
            Assert.AreEqual(Huge.Length, big.waypoints[0].label.Length, "the change is back");
            Assert.AreEqual(at, Writer.Position(id), "the position");
            Assert.AreEqual(count, Steps, "no step nobody made");
        }

        [UnityTest]
        public IEnumerator UndoOfARefusedChangeLeavesTheSceneAndItsPlaceTheSame()
        {
            yield return Refused(() => Label(big, Huge));
            int count = Steps;
            LogAssert.ignoreFailingMessages = true; // the way back is as big: it may be said too
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual("a", big.waypoints[0].label);
            Assert.AreEqual(count, Steps, "no step nobody made");
            CheckpointTests.AssertSame(CheckpointTests.Live(scene), Here(), "the state at the position");
            LogAssert.ignoreFailingMessages = false;
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator AnErrorAfterTheStepWasWrittenSaysItIsThere()
        {
            Action<HistoryRecord> fails = _ => throw new InvalidOperationException("planted");
            int count = Steps;
            LogAssert.Expect(LogType.Error, new Regex("Hindsight recorded .*but an error came after it"));
            HindsightSceneCapture.RecordCaptured += fails;
            try { Move(other, 4); yield return Quiet(); }
            finally { HindsightSceneCapture.RecordCaptured -= fails; }
            Assert.AreEqual(count + 1, Steps);
            yield return NextIsRecorded();
        }

        [UnityTest, Order(1000)]
        public IEnumerator AListGrownByFiftyThousandIsSaidAndTheNextChangeIsRecorded()
        {
            yield return Refused(() =>
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(big, "Edit");
                big.numbers.AddRange(Enumerable.Range(0, 50000));
                Undo.FlushUndoRecordObjects();
            });
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator TheStepBeforeTheNextOneKeepsItsOwnValues()
        {
            yield return Refused(() => Label(big, Huge));
            yield return NextIsRecorded();
            HindsightRestore.Instance.JumpTo(id, Steps - 1); yield return Quiet();
            Assert.AreEqual(1, big.waypoints[0].label.Length, "the text at the step before");
            HindsightRestore.Instance.JumpTo(id, Steps); yield return Quiet();
            Assert.AreEqual(Huge.Length, big.waypoints[0].label.Length, "the text at the next step");
        }

        [UnityTest]
        public IEnumerator AnObjectDeletedAfterARefusedChangeComesBack()
        {
            yield return Refused(() => Label(big, Huge));
            yield return Refused(() => { Undo.IncrementCurrentGroup(); Undo.DestroyObjectImmediate(big.gameObject); });
            yield return NextIsRecorded();
            HindsightRestore.Instance.JumpTo(id, Steps - 1); yield return Quiet();
            GameObject back = GameObject.Find("HS_Big");
            Assert.IsTrue(back != null, "the object at the step before");
            Assert.AreEqual(1, back.GetComponent<HindsightFieldFixture>().waypoints[0].label.Length, "its text");
        }

        [UnityTest]
        public IEnumerator TwoObjectsRefusedAtOnceGoBackTogether()
        {
            var second = other.GetComponent<HindsightFieldFixture>();
            Move(other, 1); yield return Quiet();
            yield return Refused(() => { Undo.IncrementCurrentGroup(); Undo.RecordObjects(new UnityEngine.Object[] { big, second }, "Edit"); big.waypoints[0].label = second.waypoints[0].label = Huge; Undo.FlushUndoRecordObjects(); });
            HindsightRestore.Instance.JumpTo(id, Writer.Position(id) - 1); yield return Quiet();
            Assert.AreEqual(1, big.waypoints[0].label.Length); Assert.AreEqual(1, second.waypoints[0].label.Length); Assert.AreEqual(0, other.localPosition.x);
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator ARefusedChangeOfPlaceGoesBackToo([Values(false, true)] bool parent)
        {
            Move(other, 1); yield return Quiet();
            Assert.AreEqual(0, big.transform.GetSiblingIndex(), "it is the first root object");
            yield return Refused(() =>
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(big, "Edit");
                big.waypoints[0].label = Huge;
                if (parent) Undo.SetTransformParent(big.transform, other, "Edit"); else Undo.SetSiblingIndex(big.transform, 1, "Edit");
                Undo.FlushUndoRecordObjects();
            });
            Assert.IsTrue(parent ? big.transform.parent == other : big.transform.GetSiblingIndex() == 1, "the change moved it");
            HindsightRestore.Instance.JumpTo(id, Writer.Position(id) - 1); yield return Quiet();
            Assert.AreEqual(1, big.waypoints[0].label.Length, "its text");
            Assert.IsTrue(big.transform.parent == null, "its parent");
            Assert.AreEqual(0, big.transform.GetSiblingIndex(), "its place among its siblings");
            CheckpointTests.AssertSame(CheckpointTests.Live(scene), Here(), "the scene is that place's state");
            yield return NextIsRecorded();
        }

        /// <summary>Needs #858 and #928 together: the click looks at the scene's own order, and a sibling that isn't recorded stands in it.</summary>
        [UnityTest]
        public IEnumerator ARefusedChangeOfPlaceGoesBackBesideAHiddenSibling()
        {
            Move(other, 1); yield return Quiet();
            var hidden = new GameObject("HS_Hidden") { hideFlags = HideFlags.HideInHierarchy };
            yield return Quiet();
            Assert.AreEqual(2, hidden.transform.GetSiblingIndex(), "it is the last root object");
            yield return Refused(() =>
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(big, "Edit");
                big.waypoints[0].label = Huge;
                Undo.SetSiblingIndex(big.transform, 2, "Edit");
                Undo.FlushUndoRecordObjects();
            });
            HindsightRestore.Instance.JumpTo(id, Writer.Position(id) - 1); yield return Quiet();
            Assert.IsTrue(hidden != null, "the hidden object is still there");
            Assert.AreEqual(1, big.waypoints[0].label.Length, "the text");
            CollectionAssert.AreEqual(new[] { 0, 1, 2 }, new[] { big.transform, other, hidden.transform }.Select(t => t.GetSiblingIndex()), "the places");
        }

        /// <summary>Needs #858 and the writing of many values in one walk together: the checkpoint gives the 50,000 entries back.</summary>
        [UnityTest]
        public IEnumerator AListGrownByFiftyThousandGoesBackAndComesAgain()
        {
            int had = big.numbers.Count;
            yield return Refused(() =>
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(big, "Edit");
                big.numbers.AddRange(Enumerable.Range(0, 50000));
                Undo.FlushUndoRecordObjects();
            });
            yield return NextIsRecorded();
            HindsightRestore.Instance.JumpTo(id, Steps - 1); yield return Quiet();
            Assert.AreEqual(had, big.numbers.Count, "the list at the step before");
            HindsightRestore.Instance.JumpTo(id, Steps); yield return Quiet();
            CollectionAssert.AreEqual(Enumerable.Range(0, 50000), big.numbers.Skip(had), "the entries at the next step");
        }

        [UnityTest]
        public IEnumerator AfterABigChangeEachNextChangeIsAStep([Values("5000", "50000", "200000", "text", "two")] string what)
        {
            var second = other.GetComponent<HindsightFieldFixture>();
            int count = Writer.Position(id);
            LogAssert.ignoreFailingMessages = true; // whether it fits a step is not this test's question
            Undo.IncrementCurrentGroup();
            Undo.RecordObjects(new UnityEngine.Object[] { big, second }, "Edit");
            if (what == "text") big.waypoints[0].label = Huge.Substring(0, 2 * 1024 * 1024);
            else if (what == "two") { big.waypoints[0].label = Huge; second.waypoints[0].label = "b"; }
            else big.numbers.AddRange(Enumerable.Range(0, int.Parse(what)));
            Undo.FlushUndoRecordObjects();
            yield return Quiet();
            LogAssert.ignoreFailingMessages = false;
            Assert.AreEqual(count + (what == "5000" || what == "text" ? 1 : 0), Writer.Position(id), "the big change");
            for (int x = 7; x < 10; x++) { int at = x; yield return Recorded(() => Move(other, at)); }
        }

        [UnityTest]
        public IEnumerator AfterASlowFrameEachChangeIsAStep()
        {
            for (int x = 7; x < 9; x++) { int at = x; yield return Recorded(() => { Move(other, at); System.Threading.Thread.Sleep(700); }); }
            int count = Steps;
            Move(other, 9); System.Threading.Thread.Sleep(700); yield return null;
            Move(other, 10); // before the late one has settled
            yield return Quiet();
            Assert.AreEqual(count + 2, Steps, "two changes, two steps");
        }

        [UnityTest]
        public IEnumerator AfterUndoOfTheNextChangeEveryPlaceShowsItsOwnValues([Values(0, 1, 2, 3)] int undos)
        {
            if (undos == 3) Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath)); yield return Quiet(); // its objects keep their IDs with Record off and on
            id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            for (int x = 1; x <= 2; x++) { Move(other, x); yield return Quiet(); }
            int at = Writer.Position(id);
            yield return Refused(() => Label(big, Huge));
            yield return NextIsRecorded();
            for (int i = 0; i < undos; i++)
            {
                if (i > 0) { Undo.PerformRedo(); yield return Quiet(); Assert.AreEqual(at + 1, Writer.Position(id), "Redo goes one step ahead"); }
                Undo.PerformUndo(); yield return Quiet();
                Assert.AreEqual(at, Writer.Position(id), "Undo goes one step back");
            }
            if (undos == 3) // as after a script reload: nothing is remembered, and the scene is compared
            {
                LogAssert.Expect(LogType.Error, NotRecorded);
                HindsightSceneCapture.refused.Clear();
                foreach (bool on in new[] { false, true }) { HindsightSettings.Preferences.recordingEnabled = on; HindsightSettings.Save(); yield return null; } // no writer while it is off
                yield return CheckpointTests.WaitUntil(() => HindsightSceneCapture.IsRecording, "recording");
                yield return Quiet();
                Assert.IsTrue(HindsightSceneCapture.refused.ContainsKey(id), "the scene was compared, and the change refused again");
                Assert.AreEqual(at, Writer.Position(id), "no step nobody made");
            }
            foreach (int step in undos == 0 ? new[] { at, at - 1, at + 1 } : new[] { at - 1, at + 1, at })
            {
                HindsightRestore.Instance.JumpTo(id, step); yield return Quiet();
                Assert.AreEqual(step > at ? Huge.Length : 1, big.waypoints[0].label.Length, "the text at place " + (step - at));
                CheckpointTests.AssertSame(CheckpointTests.Live(scene), Here(), "the scene is that place's state");
            }
            yield return Recorded(() => Move(other, 9)); // 7 is where the next step has it: no change
        }

        [UnityTest]
        public IEnumerator AfterUndoOfTheNextChangeTheSavedSceneIsCompared()
        {
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, ScenePath)); yield return Quiet();
            id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Refused(() => Label(big, Huge));
            yield return NextIsRecorded();
            Undo.PerformUndo(); yield return Quiet();
            Assert.IsTrue(EditorSceneManager.SaveScene(scene)); yield return Quiet();
            LogAssert.Expect(LogType.Error, NotRecorded);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            scene = EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single); yield return Quiet();
        }

        [Test]
        public void IdsWithAQuoteAreReadBackAsTheyAre()
        {
            var step = new SceneStep { SceneId = id, Name = "Edit", Scene = new SceneEvent { kind = "saved", sceneId = id }, Also = new[] { "a\"b" } };
            CollectionAssert.AreEqual(new[] { "a\"b" }, SceneState.ObjectIds(JournalStepWriter.ToRecord(step).CopyPayload()));
        }

        [UnityTest]
        public IEnumerator AnOrdinaryChangeRefusedWithATooBigOneIsNamed()
        {
            LogAssert.Expect(LogType.Error, new Regex("could not record .*(HS_Big, HS_Other|HS_Other, HS_Big)"));
            Undo.IncrementCurrentGroup(); Undo.RecordObjects(new UnityEngine.Object[] { big, other }, "Edit");
            big.waypoints[0].label = Huge; other.localPosition = Vector3.right; Undo.FlushUndoRecordObjects();
            yield return Quiet();
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator BesideAChangeTooBigAssetsGetTheirOwnStep([Values(1, 2)] int assets, [Values(false, true)] bool ordinary, [Values(false, true)] bool lighting)
        {
            Material[] materials = Materials(assets);
            yield return Quiet();
            int count = Writer.Position(id);
            string line = Writer.BranchOf(id);
            LogAssert.Expect(LogType.Error, NotRecorded);
            var edited = new List<UnityEngine.Object>(materials) { big };
            if (ordinary) edited.Add(other);
            if (lighting) edited.Add((UnityEngine.Object)typeof(RenderSettings).GetMethod("GetRenderSettings", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic).Invoke(null, null));
            Undo.IncrementCurrentGroup();
            Undo.RecordObjects(edited.ToArray(), "Edit");
            foreach (Material material in materials) material.color = Color.red;
            if (ordinary) other.localPosition = Vector3.right;
            if (lighting) RenderSettings.fogDensity = 0.5f;
            big.waypoints[0].label = Huge;
            Undo.FlushUndoRecordObjects();
            yield return Quiet();
            Assert.AreEqual(count + 1, Writer.Position(id), "one step, of the assets");
            CollectionAssert.AreEquivalent(materials.Select(Guid), Writer.AssetsBetween(id, line, count, line, count + 1).Keys, "the assets of that step");
            Undo.PerformUndo();
            yield return Quiet();
            Assert.AreEqual(count, Writer.Position(id), "Undo goes back over it");
            Assert.AreEqual(count + 1, Writer.StepCount(id, line), "Undo makes no step");
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator AnAssetNoStepCanHoldIsNamedAndTheOtherIsRecorded([Values(1, 2)] int assets)
        {
            Material[] materials = Materials(assets);
            yield return Quiet();
            var writer = new Refuses { At = step => step.Assets.Any(asset => asset.path == MaterialPath(0)) };
            HindsightSceneCapture.StepWriter = writer;
            for (int time = 0; time < 2; time++) // the second loss is said too
            {
                LogAssert.Expect(LogType.Error, new Regex("could not record .*" + Regex.Escape(MaterialPath(0)) + ".*recorded as always\\.$"));
                Paint(materials, time == 0 ? Color.red : Color.green);
                yield return Quiet();
            }
            Assert.AreEqual(2 * (assets - 1), writer.Written.Count, "the other asset's steps");
            writer.At = step => false;
            writer.Written.Clear();
            Paint(materials, Color.blue);
            yield return Quiet();
            List<AssetChange> later = writer.Written.SelectMany(step => step.Assets).Where(asset => asset.path == MaterialPath(0)).ToList();
            Assert.IsNotEmpty(later, "the next change of the refused asset");
            string last = Writer.AssetsBetween(id, Writer.BranchOf(id), 0, Writer.BranchOf(id), Steps).TryGetValue(Guid(materials[0]), out AssetChange held) ? held.after : "";
            Assert.AreEqual(last, later[0].before, "it starts from the last version a step has");
        }

        /// <summary>No edit after Undo: no step. An edit before or after Unity's late report of the undo: one step, from the version undone to.</summary>
        [UnityTest]
        public IEnumerator AnAssetEditedAfterAnUndoStartsFromTheVersionUndoneTo([Values("none", "later", "at once")] string edit)
        {
            Material material = Materials(1)[0];
            void Queue(int queue)
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(material, "Queue");
                material.renderQueue = queue;
                Undo.FlushUndoRecordObjects();
            }
            Queue(2100);
            yield return Quiet();
            int count = Writer.Position(id);
            Queue(2200);
            yield return Quiet();
            Assert.AreEqual(count + 1, Writer.Position(id), "the edit is one step");
            string line = Writer.BranchOf(id), was = Writer.AssetsBetween(id, line, count + 1, line, count)[Guid(material)].after;
            Undo.PerformUndo();
            if (edit == "later") yield return Quiet();
            if (edit != "none") Queue(2300);
            yield return Quiet();
            Assert.AreEqual(count + (edit == "none" ? 0 : 1), Writer.Position(id), "steps after the undo");
            if (edit == "none") yield break;
            line = Writer.BranchOf(id);
            Assert.AreEqual(was, Writer.AssetsBetween(id, line, count + 1, line, count)[Guid(material)].after, "the version before the new step");
        }

        /// <summary>The scene is read at Stop and again a tick later (#553): what is too big for a step is said by the first only.</summary>
        [UnityTest]
        public IEnumerator AChangeTooBigIsSaidOnceByTheTwoReadsAfterPlayMode()
        {
            yield return Quiet();
            int count = Steps;
            big.waypoints[0].label = Huge; // a script's, without Undo
            UnityEditor.SceneManagement.EditorSceneManager.MarkSceneDirty(scene);
            LogAssert.Expect(LogType.Error, NotRecorded);
            foreach (string read in new[] { "AdoptLoadedScenes", "AdoptAgain" })
                typeof(HindsightSceneCapture).GetMethod(read, BindingFlags.NonPublic | BindingFlags.Static).Invoke(null, null);
            Assert.AreEqual(count, Steps, "no step holds it");
            yield return NextIsRecorded();
        }

        [UnityTest]
        public IEnumerator ATooBigChangeLeavesTheOtherScenesStep()
        {
            EditorSceneManager.SaveScene(scene, ScenePath);
            yield return Quiet();
            id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Scene second = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
            Transform there = Made("HS_There").transform;
            SceneManager.MoveGameObjectToScene(there.gameObject, second);
            yield return Quiet();
            string secondId = HindsightSceneCapture.GetSceneIdForHistory(second);
            int count = Writer.Position(secondId), here = Writer.Position(id);
            LogAssert.Expect(LogType.Error, NotRecorded);
            Undo.IncrementCurrentGroup();
            Undo.RecordObjects(new UnityEngine.Object[] { big, there }, "Edit");
            big.waypoints[0].label = Huge;
            there.localPosition = Vector3.right;
            Undo.FlushUndoRecordObjects();
            yield return Quiet();
            Assert.AreEqual(count + 1, Writer.Position(secondId), "the other scene's step");
            Undo.PerformUndo();
            LogAssert.ignoreFailingMessages = true; // the text going back is too big as well, and may be said
            yield return Quiet();
            Assert.AreEqual(count, Writer.Position(secondId), "Undo goes back over it");
            Assert.AreEqual(here, Writer.Position(id), "no step in the first scene");
        }

        [UnityTest]
        public IEnumerator RecordOffAndOnKeepsTheIdsOfASceneNeverSaved()
        {
            string before = CheckpointTests.Live(scene).Digest();
            int count = Steps;
            foreach (bool on in new[] { false, true })
            {
                HindsightSettings.Preferences.recordingEnabled = on;
                HindsightSettings.Save();
                yield return null;
            }
            double end = EditorApplication.timeSinceStartup + 15;
            while (!HindsightSceneCapture.IsRecording && EditorApplication.timeSinceStartup < end) yield return null;
            yield return Quiet();
            Assert.AreEqual(id, HindsightSceneCapture.GetSceneIdForHistory(scene), "the scene's");
            Assert.AreEqual(before, CheckpointTests.Live(scene).Digest(), "the objects', with their values");
            Assert.AreEqual(count, Steps, "a step nobody made");
        }

        [Test]
        public void ASceneEventThatCannotBeWrittenIsSaidEveryTime()
        {
            HindsightSceneCapture.StepWriter = new Refuses { At = step => true };
            for (int i = 0; i < 2; i++)
            {
                LogAssert.Expect(LogType.Error, new Regex("could not record \"scene-saved\""));
                HindsightSceneCapture.WriteSceneStep(new SceneStep { SceneId = id, Scene = new SceneEvent { kind = "scene-saved", sceneId = id } });
            }
        }

        private sealed class Refuses : ISceneStepWriter
        {
            public Predicate<SceneStep> At;
            public readonly List<SceneStep> Written = new List<SceneStep>();
            public void Write(SceneStep step)
            {
                if (At(step)) throw new ArgumentException("too big");
                Written.Add(step);
            }
        }

        private static string MaterialPath(int i) => "Assets/HS858_Material" + i + ".mat";
        private static string Guid(Material material) => AssetDatabase.AssetPathToGUID(AssetDatabase.GetAssetPath(material));

        private static Material[] Materials(int count) => Enumerable.Range(0, count).Select(i =>
        {
            var material = new Material(Shader.Find("Standard"));
            AssetDatabase.CreateAsset(material, MaterialPath(i));
            return material;
        }).ToArray();

        private static void Paint(Material[] materials, Color color)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObjects(materials, "Paint");
            foreach (Material material in materials) material.color = color;
            Undo.FlushUndoRecordObjects();
        }

        /// <summary>One change that no step holds: said once, no step, no branch, every place the same, still recording.</summary>
        private IEnumerator Refused(Action change, int events = 0)
        {
            string line = Writer.BranchOf(id);
            int position = Writer.Position(id), branches = Writer.BranchesOf(id).Count;
            List<string> before = Places(line);
            LogAssert.Expect(LogType.Error, NotRecorded);
            change();
            yield return Quiet();
            Assert.IsTrue(HindsightSceneCapture.IsRecording, "recording goes on");
            Assert.AreEqual(position + events, Writer.Position(id), "the position");
            Assert.AreEqual(branches, Writer.BranchesOf(id).Count, "the branches");
            CollectionAssert.AreEqual(before.Concat(Enumerable.Repeat(before.Last(), events)), Places(line), "the steps and what each place holds");
        }

        private IEnumerator NextIsRecorded() => Recorded(() => Move(other, 7));

        /// <summary>One change that makes one step, whose state is the whole scene.</summary>
        private IEnumerator Recorded(Action change)
        {
            int count = Writer.Position(id); // behind the last step a change starts a new branch
            change();
            yield return Quiet();
            Assert.AreEqual(count + 1, Writer.Position(id), "the next change is one step");
            CheckpointTests.AssertSame(CheckpointTests.Live(scene), Here(), "the state at the next step");
        }

        private List<string> Places(string line)
            => Enumerable.Range(0, Writer.StepCount(id, line) + 1).Select(i => Writer.StateAt(id, line, i, out _).Digest()).ToList();

        private SceneState Here() => Writer.StateAt(id, Writer.Position(id), out _);

        /// <summary>A slow frame between Unity's two reports of one change makes the settle longer than Quiet waits: late, not lost.</summary>
        private IEnumerator Quiet()
        {
            FieldInfo pending = typeof(HindsightSceneCapture).GetField("pending", BindingFlags.NonPublic | BindingFlags.Static);
            yield return CheckpointTests.Quiet(Writer, id);
            if (!(bool)pending.GetValue(null)) yield break;
            double from = EditorApplication.timeSinceStartup;
            yield return CheckpointTests.WaitUntil(() => !(bool)pending.GetValue(null), "the step");
            Debug.Log("HS858 LATE by " + (EditorApplication.timeSinceStartup - from).ToString("0.00") + " s, steps " + Steps);
        }

        private static HindsightFieldFixture Made(string name)
        {
            var fixture = new GameObject(name).AddComponent<HindsightFieldFixture>();
            fixture.waypoints = new[] { new HindsightFieldFixture.Waypoint { label = "a" } };
            return fixture;
        }

        private static void Label(HindsightFieldFixture fixture, string label)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(fixture, "Edit");
            fixture.waypoints[0].label = label;
            Undo.FlushUndoRecordObjects();
        }

        private static void Move(Transform target, float x)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(target, "Move");
            target.localPosition = new Vector3(x, 0, 0);
            Undo.FlushUndoRecordObjects();
        }
    }
}
