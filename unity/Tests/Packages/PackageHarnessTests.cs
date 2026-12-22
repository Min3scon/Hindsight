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
#if HS_POLYBRUSH
using System.Reflection;
#endif
#if HS_VFX
using UnityEngine.VFX;
using UnityEngine.VFX.Utility;
#endif
#if HS_URP
using UnityEngine.Rendering.Universal;
#endif
#if HS_HDRP
using UnityEngine.Rendering.HighDefinition;
#endif

namespace Hindsight.Packages.Tests
{
    /// <summary>#187: Record everything with the most common packages, under the project's render pipeline. Each test
    /// is one package through <see cref="PackageHarness.Run"/>; a package the project lacks has no test.</summary>
    public class PackageHarnessTests
    {
        /// <summary>A package script Unity left unbound (no class) is saved as a missing script, so every case would fail
        /// on reopening for a reason that is not Hindsight's. That happens when the project runs in place inside unity/
        /// (its Library sits in the package folder) or its Library is a junction (unity/README.md, Package harness).</summary>
        [OneTimeSetUp]
        public void ThePackagesScriptsAreBound()
        {
            // Not the user's own list of recorded assets (HindsightRecordedAssets.Folder); until the editor closes.
            SessionState.SetString("Hindsight.RecordedAssets.Folder", Path.Combine(Path.GetTempPath(), "hs-recorded-" + System.Guid.NewGuid().ToString("N")));
#if HS_TIMELINE
            var probe = ScriptableObject.CreateInstance<TimelineAsset>();
            try { Assert.IsNotNull(MonoScript.FromScriptableObject(probe), "the packages' scripts are unbound: run this project from a copy outside unity/ with a real Library folder (unity/README.md, Package harness)"); }
            finally { Object.DestroyImmediate(probe); }
#endif
        }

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
            Assert.AreEqual(ColorSpace.Linear, PlayerSettings.colorSpace, "HDRP renders nothing in Gamma, only an error");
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
                Driven =
                {
                    ["HS_MainCamera@0:UnityEngine.Transform#0"] = "the Unity camera's place: Cinemachine's brain sets it from the live Cinemachine camera on every update, without Undo",
                    ["HS_MainCamera@0:UnityEngine.Camera#0"] = "the Unity camera's lens: the brain sets it the same way"
                },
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
                StaleAfterUndo = "the drawn mesh: ProBuilder rebuilds it from its data after an Undo only for the selection (its UndoUtility)",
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
                StaleAfterUndo = "the cached length: Splines measures again after an Undo only from an open inspector (its SplineContainerEditor)",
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

#if HS_POLYBRUSH
        /// <summary>Polybrush keeps a mesh's edited data in its PolybrushMesh component and draws a mesh rebuilt from it. The
        /// component is internal to the package, so the edits call it by reflection, as its brushes do.</summary>
        [UnityTest]
        public IEnumerator Polybrush()
        {
            System.Type type = System.Type.GetType("UnityEngine.Polybrush.PolybrushMesh, Unity.Polybrush", true);
            const BindingFlags any = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
            GameObject rock = null;
            Component pb = null;
            object Data(Component p) => type.GetProperty("polyMesh", any).GetValue(p);
            FieldInfo Field(Component p, string name) => Data(p).GetType().GetField(name, any);
            void Draw() => type.GetMethod("SynchronizeWithMeshRenderer", any).Invoke(pb, null);
            var c = new PackageCase
            {
                Name = "Polybrush",
                StaleAfterUndo = "the drawn mesh: Polybrush rebuilds it after an Undo only for the objects its window is editing (its UndoRedoPerformed)",
                Setup = () =>
                {
                    rock = GameObject.CreatePrimitive(PrimitiveType.Cube);
                    rock.name = "HS_Rock";
                },
                // The mesh Unity draws is the one Polybrush's data describes.
                Problem = () =>
                {
                    var p = (Component)Object.FindFirstObjectByType(type);
                    if (p == null) return null;
                    Mesh mesh = p.GetComponent<MeshFilter>().sharedMesh;
                    var vertices = (Vector3[])Field(p, "vertices").GetValue(Data(p));
                    var colors = (Color[])Field(p, "colors").GetValue(Data(p));
                    if (mesh == null || !mesh.vertices.SequenceEqual(vertices)) return "the drawn mesh is not Polybrush's vertices";
                    return colors == null || colors.Length == 0 || mesh.colors.SequenceEqual(colors) ? null : "the drawn mesh is not Polybrush's colours";
                }
            };
            c.Edit("Start a Polybrush edit", () =>
            {
                pb = Undo.AddComponent(rock, type);
                type.GetMethod("Initialize", any).Invoke(pb, null);
            })
            .Edit("Sculpt", () => Recorded(pb, () =>
            {
                var vertices = (Vector3[])Field(pb, "vertices").GetValue(Data(pb));
                for (int i = 0; i < 4; i++) vertices[i] += Vector3.up * 0.25f;
                Draw();
            }))
            .Edit("Paint vertex colours", () => Recorded(pb, () =>
            {
                var colors = Enumerable.Repeat(Color.white, rock.GetComponent<MeshFilter>().sharedMesh.vertexCount).ToArray();
                for (int i = 0; i < 4; i++) colors[i] = Color.red;
                Field(pb, "colors").SetValue(Data(pb), colors);
                Draw();
            }));
            yield return Run(c);
        }
#endif

#if HS_VFX
        [UnityTest]
        public IEnumerator VisualEffectGraph()
        {
            VisualEffect effect = null;
            // A binder type of the package's own (its binders are internal), added as its Add Binder menu adds it.
            System.Type positionBinder = typeof(VFXBinderBase).Assembly.GetType("UnityEngine.VFX.Utility.VFXPositionBinder", true);
            var c = new PackageCase
            {
                Name = "VisualEffectGraph",
                Setup = () =>
                {
                    Assert.IsTrue(AssetDatabase.CopyAsset("Packages/com.unity.visualeffectgraph/Editor/Templates/" + (AssetDatabase.AssetPathExists("Packages/com.unity.visualeffectgraph/Editor/Templates/Minimal_System.vfx") ? "Minimal_System.vfx" : "01_Minimal_System.vfx"), Folder + "/HS_Effect.vfx"), "the graph from the package's template");
                    effect = new GameObject("HS_Effect").AddComponent<VisualEffect>();
                    effect.visualEffectAsset = AssetDatabase.LoadAssetAtPath<VisualEffectAsset>(Folder + "/HS_Effect.vfx");
                },
                // The effect has its graph, and the property binder updates each binder on its object once.
                Problem = () =>
                {
                    var e = Object.FindFirstObjectByType<VisualEffect>();
                    if (e.visualEffectAsset == null) return "the effect lost its graph";
                    var binder = e.GetComponent<VFXPropertyBinder>();
                    if (binder == null) return null;
                    VFXBinderBase[] on = e.GetComponents<VFXBinderBase>();
                    return binder.m_Bindings.Count == on.Length && on.All(binder.m_Bindings.Contains) ? null : "the property binder lists " + binder.m_Bindings.Count + " binders, the object has " + on.Length;
                }
            };
            c.Edit("Seed", () => Recorded(effect, () => { effect.resetSeedOnPlay = false; effect.startSeed = 42; }))
             .Edit("Initial event", () => Recorded(effect, () => effect.initialEventName = "HS_Start"))
             .Edit("Add a property binder", () => Undo.AddComponent<VFXPropertyBinder>(effect.gameObject))
             .Edit("Add a position binder", () => Undo.AddComponent(effect.gameObject, positionBinder))
             .Edit("Bind the position to a target", () => Inspector(effect.GetComponent(positionBinder), "Target", p => p.objectReferenceValue = effect.transform));
            yield return Run(c);
        }
#endif

#if HS_URP || HS_HDRP
        /// <summary>A sub-asset added to a list of the asset that owns it, as the pipelines' editors add a renderer feature
        /// or a volume override: Undo, the sub-asset, the list (and its map), then a save.</summary>
        private static void AddSubAsset(Object owner, ScriptableObject item, string list, string map = null)
        {
            var serialized = new SerializedObject(owner);
            Undo.RegisterCreatedObjectUndo(item, "Add " + item.name);
            AssetDatabase.AddObjectToAsset(item, owner);
            SerializedProperty items = serialized.FindProperty(list);
            items.arraySize++;
            items.GetArrayElementAtIndex(items.arraySize - 1).objectReferenceValue = item;
            if (map != null)
            {
                AssetDatabase.TryGetGUIDAndLocalFileIdentifier(item, out string _, out long localId);
                SerializedProperty ids = serialized.FindProperty(map);
                ids.arraySize++;
                ids.GetArrayElementAtIndex(ids.arraySize - 1).longValue = localId;
            }
            serialized.ApplyModifiedProperties();
            EditorUtility.SetDirty(owner);
            AssetDatabase.SaveAssets();
        }

        /// <summary>An asset (or sub-asset) changed as its Inspector changes it, then saved.</summary>
        private static void SavedAsset(Object asset, System.Action change)
        {
            Undo.RecordObject(asset, "Edit");
            change();
            EditorUtility.SetDirty(asset);
            AssetDatabase.SaveAssets();
        }

        /// <summary>Each item of the list is a sub-asset of the asset at <paramref name="path"/>, none missing.</summary>
        private static string SubAssetsProblem(string path, System.Collections.Generic.IEnumerable<Object> items)
        {
            foreach (Object item in items)
                if (item == null || AssetDatabase.GetAssetPath(item) != path) return "an item of " + path + " is missing or not its own";
            return null;
        }
#endif

#if HS_URP
        /// <summary>URP: a renderer's features (sub-assets of the renderer) and a camera's URP data.</summary>
        [UnityTest]
        public IEnumerator UniversalRendererFeatures()
        {
            const string path = Folder + "/HS_Renderer.asset";
            UniversalRendererData renderer = null;
            UniversalAdditionalCameraData camera = null;
            RenderObjects Feature() => (RenderObjects)renderer.rendererFeatures[0];
            var c = new PackageCase
            {
                Name = "UniversalRendererFeatures",
                Setup = () =>
                {
                    renderer = ScriptableObject.CreateInstance<UniversalRendererData>();
                    AssetDatabase.CreateAsset(renderer, path);
                    camera = new GameObject("HS_Camera", typeof(Camera)).GetComponent<Camera>().GetUniversalAdditionalCameraData();
                },
                // Each feature is the renderer's own sub-asset, and the renderer's map names each one.
                Problem = () =>
                {
                    var r = AssetDatabase.LoadAssetAtPath<UniversalRendererData>(path);
                    int mapped = new SerializedObject(r).FindProperty("m_RendererFeatureMap").arraySize;
                    if (mapped != r.rendererFeatures.Count) return "the renderer maps " + mapped + " features of " + r.rendererFeatures.Count;
                    return SubAssetsProblem(path, r.rendererFeatures);
                }
            };
            c.Edit("Add a renderer feature", () =>
            {
                var feature = ScriptableObject.CreateInstance<RenderObjects>();
                feature.name = "HS_RenderObjects";
                AddSubAsset(renderer, feature, "m_RendererFeatures", "m_RendererFeatureMap");
            })
            .Edit("Feature event and layers", () => SavedAsset(Feature(), () =>
            {
                Feature().settings.Event = RenderPassEvent.AfterRenderingTransparents;
                Feature().settings.filterSettings.LayerMask = 1 << 3;
            }))
            .Edit("Turn the feature off", () => SavedAsset(Feature(), () => Feature().SetActive(false)))
            .Edit("Camera post-processing and anti-aliasing", () => Recorded(camera, () =>
            {
                camera.renderPostProcessing = true;
                camera.antialiasing = AntialiasingMode.SubpixelMorphologicalAntiAliasing;
            }))
            .Edit("Camera shadows", () => Recorded(camera, () => camera.renderShadows = false));
            yield return Run(c);
        }
#endif

#if HS_HDRP
        /// <summary>HDRP: a volume, its profile's overrides (sub-assets of the profile) and a camera's HDRP data.</summary>
        [UnityTest]
        public IEnumerator HighDefinitionVolumes()
        {
            const string path = Folder + "/HS_Profile.asset";
            VolumeProfile profile = null;
            Volume volume = null;
            HDAdditionalCameraData camera = null;
            Bloom Override() => (Bloom)profile.components[0];
            var c = new PackageCase
            {
                Name = "HighDefinitionVolumes",
                Setup = () =>
                {
                    profile = ScriptableObject.CreateInstance<VolumeProfile>();
                    AssetDatabase.CreateAsset(profile, path);
                    volume = new GameObject("HS_Volume").AddComponent<Volume>();
                    volume.sharedProfile = profile;
                    camera = new GameObject("HS_Camera", typeof(Camera), typeof(HDAdditionalCameraData)).GetComponent<HDAdditionalCameraData>();
                },
                // Each override is the profile's own sub-asset, and the volume uses the profile.
                Problem = () =>
                {
                    var p = AssetDatabase.LoadAssetAtPath<VolumeProfile>(path);
                    if (Object.FindFirstObjectByType<Volume>().sharedProfile != p) return "the volume lost its profile";
                    return SubAssetsProblem(path, p.components);
                }
            };
            c.Edit("Add a bloom override", () =>
            {
                var bloom = ScriptableObject.CreateInstance<Bloom>();
                bloom.name = "Bloom";
                bloom.hideFlags = HideFlags.HideInInspector | HideFlags.HideInHierarchy;
                AddSubAsset(profile, bloom, "components");
            })
            .Edit("Bloom intensity", () => SavedAsset(Override(), () => Override().intensity.Override(0.6f)))
            .Edit("Volume weight and priority", () => Recorded(volume, () => { volume.weight = 0.5f; volume.priority = 3; }))
            .Edit("Camera background", () => Recorded(camera, () =>
            {
                camera.clearColorMode = HDAdditionalCameraData.ClearColorMode.Color;
                camera.backgroundColorHDR = Color.blue;
            }))
            .Edit("Camera anti-aliasing", () => Recorded(camera, () => camera.antialiasing = HDAdditionalCameraData.AntialiasingMode.TemporalAntialiasing));
            yield return Run(c);
        }
#endif
    }
}
