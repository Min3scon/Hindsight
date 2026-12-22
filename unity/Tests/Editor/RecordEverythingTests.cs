using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using System.Text;
using Hindsight.Data;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>#194: every kind of change in the editor scene makes exactly one step, including changes made without
    /// Undo, and the preview replays the recorded field values.</summary>
    public class RecordEverythingTests
    {
        private const double TimeoutSeconds = 15;
        private const double QuietSeconds = 1.0;
        private const string Fixture = "Hindsight.Tests.Fixtures.HindsightFieldFixture#0";
        private const string Box = "UnityEngine.BoxCollider#0";
        private const string GameObjectKey = "UnityEngine.GameObject";
        private const string PrefabPath = "Assets/HS_OverridePrefab.prefab";
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;

        [Serializable] private class Payload { public Change[] objects; }
        [Serializable] private class Change { public string objectId; public string change; public State before; public State after; public Property[] properties; }
        [Serializable] private class Property { public string component; public string path; public string before; public string after; }
        [Serializable] private class State { public string name; public string parentId; public int siblingIndex; public bool active; }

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
            if (HindsightTimelineReplay.IsPreviewing)
            {
                HindsightTimelineReplay.EndPreview();
                yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            }
            AssetDatabase.DeleteAsset(PrefabPath);
            yield return null;
        }

        // ---- Serialized fields

        [UnityTest]
        public IEnumerator ArraysAndNestedStructsAreRecorded()
        {
            GameObject go = null;
            yield return Existing("HS_Arrays", g => go = g, typeof(HindsightFieldFixture));
            var fixture = go.GetComponent<HindsightFieldFixture>();
            yield return Step(() => Edit(fixture, () =>
            {
                fixture.numbers.Add(7);
                fixture.waypoints = new[] { new HindsightFieldFixture.Waypoint { position = Vector3.up, label = "a" } };
            }));
            Change change = OnlyObject(go);
            Assert.AreEqual("0", Find(change, Fixture, "numbers.Array.size").before);
            Assert.AreEqual("1", Find(change, Fixture, "numbers.Array.size").after);
            Assert.AreEqual("7", Find(change, Fixture, "numbers.Array.data[0]").after);
            Assert.AreEqual("a", Find(change, Fixture, "waypoints.Array.data[0].label").after);
            Assert.AreEqual("1", Find(change, Fixture, "waypoints.Array.data[0].position.y").after);

            yield return Step(() => Edit(fixture, () => fixture.numbers[0] = 8));
            Property element = Find(OnlyObject(go), Fixture, "numbers.Array.data[0]");
            Assert.AreEqual("7", element.before);
            Assert.AreEqual("8", element.after);
        }

        [UnityTest]
        public IEnumerator ManagedReferencesAreRecorded()
        {
            GameObject go = null;
            yield return Existing("HS_Managed", g => go = g, typeof(HindsightFieldFixture));
            var fixture = go.GetComponent<HindsightFieldFixture>();
            yield return Step(() => Edit(fixture, () => fixture.shape = new HindsightFieldFixture.Circle { radius = 2 }));
            Change change = OnlyObject(go);
            Property shape = Find(change, Fixture, "shape");
            Assert.AreEqual("type:", shape.before);
            StringAssert.Contains("Circle", shape.after);
            Assert.AreEqual("2", Find(change, Fixture, "shape.radius").after);

            yield return Step(() => Edit(fixture, () => ((HindsightFieldFixture.Circle)fixture.shape).radius = 3));
            Property radius = Find(OnlyObject(go), Fixture, "shape.radius");
            Assert.AreEqual("2", radius.before);
            Assert.AreEqual("3", radius.after);
        }

        // ---- The GameObject's own flags and the hierarchy

        [UnityTest]
        public IEnumerator TagLayerStaticAndActiveAreOneStepEach()
        {
            GameObject go = null;
            yield return Existing("HS_Flags", g => go = g);
            yield return Step(() => Edit(go, () => go.tag = "EditorOnly"));
            Assert.AreEqual("EditorOnly", Find(OnlyObject(go), GameObjectKey, "m_TagString").after);
            yield return Step(() => Edit(go, () => go.layer = 4));
            Assert.AreEqual("4", Find(OnlyObject(go), GameObjectKey, "m_Layer").after);
            yield return Step(() => Edit(go, () => GameObjectUtility.SetStaticEditorFlags(go, StaticEditorFlags.BatchingStatic)));
            Assert.AreEqual(((int)StaticEditorFlags.BatchingStatic).ToString(), Find(OnlyObject(go), GameObjectKey, "m_StaticEditorFlags").after);
            yield return Step(() => Edit(go, () => go.SetActive(false)));
            Change change = OnlyObject(go);
            Assert.AreEqual("0", Find(change, GameObjectKey, "m_IsActive").after);
            Assert.IsFalse(change.after.active);
        }

        [UnityTest]
        public IEnumerator SiblingAndRootOrderAreOneStepEach()
        {
            GameObject parent = null, first = null, last = null;
            yield return Existing("HS_OrderParent", g =>
            {
                parent = g;
                first = new GameObject("HS_OrderA");
                first.transform.SetParent(g.transform);
                new GameObject("HS_OrderB").transform.SetParent(g.transform);
                last = new GameObject("HS_OrderC");
                last.transform.SetParent(g.transform);
            });
            yield return Step(() => { Undo.IncrementCurrentGroup(); Undo.SetSiblingIndex(last.transform, 0, "Reorder"); });
            Change moved = Entry(Read(captured[0]), last);
            Assert.AreEqual(2, moved.before.siblingIndex);
            Assert.AreEqual(0, moved.after.siblingIndex);
            Assert.AreEqual(1, Entry(Read(captured[0]), first).after.siblingIndex);

            GameObject root = null;
            yield return Existing("HS_OrderRoot", g => root = g);
            yield return Step(() => { Undo.IncrementCurrentGroup(); Undo.SetSiblingIndex(root.transform, 0, "Reorder root"); });
            Assert.AreEqual(0, Entry(Read(captured[0]), root).after.siblingIndex);
        }

        // ---- Changes made without Undo (by scripts and tools)

        [UnityTest]
        public IEnumerator ChangesWithoutUndoAreRecorded()
        {
            GameObject go = null;
            yield return Existing("HS_NoUndo", g => go = g, typeof(BoxCollider));
            var box = go.GetComponent<BoxCollider>();
            Selection.activeGameObject = go;
            yield return Quiet();

            yield return Step(() => box.size = new Vector3(2, 1, 1));
            Property size = Find(OnlyObject(go), Box, "m_Size.x");
            Assert.AreEqual("1", size.before);
            Assert.AreEqual("2", size.after);

            yield return Step(() => go.name = "HS_NoUndoRenamed");
            Assert.AreEqual("HS_NoUndoRenamed", Find(OnlyObject(go), GameObjectKey, "m_Name").after);

            GameObject child = null;
            yield return Step(() =>
            {
                child = new GameObject("HS_NoUndoChild");
                child.transform.SetParent(go.transform, false);
            });
            Change created = OnlyObject(child);
            Assert.AreEqual("created", created.change);
            Assert.AreEqual(Id(go), created.after.parentId);

            string childId = Id(child);
            yield return Step(() => UnityEngine.Object.DestroyImmediate(child));
            Payload deleted = Read(captured[0]);
            Assert.AreEqual(1, deleted.objects.Length);
            Assert.AreEqual(childId, deleted.objects[0].objectId);
            Assert.AreEqual("deleted", deleted.objects[0].change);

            // No longer selected, but changed recently.
            Selection.activeObject = null;
            yield return Quiet();
            yield return Step(() => box.center = new Vector3(0, 3, 0));
            Assert.AreEqual("3", Find(OnlyObject(go), Box, "m_Center.y").after);
        }

        [UnityTest]
        public IEnumerator AChildDestroyedUnderAChangedParentIsRecorded([Values] bool hierarchyUndo)
        {
            GameObject go = null, child = null, grandchild = null;
            yield return Existing("HS_Parent", g => go = g);
            yield return Step(() =>
            {
                child = new GameObject("HS_Child");
                child.transform.SetParent(go.transform, false);
                grandchild = new GameObject("HS_Grandchild");
                grandchild.transform.SetParent(child.transform, false);
            });
            string parentId = Id(go);
            string[] ids = { Id(child), Id(grandchild) };
            yield return Step(() =>
            {
                if (hierarchyUndo) Undo.RegisterFullObjectHierarchyUndo(go, "Rebuild");
                else Edit(go.transform, () => go.transform.localPosition = Vector3.one);
                UnityEngine.Object.DestroyImmediate(child);
            });
            var deleted = new List<string>();
            var others = new List<string>();
            foreach (Change change in Read(captured[0]).objects) (change.change == "deleted" ? deleted : others).Add(change.objectId);
            CollectionAssert.AreEquivalent(ids, deleted, "the destroyed objects are deleted in the step");
            if (!hierarchyUndo) CollectionAssert.AreEqual(new[] { parentId }, others, "the parent's edit is in the same step");
        }

        // ---- Prefab instance overrides (#184 owns the prefab itself)

        [UnityTest]
        public IEnumerator PrefabOverridesAndRevertsAreOneStepEach()
        {
            var source = new GameObject("HS_Prefab", typeof(BoxCollider));
            GameObject asset = PrefabUtility.SaveAsPrefabAsset(source, PrefabPath);
            UnityEngine.Object.DestroyImmediate(source);
            GameObject instance = null;
            yield return Existing("HS_PrefabInstance", g => instance = g, prefab: asset);
            var box = instance.GetComponent<BoxCollider>();

            yield return Step(() =>
            {
                Edit(box, () => box.size = new Vector3(5, 1, 1));
                PrefabUtility.RecordPrefabInstancePropertyModifications(box);
            });
            Assert.AreEqual("5", Find(OnlyObject(instance), Box, "m_Size.x").after);
            Assert.IsTrue(PrefabUtility.HasPrefabInstanceAnyOverrides(instance, false));

            yield return Step(() => { Undo.IncrementCurrentGroup(); PrefabUtility.RevertObjectOverride(box, InteractionMode.UserAction); });
            Property reverted = Find(OnlyObject(instance), Box, "m_Size.x");
            Assert.AreEqual("5", reverted.before);
            Assert.AreEqual("1", reverted.after);
        }

        // ---- Lighting and render settings

        [UnityTest]
        public IEnumerator LightingAndRenderSettingsAreRecorded()
        {
            yield return Quiet();
            var renderSettings = (UnityEngine.Object)typeof(RenderSettings)
                .GetMethod("GetRenderSettings", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public).Invoke(null, null);
            yield return Step(() =>
            {
                var serialized = new SerializedObject(renderSettings);
                serialized.FindProperty("m_FogDensity").floatValue = 0.25f;
                Undo.IncrementCurrentGroup();
                serialized.ApplyModifiedProperties();
            });
            Change fog = Settings();
            Assert.AreEqual("0.25", Find(fog, "UnityEngine.RenderSettings", "m_FogDensity").after);

            // Without Undo, as a script would.
            yield return Step(() => Lightmapping.lightingSettings = new LightingSettings { name = "HS_Lighting" });
            StringAssert.Contains("HS_Lighting", Find(Settings(), "UnityEngine.LightmapSettings", "m_LightingSettings").after);
        }

        // ---- The preview replays field values

        [UnityTest]
        public IEnumerator PreviewReplaysFieldValues()
        {
            GameObject go = null;
            yield return Existing("HS_ReplayFields", g => go = g, typeof(BoxCollider), typeof(HindsightFieldFixture));
            var box = go.GetComponent<BoxCollider>();
            var fixture = go.GetComponent<HindsightFieldFixture>();
            yield return Step(() => Edit(box, () => box.size = new Vector3(3, 3, 3)));
            Guid first = captured[0].Id;
            yield return Step(() => Edit(fixture, () =>
            {
                fixture.numbers.Add(7);
                fixture.shape = new HindsightFieldFixture.Circle { radius = 2 };
            }));
            Guid second = captured[0].Id;
            int firstStep = -1, secondStep = -1;
            yield return StepIndices(first, second, (a, b) => { firstStep = a; secondStep = b; });

            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, firstStep), "the preview should open");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle before the edits");
            GameObject clone = PreviewObject("HS_ReplayFields");
            Assert.AreEqual(Vector3.one, clone.GetComponent<BoxCollider>().size);
            Assert.AreEqual(0, clone.GetComponent<HindsightFieldFixture>().numbers.Count);
            Assert.IsNull(clone.GetComponent<HindsightFieldFixture>().shape);

            HindsightTimelineReplay.SetSelectedStep(secondStep + 1);
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle after the edits");
            Assert.AreEqual(new Vector3(3, 3, 3), clone.GetComponent<BoxCollider>().size);
            CollectionAssert.AreEqual(new[] { 7 }, clone.GetComponent<HindsightFieldFixture>().numbers);
            var circle = clone.GetComponent<HindsightFieldFixture>().shape as HindsightFieldFixture.Circle;
            Assert.IsNotNull(circle, "the managed reference is replayed");
            Assert.AreEqual(2f, circle.radius);
            Assert.IsFalse(clone.GetComponent<HindsightFieldFixture>().enabled, "scripts stay disabled in the preview");
            Assert.AreEqual(new Vector3(3, 3, 3), box.size, "the live scene is untouched");
        }

        [UnityTest]
        public IEnumerator PreviewRebuildsADeletedObjectsFields()
        {
            var go = new GameObject("HS_Gone", typeof(BoxCollider));
            go.GetComponent<BoxCollider>().size = new Vector3(4, 4, 4);
            yield return Step(() => { Undo.IncrementCurrentGroup(); Undo.RegisterCreatedObjectUndo(go, "Create HS_Gone"); });
            Guid created = captured[0].Id;
            yield return Step(() => { Undo.IncrementCurrentGroup(); Undo.DestroyObjectImmediate(go); });
            Guid deleted = captured[0].Id;
            int createStep = -1;
            yield return StepIndices(created, deleted, (a, b) => createStep = a);

            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, createStep + 1), "the preview should open");
            yield return WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle after the create");
            GameObject placeholder = PreviewObject("HS_Gone");
            Assert.IsTrue(placeholder.activeSelf);
            Assert.AreEqual(new Vector3(4, 4, 4), placeholder.GetComponent<BoxCollider>().size);
        }

        // ---- Cost

        [UnityTest]
        public IEnumerator CostWithoutUndoOnA5000ObjectSceneIsSmall()
        {
            var roots = new List<GameObject>();
            for (int i = 0; i < 50; i++)
            {
                var root = new GameObject("HS_Big" + i);
                roots.Add(root);
                for (int j = 0; j < 99; j++) new GameObject("HS_Leaf").transform.SetParent(root.transform, false);
            }
            Transform selected = roots[0].transform.GetChild(0);
            Selection.activeGameObject = selected.gameObject;
            yield return Quiet();
            captured.Clear();

            const int changes = 21;
            var changeCosts = new List<double>();
            var createCosts = new List<double>();
            for (int i = 0; i < changes; i++)
            {
                TimeSpan start = HindsightSceneCapture.RecorderTime;
                selected.localPosition = new Vector3(i + 1, 0, 0);
                int expected = captured.Count + 1;
                yield return WaitUntil(() => captured.Count >= expected, "change " + expected);
                changeCosts.Add((HindsightSceneCapture.RecorderTime - start).TotalMilliseconds);

                start = HindsightSceneCapture.RecorderTime;
                new GameObject("HS_BigChild" + i).transform.SetParent(roots[i + 1].transform, false);
                expected = captured.Count + 1;
                yield return WaitUntil(() => captured.Count >= expected, "create " + expected);
                createCosts.Add((HindsightSceneCapture.RecorderTime - start).TotalMilliseconds);
            }
            changeCosts.Sort();
            createCosts.Sort();
            double perChange = changeCosts[changes / 2], perCreate = createCosts[changes / 2];
            Debug.Log($"HSPERF 5000 objects without Undo: median {perChange:F3} ms per property change, median {perCreate:F3} ms per child created below a root");
            Assert.Less(perChange, 1.0, "recorder time per change without Undo on 5,000 objects");
            Assert.Less(perCreate, 2.0, "recorder time per child created without Undo on 5,000 objects (the create budget, as with Undo)");
        }

        // ---- Helpers

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        /// <summary>Makes an object outside any step under test, then forgets what it recorded.</summary>
        private IEnumerator Existing(string name, Action<GameObject> made, params Type[] components)
            => Existing(name, made, null, components);

        private IEnumerator Existing(string name, Action<GameObject> made, GameObject prefab, params Type[] components)
        {
            GameObject go = prefab != null ? (GameObject)PrefabUtility.InstantiatePrefab(prefab, scene) : new GameObject(name, components);
            go.name = name;
            made(go);
            yield return Quiet();
            captured.Clear();
        }

        /// <summary>Makes one change and checks that it made exactly one step, which is then captured[0].</summary>
        private IEnumerator Step(Action change)
        {
            captured.Clear();
            change();
            yield return WaitUntil(() => captured.Count > 0, "a step");
            yield return Quiet();
            Assert.AreEqual(1, captured.Count, "exactly one step per change: " + string.Join(", ", captured.ConvertAll(r => r.Kind)));
        }

        private static void Edit(UnityEngine.Object target, Action change)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(target, "Edit");
            change();
            Undo.FlushUndoRecordObjects();
        }

        private IEnumerator StepIndices(Guid first, Guid second, Action<int, int> found)
        {
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int a = -1, b = -1;
            yield return WaitUntil(() =>
            {
                using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                {
                    a = b = -1;
                    for (int i = history.Count - 1; i >= 0 && (a < 0 || b < 0); i--)
                    {
                        Guid id = history.ReadAt(i).Id;
                        if (id == first) a = i;
                        if (id == second) b = i;
                    }
                }
                return a >= 0 && b > a;
            }, "both steps in the journal");
            found(a, b);
        }

        private static GameObject PreviewObject(string name)
        {
            var stage = StageUtility.GetCurrentStage() as PreviewSceneStage;
            Assert.IsNotNull(stage, "the Hindsight preview stage should be open");
            foreach (GameObject root in stage.scene.GetRootGameObjects())
                if (root.name == name) return root;
            Assert.Fail(name + " is not in the preview scene");
            return null;
        }

        private static IEnumerator Quiet()
        {
            double end = EditorApplication.timeSinceStartup + QuietSeconds;
            while (EditorApplication.timeSinceStartup < end) yield return null;
        }

        private static string Id(GameObject go) => HindsightSceneCapture.GetObjectIdForHistory(go);

        private static Payload Read(HistoryRecord record)
            => JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(record.CopyPayload()));

        private Change OnlyObject(GameObject go)
        {
            Payload payload = Read(captured[0]);
            Assert.AreEqual(1, payload.objects.Length, "one object in the step");
            Assert.AreEqual(Id(go), payload.objects[0].objectId);
            return payload.objects[0];
        }

        private Change Settings()
        {
            Payload payload = Read(captured[0]);
            Assert.AreEqual(1, payload.objects.Length, "one object in the step");
            Assert.AreEqual("scene-settings", payload.objects[0].objectId);
            return payload.objects[0];
        }

        private static Change Entry(Payload payload, GameObject go)
        {
            foreach (Change change in payload.objects)
                if (change.objectId == Id(go)) return change;
            Assert.Fail(go.name + " is not in the step");
            return null;
        }

        private static Property Find(Change change, string component, string path)
        {
            foreach (Property property in change.properties ?? new Property[0])
                if (property.component == component && property.path == path) return property;
            var parts = new List<string>();
            foreach (Property p in change.properties ?? new Property[0]) parts.Add(p.component + ":" + p.path + "=" + p.before + "->" + p.after);
            Assert.Fail(component + " " + path + " not recorded: " + string.Join("; ", parts));
            return null;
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
