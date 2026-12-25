using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using NUnit.Framework;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>#199's benchmark tier: record, checkpoint, save, open, jump and decode on scenes of 1,000, 5,000 and
    /// 20,000 real objects, each against a pinned budget, so a slowdown fails the build. Rounds are in
    /// OPTIMISATION_LOG.md (U020 on); budgets are about 3 times the medians of the A/A runs logged there.</summary>
    [Category("Perf")]
    public class PerfTests
    {
        private const int Steps = 300;

        // #283 decision 42 (the PC can be busy): budgets scale with how slow a fixed CPU spin runs against its time on an idle PC,
        // never below 1 (a fast PC keeps the exact budget) and never above MaxLoad (a real slowdown of 4 times still fails).
        internal const double MaxLoad = 4, SpinIdleMs = 40;

        internal static double LoadFactor(double spinMs, double idleMs = SpinIdleMs) => Math.Min(MaxLoad, Math.Max(1, spinMs / idleMs));

        // The fastest of several runs of the same kind of work the budgets time (strings, a dictionary, allocation), so a PC
        // that is slow for it reads as load and one preempted run does not. Plain integer maths did not feel the load.
        internal static double SpinMs()
        {
            var clock = new Stopwatch();
            double best = double.MaxValue;
            for (int r = 0; r < 7; r++)
            {
                clock.Restart();
                var map = new Dictionary<string, string>(StringComparer.Ordinal);
                for (int i = 0; i < 100000; i++) map["GlobalObjectId_V1-2-" + i] = i.ToString();
                int hits = 0;
                for (int i = 0; i < 100000; i++) if (map.TryGetValue("GlobalObjectId_V1-2-" + (i * 7 % 100000), out string v) && v.Length > 0) hits++;
                if (hits == 42) Debug.Log("spin"); // keeps the loop
                best = Math.Min(best, clock.Elapsed.TotalMilliseconds);
            }
            return best;
        }

        [Test]
        public void TheLoadMarginIsOneOnAnIdlePcAndCappedWhenSlow()
        {
            Assert.AreEqual(1, LoadFactor(SpinIdleMs / 2), "a fast PC keeps the exact budget");
            Assert.AreEqual(1, LoadFactor(SpinIdleMs));
            Assert.AreEqual(2.5, LoadFactor(SpinIdleMs * 2.5), 1e-9, "a busy PC scales the budget by its slowdown");
            Assert.AreEqual(MaxLoad, LoadFactor(SpinIdleMs * 100), "a real regression of more than 4 times still fails");
        }

        private struct Budget
        {
            public double Read, Checkpoint, Record, Worst, Save, Open, FarJump, OneStep, Decode, CatchUp;

            public Budget Scaled(double k) => new Budget
            {
                Read = Read * k, Checkpoint = Checkpoint * k, Record = Record * k, Worst = Worst * k, Save = Save * k, Open = Open * k,
                FarJump = FarJump * k, OneStep = OneStep * k, Decode = Decode * k, CatchUp = CatchUp * k
            };
        }

        // Milliseconds; 20,000 objects scale the 5,000-object budgets by 4 (all of these are linear in the scene). Open, far
        // jump and decode were tightened after U030 (about 3 to 4 times its medians). U031 added the worst step write (a
        // checkpoint packs on a worker) and tightened checkpoint and save; save now waits for a pack still running.
        private static Budget BudgetFor(int objects)
        {
            double k = objects / 5000.0;
            return new Budget
            {
                Read = 12000 * k, Checkpoint = 400 * Math.Max(1, k), Record = 1.5, Worst = 50 * Math.Max(1, k), Save = 1000 * Math.Max(1, k),
                Open = 200 * k, FarJump = 200 * k, OneStep = 50, Decode = 200 * k,
                // #269's compare at capture start (a decode and a whole-state compare): open's budget, floored at 5,000 objects
                // like checkpoint and save (it measured 42 ms at 1,000 against open's 40 once #199 tightened open).
                CatchUp = 200 * Math.Max(1, k)
            };
        }

        private string folder;
        private int savedEvery;

        [SetUp]
        public void SetUp()
        {
            folder = Path.Combine(Path.GetTempPath(), "hs199-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            savedEvery = EngineStepWriter.CheckpointEvery;
            EngineStepWriter.CheckpointEvery = EngineStepWriter.DefaultCheckpointEvery;
        }

        [TearDown]
        public void TearDown()
        {
            EngineStepWriter.CheckpointEvery = savedEvery;
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
        }

        [TestCase(1000)]
        [TestCase(5000)]
        [TestCase(20000)]
        public void BudgetsHold(int objects)
        {
            double load = LoadFactor(SpinMs());
            Budget budget = BudgetFor(objects);
            string journal = Path.Combine(folder, "engine.journal"), file = Path.Combine(folder, "Big.hindsight");
            Func<string, string> fileOf = id => id == "big" ? file : null;
            Scene scene = EditorSceneManager.NewPreviewScene();
            var clock = new Stopwatch();
            try
            {
                var ids = new Dictionary<SessionId, string>();
                var all = new List<GameObject>();
                for (int i = 0; i < objects; i++)
                {
                    GameObject go = GameObject.CreatePrimitive(i % 2 == 0 ? PrimitiveType.Cube : PrimitiveType.Sphere);
                    go.name = "HS_" + i;
                    SceneManager.MoveGameObjectToScene(go, scene);
                    if (i % 10 != 0) go.transform.SetParent(all[i - i % 10].transform, false);
                    go.transform.localPosition = new Vector3(i % 71, i % 13, i % 29);
                    ids[SessionId.Of(go)] = "o" + i;
                    all.Add(go);
                }

                clock.Restart();
                SceneState baseline = SceneState.Read(scene, go => ids[SessionId.Of(go)]);
                double read = clock.Elapsed.TotalMilliseconds;

                double baselineMs, worst = 0, save, open, decode, pack;
                var record = new List<double>();
                using (var writer = new EngineStepWriter(journal, null, null, fileOf))
                {
                    clock.Restart();
                    writer.Baseline("big", baseline);
                    baselineMs = clock.Elapsed.TotalMilliseconds;
                    var random = new System.Random(objects);
                    for (int i = 1; i <= Steps; i++)
                    {
                        string id = "o" + random.Next(objects);
                        SceneStep step = CheckpointTests.Move("big", id, i, baseline.Objects[id].State);
                        clock.Restart();
                        writer.Write(step);
                        double ms = clock.Elapsed.TotalMilliseconds;
                        worst = Math.Max(worst, ms); // a step that makes a checkpoint is the editor's longest stall
                        if (i % EngineStepWriter.CheckpointEvery != 0) record.Add(ms);
                    }
                    clock.Restart();
                    writer.Saved("big");
                    save = clock.Elapsed.TotalMilliseconds;
                    writer.Saved("big", opened: true, file: "big-file"); // as capture keeps the saved scene file's fingerprint (U032)
                }

                // A later session opening the unchanged scene file adopts the state kept for it instead of reading the scene (U032).
                // The median of three, as every other timing here: one reopen on a busy disk was 4 times the others.
                var reopens = new List<double>();
                for (int r = 0; r < 3; r++)
                {
                    clock.Restart();
                    using (var writer = new EngineStepWriter(journal, null, null, fileOf))
                    {
                        Assert.IsNotNull(writer.Reopened("big", "big-file"), "the unchanged scene file is adopted");
                        reopens.Add(clock.Elapsed.TotalMilliseconds);
                    }
                }
                double reopen = Median(reopens);

                SceneState end;
                clock.Restart();
                using (var writer = new EngineStepWriter(journal, null, null, fileOf))
                {
                    end = writer.StateAt("big", writer.StepCount("big"), out _);
                    open = clock.Elapsed.TotalMilliseconds;
                    Assert.AreEqual(Steps, writer.StepCount("big"));

                    var far = new List<double>();
                    foreach (int k in new[] { 290, 5, 150, 299, 60, 220 })
                    {
                        clock.Restart();
                        writer.StateAt("big", k, out _);
                        far.Add(clock.Elapsed.TotalMilliseconds);
                    }
                    var one = new List<double>();
                    for (int k = 120; k < 130; k++)
                    {
                        writer.StateAt("big", k, out _);
                        clock.Restart();
                        writer.StateAt("big", k + 1, out _);
                        one.Add(clock.Elapsed.TotalMilliseconds);
                    }

                    clock.Restart();
                    byte[] raw = end.ToBytes();
                    byte[] blob = EngineStepWriter.Codec.Compress(raw);
                    pack = clock.Elapsed.TotalMilliseconds;
                    var decodes = new List<double>();
                    for (int r = 0; r < 3; r++)
                    {
                        clock.Restart();
                        SceneState.FromBytes(EngineStepWriter.Codec.Decompress(blob, raw.Length));
                        decodes.Add(clock.Elapsed.TotalMilliseconds);
                    }
                    decode = Median(decodes);

                    string report = string.Format(System.Globalization.CultureInfo.InvariantCulture,
                        "HSPERF199 {0} objects, {1} steps: read {2:F0} ms; reopen {15:F0} ms; baseline {3:F0} ms; checkpoint pack {4:F0} ms; record median {5:F3} ms, p95 {6:F3} ms, worst {7:F1} ms; save {8:F0} ms; open {9:F0} ms; far jump median {10:F0} ms; one step median {11:F2} ms; decode median {12:F0} ms; checkpoint {13:F2} MB raw, {14:F2} MB packed",
                        objects, Steps, read, baselineMs, pack, Median(record), Percentile(record, 0.95), worst, save, open, Median(far), Median(one), decode, raw.Length / 1048576.0, blob.Length / 1048576.0, reopen);
                    load = Math.Max(load, LoadFactor(SpinMs()));
                    report += string.Format(System.Globalization.CultureInfo.InvariantCulture, "; spin {0:F1} ms, load margin x{1:F2}", SpinMs(), load);
                    Debug.Log(report);
                    budget = budget.Scaled(load);
                    Assert.Less(read, budget.Read, "read: " + report);
                    Assert.Less(pack, budget.Checkpoint, "checkpoint pack: " + report);
                    Assert.Less(baselineMs, budget.Checkpoint, "baseline: " + report);
                    Assert.Less(Median(record), budget.Record, "record: " + report);
                    Assert.Less(worst, budget.Worst, "worst step write (a checkpoint packs on a worker, U031): " + report);
                    Assert.Less(save, budget.Save, "save: " + report);
                    Assert.Less(open, budget.Open, "open: " + report);
                    Assert.Less(reopen, budget.Open, "reopen: " + report);
                    Assert.Less(Median(far), budget.FarJump, "far jump: " + report);
                    Assert.Less(Median(one), budget.OneStep, "one step: " + report);
                    Assert.Less(decode, budget.Decode, "decode: " + report);
                }
                Assert.AreEqual(baseline.Objects.Count, end.Objects.Count);

                // #269: capture adopting the unchanged scene again (each domain reload) first compares it with the
                // recorded state at the position. A: adopted as before, B: with that compare; neither writes a step.
                var adopt = new double[2];
                SceneState live = end.Clone();
                foreach (RecordedObject o in live.Objects.Values) _ = o.Values; // as a whole-scene read gives it: not packed
                for (int ab = 0; ab < 2; ab++)
                    using (var writer = new EngineStepWriter(journal, null, null, fileOf))
                    {
                        clock.Restart();
                        writer.Baseline("big", live.Clone(), ab == 0 ? null : HindsightSceneCapture.ChangesOutside);
                        adopt[ab] = clock.Elapsed.TotalMilliseconds;
                        Assert.AreEqual(Steps, writer.StepCount("big"), "no catch-up step for the unchanged scene");
                    }
                string adopted = string.Format(System.Globalization.CultureInfo.InvariantCulture,
                    "HSPERF269 {0} objects: adopt again {1:F0} ms, with the catch-up compare {2:F0} ms", objects, adopt[0], adopt[1]);
                Debug.Log(adopted);
                Assert.Less(adopt[1], budget.CatchUp * Math.Max(load, LoadFactor(SpinMs())), adopted);
            }
            finally { EditorSceneManager.ClosePreviewScene(scene); }
        }

        private static double Median(List<double> values) => Percentile(values, 0.5);

        private static double Percentile(List<double> values, double p)
        {
            var sorted = new List<double>(values);
            sorted.Sort();
            return sorted[Math.Min(sorted.Count - 1, (int)(p * sorted.Count))];
        }
    }
}
