using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>#177: per-property change detection. Each user operation makes exactly one step, after a settle
    /// period, holding only the properties that changed; editor noise and unchanged values make none.</summary>
    public class ChangeDetectionTests
    {
        private const double TimeoutSeconds = 15;
        // Longer than the settle time (and its drag stretch), so a second step would have appeared by then.
        private const double QuietSeconds = 1.0;
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;

        [Serializable] private class Payload { public int schemaVersion; public string objectId; public State before; public State after; public Change[] objects; }
        [Serializable] private class Change { public string objectId; public string change; public State before; public State after; public Property[] properties; public string[] componentsAdded; public string[] componentsRemoved; }
        [Serializable] private class Property { public string component; public string path; public string before; public string after; }
        [Serializable] private class State { public string name; public string parentId; public bool active; public Vector3 localPosition; public string[] componentTypes; }

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            captured.Clear();
            HindsightSceneCapture.RecordCaptured += OnCaptured;
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            HindsightSceneCapture.RecordCaptured -= OnCaptured;
            Selection.activeObject = null;
            yield return null;
        }

        [UnityTest]
        public IEnumerator FirstChangeInANewSceneIsRecorded()
        {
            Undo.IncrementCurrentGroup();
            var go = new GameObject("HS_First");
            Undo.RegisterCreatedObjectUndo(go, "Create HS_First");
            yield return OneStep();
            Assert.AreEqual("object-created", captured[0].Kind);
            Assert.AreEqual("HS_First", Read(captured[0]).after.name);
        }

        [UnityTest]
        public IEnumerator MovingOneAxisRecordsOnlyThatProperty()
        {
            GameObject go = null;
            yield return Existing("HS_Axis", g => go = g);
            Edit(go.transform, () => go.transform.localPosition = new Vector3(2, 0, 0));
            yield return OneStep();
            Change change = OnlyObject(captured[0], go);
            Assert.AreEqual("transform-changed", captured[0].Kind);
            Property x = Find(change, "UnityEngine.Transform#0", "m_LocalPosition.x");
            Assert.AreEqual("0", x.before);
            Assert.AreEqual("2", x.after);
            Assert.AreEqual(1, change.properties.Length, "only the changed axis: " + Describe(change));
        }

        [UnityTest]
        public IEnumerator ComponentFieldEditedInTheInspectorIsOneStep()
        {
            GameObject go = null;
            yield return Existing("HS_Field", g => go = g, typeof(BoxCollider));
            var serialized = new SerializedObject(go.GetComponent<BoxCollider>());
            serialized.FindProperty("m_Size").vector3Value = new Vector3(1, 3, 1);
            Undo.IncrementCurrentGroup();
            serialized.ApplyModifiedProperties();
            yield return OneStep();
            Change change = OnlyObject(captured[0], go);
            Property y = Find(change, "UnityEngine.BoxCollider#0", "m_Size.y");
            Assert.AreEqual("1", y.before);
            Assert.AreEqual("3", y.after);
            Assert.AreEqual(1, change.properties.Length, Describe(change));
        }

        [UnityTest]
        public IEnumerator AddingAComponentIsOneStep()
        {
            GameObject go = null;
            yield return Existing("HS_Add", g => go = g);
            Undo.IncrementCurrentGroup();
            Undo.AddComponent<BoxCollider>(go);
            yield return OneStep();
            Change change = OnlyObject(captured[0], go);
            CollectionAssert.AreEqual(new[] { "UnityEngine.BoxCollider#0" }, change.componentsAdded);
            CollectionAssert.Contains(change.after.componentTypes, "UnityEngine.BoxCollider");
        }

        [UnityTest]
        public IEnumerator RemovingAComponentIsOneStep()
        {
            GameObject go = null;
            yield return Existing("HS_Remove", g => go = g, typeof(BoxCollider), typeof(SphereCollider));
            Undo.IncrementCurrentGroup();
            Undo.DestroyObjectImmediate(go.GetComponent<BoxCollider>());
            yield return OneStep();
            Change change = OnlyObject(captured[0], go);
            CollectionAssert.AreEqual(new[] { "UnityEngine.BoxCollider#0" }, change.componentsRemoved);
            CollectionAssert.DoesNotContain(change.after.componentTypes, "UnityEngine.BoxCollider");
        }

        [UnityTest]
        public IEnumerator RenameIsRecordedAsTheNameProperty()
        {
            GameObject go = null;
            yield return Existing("HS_Name", g => go = g);
            Edit(go, () => go.name = "HS_Renamed");
            yield return OneStep();
            Change change = OnlyObject(captured[0], go);
            Property name = Find(change, "UnityEngine.GameObject", "m_Name");
            Assert.AreEqual("HS_Name", name.before);
            Assert.AreEqual("HS_Renamed", name.after);
            Assert.AreEqual("HS_Renamed", change.after.name);
        }

        [UnityTest]
        public IEnumerator ParentingIsOneStepWithTheNewParent()
        {
            GameObject parent = null, child = null;
            yield return Existing("HS_Parent", g => parent = g);
            yield return Existing("HS_Child", g => child = g);
            Undo.IncrementCurrentGroup();
            Undo.SetTransformParent(child.transform, parent.transform, "Parent HS_Child");
            yield return OneStep();
            Change change = OnlyObject(captured[0], child);
            Assert.AreEqual(HindsightSceneCapture.GetObjectIdForHistory(parent), change.after.parentId);
            Assert.AreEqual(string.Empty, change.before.parentId);
        }

        [UnityTest]
        public IEnumerator MaterialOnARendererIsRecorded()
        {
            var first = new Material(Shader.Find("Hidden/InternalErrorShader")) { name = "HS_MatA" };
            var second = new Material(first) { name = "HS_MatB" };
            GameObject go = null;
            yield return Existing("HS_Renderer", g => { go = g; g.GetComponent<MeshRenderer>().sharedMaterial = first; }, typeof(MeshRenderer));
            var renderer = go.GetComponent<MeshRenderer>();
            Edit(renderer, () => renderer.sharedMaterial = second);
            yield return OneStep();
            Property slot = Find(OnlyObject(captured[0], go), "UnityEngine.MeshRenderer#0", "m_Materials.Array.data[0]");
            StringAssert.Contains("HS_MatA", slot.before);
            StringAssert.Contains("HS_MatB", slot.after);
        }

        [UnityTest]
        public IEnumerator MovingTwoObjectsInOneOperationIsOneStep()
        {
            GameObject a = null, b = null;
            yield return Existing("HS_MultiA", g => a = g);
            yield return Existing("HS_MultiB", g => b = g);
            Undo.IncrementCurrentGroup();
            Undo.RecordObjects(new UnityEngine.Object[] { a.transform, b.transform }, "Move two");
            a.transform.localPosition = Vector3.one;
            b.transform.localPosition = Vector3.one * 2;
            Undo.FlushUndoRecordObjects();
            yield return OneStep();
            Payload payload = Read(captured[0]);
            Assert.AreEqual(2, payload.objects.Length);
            var ids = new HashSet<string> { payload.objects[0].objectId, payload.objects[1].objectId };
            Assert.IsTrue(ids.SetEquals(new[] { Id(a), Id(b) }));
        }

        [UnityTest]
        public IEnumerator ManyUpdatesInOneOperationAreOneStep()
        {
            GameObject go = null;
            yield return Existing("HS_Drag", g => go = g);
            Undo.IncrementCurrentGroup();
            for (int i = 1; i <= 5; i++)
            {
                Undo.RecordObject(go.transform, "Drag");
                go.transform.localPosition = new Vector3(i, 0, 0);
                Undo.FlushUndoRecordObjects();
                yield return null;
            }
            yield return OneStep();
            Property x = Find(OnlyObject(captured[0], go), "UnityEngine.Transform#0", "m_LocalPosition.x");
            Assert.AreEqual("0", x.before);
            Assert.AreEqual("5", x.after);
        }

        [UnityTest]
        public IEnumerator SelectionAndUnchangedValuesRecordNothing()
        {
            GameObject go = null;
            yield return Existing("HS_Quiet", g => go = g);
            Selection.activeObject = go;
            Edit(go.transform, () => go.transform.localPosition = Vector3.zero);
            yield return Quiet();
            Assert.AreEqual(0, captured.Count, "no step without a real change");
        }

        [UnityTest]
        public IEnumerator MovingAnObjectBeforeItsCreationSettlesIsAStepOfItsOwn()
        {
            bool reported = false;
            Action onChanged = () => reported = true;
            EditorApplication.hierarchyChanged += onChanged;
            Undo.IncrementCurrentGroup();
            var go = new GameObject("HS_MadeThenMoved");
            Undo.RegisterCreatedObjectUndo(go, "Create HS_MadeThenMoved");
            yield return WaitUntil(() => reported, "the creation to be reported");
            EditorApplication.hierarchyChanged -= onChanged;

            // A new operation inside the settle time: its Undo report commits the creation, whose values are already moved.
            Edit(go.transform, () => go.transform.localPosition = new Vector3(2, 0, 0));
            yield return WaitUntil(() => captured.Count >= 2, "two steps");
            yield return Quiet();

            Assert.AreEqual(2, captured.Count, string.Join(", ", captured.ConvertAll(r => r.Kind)));
            Assert.AreEqual("object-created", captured[0].Kind);
            Assert.AreEqual(Vector3.zero, Read(captured[0]).after.localPosition, "created where it was made");
            Assert.AreEqual("transform-changed", captured[1].Kind);
            Property x = Find(OnlyObject(captured[1], go), "UnityEngine.Transform#0", "m_LocalPosition.x");
            Assert.AreEqual("0", x.before);
            Assert.AreEqual("2", x.after);
        }

        [UnityTest]
        public IEnumerator UndoOfAFieldEditIsNoStepAndTheNextEditStartsFromIt()
        {
            // #178: Unity's undo moves the scene's position back instead of recording the reverse as a step, and the
            // recorded values follow it, so the next edit's 'before' is the undone value.
            GameObject go = null;
            yield return Existing("HS_Undo", g => go = g, typeof(BoxCollider));
            var box = go.GetComponent<BoxCollider>();
            Edit(box, () => box.isTrigger = true);
            yield return OneStep();
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(go.scene);
            int at = HindsightRestore.Instance.Position(sceneId);
            captured.Clear();
            Undo.PerformUndo();
            Assert.IsFalse(box.isTrigger);
            yield return Quiet();
            Assert.AreEqual(0, captured.Count, "no step for the undo: " + string.Join(", ", captured.ConvertAll(r => r.Kind)));
            Assert.AreEqual(at - 1, HindsightRestore.Instance.Position(sceneId), "the undo moved the position back");
            Edit(box, () => box.isTrigger = true);
            yield return OneStep();
            Property trigger = Find(OnlyObject(captured[0], go), "UnityEngine.BoxCollider#0", "m_IsTrigger");
            Assert.AreEqual("0", trigger.before);
            Assert.AreEqual("1", trigger.after);
        }

        [UnityTest]
        public IEnumerator CostPerChangeOnA5000ObjectSceneIsSmall()
        {
            var roots = new List<GameObject>();
            for (int i = 0; i < 50; i++)
            {
                var root = new GameObject("HS_Big" + i);
                roots.Add(root);
                for (int j = 0; j < 99; j++) new GameObject("HS_Leaf").transform.SetParent(root.transform, false);
            }
            yield return Quiet();
            captured.Clear();

            // The median of many samples: this PC runs other jobs, so single samples are noisy.
            const int changes = 21;
            var changeCosts = new List<double>();
            var createCosts = new List<double>();
            for (int i = 0; i < changes; i++)
            {
                Transform target = roots[i].transform.GetChild(i);
                TimeSpan start = HindsightSceneCapture.RecorderTime;
                Edit(target, () => target.localPosition = new Vector3(i + 1, 0, 0));
                int expected = captured.Count + 1;
                yield return WaitUntil(() => captured.Count >= expected, "step " + expected);
                changeCosts.Add((HindsightSceneCapture.RecorderTime - start).TotalMilliseconds);

                start = HindsightSceneCapture.RecorderTime;
                Undo.IncrementCurrentGroup();
                var created = new GameObject("HS_BigNew" + i);
                Undo.RegisterCreatedObjectUndo(created, "Create");
                expected = captured.Count + 1;
                yield return WaitUntil(() => captured.Count >= expected, "create " + expected);
                createCosts.Add((HindsightSceneCapture.RecorderTime - start).TotalMilliseconds);
            }
            changeCosts.Sort();
            createCosts.Sort();
            double perChange = changeCosts[changes / 2], perCreate = createCosts[changes / 2];

            double meanChange = 0, meanCreate = 0;
            foreach (double c in changeCosts) meanChange += c / changes;
            foreach (double c in createCosts) meanCreate += c / changes;
            Debug.Log($"HSPERF 5000 objects: median {perChange:F3} ms (mean {meanChange:F3}) per property change, median {perCreate:F3} ms (mean {meanCreate:F3}) per create");
            Assert.Less(perChange, 1.0, "recorder time per property change on 5,000 objects");
            Assert.Less(perCreate, 2.0, "recorder time per create on 5,000 objects");
        }

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        /// <summary>Makes an object outside any step under test, then forgets what it recorded.</summary>
        private IEnumerator Existing(string name, Action<GameObject> made, params Type[] components)
        {
            var go = new GameObject(name, components);
            made(go);
            yield return Quiet();
            captured.Clear();
        }

        private static void Edit(UnityEngine.Object target, Action change)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(target, "Edit");
            change();
            Undo.FlushUndoRecordObjects();
        }

        private IEnumerator OneStep()
        {
            yield return WaitUntil(() => captured.Count > 0, "a step");
            yield return Quiet();
            Assert.AreEqual(1, captured.Count, "exactly one step per operation: " + string.Join(", ", captured.ConvertAll(r => r.Kind)));
        }

        private static IEnumerator Quiet()
        {
            double end = EditorApplication.timeSinceStartup + QuietSeconds;
            while (EditorApplication.timeSinceStartup < end) yield return null;
        }

        private static string Id(GameObject go) => HindsightSceneCapture.GetObjectIdForHistory(go);

        private static Payload Read(HistoryRecord record)
            => JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(record.CopyPayload()));

        private static Change OnlyObject(HistoryRecord record, GameObject go)
        {
            Payload payload = Read(record);
            Assert.AreEqual(2, payload.schemaVersion);
            Assert.IsNotNull(payload.objects);
            Assert.AreEqual(1, payload.objects.Length, "one object in the step");
            Assert.AreEqual(Id(go), payload.objects[0].objectId);
            Assert.AreEqual(Id(go), payload.objectId, "the first object also fills the v1 fields");
            return payload.objects[0];
        }

        private static Property Find(Change change, string component, string path)
        {
            foreach (Property property in change.properties ?? new Property[0])
                if (property.component == component && property.path == path) return property;
            Assert.Fail(component + " " + path + " not recorded: " + Describe(change));
            return null;
        }

        private static string Describe(Change change)
        {
            var parts = new List<string>();
            foreach (Property p in change.properties ?? new Property[0]) parts.Add(p.component + ":" + p.path + "=" + p.before + "->" + p.after);
            return string.Join("; ", parts);
        }

        private static IEnumerator WaitUntil(Func<bool> condition, string what)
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
