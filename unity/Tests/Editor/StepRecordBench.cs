using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using NUnit.Framework;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>What recording, jumping, saving and opening cost per step (#199, U037), on steps of 1 and of 8,192 values
    /// in a scene of one object, so the scene's own size (see PerfTests) stays out of it. Run alone with
    /// <c>-testFilter StepRecordBench</c>; the medians of five rounds.</summary>
    public class StepRecordBench
    {
        private static SceneStep Step(int values, int n)
        {
            var state = new SceneObjectState { name = "a", active = true, localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform" } };
            var step = new SceneStep { SceneId = "s", Name = "Move", UtcTicks = 638000000000000000L + n };
            var change = new ObjectChange { ObjectId = "GlobalObjectId_V1-2-9fc0d4010bbf28b4594072e72b8655ab-1234567-0", Type = ObjectChangeType.Changed, After = state, Before = state, AssetGuids = new string[0] };
            for (int i = 0; i < values; i++)
                change.Properties.Add(new PropertyChange
                {
                    Component = "UnityEngine.MeshFilter#0", Path = "m_Mesh.data[" + i + "].x",
                    Before = ((i * 37 + n) % 1000 / 7f).ToString("R", CultureInfo.InvariantCulture), After = ((i * 37 + n + 1) % 1000 / 7f).ToString("R", CultureInfo.InvariantCulture)
                });
            step.Objects.Add(change);
            return step;
        }

        private const int Rounds = 10;

        [Test, Explicit("U037's profile and A/B")]
        public void Bench([Values(1, 8192)] int values)
        {
            int steps = values == 1 ? 90 : 20; // below CheckpointEvery: a jump to the end applies every step
            var times = new SortedDictionary<string, List<double>>(StringComparer.Ordinal);
            void Add(string name, double ms) { if (!times.TryGetValue(name, out List<double> list)) times[name] = list = new List<double>(); list.Add(ms); }
            long journalBytes = 0, fileBytes = 0;
            for (int round = 0; round < Rounds; round++)
            {
                string folder = Path.Combine(Path.GetTempPath(), "hsbench37-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(folder);
                try
                {
                    string journal = Path.Combine(folder, "engine.journal"), file = Path.Combine(folder, "S.hindsight");
                    Func<string, string> fileOf = id => id == "s" ? file : null;
                    var made = new List<SceneStep>();
                    for (int i = 0; i < steps; i++) made.Add(Step(values, i));
                    var clock = Stopwatch.StartNew();
                    foreach (SceneStep step in made) JournalStepWriter.ToRecord(step);
                    Add("1 record: ToRecord", clock.Elapsed.TotalMilliseconds / steps);
                    var state = new SceneState();
                    clock.Restart();
                    foreach (SceneStep step in made) state.Apply(step);
                    Add("1 record: apply", clock.Elapsed.TotalMilliseconds / steps);
                    using (var writer = new EngineStepWriter(journal, null, null, fileOf))
                    {
                        writer.Baseline("s", new SceneState());
                        clock.Restart();
                        foreach (SceneStep step in made)
                        {
                            long before = GC.GetTotalMemory(false);
                            clock.Restart();
                            writer.Write(step);
                            Add("1 record: Write, one step", clock.Elapsed.TotalMilliseconds);
                            Add("6 KB allocated by Write, one step (not ms)", (GC.GetTotalMemory(false) - before) / 1024.0);
                        }
                    }
                    journalBytes = new FileInfo(journal).Length;
                    clock.Restart();
                    using (var writer = new EngineStepWriter(journal, null, null, fileOf))
                    {
                        Add("4 open: journal", clock.Elapsed.TotalMilliseconds);
                        clock.Restart();
                        writer.StateAt("s", steps, out _);
                        Add("2 jump: all steps applied, per step", clock.Elapsed.TotalMilliseconds / steps);
                        clock.Restart();
                        for (int i = 0; i < steps; i++) Hindsight.Editor.Timeline.SceneHistorySource.Label(writer.RecordAt("s", i));
                        Add("5 timeline: label, per step", clock.Elapsed.TotalMilliseconds / steps);
                        clock.Restart();
                        writer.Saved("s");
                        Add("3 save: whole", clock.Elapsed.TotalMilliseconds);
                    }
                    fileBytes = new FileInfo(file).Length;
                    List<byte[]> stored = HindsightFile.Read(file).Steps; // what the editor reads: CopyPayload is JSON whatever is stored
                    clock.Restart();
                    foreach (byte[] payload in stored) SceneState.ObjectIds(payload);
                    Add("2 jump: ObjectIds, per step", clock.Elapsed.TotalMilliseconds / steps);
                    clock.Restart();
                    using (new EngineStepWriter(journal, null, null, fileOf)) Add("4 open: file", clock.Elapsed.TotalMilliseconds);
                }
                finally { Directory.Delete(folder, true); }
            }
            foreach (KeyValuePair<string, List<double>> t in times)
            {
                t.Value.Sort();
                Debug.Log(string.Format(CultureInfo.InvariantCulture, "HSBENCH37 {0} values | {1} | {2:F3} ms ({3:F3} to {4:F3}), slowest 1 in 100 {5:F3}, n {6}", values, t.Key,
                    t.Value[t.Value.Count / 2], t.Value[0], t.Value[t.Value.Count - 1], t.Value[(t.Value.Count * 99 - 1) / 100], t.Value.Count));
            }
            Debug.Log(string.Format(CultureInfo.InvariantCulture, "HSBENCH37 {0} values | bytes | journal {1}, file {2}, {3} steps", values, journalBytes, fileBytes, steps));
        }
    }
}
