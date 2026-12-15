using System;
using System.Collections;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>#187: what the package harness (unity/Tests/Packages) found in Hindsight itself, each shown here without
    /// the package that found it.</summary>
    public class PackageFindingsTests
    {
        private const string Folder = "Assets/HS187F";
        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private Scene scene;
        private string sceneId;
        private EngineStepWriter writer;

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Folder);
            yield return null;
        }

        /// <summary>Animation Rigging's RigLayer: an element added to a list on an object whose values the recorder has not
        /// read yet. Its values (m_Active true) are recorded, so walking forward writes them, not a new element's defaults.</summary>
        [UnityTest]
        public IEnumerator AListElementAddedToAnObjectNotYetReadWalksForwardWithItsValues()
        {
            HindsightFieldFixture fixture = null;
            yield return Saved(() => fixture = new GameObject("HS_List").AddComponent<HindsightFieldFixture>());
            int start = writer.StepCount(sceneId);
            yield return Step("add an element", () =>
            {
                Undo.RecordObject(fixture, "Add");
                fixture.waypoints = new[] { new HindsightFieldFixture.Waypoint { position = Vector3.up, label = "a" } };
            });
            int head = writer.StepCount(sceneId);
            Jumps.JumpTo(sceneId, start);
            Assert.AreEqual(0, fixture.waypoints.Length, "back: no element");
            Jumps.JumpTo(sceneId, head);
            Assert.AreEqual(1, fixture.waypoints.Length, "forward: the element");
            Assert.AreEqual("a", fixture.waypoints[0].label, "forward: the element's own values, not a new element's defaults");
            Assert.AreEqual(Vector3.up, fixture.waypoints[0].position);
        }

        /// <summary>Cinemachine sets m_StreamingVersion itself (in Start), without Undo and without dirtying, after the
        /// recorder read the camera. A jump that removes another component keeps the camera's values: it writes a kept
        /// component where the record differs, never whole from the record.</summary>
        [UnityTest]
        public IEnumerator AJumpThatRemovesAComponentKeepsAValueAPackageSetOnAnotherWithoutUndo()
        {
            HindsightFieldFixture fixture = null;
            yield return Saved(() => fixture = new GameObject("HS_Silent").AddComponent<HindsightFieldFixture>());
            fixture.numbers.Add(5); // as the package does: no Undo, nothing dirty, so no step
            int start = writer.StepCount(sceneId);
            yield return Step("add a collider", () => Undo.AddComponent<BoxCollider>(fixture.gameObject));
            Jumps.JumpTo(sceneId, start);
            Assert.IsNull(fixture.GetComponent<BoxCollider>(), "the collider the step added is gone");
            CollectionAssert.AreEqual(new[] { 5 }, fixture.numbers, "the value no step changed is kept");
        }

        /// <summary>Splines fills a spline's tangent modes (m_MetaData) itself when it first measures it, without Undo and
        /// without dirtying, so no step has them and the state before a later edit that changes them (auto-smooth) lacks
        /// them. Walking back over that edit writes the values its own record found, as the preview and Unity's Undo do.</summary>
        [UnityTest]
        public IEnumerator WalkingBackOverAnEditWritesWhatItFoundThoughAPackageSetItWithoutUndo()
        {
            HindsightFieldFixture fixture = null;
            yield return Saved(() => fixture = new GameObject("HS_Lazy").AddComponent<HindsightFieldFixture>());
            fixture.numbers.Add(5); // as the package does: no Undo, nothing dirty, so no step
            yield return Step("edit another field", () =>
            {
                Undo.RecordObject(fixture, "Waypoint");
                fixture.waypoints = new[] { new HindsightFieldFixture.Waypoint { label = "a" } };
            });
            int before = writer.StepCount(sceneId);
            yield return Step("change the value", () =>
            {
                Undo.RecordObject(fixture, "Change");
                fixture.numbers[0] = 7;
            });
            Jumps.JumpTo(sceneId, before);
            CollectionAssert.AreEqual(new[] { 5 }, fixture.numbers, "back over the change: the value it had");
        }

        /// <summary>Terrain and Timeline keep their edits in assets (TerrainData, the .playable): a jump walks the asset
        /// versions its steps recorded, as the preview does, and Undo of the jump walks them back.</summary>
        [UnityTest]
        public IEnumerator AJumpWalksTheAssetsItsStepsChanged()
        {
            string path = Folder + "/HS_Fields.asset";
            yield return Saved(() => AssetDatabase.CreateAsset(ScriptableObject.CreateInstance<HindsightAssetFixture>(), path));
            int Count() => AssetDatabase.LoadAssetAtPath<HindsightAssetFixture>(path).count;
            int start = writer.StepCount(sceneId);
            yield return Step("edit the asset", () =>
            {
                var asset = AssetDatabase.LoadAssetAtPath<HindsightAssetFixture>(path);
                Undo.RecordObject(asset, "Edit");
                asset.count = 7;
            });
            int head = writer.StepCount(sceneId);
            Jumps.JumpTo(sceneId, start);
            Assert.AreEqual(0, Count(), "back: the asset as it was");
            Jumps.JumpTo(sceneId, head);
            Assert.AreEqual(7, Count(), "forward: the asset as edited");
            Undo.PerformUndo();
            Assert.AreEqual(start, Jumps.Position(sceneId), "Undo of the jump");
            Assert.AreEqual(0, Count(), "Undo of the jump: the asset as it was");
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(head, writer.StepCount(sceneId), "the jumps' asset writes are not steps");
        }

        /// <summary>Timeline binds a track that the step before added to its .playable. A jump over both steps restores the
        /// asset versions first, so the scene's reference to the new sub-asset resolves.</summary>
        [UnityTest]
        public IEnumerator AJumpOverASubAssetAndAReferenceToItRestoresTheAssetFirst()
        {
            string path = Folder + "/HS_Fields.asset";
            MeshFilter filter = null;
            yield return Saved(() =>
            {
                AssetDatabase.CreateAsset(ScriptableObject.CreateInstance<HindsightAssetFixture>(), path);
                filter = new GameObject("HS_Bound").AddComponent<MeshFilter>();
            });
            int start = writer.StepCount(sceneId);
            yield return Step("add a sub-asset", () =>
            {
                var asset = AssetDatabase.LoadAssetAtPath<HindsightAssetFixture>(path);
                Undo.RegisterCompleteObjectUndo(asset, "Add");
                var mesh = new Mesh { name = "HS_Sub" };
                AssetDatabase.AddObjectToAsset(mesh, path);
                Undo.RegisterCreatedObjectUndo(mesh, "Add");
                AssetDatabase.SaveAssets();
            });
            yield return Step("use it", () =>
            {
                Undo.RecordObject(filter, "Use");
                filter.sharedMesh = AssetDatabase.LoadAssetAtPath<Mesh>(path);
            });
            int head = writer.StepCount(sceneId);
            Jumps.JumpTo(sceneId, start);
            Assert.IsNull(AssetDatabase.LoadAssetAtPath<Mesh>(path), "back: the asset has no mesh");
            Jumps.JumpTo(sceneId, head);
            Assert.IsNotNull(filter.sharedMesh, "forward over both steps: the reference to the mesh the asset holds again");
            Assert.AreEqual("HS_Sub", filter.sharedMesh.name);
        }

        // Objects made before the scene's first save, as a package case's setup makes them: none of their values read yet.
        private IEnumerator Saved(Action setup)
        {
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HS187F");
            setup();
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, Folder + "/Scene.unity"), "save the scene");
            writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            Assert.NotNull(writer, "the engine writer records steps");
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return Quiet(writer, sceneId);
        }

        private IEnumerator Step(string what, Action edit)
        {
            int before = writer.StepCount(sceneId);
            Undo.IncrementCurrentGroup();
            edit();
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => writer.StepCount(sceneId) > before, "a step for " + what);
            yield return Quiet(writer, sceneId);
            Assert.AreEqual(before + 1, writer.StepCount(sceneId), "one step for " + what);
        }
    }
}
