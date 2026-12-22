using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text.RegularExpressions;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#196: full checkpoints every N steps and on save, diffs between them; a jump to step k loads the nearest
    /// checkpoint at or before k, applies at most N-1 diffs and rebuilds the real scene objects, components and values.</summary>
    public class CheckpointTests
    {
        // Budgets are about 3 times the medians measured on the development PC (unity/README.md, "Checkpoints"),
        // as Blender's tier 1 budgets are, so a real slowdown fails and machine noise doesn't.
        private const double JumpStateMs = 2400;     // a far jump's state: decode a 5,000-object checkpoint, apply its diffs
        private const double ColdRebuildMs = 33000;  // the first jump: build all 5,000 objects
        private const double WarmJumpMs = 4000;      // a far jump with the scene already built: touch only what differs
        private const double CheckpointWriteMs = 2000;// one checkpoint of 5,000 objects
        private const double BaselineReadMs = 12000; // reading a 5,000-object scene once, when capture adopts it
        private const double DiskMbPer1000 = 11;     // journal growth per 1,000 steps on 5,000 objects
        private const double MemoryMbPer1000 = 22;   // managed memory growth per 1,000 steps on 5,000 objects

        private const double TimeoutSeconds = 15;
        private const double QuietSeconds = 1.0;
        private readonly List<string> paths = new List<string>();
        private readonly List<Object> made = new List<Object>();
        private int savedEvery;

        [SetUp]
        public void SetUp() => savedEvery = EngineStepWriter.CheckpointEvery;

        [TearDown]
        public void TearDown()
        {
            EngineStepWriter.CheckpointEvery = savedEvery;
            foreach (Object o in made) if (o != null) Object.DestroyImmediate(o);
            made.Clear();
            foreach (string path in paths) if (File.Exists(path)) File.Delete(path);
            paths.Clear();
        }

        // ---- The real recorder: jump to every step of a random history and compare it with the live scene there.

        [UnityTest]
        public IEnumerator JumpRebuildsTheRecordedSceneAtEveryStep()
        {
            const int every = 4;
            EngineStepWriter.CheckpointEvery = every;
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            var writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            Assert.NotNull(writer, "the engine writer records steps");
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            var expected = new Dictionary<int, SceneState> { [0] = Live(scene) };

            var random = new System.Random(196);
            var objects = new List<GameObject>();
            for (int op = 0; op < 24; op++)
            {
                int before = writer.StepCount(sceneId);
                Operate(random, objects, op);
                yield return WaitUntil(() => writer.StepCount(sceneId) > before, "a step after operation " + op);
                yield return Quiet(writer, sceneId);
                expected[writer.StepCount(sceneId)] = Live(scene);
            }

            int count = writer.StepCount(sceneId);
            var order = new List<int>(expected.Keys);
            for (int i = order.Count - 1; i > 0; i--) { int j = random.Next(i + 1); (order[i], order[j]) = (order[j], order[i]); }
            using (var rebuild = new SceneRebuild())
            {
                foreach (int k in order)
                {
                    SceneState state = writer.StateAt(sceneId, k, out JumpInfo info);
                    Assert.LessOrEqual(info.DiffsApplied, every - 1, "step " + k + " came from checkpoint " + info.CheckpointStep);
                    AssertSame(expected[k], state, "the state at step " + k + " of " + count);
                    rebuild.SyncTo(state);
                    AssertSame(expected[k], SceneState.Read(rebuild.Scene, rebuild.IdOf), "the rebuilt scene at step " + k + " of " + count);
                }
            }
        }

        /// <summary>One random editor operation, made with Undo the way a user makes it.</summary>
        internal static void Operate(System.Random random, List<GameObject> objects, int op)
        {
            objects.RemoveAll(o => o == null);
            int kind = objects.Count < 3 ? 0 : random.Next(9);
            GameObject target = objects.Count > 0 ? objects[random.Next(objects.Count)] : null;
            Undo.IncrementCurrentGroup();
            switch (kind)
            {
                case 0:
                    GameObject made = random.Next(2) == 0 ? GameObject.CreatePrimitive(PrimitiveType.Cube) : new GameObject();
                    made.name = "HS_" + op;
                    made.transform.position = new Vector3(random.Next(-9, 9), random.Next(0, 5), random.Next(-9, 9));
                    Undo.RegisterCreatedObjectUndo(made, "Create");
                    objects.Add(made);
                    break;
                case 1:
                    Undo.RecordObject(target.transform, "Move");
                    target.transform.localPosition += new Vector3(1.25f, -0.5f, 0.75f);
                    target.transform.localRotation = Quaternion.Euler(0, random.Next(360), 0);
                    break;
                case 2:
                    Undo.RecordObject(target, "Rename");
                    target.name = "HS_renamed_" + op;
                    break;
                case 3:
                    if (target.GetComponent<Rigidbody>() == null) Undo.AddComponent<Rigidbody>(target).mass = 2.5f;
                    else Undo.DestroyObjectImmediate(target.GetComponent<Rigidbody>());
                    break;
                case 4:
                    var box = target.GetComponent<BoxCollider>(); // an editor "fake null" when absent, so no ??
                    if (box == null) box = Undo.AddComponent<BoxCollider>(target);
                    Undo.RecordObject(box, "Size");
                    box.size = new Vector3(1 + op, 2, 0.5f);
                    break;
                case 5:
                    GameObject parent = objects[random.Next(objects.Count)];
                    if (parent != target && !parent.transform.IsChildOf(target.transform)) Undo.SetTransformParent(target.transform, parent.transform, "Parent");
                    else Undo.SetTransformParent(target.transform, null, "Unparent");
                    break;
                case 6:
                    Undo.RecordObject(target, "Active");
                    target.SetActive(!target.activeSelf);
                    break;
                case 7:
                    Undo.RegisterFullObjectHierarchyUndo(target.transform.parent != null ? target.transform.parent.gameObject : target, "Order");
                    target.transform.SetAsFirstSibling();
                    break;
                default:
                    Undo.DestroyObjectImmediate(target);
                    break;
            }
            Undo.FlushUndoRecordObjects();
        }

        // ---- The store alone, on synthetic steps.

        [Test]
        public void CheckpointsAreEveryNStepsAndOnSave()
        {
            EngineStepWriter.CheckpointEvery = 10;
            string path = TempJournal();
            SceneState expected;
            using (var writer = new EngineStepWriter(path))
            {
                writer.Baseline("scene-a", Grid(3));
                for (int i = 1; i <= 23; i++) writer.Write(Move("scene-a", "o" + (i % 3), i));
                writer.Saved("scene-a");
                writer.Write(Move("scene-a", "o0", 24));
                CollectionAssert.AreEqual(new[] { 0, 10, 20, 23 }, writer.CheckpointSteps("scene-a"));
                expected = writer.StateAt("scene-a", 17, out JumpInfo info);
                Assert.AreEqual(10, info.CheckpointStep);
                Assert.AreEqual(7, info.DiffsApplied);
                Assert.AreEqual("17", expected.Objects["o2"].Values["UnityEngine.Transform#0"]["m_LocalPosition.x"]);
                Assert.AreEqual("15", expected.Objects["o0"].Values["UnityEngine.Transform#0"]["m_LocalPosition.x"]);
            }
            using (var reopened = new EngineStepWriter(path))
            {
                CollectionAssert.AreEqual(new[] { 0, 10, 20, 23 }, reopened.CheckpointSteps("scene-a"), "the checkpoints are in the engine journal");
                Assert.AreEqual(24, reopened.StepCount("scene-a"));
                AssertSame(expected, reopened.StateAt("scene-a", 17, out _), "the state at step 17 after reopening");
                reopened.Write(Move("scene-a", "o1", 25));
                reopened.Write(Move("scene-a", "o1", 26));
                reopened.Write(Move("scene-a", "o1", 27));
                reopened.Write(Move("scene-a", "o1", 28));
                reopened.Write(Move("scene-a", "o1", 29));
                reopened.Write(Move("scene-a", "o1", 30));
                CollectionAssert.AreEqual(new[] { 0, 10, 20, 23, 30 }, reopened.CheckpointSteps("scene-a"), "every N steps carries on after reopening");
                Assert.AreEqual("30", reopened.StateAt("scene-a", 30, out _).Objects["o1"].Values["UnityEngine.Transform#0"]["m_LocalPosition.x"]);
            }
        }

        [Test]
        public void AStateAdoptedAtThePositionReplacesAJumpsCachedOne()
        {
            using (var writer = new EngineStepWriter(TempJournal()))
            {
                writer.Baseline("scene-a", Grid(3));
                for (int i = 1; i <= 3; i++) writer.Write(Move("scene-a", "o0", i));
                writer.StateAt("scene-a", 3, out _); // a jump there keeps its state
                SceneState file = Grid(2);            // a file that holds another state (#225: a reused scene GUID)
                writer.Baseline("scene-a", file);
                AssertSame(file, writer.StateAt("scene-a", 3, out _), "the state adopted at the position");
            }
        }

        [Test]
        public void DamagedCheckpointFallsBackToThePreviousOne()
        {
            EngineStepWriter.CheckpointEvery = 10;
            using (var writer = new EngineStepWriter(TempJournal()))
            {
                writer.Baseline("scene-a", Grid(3));
                for (int i = 1; i <= 23; i++) writer.Write(Move("scene-a", "o" + (i % 3), i));
                SceneState good = writer.StateAt("scene-a", 23, out _);
                using (var fresh = new EngineStepWriter(TempJournal()))
                {
                    fresh.Baseline("scene-a", Grid(3));
                    for (int i = 1; i <= 23; i++) fresh.Write(Move("scene-a", "o" + (i % 3), i));
                    fresh.DamageCheckpoint("scene-a", 20);
                    LogAssert.Expect(LogType.Warning, new Regex("full copy of the scene at step 20 of scene-a is damaged.*step 10"));
                    SceneState state = fresh.StateAt("scene-a", 23, out JumpInfo info);
                    Assert.AreEqual(10, info.CheckpointStep);
                    Assert.AreEqual(13, info.DiffsApplied);
                    AssertSame(good, state, "the state rebuilt from the previous checkpoint");
                }
            }
        }

        [Test]
        public void ComponentsRemovedShiftTheLaterOnesOfTheirType()
        {
            var state = new SceneState();
            state.Apply(Step("a", "created", null, new[] { "UnityEngine.Transform", "UnityEngine.BoxCollider", "UnityEngine.BoxCollider" },
                ("UnityEngine.BoxCollider#0", "m_Size.x", "1"), ("UnityEngine.BoxCollider#1", "m_Size.x", "2")));
            state.Apply(Step("a", "changed", "UnityEngine.BoxCollider#0", new[] { "UnityEngine.Transform", "UnityEngine.BoxCollider" }));
            Assert.AreEqual("2", state.Objects["a"].Values["UnityEngine.BoxCollider#0"]["m_Size.x"]);
            Assert.False(state.Objects["a"].Values.ContainsKey("UnityEngine.BoxCollider#1"));
        }

        /// <summary>A codec that takes its time, so a checkpoint is still packing on its worker when the test jumps.</summary>
        internal sealed class SlowCodec : ICheckpointCodec
        {
            private readonly ICheckpointCodec inner = new EngineCheckpointCodec();
            public byte[] Compress(byte[] raw) { System.Threading.Thread.Sleep(300); return inner.Compress(raw); }
            public byte[] Decompress(byte[] blob, int rawLength) => inner.Decompress(blob, rawLength);
        }

        [Test]
        public void AJumpWhileCheckpointsAreStillPackingGetsTheRightState()
        {
            // #199 (U031): checkpoints pack on a worker; a jump meanwhile starts from the snapshot being packed.
            ICheckpointCodec saved = EngineStepWriter.Codec;
            EngineStepWriter.CheckpointEvery = 3;
            EngineStepWriter.Codec = new SlowCodec();
            try
            {
                using (var writer = new EngineStepWriter(TempJournal(), null, null, _ => null))
                {
                    SceneState grid = HindsightFileTests.Grid(4), expected = grid.Clone();
                    writer.Baseline("s", grid);
                    Assert.AreEqual(grid.Digest(), writer.StateAt("s", 0, out _).Digest(), "a jump before the first checkpoint is packed");
                    for (int i = 1; i <= 4; i++)
                    {
                        SceneStep step = Move("s", "o1", i, grid.Objects["o1"].State);
                        writer.Write(step);
                        expected.Apply(step);
                    }
                    Assert.AreEqual(expected.Digest(), writer.StateAt("s", 4, out JumpInfo info).Digest(), "a jump past a checkpoint still packing");
                    Assert.AreEqual(3, info.CheckpointStep, "from the snapshot of the checkpoint at step 3, still packing");
                    CollectionAssert.AreEqual(new[] { 0, 3 }, writer.CheckpointSteps("s"));
                }
            }
            finally { EngineStepWriter.Codec = saved; }
        }

        // ---- Budgets: 5,000 objects, 1,000 steps.

        [Test]
        public void BudgetsOnFiveThousandObjects()
        {
            Scene scene = EditorSceneManager.NewPreviewScene();
            try
            {
                var ids = new Dictionary<SessionId, string>();
                var all = new List<GameObject>();
                for (int i = 0; i < 5000; i++)
                {
                    GameObject go = GameObject.CreatePrimitive(i % 2 == 0 ? PrimitiveType.Cube : PrimitiveType.Sphere);
                    go.name = "HS_" + i;
                    SceneManager.MoveGameObjectToScene(go, scene);
                    if (i >= 10 && i % 10 != 0) go.transform.SetParent(all[i - i % 10].transform, false);
                    go.transform.localPosition = new Vector3(i % 71, i % 13, i % 29);
                    ids[SessionId.Of(go)] = "o" + i;
                    all.Add(go);
                }
                var clock = Stopwatch.StartNew();
                SceneState baseline = SceneState.Read(scene, go => ids[SessionId.Of(go)]);
                double readMs = clock.Elapsed.TotalMilliseconds;

                EngineStepWriter.CheckpointEvery = EngineStepWriter.DefaultCheckpointEvery;
                string path = TempJournal();
                using (var writer = new EngineStepWriter(path))
                {
                    writer.Baseline("big", baseline);
                    long disk0 = new FileInfo(path).Length;
                    long memory0 = GC.GetTotalMemory(true);
                    double worstWrite = 0;
                    var random = new System.Random(5000);
                    for (int i = 1; i <= 1000; i++)
                    {
                        clock.Restart();
                        string id = "o" + random.Next(5000);
                        writer.Write(Move("big", id, i, baseline.Objects[id].State));
                        worstWrite = Math.Max(worstWrite, clock.Elapsed.TotalMilliseconds);
                    }
                    writer.CheckpointSteps("big"); // #199: the 1,000th step's checkpoint packs on a worker; count it written, as before
                    double diskMb = (new FileInfo(path).Length - disk0) / 1048576.0;
                    double memoryMb = (GC.GetTotalMemory(true) - memory0) / 1048576.0;

                    var stateMs = new List<double>();
                    foreach (int k in new[] { 999, 3, 517, 1000, 250, 750 })
                    {
                        clock.Restart();
                        writer.StateAt("big", k, out _);
                        stateMs.Add(clock.Elapsed.TotalMilliseconds);
                    }
                    using (var rebuild = new SceneRebuild())
                    {
                        clock.Restart();
                        rebuild.SyncTo(writer.StateAt("big", 990, out _));
                        double coldMs = clock.Elapsed.TotalMilliseconds;
                        var warmMs = new List<double>();
                        foreach (int k in new[] { 10, 600, 1000, 333 })
                        {
                            clock.Restart();
                            rebuild.SyncTo(writer.StateAt("big", k, out _));
                            warmMs.Add(clock.Elapsed.TotalMilliseconds);
                        }
                        AssertSame(writer.StateAt("big", 333, out _), SceneState.Read(rebuild.Scene, rebuild.IdOf), "the rebuilt big scene at step 333");

                        string report = string.Format(System.Globalization.CultureInfo.InvariantCulture,
                            "#196 budgets, 5,000 objects, N={0}: baseline read {1:F0} ms; worst step write {2:F1} ms; per 1,000 steps disk {3:F2} MB, memory {4:F2} MB; far jump state median {5:F1} ms; cold rebuild {6:F0} ms; warm jump median {7:F1} ms",
                            EngineStepWriter.CheckpointEvery, readMs, worstWrite, diskMb, memoryMb, Median(stateMs), coldMs, Median(warmMs));
                        Debug.Log(report);
                        Assert.Less(readMs, BaselineReadMs, report);
                        Assert.Less(worstWrite, CheckpointWriteMs, report);
                        Assert.Less(diskMb, DiskMbPer1000, report);
                        Assert.Less(memoryMb, MemoryMbPer1000, report);
                        Assert.Less(Median(stateMs), JumpStateMs, report);
                        Assert.Less(coldMs, ColdRebuildMs, report);
                        Assert.Less(Median(warmMs), WarmJumpMs, report);
                    }
                }
            }
            finally { EditorSceneManager.ClosePreviewScene(scene); }
        }

        // ---- Helpers

        internal static SceneState Live(Scene scene) => SceneState.Read(scene, HindsightSceneCapture.GetObjectIdForHistory);

        internal static void AssertSame(SceneState expected, SceneState actual, string what)
        {
            List<string> differences = expected.Differences(actual, 12);
            Assert.IsEmpty(differences, what + " differs:\n" + string.Join("\n", differences));
        }

        private string TempJournal()
        {
            string path = Path.Combine(Path.GetTempPath(), "hs196-" + Guid.NewGuid().ToString("N") + ".journal");
            paths.Add(path);
            return path;
        }

        /// <summary>A state of <paramref name="n"/> root objects o0..o(n-1), each with a Transform.</summary>
        internal static SceneState Grid(int n)
        {
            var state = new SceneState();
            for (int i = 0; i < n; i++)
                state.Apply(Step("o" + i, "created", null, new[] { "UnityEngine.Transform" }, ("UnityEngine.Transform#0", "m_LocalPosition.x", "0")));
            return state;
        }

        /// <summary>A step that moves <paramref name="id"/> to x = <paramref name="x"/>, its other state as <paramref name="like"/>.</summary>
        internal static SceneStep Move(string sceneId, string id, int x, SceneObjectState like = null)
        {
            var step = new SceneStep { SceneId = sceneId };
            SceneObjectState after = like != null
                ? JsonUtility.FromJson<SceneObjectState>(JsonUtility.ToJson(like))
                : new SceneObjectState { name = id, localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform" } };
            after.localPosition.x = x;
            var change = new ObjectChange
            {
                ObjectId = id, Type = ObjectChangeType.Changed, AssetGuids = new string[0],
                Before = new SceneObjectState { name = id, componentTypes = new[] { "UnityEngine.Transform" } },
                After = after
            };
            change.Properties.Add(new PropertyChange { Component = "UnityEngine.Transform#0", Path = "m_LocalPosition.x", Before = "", After = x.ToString() });
            step.Objects.Add(change);
            return step;
        }

        private static SceneStep Step(string id, string kind, string removed, string[] types, params (string component, string path, string value)[] values)
        {
            var step = new SceneStep { SceneId = "s" };
            var change = new ObjectChange
            {
                ObjectId = id, AssetGuids = new string[0],
                Type = kind == "created" ? ObjectChangeType.Created : ObjectChangeType.Changed,
                After = new SceneObjectState { name = id, localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = types }
            };
            if (removed != null) change.ComponentsRemoved.Add(removed);
            foreach (var (component, path, value) in values)
                change.Properties.Add(new PropertyChange { Component = component, Path = path, Before = "", After = value });
            step.Objects.Add(change);
            return step;
        }

        internal static double Median(List<double> values)
        {
            values.Sort();
            return values[values.Count / 2];
        }

        internal static IEnumerator Quiet(EngineStepWriter writer, string sceneId)
        {
            int count = writer.StepCount(sceneId);
            double until = EditorApplication.timeSinceStartup + QuietSeconds;
            while (EditorApplication.timeSinceStartup < until)
            {
                if (writer.StepCount(sceneId) != count) { count = writer.StepCount(sceneId); until = EditorApplication.timeSinceStartup + QuietSeconds; }
                yield return null;
            }
        }

        internal static IEnumerator WaitUntil(Func<bool> condition, string what)
        {
            double end = EditorApplication.timeSinceStartup + TimeoutSeconds;
            while (!condition())
            {
                if (EditorApplication.timeSinceStartup > end) Assert.Fail("Timed out waiting for " + what);
                yield return null;
            }
        }
    }
}
