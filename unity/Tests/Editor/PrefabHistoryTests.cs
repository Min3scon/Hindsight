using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NUnit.Framework;
using Hindsight.Data;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>#184: prefabs and shared assets. A prefab's versions are walked like any asset's, so its instances,
    /// variants and nested parents follow; a change to a shared asset belongs to the history that recorded it, walking
    /// that history names the objects outside it that use the asset, and its live end never undoes another history's
    /// later edit.</summary>
    public class PrefabHistoryTests
    {
        private const double TimeoutSeconds = 20;
        private const string Folder = "Assets/HS_PrefabHistory";
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private readonly List<string> warnings = new List<string>();
        private readonly Dictionary<Guid, string> sceneOf = new Dictionary<Guid, string>();
        private Scene scene;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            AssetDatabase.CreateFolder("Assets", "HS_PrefabHistory");
            yield return Quiet();
            captured.Clear();
            warnings.Clear();
            HindsightSceneCapture.RecordCaptured += OnCaptured;
            Application.logMessageReceived += OnLog;
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            HindsightSceneCapture.RecordCaptured -= OnCaptured;
            Application.logMessageReceived -= OnLog;
            yield return Close();
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Folder);
            yield return Quiet();
        }

        // ---- Prefabs

        [UnityTest]
        public IEnumerator PrefabModeEditWalksBackAndForwardAndTheInstancesFollow()
        {
            string path = Folder + "/HS_Box.prefab";
            GameObject asset = MakePrefab(path, "HS_Box", 1);
            yield return Placed(asset, "HS_BoxInstance");
            byte[] fileBefore = File.ReadAllBytes(path);

            yield return Steps(() =>
            {
                PrefabStage stage = PrefabStageUtility.OpenPrefab(path);
                Assert.IsNotNull(stage, "Prefab Mode should open");
                var box = stage.prefabContentsRoot.GetComponent<BoxCollider>();
                Undo.RecordObject(box, "Size");
                box.size = Vector3.one * 3;
                PrefabUtility.SaveAsPrefabAsset(stage.prefabContentsRoot, path);
                stage.ClearDirtiness();
                StageUtility.GoToMainStage();
            });
            Assert.AreEqual(Vector3.one * 3, Size(path), "Prefab Mode saved the prefab");
            Assert.AreEqual(Vector3.one * 3, Size(Live("HS_BoxInstance")), "the live instance followed");
            byte[] fileAfter = File.ReadAllBytes(path);

            yield return Walk(scene, captured[0].Id, 0);
            CollectionAssert.AreEqual(fileBefore, File.ReadAllBytes(path), "walked back: the prefab's bytes");
            Assert.AreEqual(Vector3.one, Size(path), "walked back: the prefab");
            Assert.AreEqual(Vector3.one, Size(PreviewObject("HS_BoxInstance")), "walked back: the instance follows");

            yield return WalkTo(scene, captured[captured.Count - 1].Id, 1);
            CollectionAssert.AreEqual(fileAfter, File.ReadAllBytes(path), "walked forward: the prefab's bytes");
            Assert.AreEqual(Vector3.one * 3, Size(PreviewObject("HS_BoxInstance")), "walked forward: the instance follows");

            yield return WalkTo(scene, captured[0].Id, 0);
            Assert.AreEqual(Vector3.one, Size(PreviewObject("HS_BoxInstance")), "walked back again: the instance follows");

            yield return CloseExpectingNoStep();
            CollectionAssert.AreEqual(fileAfter, File.ReadAllBytes(path), "the live prefab is back");
            Assert.AreEqual(Vector3.one * 3, Size(Live("HS_BoxInstance")), "the live instance is back");
        }

        [UnityTest]
        public IEnumerator AppliedOverrideAndRevertWalkBackThroughHindsight()
        {
            string path = Folder + "/HS_Apply.prefab";
            GameObject asset = MakePrefab(path, "HS_Apply", 1);
            yield return Placed(asset, "HS_Overridden");
            yield return Placed(asset, "HS_Plain");
            GameObject overridden = Live("HS_Overridden");

            yield return Steps(() => SetSize(overridden.GetComponent<BoxCollider>(), 2));
            Guid overrideStep = captured[0].Id;
            yield return Steps(() =>
            {
                Undo.IncrementCurrentGroup();
                PrefabUtility.ApplyPrefabInstance(overridden, InteractionMode.UserAction);
            });
            Guid applyFirst = captured[0].Id, applyLast = captured[captured.Count - 1].Id;
            Assert.AreEqual(Vector3.one * 2, Size(path), "the override was applied to the prefab");
            Assert.AreEqual(Vector3.one * 2, Size(Live("HS_Plain")), "the other instance follows the apply");
            yield return Steps(() => SetSize(overridden.GetComponent<BoxCollider>(), 5));
            yield return Steps(() =>
            {
                Undo.IncrementCurrentGroup();
                PrefabUtility.RevertObjectOverride(overridden.GetComponent<BoxCollider>(), InteractionMode.UserAction);
            });
            Guid revertStep = captured[0].Id;
            Assert.AreEqual(Vector3.one * 2, Size(overridden), "the revert took the prefab's value");

            yield return Walk(scene, revertStep, 0);
            Assert.AreEqual(Vector3.one * 5, Size(PreviewObject("HS_Overridden")), "back before the revert: the override");
            yield return WalkTo(scene, applyFirst, 0);
            Assert.AreEqual(Vector3.one, Size(path), "back before the apply: the prefab");
            Assert.AreEqual(Vector3.one * 2, Size(PreviewObject("HS_Overridden")), "back before the apply: the override");
            Assert.AreEqual(Vector3.one, Size(PreviewObject("HS_Plain")), "back before the apply: the other instance");
            yield return WalkTo(scene, overrideStep, 0);
            Assert.AreEqual(Vector3.one, Size(PreviewObject("HS_Overridden")), "back before the override");
            yield return WalkTo(scene, applyLast, 1);
            Assert.AreEqual(Vector3.one * 2, Size(path), "forward past the apply: the prefab");
            Assert.AreEqual(Vector3.one * 2, Size(PreviewObject("HS_Plain")), "forward past the apply: the other instance");

            yield return CloseExpectingNoStep();
            Assert.AreEqual(Vector3.one * 2, Size(path), "the live prefab is back");
            Assert.AreEqual(Vector3.one * 2, Size(Live("HS_Plain")), "the live instance is back");
        }

        [UnityTest]
        public IEnumerator AVariantChainAndANestedPrefabFollowTheirBase()
        {
            string basePath = Folder + "/HS_Base.prefab", firstPath = Folder + "/HS_Variant.prefab";
            string secondPath = Folder + "/HS_VariantOfVariant.prefab", nestPath = Folder + "/HS_Nest.prefab";
            GameObject baseAsset = MakePrefab(basePath, "HS_Base", 1);
            GameObject first = Variant(baseAsset, firstPath, null);
            GameObject second = Variant(first, secondPath, box => box.center = Vector3.up);
            var nest = new GameObject("HS_Nest");
            ((GameObject)PrefabUtility.InstantiatePrefab(baseAsset)).transform.SetParent(nest.transform);
            GameObject nestAsset = PrefabUtility.SaveAsPrefabAsset(nest, nestPath);
            UnityEngine.Object.DestroyImmediate(nest);
            yield return Placed(second, "HS_SecondInstance");
            yield return Placed(nestAsset, "HS_NestInstance");

            yield return Steps(() => EditContents(basePath, root => root.GetComponent<BoxCollider>().size = Vector3.one * 4));
            Assert.AreEqual(Vector3.one * 4, Size(secondPath), "the variant of a variant follows its base");

            yield return Walk(scene, captured[0].Id, 0);
            Assert.AreEqual(Vector3.one, Size(firstPath), "walked back: the variant");
            Assert.AreEqual(Vector3.one, Size(secondPath), "walked back: the variant of a variant");
            Assert.AreEqual(Vector3.up, AssetDatabase.LoadAssetAtPath<GameObject>(secondPath).GetComponent<BoxCollider>().center, "walked back: the variant keeps its own override");
            Assert.AreEqual(Vector3.one, Size(PreviewObject("HS_SecondInstance")), "walked back: the variant's instance");
            Assert.AreEqual(Vector3.one, Size(PreviewObject("HS_NestInstance").transform.GetChild(0).gameObject), "walked back: the nested prefab");
            yield return WalkTo(scene, captured[captured.Count - 1].Id, 1);
            Assert.AreEqual(Vector3.one * 4, Size(secondPath), "walked forward: the variant of a variant");
            Assert.AreEqual(Vector3.one * 4, Size(PreviewObject("HS_SecondInstance")), "walked forward: the variant's instance");
            Assert.AreEqual(Vector3.one * 4, Size(PreviewObject("HS_NestInstance").transform.GetChild(0).gameObject), "walked forward: the nested prefab");

            yield return CloseExpectingNoStep();
            Assert.AreEqual(Vector3.one * 4, Size(secondPath), "the live variant is back");
        }

        [UnityTest]
        public IEnumerator WalkingAPrefabNeverDestroysPartsOfALiveInstance()
        {
            string path = Folder + "/HS_Grows.prefab";
            GameObject asset = MakePrefab(path, "HS_Grows", 1);
            yield return Steps(() => EditContents(path, root => new GameObject("HS_Child").transform.SetParent(root.transform)));
            Guid childStep = captured[0].Id;
            yield return Placed(asset, "HS_GrowsInstance");
            Transform child = Live("HS_GrowsInstance").transform.Find("HS_Child");
            yield return Steps(() =>
            {
                Undo.IncrementCurrentGroup();
                var added = new GameObject("HS_AddedBelow");
                Undo.RegisterCreatedObjectUndo(added, "Add");
                added.transform.SetParent(child, false);
                Undo.AddComponent<SphereCollider>(child.gameObject);
                Undo.RecordObject(child, "Move");
                child.localPosition = Vector3.right * 2;
            });

            yield return Walk(scene, childStep, 0);
            Assert.IsFalse(PreviewObject("HS_GrowsInstance").transform.Find("HS_Child").gameObject.activeSelf, "walked back: the instance's copy has no child");
            Assert.IsNotNull(AssetDatabase.LoadAssetAtPath<GameObject>(path).transform.Find("HS_Child"), "the prefab is left as it is");
            Assert.IsTrue(warnings.Exists(w => w.Contains("HS_Grows.prefab") && w.Contains("HS_GrowsInstance")), "the instance that keeps the prefab as it is is named: " + string.Join(" | ", warnings));
            yield return CloseExpectingNoStep();
            child = Live("HS_GrowsInstance").transform.Find("HS_Child");
            Assert.IsNotNull(child, "the instance's child is kept");
            Assert.IsNotNull(child.Find("HS_AddedBelow"), "the object the instance added below it is kept");
            Assert.IsNotNull(child.GetComponent<SphereCollider>(), "the component the instance added is kept");
            Assert.AreEqual(Vector3.right * 2, child.localPosition, "the instance's override is kept");
        }

        // ---- Shared assets

        [UnityTest]
        public IEnumerator AMaterialSharedByTwoObjectsNamesTheOneOutsideTheWalkedHistory()
        {
            string path = Folder + "/HS_Shared.mat";
            Material material = MakeMaterial(path);
            Scene other = default;
            yield return Made(() =>
            {
                Renderer("HS_X", material);
                Renderer("HS_Z", material);
                EditorSceneManager.SaveScene(scene, Folder + "/HS_Walked.unity");
                other = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
                SceneManager.MoveGameObjectToScene(Renderer("HS_Y", material).gameObject, other);
                SceneManager.SetActiveScene(scene);
            });

            yield return Steps(() => Recolour(path, Color.red));
            yield return Walk(scene, captured[0].Id, 0);
            Assert.AreEqual(Color.white, Load<Material>(path).color, "walked back: the material");
            string message = warnings.Find(w => w.Contains("HS_Shared"));
            Assert.IsNotNull(message, "walking a shared material names the objects outside the history: " + string.Join(" | ", warnings));
            StringAssert.Contains("HS_Y", message, "the object in the other scene is named");
            StringAssert.DoesNotContain("HS_Z", message, "an object of the walked history is not");

            yield return CloseExpectingNoStep();
            Assert.AreEqual(Color.red, Load<Material>(path).color, "the live material is back");
        }

        [UnityTest]
        public IEnumerator WalkingOneHistoryKeepsAnotherHistorysLaterEdit()
        {
            string path = Folder + "/HS_Later.mat";
            Material material = MakeMaterial(path);
            Scene other = default;
            yield return Made(() =>
            {
                Renderer("HS_X", material);
                EditorSceneManager.SaveScene(scene, Folder + "/HS_LaterA.unity");
                other = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
                SceneManager.MoveGameObjectToScene(Renderer("HS_Y", material).gameObject, other);
                EditorSceneManager.SaveScene(other, Folder + "/HS_LaterB.unity");
                SceneManager.SetActiveScene(scene);
            });
            yield return Steps(() => Recolour(path, Color.red));
            Guid redStep = captured[0].Id;
            SceneManager.SetActiveScene(other);
            yield return Steps(() => Recolour(path, Color.blue));
            Guid blueStep = captured[0].Id;
            Assert.AreEqual(HindsightSceneCapture.GetSceneIdForHistory(other), captured[0].SceneId, "the later edit is in the other scene's history");

            yield return Walk(scene, redStep, 0);
            Assert.AreEqual(Color.white, Load<Material>(path).color, "walked back past this history's edit");
            Assert.IsTrue(warnings.Exists(w => w.Contains("HS_Later") && w.Contains("HS_Y")), "the other scene's user is named");
            yield return WalkTo(scene, redStep, 1);
            Assert.AreEqual(Color.blue, Load<Material>(path).color, "this history's live end shows the other history's later edit");
            yield return CloseExpectingNoStep();
            Assert.AreEqual(Color.blue, Load<Material>(path).color, "the live material is back");

            warnings.Clear();
            yield return Walk(other, blueStep, 0);
            Assert.AreEqual(Color.red, Load<Material>(path).color, "the other history walks back to the version before its edit");
            Assert.IsTrue(warnings.Exists(w => w.Contains("HS_Later") && w.Contains("HS_X")), "this scene's user is named");
            yield return CloseExpectingNoStep();
            Assert.AreEqual(Color.blue, Load<Material>(path).color, "the live material is back again");
        }

        // ---- Between two steps of one history

        [UnityTest]
        public IEnumerator APositionKeepsAnotherHistorysEditMadeBeforeThisHistorysNextEdit()
        {
            string path = Folder + "/HS_Between.mat";
            Material material = MakeMaterial(path);
            Scene other = default;
            yield return Made(() =>
            {
                Renderer("HS_X", material);
                EditorSceneManager.SaveScene(scene, Folder + "/HS_BetweenA.unity");
                other = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Additive);
                SceneManager.MoveGameObjectToScene(Renderer("HS_Y", material).gameObject, other);
                EditorSceneManager.SaveScene(other, Folder + "/HS_BetweenB.unity");
                SceneManager.SetActiveScene(scene);
            });
            yield return Steps(() => Recolour(path, Color.red));
            Guid redStep = captured[0].Id;
            SceneManager.SetActiveScene(other);
            yield return Steps(() => Recolour(path, Color.blue));
            SceneManager.SetActiveScene(scene);
            yield return Steps(() => Recolour(path, Color.green));
            Guid greenStep = captured[0].Id;

            yield return Walk(scene, redStep, 0);
            Assert.AreEqual(Color.white, Load<Material>(path).color, "walked back past this history's first edit");
            yield return WalkTo(scene, greenStep, 0);
            Assert.AreEqual(Color.blue, Load<Material>(path).color,
                "walked forward to the position before this history's next edit: the other history's edit made before it is kept, not undone");
            yield return WalkTo(scene, greenStep, 1);
            Assert.AreEqual(Color.green, Load<Material>(path).color, "the live end");
            yield return WalkTo(scene, greenStep, 0);
            Assert.AreEqual(Color.blue, Load<Material>(path).color, "the same position shows the same version from either side");
            yield return CloseExpectingNoStep();
            Assert.AreEqual(Color.green, Load<Material>(path).color, "the live material is back");
        }

        // ---- Deleted assets

        [UnityTest]
        public IEnumerator ADeletedAssetIsMadeAgainWalkingBackAndDeletedAgainWalkingForward()
        {
            string path = Folder + "/HS_Gone.mat";
            Material material = MakeMaterial(path);
            string guid = AssetDatabase.AssetPathToGUID(path);
            MeshRenderer user = null;
            yield return Made(() => user = Renderer("HS_User", material));
            yield return Steps(() => Recolour(path, Color.red));
            byte[] meta = File.ReadAllBytes(path + ".meta");
            yield return Steps(() => AssetDatabase.DeleteAsset(path));
            HistoryRecord delete = Naming(guid);
            Assert.IsFalse(File.Exists(path), "deleted");

            yield return Walk(scene, delete.Id, 0);
            Assert.IsTrue(File.Exists(path), "walked back past the delete: the asset is made again at its path");
            Assert.AreEqual(guid, AssetDatabase.AssetPathToGUID(path), "with its GUID");
            CollectionAssert.AreEqual(meta, File.ReadAllBytes(path + ".meta"), "and its .meta");
            Assert.AreEqual(Color.red, Load<Material>(path).color, "as it was when deleted");
            Assert.AreEqual(Load<Material>(path), user.sharedMaterial, "the live object's reference to it reconnects");
            yield return WalkTo(scene, delete.Id, 1);
            Assert.IsFalse(File.Exists(path) || File.Exists(path + ".meta"), "walked forward past the delete: deleted again");
            yield return WalkTo(scene, delete.Id, 0);
            Assert.IsTrue(File.Exists(path), "and made again");
            yield return CloseExpectingNoStep();
            Assert.IsFalse(File.Exists(path) || File.Exists(path + ".meta"), "closing the preview leaves it deleted, as it is live");

            // The delete is a step, not a deletion of the history: the asset's steps keep their payloads when the journal opens again.
            using (HindsightSceneHistory journal = HindsightSceneCapture.GetSceneHistory(HindsightSceneCapture.GetSceneIdForHistory(scene)))
                for (int i = 0; i < journal.Count; i++)
                {
                    HistoryRecord record = journal.ReadAt(i);
                    if (record.AssetGuids.Contains(guid)) Assert.IsFalse(record.IsAssetDeleted, record.Kind + " step " + i + " was purged");
                }
        }

        [UnityTest]
        public IEnumerator AnAssetMadeAgainAtADeletedPathWalksBackToTheDeletedOne()
        {
            string path = Folder + "/HS_Again.mat";
            MakeMaterial(path);
            string guid = AssetDatabase.AssetPathToGUID(path);
            yield return Steps(() => Recolour(path, Color.red));
            yield return Steps(() => AssetDatabase.DeleteAsset(path));
            HistoryRecord delete = Naming(guid);
            yield return Steps(() => AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")) { color = Color.green }, path));
            Assert.AreEqual(guid, AssetDatabase.AssetPathToGUID(path), "Unity gives an asset made again at a recently deleted path the same GUID (#183)");
            HistoryRecord made = Naming(guid);

            yield return Walk(scene, made.Id, 0);
            Assert.IsFalse(File.Exists(path), "walked back past the making: the path is empty, as after the delete");
            yield return WalkTo(scene, delete.Id, 0);
            Assert.AreEqual(Color.red, Load<Material>(path).color, "walked back past the delete: the deleted asset");
            yield return CloseExpectingNoStep();
            Assert.AreEqual(Color.green, Load<Material>(path).color, "the live asset is back");
        }

        [UnityTest]
        public IEnumerator AnotherAssetAtADeletedAssetsPathIsNeverOverwritten()
        {
            string path = Folder + "/HS_Taken.mat", elsewhere = Folder + "/HS_Elsewhere.mat";
            MakeMaterial(path);
            string guid = AssetDatabase.AssetPathToGUID(path);
            yield return Steps(() => Recolour(path, Color.red));
            yield return Steps(() => AssetDatabase.DeleteAsset(path));
            HistoryRecord delete = Naming(guid);
            yield return Made(() =>
            {
                MakeMaterial(elsewhere);
                Assert.AreEqual("", AssetDatabase.MoveAsset(elsewhere, path));
            });
            string taken = AssetDatabase.AssetPathToGUID(path);
            Assert.AreNotEqual(guid, taken, "another asset, with its own GUID, is at the deleted asset's path");
            byte[] file = File.ReadAllBytes(path), meta = File.ReadAllBytes(path + ".meta");

            yield return Walk(scene, delete.Id, 0);
            CollectionAssert.AreEqual(file, File.ReadAllBytes(path), "the other asset is left as it is");
            CollectionAssert.AreEqual(meta, File.ReadAllBytes(path + ".meta"), "with its own .meta");
            Assert.AreEqual(taken, AssetDatabase.AssetPathToGUID(path), "and its GUID");
            Assert.IsTrue(warnings.Exists(w => w.Contains(path) && w.Contains("another asset now has its path")), "a message says why the deleted asset is not made again: " + string.Join(" | ", warnings));
            yield return CloseExpectingNoStep();
            CollectionAssert.AreEqual(file, File.ReadAllBytes(path), "the other asset is still as it was");
        }

        // ---- Helpers

        private HistoryRecord Naming(string guid)
        {
            HistoryRecord record = captured.Find(r => r.AssetGuids.Contains(guid));
            Assert.IsNotNull(record, "a step names the asset " + guid + ": " + string.Join(", ", captured.ConvertAll(r => r.Kind)));
            return record;
        }

        private static GameObject MakePrefab(string path, string name, float size)
        {
            var source = new GameObject(name, typeof(BoxCollider));
            source.GetComponent<BoxCollider>().size = Vector3.one * size;
            GameObject asset = PrefabUtility.SaveAsPrefabAsset(source, path);
            UnityEngine.Object.DestroyImmediate(source);
            return asset;
        }

        private static GameObject Variant(GameObject from, string path, Action<BoxCollider> change)
        {
            var instance = (GameObject)PrefabUtility.InstantiatePrefab(from);
            change?.Invoke(instance.GetComponent<BoxCollider>());
            GameObject asset = PrefabUtility.SaveAsPrefabAsset(instance, path);
            UnityEngine.Object.DestroyImmediate(instance);
            return asset;
        }

        // As Prefab Mode saves: the prefab's contents loaded on their own, changed and saved.
        private static void EditContents(string path, Action<GameObject> change)
        {
            GameObject root = PrefabUtility.LoadPrefabContents(path);
            try
            {
                change(root);
                PrefabUtility.SaveAsPrefabAsset(root, path);
            }
            finally { PrefabUtility.UnloadPrefabContents(root); }
        }

        private static Material MakeMaterial(string path)
        {
            AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")) { color = Color.white }, path);
            return Load<Material>(path);
        }

        private static MeshRenderer Renderer(string name, Material material)
        {
            var renderer = new GameObject(name, typeof(MeshFilter), typeof(MeshRenderer)).GetComponent<MeshRenderer>();
            renderer.sharedMaterial = material;
            return renderer;
        }

        private static void Recolour(string path, Color colour)
        {
            Material material = Load<Material>(path);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(material, "Colour");
            material.color = colour;
            Undo.FlushUndoRecordObjects();
        }

        private static void SetSize(BoxCollider box, float size)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(box, "Size");
            box.size = Vector3.one * size;
            Undo.FlushUndoRecordObjects();
        }

        private static Vector3 Size(string path) => Size(AssetDatabase.LoadAssetAtPath<GameObject>(path));

        private static Vector3 Size(GameObject gameObject) => gameObject.GetComponent<BoxCollider>().size;

        private static T Load<T>(string path) where T : UnityEngine.Object => AssetDatabase.LoadAssetAtPath<T>(path);

        private GameObject Live(string name)
        {
            foreach (GameObject root in scene.GetRootGameObjects())
                if (root.name == name) return root;
            Assert.Fail(name + " is not in the scene");
            return null;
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

        private IEnumerator Placed(GameObject prefab, string name)
            => Made(() => ((GameObject)PrefabUtility.InstantiatePrefab(prefab, scene)).name = name);

        private IEnumerator Made(Action make)
        {
            make();
            yield return Quiet();
            captured.Clear();
        }

        /// <summary>One operation: it may make more than one step (a prefab's save, then its instances' update).</summary>
        private IEnumerator Steps(Action change)
        {
            captured.Clear();
            change();
            yield return WaitUntil(() => captured.Count > 0, "a step");
            yield return Quiet();
        }

        /// <summary>Opens the preview of a history at the step's position plus offset (0: before it, 1: after it).</summary>
        private IEnumerator Walk(Scene history, Guid step, int offset)
        {
            int index = -1;
            yield return StepIndex(history, step, i => index = i);
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(history, index + offset), "the preview should open");
            yield return Settled();
        }

        private IEnumerator WalkTo(Scene history, Guid step, int offset)
        {
            int index = -1;
            yield return StepIndex(history, step, i => index = i);
            HindsightTimelineReplay.SetSelectedStep(index + offset);
            yield return Settled();
        }

        private IEnumerator CloseExpectingNoStep()
        {
            captured.Clear();
            yield return Close();
            yield return Quiet();
            Assert.AreEqual(0, captured.Count, "walking and closing the preview record nothing: " + string.Join(", ", captured.ConvertAll(r => r.Kind)));
        }

        private static IEnumerator Close()
        {
            if (!HindsightTimelineReplay.IsPreviewing) yield break;
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
        }

        private IEnumerator StepIndex(Scene history, Guid id, Action<int> found)
        {
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(history);
            int index = -1;
            yield return WaitUntil(() =>
            {
                using (HindsightSceneHistory journal = HindsightSceneCapture.GetSceneHistory(sceneId))
                    for (int i = journal.Count - 1; i >= 0 && index < 0; i--)
                        if (journal.ReadAt(i).Id == id) index = i;
                return index >= 0;
            }, "the step in the journal of " + history.name + " (" + sceneId + "); it was recorded in " + (sceneOf.TryGetValue(id, out string recorded) ? recorded : "?"));
            found(index);
        }

        private void OnCaptured(HistoryRecord record)
        {
            captured.Add(record);
            sceneOf[record.Id] = record.SceneId + " as " + record.Kind;
        }

        private void OnLog(string message, string stackTrace, LogType type)
        {
            if (type == LogType.Warning) warnings.Add(message);
        }

        private static IEnumerator Settled() => WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle");

        private static IEnumerator Quiet()
        {
            double end = EditorApplication.timeSinceStartup + 1.0;
            while (EditorApplication.timeSinceStartup < end) yield return null;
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
