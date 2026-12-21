using System.Collections.Generic;
using System.Diagnostics;
using NUnit.Framework;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>The A/B of U035 (#199): A applies a step through its JSON (the record's payload), B from the step itself.
    /// Run alone with <c>-testFilter StepApplyBench</c>; each case alternates A and B for three rounds.</summary>
    public class StepApplyBench
    {
        private static SceneStep Big(int values)
        {
            var state = new SceneObjectState { name = "a", active = true, localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform" } };
            var step = new SceneStep { SceneId = "s" };
            var change = new ObjectChange { ObjectId = "a", Type = ObjectChangeType.Changed, After = state, Before = state, AssetGuids = new string[0] };
            for (int i = 0; i < values; i++)
                change.Properties.Add(new PropertyChange { Component = "UnityEngine.MeshFilter#0", Path = "m_Mesh.v" + i, Before = "1", After = "2.5" });
            step.Objects.Add(change);
            return step;
        }

        [Test, Explicit("U035's A/B")]
        public void Bench([Values(1, 8192)] int values)
        {
            SceneStep step = Big(values);
            int reps = values == 1 ? 2000 : 6;
            var clock = new Stopwatch();
            var a = new List<double>();
            var b = new List<double>();
            for (int round = 0; round < 3; round++)
            {
                var state = new SceneState();
                clock.Restart();
                for (int i = 0; i < reps; i++) state.Apply(JournalStepWriter.ToRecord(step).CopyPayload());
                a.Add(clock.Elapsed.TotalMilliseconds / reps);
                state = new SceneState();
                clock.Restart();
                for (int i = 0; i < reps; i++) state.Apply(step);
                b.Add(clock.Elapsed.TotalMilliseconds / reps);
            }
            clock.Restart();
            for (int i = 0; i < reps; i++) JournalStepWriter.ToRecord(step);
            Debug.Log(string.Format(System.Globalization.CultureInfo.InvariantCulture,
                "HSBENCH35 {0} values: apply through ToRecord and the JSON parse (A) {1:F3} / {2:F3} / {3:F3} ms, from the step (B) {4:F3} / {5:F3} / {6:F3} ms; ToRecord alone {7:F3} ms",
                values, a[0], a[1], a[2], b[0], b[1], b[2], clock.Elapsed.TotalMilliseconds / reps));
        }
    }
}
