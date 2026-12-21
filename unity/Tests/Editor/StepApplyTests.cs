using System.Collections.Generic;
using System.Diagnostics;
using NUnit.Framework;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>U035 (#199): the step writer applies a step to the current state from the step itself, not by parsing the JSON it
    /// just wrote. The two must give the same state.</summary>
    public class StepApplyTests
    {
        private static SceneObjectState State(string name, string parent, int sibling, float x) => new SceneObjectState
        {
            name = name, parentId = parent, siblingIndex = sibling, active = true, localPosition = new Vector3(x, 0.1f, -3.25f),
            localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform", "UnityEngine.BoxCollider" }
        };

        private static SceneStep Step(params ObjectChange[] changes)
        {
            var step = new SceneStep { SceneId = "s" };
            step.Objects.AddRange(changes);
            return step;
        }

        private static ObjectChange Change(string id, ObjectChangeType type, SceneObjectState after, string removed = null, params (string component, string path, string value)[] values)
        {
            var change = new ObjectChange { ObjectId = id, Type = type, After = after, AssetGuids = new string[0], Before = type == ObjectChangeType.Created ? null : State(id, null, 0, 0) };
            foreach (var (component, path, value) in values) change.Properties.Add(new PropertyChange { Component = component, Path = path, Before = "", After = value });
            if (removed != null) change.ComponentsRemoved.Add(removed);
            return change;
        }

        private static IEnumerable<SceneStep> Script()
        {
            yield return Step(Change("a", ObjectChangeType.Created, State("a", null, 0, 1), null, ("UnityEngine.Transform#0", "m_LocalPosition.x", "1"), ("UnityEngine.BoxCollider#0", "m_Size.x", "2")),
                Change("b", ObjectChangeType.Created, State("b", "a", 0, 2), null, ("UnityEngine.Transform#0", "m_LocalPosition.x", "2")),
                Change("c", ObjectChangeType.Created, State("c", "a", 0, 3), null, ("UnityEngine.Transform#0", "m_LocalPosition.x", "3")));
            yield return Step(Change("b", ObjectChangeType.Changed, State("b", "a", 1, 5.123456f), null, ("UnityEngine.Transform#0", "m_LocalPosition.x", "5.123456")));
            yield return Step(Change("a", ObjectChangeType.Changed, State("a", null, 0, 1), "UnityEngine.BoxCollider#0"));
            yield return Step(Change("c", ObjectChangeType.Deleted, null));
            yield return Step(Change("b", ObjectChangeType.Changed, State("b", null, 0, 5), null, ("UnityEngine.Transform#0", "m_LocalPosition.y", ""))); // reparented, and a value emptied
        }

        [Test]
        public void ApplyingAStepFromItselfGivesTheStateOfApplyingItsRecord()
        {
            var direct = new SceneState();
            var viaJson = new SceneState();
            int n = 0;
            foreach (SceneStep step in Script())
            {
                direct.Apply(step);
                viaJson.Apply(JournalStepWriter.ToRecord(step).CopyPayload());
                n++;
                Assert.IsEmpty(direct.Differences(viaJson, 10), "after step " + n);
                Assert.IsEmpty(viaJson.Differences(direct, 10), "after step " + n);
                Assert.IsTrue(direct.Same(viaJson), "after step " + n);
            }
            Assert.AreEqual(2, direct.Objects.Count);
        }

        [Test]
        public void TheWriterTracksAStepWithoutParsingItsJson()
        {
            string path = System.IO.Path.Combine(System.IO.Path.GetTempPath(), "hs199d-" + System.Guid.NewGuid().ToString("N"));
            System.IO.Directory.CreateDirectory(path);
            try
            {
                using (var writer = new EngineStepWriter(System.IO.Path.Combine(path, "e.journal"), null, null, id => null))
                {
                    writer.Baseline("s", new SceneState());
                    int start = SceneState.JsonParses;
                    foreach (SceneStep step in Script()) writer.Write(step);
                    Assert.AreEqual(start, SceneState.JsonParses, "a written step is applied from the step, not parsed again");
                }
            }
            finally { System.IO.Directory.Delete(path, true); }
        }
    }
}
