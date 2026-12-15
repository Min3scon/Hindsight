using System.Collections;
using System.IO;
using System.Linq;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.TestTools;
using static Hindsight.Packages.Tests.PackageHarness;
#if HS_CINEMACHINE
using Unity.Cinemachine;
#endif
#if HS_PROBUILDER
using UnityEngine.ProBuilder;
using UnityEngine.ProBuilder.MeshOperations;
#endif
#if HS_TIMELINE
using UnityEngine.Playables;
using UnityEngine.Timeline;
#endif
#if HS_TEXTMESHPRO
using TMPro;
#endif
#if HS_SPLINES
using Unity.Mathematics;
using UnityEngine.Splines;
#endif
#if HS_RIGGING
using UnityEngine.Animations.Rigging;
#endif

namespace Hindsight.Packages.Tests
{
    /// <summary>#187: Record everything with the most common packages, under the project's render pipeline. Each test
    /// is one package through <see cref="PackageHarness.Run"/>; a package the project lacks has no test.</summary>
    public class PackageHarnessTests
    {
        [UnityTearDown]
        public IEnumerator TearDown()
        {
            CleanUp();
            yield return null;
        }

        /// <summary>The project's pipeline is the one its packages say, so each project's run is that pipeline's.</summary>
        [Test]
        public void TheProjectRunsItsRenderPipeline()
        {
            string active = GraphicsSettings.currentRenderPipeline == null ? "Built-in" : GraphicsSettings.currentRenderPipeline.GetType().Name;
#if HS_HDRP
            Assert.AreEqual("HDRenderPipelineAsset", active);
#elif HS_URP
            Assert.AreEqual("UniversalRenderPipelineAsset", active);
#else
            Assert.AreEqual("Built-in", active);
#endif
        }

        /// <summary>The harness's own check: the snapshot names a scene reference by its object, not as null.</summary>
        [Test]
        public void TheSnapshotNamesSceneReferences()
        {
            UnityEngine.SceneManagement.Scene scene = UnityEditor.SceneManagement.EditorSceneManager.NewScene(UnityEditor.SceneManagement.NewSceneSetup.EmptyScene);
            var joint = new GameObject("A").AddComponent<FixedJoint>();
            joint.connectedBody = new GameObject("B").AddComponent<Rigidbody>();
            string json = Snapshot(scene)["A@0:UnityEngine.FixedJoint#0"];
            StringAssert.Contains(" m_ConnectedBody=B@1:UnityEngine.Rigidbody#0", json);
        }

        [UnityTest]
        public IEnumerator Terrain()
        {
            TerrainData data = null;
            UnityEngine.Terrain terrain = null;
            TerrainLayer layer = null;
            var c = new PackageCase
            {
                Name = "Terrain",
                Setup = () =>
                {
                    data = new TerrainData { heightmapResolution = 33, alphamapResolution = 16, size = new Vector3(20, 10, 20) };
                    AssetDatabase.CreateAsset(data, Folder + "/HS_Terrain.asset");
                    layer = new TerrainLayer { tileSize = new Vector2(4, 4) };
                    AssetDatabase.CreateAsset(layer, Folder + "/HS_Layer.terrainlayer");
                    terrain = UnityEngine.Terrain.CreateTerrainGameObject(data).GetComponent<UnityEngine.Terrain>();
                    terrain.name = "HS_Terrain";
                },
                Problem = () =>
                {
                    var t = Object.FindFirstObjectByType<UnityEngine.Terrain>();
                    if (t == null || t.terrainData == null) return "no terrain or no data";
                    return t.GetComponent<TerrainCollider>().terrainData == t.terrainData ? null : "the collider's data is not the terrain's";
                }
            };
            c.Edit("Sculpt", () =>
            {
                Undo.RegisterCompleteObjectUndo(data, "Sculpt");
                data.SetHeights(8, 8, new[,] { { 0.4f, 0.5f }, { 0.5f, 0.6f } });
                AssetDatabase.SaveAssets();
            })
            .Edit("Pixel error and instancing", () => Recorded(terrain, () => { terrain.heightmapPixelError = 20; terrain.drawInstanced = true; }))
            .Edit("Add a terrain layer", () =>
            {
                Undo.RegisterCompleteObjectUndo(data, "Add layer");
                data.terrainLayers = new[] { layer };
                AssetDatabase.SaveAssets();
            });
            yield return Run(c);
        }

#if HS_CINEMACHINE
        [UnityTest]
        public IEnumerator Cinemachine()
        {
            CinemachineCamera vcam = null;
            CinemachineFollow follow = null;
            GameObject target = null;
            var c = new PackageCase
            {
                Name = "Cinemachine",
                Driven = { "HS_MainCamera@0:UnityEngine.Transform#0", "HS_MainCamera@0:UnityEngine.Camera#0" },
                Setup = () =>
                {
                    new GameObject("HS_MainCamera", typeof(Camera), typeof(CinemachineBrain));
                    target = GameObject.CreatePrimitive(PrimitiveType.Capsule);
                    target.name = "HS_Player";
                    vcam = new GameObject("HS_FollowCamera").AddComponent<CinemachineCamera>();
                    follow = vcam.gameObject.AddComponent<CinemachineFollow>();
                },
                // Cinemachine's own registry holds each enabled camera once.
                Problem = () =>
                {
                    int live = Object.FindObjectsByType<CinemachineCamera>(FindObjectsSortMode.None).Count(v => v.isActiveAndEnabled);
                    return CinemachineCore.VirtualCameraCount == live ? null : "Cinemachine counts " + CinemachineCore.VirtualCameraCount + " cameras, the scene has " + live;
                }
            };
            c.Edit("Lens field of view", () => Recorded(vcam, () => vcam.Lens.FieldOfView = 35f))
             .Edit("Tracking target", () => Recorded(vcam, () => vcam.Follow = target.transform))
             .Edit("Follow offset", () => Recorded(follow, () => follow.FollowOffset = new Vector3(0, 4, -12)))
             .Edit("Priority", () => Recorded(vcam, () => { vcam.Priority.Enabled = true; vcam.Priority.Value = 20; }))
             .Edit("Add a rotation composer", () => Undo.AddComponent<CinemachineRotationComposer>(vcam.gameObject))
             .Edit("Disable the camera", () => Recorded(vcam, () => vcam.enabled = false));
            yield return Run(c);
        }
#endif

#if HS_PROBUILDER
        [UnityTest]
        public IEnumerator ProBuilder()
        {
            ProBuilderMesh pb = null;
            void Build() { pb.ToMesh(); pb.Refresh(); }
            var c = new PackageCase
            {
                Name = "ProBuilder",
                StaleAfterUndo = true,
                Setup = () =>
                {
                    pb = ShapeGenerator.CreateShape(ShapeType.Cube);
                    pb.gameObject.name = "HS_Shape";
                },
                // The mesh Unity draws is the one ProBuilder's data describes.
                Problem = () =>
                {
                    var shape = Object.FindFirstObjectByType<ProBuilderMesh>();
                    Mesh mesh = shape.GetComponent<MeshFilter>().sharedMesh;
                    if (mesh == null) return "no mesh";
                    Vector3[] drawn = mesh.vertices;
                    return drawn.SequenceEqual(shape.positions) ? null : "the drawn mesh has " + drawn.Length + " vertices, ProBuilder's data " + shape.vertexCount;
                }
            };
            c.Edit("Move a face's vertices", () => Recorded(pb, () => { pb.TranslateVertices(pb.faces[0].distinctIndexes, Vector3.up * 0.5f); Build(); }))
             .Edit("Extrude a face", () => Recorded(pb, () => { pb.Extrude(new[] { pb.faces[1] }, ExtrudeMethod.FaceNormal, 0.5f); Build(); }))
             .Edit("Colour a face", () => Recorded(pb, () => { pb.SetFaceColor(pb.faces[2], Color.red); Build(); }))
             .Edit("Delete a face", () => Recorded(pb, () => { pb.DeleteFace(pb.faces[3]); Build(); }));
            yield return Run(c);
        }
#endif

#if HS_TIMELINE
        [UnityTest]
        public IEnumerator Timeline()
        {
            TimelineAsset timeline = null;
            PlayableDirector director = null;
            Animator actor = null;
            var c = new PackageCase
            {
                Name = "Timeline",
                Setup = () =>
                {
                    timeline = ScriptableObject.CreateInstance<TimelineAsset>();
                    AssetDatabase.CreateAsset(timeline, Folder + "/HS_Timeline.playable");
                    director = new GameObject("HS_Director").AddComponent<PlayableDirector>();
                    director.playableAsset = timeline;
                    actor = new GameObject("HS_Actor").AddComponent<Animator>();
                },
                // Every track's clips name the track they are on, and the director plays the timeline.
                Problem = () =>
                {
                    var d = Object.FindFirstObjectByType<PlayableDirector>();
                    if (!(d.playableAsset is TimelineAsset t)) return "the director has no timeline";
                    foreach (TrackAsset track in t.GetOutputTracks())
                        foreach (TimelineClip clip in track.GetClips())
                            if (clip.GetParentTrack() != track) return "a clip of " + track.name + " names another track";
                    return null;
                }
            };
            c.Edit("Add an animation track", () =>
            {
                Undo.RegisterCompleteObjectUndo(timeline, "Add Track");
                Undo.RegisterCreatedObjectUndo(timeline.CreateTrack<AnimationTrack>(null, "Actor"), "Add Track");
                AssetDatabase.SaveAssets();
            })
            .Edit("Bind the actor", () => Recorded(director, () => director.SetGenericBinding(timeline.GetOutputTrack(0), actor)))
            .Edit("Add a clip", () =>
            {
                TrackAsset track = timeline.GetOutputTrack(0);
                Undo.RegisterCompleteObjectUndo(track, "Add Clip");
                track.CreateDefaultClip().duration = 2;
                AssetDatabase.SaveAssets();
            })
            .Edit("Wrap mode and start time", () => Recorded(director, () => { director.extrapolationMode = DirectorWrapMode.Loop; director.initialTime = 0.5; }));
            yield return Run(c);
        }
#endif

#if HS_TEXTMESHPRO
        [UnityTest]
        public IEnumerator TextMeshPro()
        {
            TextMeshPro text = null;
            var c = new PackageCase
            {
                Name = "TextMeshPro",
                Setup = () =>
                {
                    text = new GameObject("HS_Text").AddComponent<TextMeshPro>();
                    text.text = "Hindsight";
                },
                // The laid-out text is the text the component holds.
                Problem = () =>
                {
                    var t = Object.FindFirstObjectByType<TextMeshPro>();
                    t.ForceMeshUpdate(true);
                    return t.GetParsedText() == t.text ? null : "laid out \"" + t.GetParsedText() + "\", holds \"" + t.text + "\"";
                }
            };
            c.Edit("Text", () => Recorded(text, () => text.text = "Record everything"))
             .Edit("Size and colour", () => Recorded(text, () => { text.fontSize = 18; text.color = Color.red; }))
             .Edit("Alignment and wrapping", () => Recorded(text, () => { text.alignment = TextAlignmentOptions.Center; text.textWrappingMode = TextWrappingModes.NoWrap; }))
             .Edit("Rect size", () => Recorded(text.rectTransform, () => text.rectTransform.sizeDelta = new Vector2(12, 3)));
            yield return Run(c);
        }

        [UnitySetUp]
        public IEnumerator TextMeshProEssentials()
        {
            // TextMeshPro's own first-use step (Window > TextMeshPro > Import TMP Essential Resources), once per project.
            if (TestContext.CurrentContext.Test.Name != nameof(TextMeshPro) || File.Exists("Assets/TextMesh Pro/Resources/TMP Settings.asset")) yield break;
            LogAssert.ignoreFailingMessages = true; // TMP's own package asks for Shader Graph, which a Built-in project lacks
            bool done = false;
            AssetDatabase.ImportPackageCallback finished = _ => done = true;
            AssetDatabase.importPackageCompleted += finished;
            AssetDatabase.ImportPackage(Path.GetFullPath("Packages/com.unity.ugui/Package Resources/TMP Essential Resources.unitypackage"), false);
            double end = EditorApplication.timeSinceStartup + 120;
            while (!done && EditorApplication.timeSinceStartup < end) yield return null;
            AssetDatabase.importPackageCompleted -= finished;
            Assert.IsTrue(done, "TMP Essential Resources imported");
            LogAssert.ignoreFailingMessages = false;
        }
#endif

#if HS_SPLINES
        [UnityTest]
        public IEnumerator Splines()
        {
            SplineContainer container = null;
            var c = new PackageCase
            {
                Name = "Splines",
                StaleAfterUndo = true,
                Setup = () =>
                {
                    container = new GameObject("HS_Spline").AddComponent<SplineContainer>();
                    container.Spline = new Spline(new[] { new BezierKnot(new float3(0, 0, 0)), new BezierKnot(new float3(2, 0, 1)), new BezierKnot(new float3(4, 0, 0)) });
                },
                // The spline's cached length is its knots' (a restore that skips Spline's change events leaves it stale).
                Problem = () =>
                {
                    var s = Object.FindFirstObjectByType<SplineContainer>();
                    foreach (Spline spline in s.Splines)
                    {
                        float cached = spline.GetLength(), fresh = new Spline(spline).GetLength();
                        if (Mathf.Abs(cached - fresh) > 1e-4f) return "cached length " + cached + ", the knots' " + fresh;
                    }
                    return null;
                }
            };
            c.Edit("Move a knot", () => Recorded(container, () => container.Spline.SetKnot(1, new BezierKnot(new float3(2, 3, 1)))))
             .Edit("Add a knot", () => Recorded(container, () => container.Spline.Add(new BezierKnot(new float3(6, 1, 2)))))
             .Edit("Auto-smooth tangents", () => Recorded(container, () => container.Spline.SetTangentMode(TangentMode.AutoSmooth)))
             .Edit("Close the spline", () => Recorded(container, () => container.Spline.Closed = true))
             .Edit("Add a second spline", () => Recorded(container, () => container.AddSpline(new Spline(new[] { new BezierKnot(new float3(0, 5, 0)), new BezierKnot(new float3(3, 5, 0)) }))));
            yield return Run(c);
        }
#endif

#if HS_RIGGING
        [UnityTest]
        public IEnumerator AnimationRigging()
        {
            RigBuilder builder = null;
            Rig rig = null;
            Transform root = null, mid = null, tip = null, target = null;
            var c = new PackageCase
            {
                Name = "AnimationRigging",
                Setup = () =>
                {
                    builder = new GameObject("HS_Character", typeof(Animator)).AddComponent<RigBuilder>();
                    root = new GameObject("Upper").transform; root.SetParent(builder.transform, false);
                    mid = new GameObject("Lower").transform; mid.SetParent(root, false); mid.localPosition = Vector3.down;
                    tip = new GameObject("Hand").transform; tip.SetParent(mid, false); tip.localPosition = Vector3.down;
                    rig = new GameObject("Rig").AddComponent<Rig>(); rig.transform.SetParent(builder.transform, false);
                    target = new GameObject("Target").transform; target.SetParent(rig.transform, false);
                },
                // Each rig layer has its rig, and each constraint is complete.
                Problem = () =>
                {
                    var b = Object.FindFirstObjectByType<RigBuilder>();
                    if (b.layers.Any(l => l.rig == null)) return "a rig layer lost its rig";
                    foreach (IRigConstraint constraint in b.GetComponentsInChildren<IRigConstraint>())
                        if (!constraint.IsValid()) return constraint.GetType().Name + " is not valid";
                    return null;
                }
            };
            c.Edit("Add the rig to the builder", () => Recorded(builder, () => builder.layers.Add(new RigLayer(rig))))
             .Edit("Add a two-bone IK", () =>
             {
                 var ik = Undo.AddComponent<TwoBoneIKConstraint>(rig.gameObject);
                 Recorded(ik, () =>
                 {
                     TwoBoneIKConstraintData data = ik.data;
                     data.root = root; data.mid = mid; data.tip = tip; data.target = target;
                     ik.data = data;
                 });
             })
             .Edit("Rig weight", () => Recorded(rig, () => rig.weight = 0.5f))
             .Edit("Constraint weight", () => { var ik = rig.GetComponent<TwoBoneIKConstraint>(); Recorded(ik, () => ik.weight = 0.25f); });
            yield return Run(c);
        }
#endif
    }
}
