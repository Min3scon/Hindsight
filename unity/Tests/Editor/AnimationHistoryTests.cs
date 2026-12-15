using System;
using System.Collections;
using System.Globalization;
using System.IO;
using System.Text;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.Animations;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>#272: animation clips, Animator controllers and avatar masks are assets (#195), edited in memory by the
    /// Animation and Animator windows through Undo. Each edit is one step that walks back and forward byte for byte.
    /// Timeline assets are left out: the test project has no Timeline package.</summary>
    public partial class AssetHistoryTests
    {
        private static readonly EditorCurveBinding PositionX = EditorCurveBinding.FloatCurve("", typeof(Transform), "m_LocalPosition.x");
        private static readonly EditorCurveBinding PositionY = EditorCurveBinding.FloatCurve("", typeof(Transform), "m_LocalPosition.y");

        // ---- Animation clips: the Animation window's edits

        [UnityTest]
        public IEnumerator AnimationKeyAddedWalksBackAndForward() => ClipWalk(c => Curve(c, PositionX, curve => curve.AddKey(new Keyframe(0.5f, 2f))));

        [UnityTest]
        public IEnumerator AnimationKeyMovedWalksBackAndForward() => ClipWalk(c => Curve(c, PositionX, curve => curve.MoveKey(1, new Keyframe(0.75f, 3f))));

        [UnityTest]
        public IEnumerator AnimationKeyDeletedWalksBackAndForward() => ClipWalk(c => Curve(c, PositionX, curve => curve.RemoveKey(0)));

        [UnityTest]
        public IEnumerator AnimationTangentsWalkBackAndForward() => ClipWalk(c => Curve(c, PositionX, curve =>
        {
            AnimationUtility.SetKeyRightTangentMode(curve, 0, AnimationUtility.TangentMode.Constant);
            AnimationUtility.SetKeyLeftTangentMode(curve, 1, AnimationUtility.TangentMode.Linear);
        }));

        [UnityTest]
        public IEnumerator AnimationPropertyAddedWalksBackAndForward() => ClipWalk(c => Curve(c, PositionY, curve => curve.AddKey(0f, 5f)));

        [UnityTest]
        public IEnumerator AnimationEventsWalkBackAndForward() => ClipWalk(c => Whole(Load<AnimationClip>(c), clip =>
            AnimationUtility.SetAnimationEvents(clip, new[] { new AnimationEvent { time = 0.25f, functionName = "Footstep", intParameter = 3 } })));

        [UnityTest]
        public IEnumerator AnimationClipSettingsWalkBackAndForward() => ClipWalk(c => Whole(Load<AnimationClip>(c), clip =>
        {
            AnimationClipSettings settings = AnimationUtility.GetAnimationClipSettings(clip);
            settings.loopTime = true;
            settings.cycleOffset = 0.25f;
            AnimationUtility.SetAnimationClipSettings(clip, settings);
            clip.frameRate = 24f;
        }));

        [UnityTest]
        public IEnumerator AClipEditedInMemoryIsSavedByItsStep()
        {
            string path = Folder + "/HS_Unsaved.anim";
            yield return Made(() => MakeClip(path));
            byte[] before = File.ReadAllBytes(path);
            yield return Step(() => Curve(path, PositionX, curve => curve.AddKey(new Keyframe(0.5f, 2f))));
            AssetChange change = OnlyAsset(path);
            string edited = Describe(Load<AnimationClip>(path));
            Assert.IsFalse(EditorUtility.IsDirty(Load<AnimationClip>(path)), "the step saved the clip");
            CollectionAssert.AreNotEqual(before, File.ReadAllBytes(path), "its file holds the edit");
            CollectionAssert.AreEqual(File.ReadAllBytes(path), HindsightAssetHistory.Store.Get(change.after), "and the step names that version");
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            Assert.AreEqual(edited, Describe(Load<AnimationClip>(path)), "read again from the disk, the clip has the edit");
        }

        [UnityTest]
        public IEnumerator AClipStepWalksBackAfterSavingAndReopeningTheScene()
        {
            string path = Folder + "/HS_Reopen.anim", scenePath = Folder + "/HS_Reopen.unity";
            yield return Made(() =>
            {
                MakeClip(path);
                Assert.IsTrue(EditorSceneManager.SaveScene(scene, scenePath)); // its own history, kept in its .hindsight file
            });
            byte[] fileBefore = File.ReadAllBytes(path), metaBefore = File.ReadAllBytes(path + ".meta");
            string valueBefore = Describe(Load<AnimationClip>(path));
            yield return Step(() => Curve(path, PositionX, curve => curve.AddKey(new Keyframe(0.5f, 2f))));
            Guid id = captured[0].Id;
            byte[] fileAfter = File.ReadAllBytes(path), metaAfter = File.ReadAllBytes(path + ".meta");
            string valueAfter = Describe(Load<AnimationClip>(path));

            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return null;
            scene = EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single);
            yield return null;
            int index = -1;
            yield return StepIndex(id, i => index = i);
            Func<object> read = () => Describe(Load<AnimationClip>(path));
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, index), "the preview should open");
            yield return Settled();
            Expect(path, fileBefore, metaBefore, valueBefore, read, "walked back after reopening");
            HindsightTimelineReplay.SetSelectedStep(index + 1);
            yield return Settled();
            Expect(path, fileAfter, metaAfter, valueAfter, read, "walked forward after reopening");
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            yield return Quiet();
            Expect(path, fileAfter, metaAfter, valueAfter, read, "the live version is back after the preview");
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single); // the folder with the scene goes in TearDown
        }

        // The red record button: Animation Mode drives the object every frame, which is no step; each recorded change
        // is a key the window writes into the clip, one step.
        [UnityTest]
        public IEnumerator AnimationModeIsNoStepAndARecordedKeyIsOne()
        {
            string path = Folder + "/HS_Record.anim";
            GameObject animated = null;
            yield return Made(() =>
            {
                MakeClip(path);
                animated = new GameObject("HS_Record");
                Undo.RegisterCreatedObjectUndo(animated, "Make");
            });
            AnimationClip clip = Load<AnimationClip>(path);
            AnimationMode.StartAnimationMode();
            try
            {
                for (int frame = 1; frame <= 30; frame++)
                {
                    AnimationMode.BeginSampling();
                    AnimationMode.SampleAnimationClip(animated, clip, frame / 30f);
                    AnimationMode.EndSampling();
                    yield return null;
                }
                yield return Quiet();
                Assert.AreNotEqual(0f, animated.transform.localPosition.x, "sampling moved the object");
                Assert.AreEqual(0, captured.Count, "sampling is no step: " + string.Join(", ", captured.ConvertAll(r => r.Kind)));
                yield return Step(() => Curve(path, PositionX, curve => curve.AddKey(new Keyframe(0.5f, 4f))));
                OnlyAsset(path);
                captured.Clear();
            }
            finally { AnimationMode.StopAnimationMode(); }
            yield return Quiet();
            Assert.AreEqual(0, captured.Count, "leaving Animation Mode is no step");
        }

        // ---- What an object plays: a scene change

        [UnityTest]
        public IEnumerator TheClipAnAnimationComponentPlaysWalksBackAndForward()
        {
            string path = Folder + "/HS_Plays.anim";
            yield return Made(() => MakeClip(path));
            yield return PlaysWalk<Animation>(Load<AnimationClip>(path), (a, clip) => a.clip = (AnimationClip)clip, a => a.clip);
        }

        [UnityTest]
        public IEnumerator TheControllerAnAnimatorPlaysWalksBackAndForward()
        {
            string path = Folder + "/HS_Plays.controller";
            yield return Made(() => MakeController(path));
            yield return PlaysWalk<Animator>(Load<AnimatorController>(path), (a, controller) => a.runtimeAnimatorController = (RuntimeAnimatorController)controller, a => a.runtimeAnimatorController);
        }

        // ---- Animator controllers: the Animator window's edits (its API records Undo itself)

        [UnityTest]
        public IEnumerator AnimatorParameterAddedWalksBackAndForward()
            => ControllerWalk(c => Own(() => Load<AnimatorController>(c).AddParameter("Jump", AnimatorControllerParameterType.Trigger)));

        [UnityTest]
        public IEnumerator AnimatorParameterChangedWalksBackAndForward() => ControllerWalk(c => Whole(Load<AnimatorController>(c), controller =>
        {
            AnimatorControllerParameter[] parameters = controller.parameters;
            parameters[0].defaultFloat = 1.5f;
            controller.parameters = parameters;
        }));

        [UnityTest]
        public IEnumerator AnimatorParameterRemovedWalksBackAndForward() => ControllerWalk(c => Own(() => Load<AnimatorController>(c).RemoveParameter(0)));

        [UnityTest]
        public IEnumerator AnimatorStateAddedWalksBackAndForward() => ControllerWalk(c => Own(() => Machine(c).AddState("Jump")));

        [UnityTest]
        public IEnumerator AnimatorStateChangedWalksBackAndForward()
        {
            string clipPath = Folder + "/HS_Run.anim";
            yield return Made(() => MakeClip(clipPath));
            yield return ControllerWalk(c => Edit(State(c, "Run"), state =>
            {
                state.speed = 2f;
                state.motion = Load<AnimationClip>(clipPath); // the clip a state plays
            }));
        }

        [UnityTest]
        public IEnumerator AnimatorStateRemovedWalksBackAndForward() => ControllerWalk(c => Own(() => Machine(c).RemoveState(State(c, "Run"))));

        [UnityTest]
        public IEnumerator AnimatorTransitionAddedWalksBackAndForward() => ControllerWalk(c => Own(() => State(c, "Run").AddTransition(State(c, "Idle"))));

        [UnityTest]
        public IEnumerator AnimatorTransitionChangedWalksBackAndForward() => ControllerWalk(c => Edit(State(c, "Idle").transitions[0], transition =>
        {
            transition.duration = 0.5f;
            transition.hasExitTime = true;
        }));

        [UnityTest]
        public IEnumerator AnimatorTransitionRemovedWalksBackAndForward()
            => ControllerWalk(c => Own(() => State(c, "Idle").RemoveTransition(State(c, "Idle").transitions[0])));

        [UnityTest]
        public IEnumerator AnimatorLayerAddedWalksBackAndForward() => ControllerWalk(c => Own(() => Load<AnimatorController>(c).AddLayer("Upper")));

        [UnityTest]
        public IEnumerator AnimatorLayerChangedWalksBackAndForward() => ControllerWalk(c => Whole(Load<AnimatorController>(c), controller =>
        {
            AnimatorControllerLayer[] layers = controller.layers;
            layers[0].name = "Legs";
            layers[0].blendingMode = AnimatorLayerBlendingMode.Additive;
            controller.layers = layers;
        }));

        // ---- Avatar masks

        [UnityTest]
        public IEnumerator AvatarMaskWalksBackAndForward()
        {
            string path = Folder + "/HS_Mask.mask";
            yield return Made(() => AssetDatabase.CreateAsset(new AvatarMask(), path));
            yield return RecordAndWalk(path, () => Edit(Load<AvatarMask>(path), mask =>
            {
                mask.SetHumanoidBodyPartActive(AvatarMaskBodyPart.Head, false);
                mask.transformCount = 1;
                mask.SetTransformPath(0, "Hips/Spine");
                mask.SetTransformActive(0, false);
            }), () => Describe(Load<AvatarMask>(path)));
        }

        // ---- Helpers

        private IEnumerator ClipWalk(Action<string> edit)
        {
            string path = Folder + "/HS_Clip.anim";
            yield return Made(() => MakeClip(path));
            yield return RecordAndWalk(path, () => edit(path), () => Describe(Load<AnimationClip>(path)));
        }

        private IEnumerator ControllerWalk(Action<string> edit)
        {
            string path = Folder + "/HS_Controller.controller";
            yield return Made(() => MakeController(path));
            yield return RecordAndWalk(path, () => edit(path), () => Describe(Load<AnimatorController>(path)));
        }

        private IEnumerator PlaysWalk<T>(UnityEngine.Object asset, Action<T, UnityEngine.Object> set, Func<T, UnityEngine.Object> plays) where T : Component
        {
            var player = new GameObject("HS_Player", typeof(T));
            yield return Made(() => Undo.RegisterCreatedObjectUndo(player, "Make"));
            yield return Step(() => Edit(player.GetComponent<T>(), component => set(component, asset)));
            int index = -1;
            yield return StepIndex(captured[0].Id, i => index = i);
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, index), "the preview should open");
            yield return Settled();
            Assert.IsNull(plays(PreviewObject(player.name).GetComponent<T>()), "walked back: it plays nothing");
            HindsightTimelineReplay.SetSelectedStep(index + 1);
            yield return Settled();
            Assert.AreEqual(asset, plays(PreviewObject(player.name).GetComponent<T>()), "walked forward: it plays the asset");
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            Assert.AreEqual(asset, plays(player.GetComponent<T>()), "the live scene still plays it");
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

        private static void MakeClip(string path)
        {
            var clip = new AnimationClip();
            AnimationUtility.SetEditorCurve(clip, PositionX, AnimationCurve.Linear(0f, 0f, 1f, 1f));
            AssetDatabase.CreateAsset(clip, path);
        }

        private static void MakeController(string path)
        {
            AnimatorController controller = AnimatorController.CreateAnimatorControllerAtPath(path);
            controller.AddParameter("Speed", AnimatorControllerParameterType.Float);
            AnimatorStateMachine machine = controller.layers[0].stateMachine;
            AnimatorState idle = machine.AddState("Idle"), run = machine.AddState("Run");
            idle.AddTransition(run).AddCondition(AnimatorConditionMode.Greater, 0.5f, "Speed");
            AssetDatabase.SaveAssets();
        }

        private static AnimatorStateMachine Machine(string path) => Load<AnimatorController>(path).layers[0].stateMachine;

        private static AnimatorState State(string path, string name) => Array.Find(Machine(path).states, child => child.state.name == name).state;

        // As the Animation window saves a curve: a complete-object Undo record of the clip, then the curve.
        private static void Curve(string path, EditorCurveBinding binding, Action<AnimationCurve> change)
        {
            AnimationClip clip = Load<AnimationClip>(path);
            AnimationCurve curve = AnimationUtility.GetEditorCurve(clip, binding) ?? new AnimationCurve();
            change(curve);
            Whole(clip, c => AnimationUtility.SetEditorCurve(c, binding, curve));
        }

        private static void Whole<T>(T target, Action<T> change) where T : UnityEngine.Object
        {
            Undo.IncrementCurrentGroup();
            Undo.RegisterCompleteObjectUndo(target, "Edit");
            change(target);
            Undo.FlushUndoRecordObjects();
        }

        // An edit through an API that records its own Undo.
        private static void Own(Action change)
        {
            Undo.IncrementCurrentGroup();
            change();
            Undo.FlushUndoRecordObjects();
        }

        private static string F(float value) => value.ToString("R", CultureInfo.InvariantCulture);

        private static string Describe(AnimationClip clip)
        {
            var text = new StringBuilder();
            foreach (EditorCurveBinding binding in AnimationUtility.GetCurveBindings(clip))
            {
                AnimationCurve curve = AnimationUtility.GetEditorCurve(clip, binding);
                text.Append(binding.path).Append('/').Append(binding.propertyName).Append(':');
                for (int i = 0; i < curve.length; i++)
                    text.Append(' ').Append(F(curve[i].time)).Append(',').Append(F(curve[i].value)).Append(',').Append(F(curve[i].inTangent)).Append(',')
                        .Append(F(curve[i].outTangent)).Append(',').Append(AnimationUtility.GetKeyLeftTangentMode(curve, i)).Append(',').Append(AnimationUtility.GetKeyRightTangentMode(curve, i));
                text.Append(';');
            }
            foreach (AnimationEvent e in AnimationUtility.GetAnimationEvents(clip)) text.Append("event ").Append(F(e.time)).Append(' ').Append(e.functionName).Append(' ').Append(e.intParameter).Append(';');
            AnimationClipSettings settings = AnimationUtility.GetAnimationClipSettings(clip);
            return text.Append("loop ").Append(settings.loopTime).Append(' ').Append(F(settings.cycleOffset)).Append(" fps ").Append(F(clip.frameRate)).ToString();
        }

        private static string Describe(AnimatorController controller)
        {
            var text = new StringBuilder();
            foreach (AnimatorControllerParameter p in controller.parameters) text.Append("parameter ").Append(p.name).Append(' ').Append(p.type).Append(' ').Append(F(p.defaultFloat)).Append(';');
            foreach (AnimatorControllerLayer layer in controller.layers)
            {
                text.Append("layer ").Append(layer.name).Append(' ').Append(layer.blendingMode).Append(' ').Append(F(layer.defaultWeight)).Append(';');
                foreach (ChildAnimatorState child in layer.stateMachine.states)
                {
                    AnimatorState state = child.state;
                    text.Append("state ").Append(state.name).Append(' ').Append(F(state.speed)).Append(' ').Append(state.motion != null ? AssetDatabase.GetAssetPath(state.motion) : "-").Append(';');
                    foreach (AnimatorStateTransition t in state.transitions)
                    {
                        text.Append("transition ").Append(state.name).Append('>').Append(t.destinationState != null ? t.destinationState.name : "-")
                            .Append(' ').Append(F(t.duration)).Append(' ').Append(t.hasExitTime);
                        foreach (AnimatorCondition condition in t.conditions) text.Append(' ').Append(condition.parameter).Append(condition.mode).Append(F(condition.threshold));
                        text.Append(';');
                    }
                }
            }
            return text.ToString();
        }

        private static string Describe(AvatarMask mask)
        {
            var text = new StringBuilder();
            for (AvatarMaskBodyPart part = AvatarMaskBodyPart.Root; part < AvatarMaskBodyPart.LastBodyPart; part++) text.Append(mask.GetHumanoidBodyPartActive(part) ? '1' : '0');
            for (int i = 0; i < mask.transformCount; i++) text.Append(';').Append(mask.GetTransformPath(i)).Append('=').Append(mask.GetTransformActive(i));
            return text.ToString();
        }
    }
}
