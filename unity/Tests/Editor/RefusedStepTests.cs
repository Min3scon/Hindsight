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
        private const string ScenePath = "Assets/HS858_Refused.unity";
        private static readonly Regex NotRecorded = new Regex("(?s)could not record .*not on the timeline"); // LogAssert keeps the pattern, not its RegexOptions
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
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(ScenePath);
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
            });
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

        /// <summary>One change that no step holds: said once, no step, no branch, every place the same, still recording.</summary>
        private IEnumerator Refused(Action change)
        {
            string line = Writer.BranchOf(id);
            int position = Writer.Position(id), branches = Writer.BranchesOf(id).Count;
            List<string> before = Places(line);
            LogAssert.Expect(LogType.Error, NotRecorded);
            change();
            yield return Quiet();
            Assert.IsTrue(HindsightSceneCapture.IsRecording, "recording goes on");
            Assert.AreEqual(position, Writer.Position(id), "the position");
            Assert.AreEqual(branches, Writer.BranchesOf(id).Count, "the branches");
            CollectionAssert.AreEqual(before, Places(line), "the steps and what each place holds");
        }

        private IEnumerator NextIsRecorded() => Recorded(() => Move(other, 7));

        /// <summary>One change that makes one step, whose state is the whole scene.</summary>
        private IEnumerator Recorded(Action change)
        {
            int count = Steps;
            change();
            yield return Quiet();
            Assert.AreEqual(count + 1, Steps, "the next change is one step");
            CheckpointTests.AssertSame(CheckpointTests.Live(scene), Here(), "the state at the next step");
        }

        private List<string> Places(string line)
            => Enumerable.Range(0, Writer.StepCount(id, line) + 1).Select(i => Writer.StateAt(id, line, i, out _).Digest()).ToList();

        private SceneState Here() => Writer.StateAt(id, Writer.Position(id), out _);

        private IEnumerator Quiet() => CheckpointTests.Quiet(Writer, id);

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
