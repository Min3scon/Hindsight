using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Object = UnityEngine.Object;
using static Hindsight.Editor.Tests.CheckpointTests;

namespace Hindsight.Editor.Tests
{
    /// <summary>What a person does to a recorded scene without thinking of Hindsight, on the project's own journal (#305): the
    /// history file deleted or damaged, two scenes open, saves in the middle of a preview or a jump, scripts changed while the
    /// scene is closed or between a jump and its undo, Play while a video is exported.</summary>
    public class UserMistakeTests
    {
        private const string Folder = "Assets/HSMistakes", Key = "Hindsight.Tests.Mistake";
        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private static EngineStepWriter Own => (EngineStepWriter)HindsightSceneCapture.DefaultWriter;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            Directory.CreateDirectory(Folder);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            if (EditorApplication.isPlaying) yield return new ExitPlayMode();
            HindsightTimelineReplay.EndPreview();
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            bool scripts = File.Exists(Folder + "/HsKind.cs");
            AssetDatabase.DeleteAsset(Folder);
            if (scripts) yield return new WaitForDomainReload(); // not in the middle of the next test
            else yield return null;
        }

        private static string PathOf(string name) => Folder + "/" + name + ".unity";
        private static string Id(Scene scene) => HindsightSceneCapture.GetSceneIdForHistory(scene);
        private static string FileOf(string name) => Folder + "/" + name + ".hindsight";
        private static Scene Get(string name) => SceneManager.GetSceneByPath(PathOf(name));
        private static Transform In(Scene scene, string name) => scene.GetRootGameObjects().FirstOrDefault(g => g.name == name)?.transform;

        private static IEnumerator Make(string name, NewSceneMode mode = NewSceneMode.Single)
        {
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, mode);
            SceneManager.SetActiveScene(scene);
            GameObject.CreatePrimitive(PrimitiveType.Cube).name = "HS_" + name;
            Assert.IsTrue(EditorSceneManager.SaveScene(scene, PathOf(name)));
            yield return Quiet(Own, Id(scene));
        }

        private static void Edit(Transform t, float x)
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(t, "Move");
            t.localPosition = new Vector3(x, 0, 0);
            Undo.FlushUndoRecordObjects();
        }

        private static IEnumerator Move(Scene scene, string name, float x)
        {
            string id = Id(scene);
            int before = Jumps.Position(id);
            Edit(In(scene, name), x);
            yield return WaitUntil(() => Jumps.Position(id) > before, "the move to " + x);
            yield return Quiet(Own, id);
        }

        private static void Reopen(string name)
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.OpenScene(PathOf(name));
        }

        [UnityTest]
        public IEnumerator TheHistoryFileDeletedWhileTheSceneIsOpenIsWholeAgainAfterTheNextSave([Values(false, true)] bool inUnity)
        {
            yield return Make("a");
            Scene scene = Get("a");
            for (int i = 1; i <= 3; i++) yield return Move(scene, "HS_a", i);
            EditorSceneManager.SaveScene(scene);
            string id = Id(scene);
            int last = Jumps.Length(id);
            Assert.IsTrue(File.Exists(FileOf("a")));
            if (inUnity) AssetDatabase.DeleteAsset(FileOf("a"));
            else { File.Delete(FileOf("a")); File.Delete(FileOf("a") + ".meta"); AssetDatabase.Refresh(); }
            yield return Quiet(Own, id);
            yield return Move(scene, "HS_a", 4);
            EditorSceneManager.SaveScene(scene);
            yield return Quiet(Own, id);
            Assert.IsTrue(File.Exists(FileOf("a")), "the save writes the file again");
            Reopen("a");
            yield return Quiet(Own, id);
            for (int i = 1; i <= 4; i++)
            {
                Jumps.JumpTo(id, last - 3 + i);
                Assert.AreEqual((float)i, In(Get("a"), "HS_a").localPosition.x, "move " + i + ": those from before the delete, and the new one");
            }
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [UnityTest]
        public IEnumerator TwoOpenScenesGoBackEachOnItsOwn()
        {
            yield return Make("a");
            yield return Make("b", NewSceneMode.Additive);
            Scene a = Get("a"), b = Get("b");
            Assert.AreNotEqual(Id(a), Id(b));
            int a0 = Jumps.Position(Id(a)), b0 = Jumps.Position(Id(b));
            for (int i = 1; i <= 3; i++) // both objects selected and moved at once
            {
                Undo.IncrementCurrentGroup();
                Undo.RecordObjects(new Object[] { In(a, "HS_a"), In(b, "HS_b") }, "Move both");
                In(a, "HS_a").localPosition = In(b, "HS_b").localPosition = new Vector3(i, 0, 0);
                Undo.FlushUndoRecordObjects();
                yield return WaitUntil(() => Jumps.Position(Id(a)) >= a0 + i && Jumps.Position(Id(b)) >= b0 + i, "the move " + i + " in both scenes");
            }
            yield return Quiet(Own, Id(b));
            SceneState headA = Live(a), headB = Live(b);

            Jumps.JumpTo(Id(a), a0 + 1);
            yield return null;
            Assert.AreEqual(1f, In(a, "HS_a").localPosition.x);
            AssertSame(headB, Live(b), "the other scene after a jump in the first");
            Jumps.JumpTo(Id(b), b0 + 2);
            yield return null;
            Assert.AreEqual(1f, In(a, "HS_a").localPosition.x, "the first scene stays where it is");
            Undo.PerformUndo();
            yield return null;
            AssertSame(headB, Live(b), "the second scene after the undo of its jump");
            Undo.PerformUndo();
            yield return null;
            AssertSame(headA, Live(a), "the first scene after the undo of its jump");

            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [UnityTest]
        public IEnumerator ASaveAndARenameDuringAPreviewKeepTheSceneItself()
        {
            yield return Make("a");
            Scene scene = Get("a");
            for (int i = 1; i <= 3; i++) yield return Move(scene, "HS_a", i);
            string id = Id(scene);
            int last = Jumps.Length(id);
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, last - 2));
            HindsightTimelineReplay.SetSelectedStep(0);
            Edit(In(scene, "HS_a"), 7); // still pending
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            HindsightTimelineReplay.SetSelectedStep(last - 1);
            Assert.IsEmpty(AssetDatabase.RenameAsset(PathOf("a"), "b"));
            yield return Quiet(Own, id);
            HindsightTimelineReplay.EndPreview();
            yield return Quiet(Own, id);
            scene = Get("b");
            Assert.AreEqual(id, Id(scene), "the renamed scene keeps its history");
            Assert.AreEqual(7f, In(scene, "HS_a").localPosition.x);
            EditorSceneManager.SaveScene(scene);
            Assert.IsTrue(File.Exists(FileOf("b")));
            Assert.IsFalse(File.Exists(FileOf("a")), "no second history under the old name");
            Reopen("b");
            yield return Quiet(Own, id);
            Assert.AreEqual(7f, In(Get("b"), "HS_a").localPosition.x, "what was saved is the scene, not the preview");
            for (int i = 1; i <= 3; i++) { Jumps.JumpTo(id, last - 3 + i); Assert.AreEqual((float)i, In(Get("b"), "HS_a").localPosition.x); }
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [UnityTest]
        public IEnumerator ASaveInTheSameUpdateAsAJumpHoldsTheStepAndKeepsTheOnesAhead()
        {
            yield return Make("a");
            Scene scene = Get("a");
            for (int i = 1; i <= 4; i++) yield return Move(scene, "HS_a", i);
            string id = Id(scene);
            int last = Jumps.Length(id);
            Jumps.JumpTo(id, last - 3);
            Jumps.JumpTo(id, last - 2);
            Assert.IsTrue(EditorSceneManager.SaveScene(scene));
            Jumps.JumpTo(id, last - 1);
            yield return Quiet(Own, id);
            Reopen("a");
            yield return Quiet(Own, id);
            Assert.AreEqual(2f, In(Get("a"), "HS_a").localPosition.x, "the step that was saved");
            Assert.AreEqual(last - 2, Jumps.Position(id));
            Jumps.JumpTo(id, last);
            Assert.AreEqual(4f, In(Get("a"), "HS_a").localPosition.x, "the steps ahead are kept");
            Assert.AreEqual(1, Jumps.Branches(id).Count);
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [UnityTest]
        public IEnumerator AJumpIsUndoneAndRedoneAfterAScriptReload()
        {
            yield return Make("a");
            Scene scene = Get("a");
            Undo.IncrementCurrentGroup();
            var made = new GameObject("HS_made");
            Undo.RegisterCreatedObjectUndo(made, "Create");
            yield return Quiet(Own, Id(scene));
            yield return Move(scene, "HS_made", 5);
            int last = Jumps.Length(Id(scene));
            Jumps.JumpTo(Id(scene), last - 2);
            Assert.IsNull(In(scene, "HS_made"));
            SessionState.SetInt(Key, last);
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload(); // fields and locals from before are gone
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start again");
            string id = Id(Get("a"));
            last = SessionState.GetInt(Key, 0);
            Undo.PerformUndo();
            yield return Quiet(Own, id);
            Assert.AreEqual(5f, In(Get("a"), "HS_made").localPosition.x, "the undo of the jump brings it back");
            Assert.AreEqual(last, Jumps.Position(id));
            Undo.PerformRedo();
            yield return Quiet(Own, id);
            Assert.IsNull(In(Get("a"), "HS_made"));
            Assert.AreEqual(last - 2, Jumps.Position(id));
            Undo.PerformUndo();
            yield return Quiet(Own, id);
            yield return Move(Get("a"), "HS_made", 6);
            Assert.AreEqual(last + 1, Jumps.Length(id), "the next edit is one step after them");
            Assert.AreEqual(1, Jumps.Branches(id).Count);
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [UnityTest]
        public IEnumerator PlayDuringAVideoExportLeavesTheSceneAndTheHistoryAlone()
        {
            if (SystemInfo.graphicsDeviceType == UnityEngine.Rendering.GraphicsDeviceType.Null) Assert.Ignore("the export renders");
            HindsightPreferences prefs = HindsightSettings.Preferences;
            string folderWas = prefs.timelapseOutputFolder;
            int framesWere = prefs.timelapseFrameCount;
            bool optionsWere = EditorSettings.enterPlayModeOptionsEnabled;
            EnterPlayModeOptions flagsWere = EditorSettings.enterPlayModeOptions;
            yield return Make("a");
            Scene scene = Get("a");
            for (int i = 1; i <= 12; i++) { Edit(In(scene, "HS_a"), i); yield return WaitUntil(() => In(Get("a"), "HS_a") != null, "a"); yield return Quiet(Own, Id(scene)); }
            string id = Id(scene);
            int last = Jumps.Length(id);
            SceneState before = Live(scene);
            try
            {
                prefs.timelapseOutputFolder = Folder;
                prefs.timelapseFrameCount = 2000;
                EditorSettings.enterPlayModeOptionsEnabled = true;
                EditorSettings.enterPlayModeOptions = EnterPlayModeOptions.DisableDomainReload;
                HindsightTimelapseExport.Start();
                for (int i = 0; i < 3; i++) yield return null;
                yield return new EnterPlayMode(false);
                double until = EditorApplication.timeSinceStartup + 2;
                while (EditorApplication.timeSinceStartup < until) yield return null;
                yield return new ExitPlayMode();
                yield return null;
                yield return WaitUntil(() => !HindsightTimelapseExport.IsRunning, "the export to end");
            }
            finally
            {
                prefs.timelapseOutputFolder = folderWas;
                prefs.timelapseFrameCount = framesWere;
                EditorSettings.enterPlayModeOptionsEnabled = optionsWere;
                EditorSettings.enterPlayModeOptions = flagsWere;
            }
            yield return Quiet(Own, id);
            AssertSame(before, Live(Get("a")), "the scene after Play");
            Assert.AreEqual(last, Jumps.Length(id), "no step");
            Assert.AreEqual(last, Jumps.Position(id));
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [UnityTest]
        public IEnumerator AScriptsBaseClassChangedWhileTheSceneWasClosedIsReadOnOpening()
        {
            File.WriteAllText(Folder + "/HsKindBase.cs", "public abstract class HsKindBase : UnityEngine.MonoBehaviour { public int one = 1; }");
            File.WriteAllText(Folder + "/HsKind.cs", "public class HsKind : HsKindBase { }");
            AssetDatabase.Refresh();
            yield return new WaitForDomainReload();
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording after the compile");
            yield return Make("a");
            Scene scene = Get("a");
            Undo.IncrementCurrentGroup();
            Undo.AddComponent(In(scene, "HS_a").gameObject, TypeCache.GetTypesDerivedFrom<MonoBehaviour>().First(t => t.Name == "HsKind"));
            yield return Quiet(Own, Id(scene));
            EditorSceneManager.SaveScene(scene);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            SessionState.SetString(Key, HindsightSceneCapture.SceneFileFingerprint(PathOf("a")));

            File.WriteAllText(Folder + "/HsKindBase.cs", "public abstract class HsKindBase : UnityEngine.MonoBehaviour { public int one = 1; public int two = 2; }");
            AssetDatabase.Refresh();
            yield return new WaitForDomainReload();
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording after the second compile");
            string id = AssetDatabase.AssetPathToGUID(PathOf("a"));
            bool same = SessionState.GetString(Key, "") == HindsightSceneCapture.SceneFileFingerprint(PathOf("a"));
            EditorSceneManager.OpenScene(PathOf("a"));
            yield return Quiet(Own, id);
            List<string> missing = Own.StateNow(id).Differences(Live(Get("a")), 10);
            Assert.IsFalse(same, "another base class is another scene");
            Assert.IsEmpty(missing);
        }

        [UnityTest]
        public IEnumerator AnObjectDraggedToAnotherOpenSceneIsAStepInBoth()
        {
            yield return Make("a");
            yield return Make("b", NewSceneMode.Additive);
            Scene a = Get("a"), b = Get("b");
            SceneState headA = Live(a), headB = Live(b);
            int a0 = Jumps.Position(Id(a)) - 3, b0 = Jumps.Position(Id(b)) - 3;
            // An object dragged from one scene to the other: a step in both, and each alone goes back.
            Undo.IncrementCurrentGroup();
            Undo.MoveGameObjectToScene(In(b, "HS_b").gameObject, a, "Drag over");
            yield return Quiet(Own, Id(a));
            yield return Quiet(Own, Id(b));
            Assert.AreEqual(0, b.rootCount);
            Assert.AreEqual(a0 + 4, Jumps.Position(Id(a)), "it arrives in a step");
            Assert.AreEqual(b0 + 4, Jumps.Position(Id(b)), "it leaves in a step");
            Jumps.JumpTo(Id(a), a0 + 3);
            yield return null;
            AssertSame(headA, Live(a), "the first scene before the drag");
            Jumps.JumpTo(Id(b), b0 + 3);
            yield return null;
            AssertSame(headB, Live(b), "the second scene before the drag");
            EditorSceneManager.SaveScene(a);
            EditorSceneManager.SaveScene(b);
            string idA = Id(a), idB = Id(b);
            Reopen("a");
            EditorSceneManager.OpenScene(PathOf("b"), OpenSceneMode.Additive);
            yield return Quiet(Own, idA);
            AssertSame(headA, Live(Get("a")), "the first scene opened again");
            AssertSame(headB, Live(Get("b")), "the second scene opened again");
            Assert.AreEqual(a0 + 3, Jumps.Position(idA));
            Assert.AreEqual(b0 + 3, Jumps.Position(idB));
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [UnityTest]
        public IEnumerator TheUndoOfADragToAnotherOpenSceneGivesBothScenesBack()
        {
            yield return Make("a");
            yield return Make("b", NewSceneMode.Additive);
            Scene a = Get("a"), b = Get("b");
            var child = new GameObject("HS_child");
            child.transform.SetParent(In(b, "HS_b"), false);
            Undo.RegisterCreatedObjectUndo(child, "Create");
            yield return Quiet(Own, Id(b));
            SceneState beforeA = Live(a), beforeB = Live(b);
            int a0 = Jumps.Position(Id(a)), b0 = Jumps.Position(Id(b));
            Undo.IncrementCurrentGroup();
            Undo.MoveGameObjectToScene(In(b, "HS_b").gameObject, a, "Drag over");
            yield return Quiet(Own, Id(a));
            yield return Quiet(Own, Id(b));
            SceneState afterA = Live(a), afterB = Live(b);
            Assert.AreEqual((a0 + 1, b0 + 1), (Jumps.Length(Id(a)), Jumps.Length(Id(b))), "the drag is a step in both");
            for (int i = 0; i < 2; i++)
            {
                Undo.PerformUndo();
                yield return Quiet(Own, Id(a));
                yield return Quiet(Own, Id(b));
                AssertSame(beforeA, Live(a), "the first scene after the undo");
                AssertSame(beforeB, Live(b), "the second scene after the undo");
                Assert.AreEqual((a0 + 1, b0 + 1), (Jumps.Length(Id(a)), Jumps.Length(Id(b))), "the undo is no step");
                Assert.AreEqual((a0, b0), (Jumps.Position(Id(a)), Jumps.Position(Id(b))), "both stand before the drag");
                Undo.PerformRedo();
                yield return Quiet(Own, Id(a));
                yield return Quiet(Own, Id(b));
                AssertSame(afterA, Live(a), "the first scene after the redo");
                AssertSame(afterB, Live(b), "the second scene after the redo");
                Assert.AreEqual((a0 + 1, b0 + 1), (Jumps.Length(Id(a)), Jumps.Length(Id(b))), "the redo is no step");
                Assert.AreEqual((a0 + 1, b0 + 1), (Jumps.Position(Id(a)), Jumps.Position(Id(b))), "both stand after the drag");
            }
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        /// <summary>The first save gives a scene another ID: its objects aren't gone from it (#662).</summary>
        [UnityTest]
        public IEnumerator TheFirstSaveOfASceneDeletesNothing([Values(false, true)] bool withOneDraggedIn)
        {
            yield return Make("a");
            Scene b = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, withOneDraggedIn ? NewSceneMode.Additive : NewSceneMode.Single);
            SceneManager.SetActiveScene(b);
            for (int i = 0; i < 3; i++)
            {
                Undo.IncrementCurrentGroup();
                Undo.RegisterCreatedObjectUndo(new GameObject("HS_" + i), "Create");
                yield return Quiet(Own, Id(b));
            }
            if (withOneDraggedIn)
            {
                Undo.IncrementCurrentGroup();
                Undo.MoveGameObjectToScene(In(Get("a"), "HS_a").gameObject, b, "Drag over");
                yield return Quiet(Own, Id(b));
            }
            yield return Move(b, "HS_0", 1);
            int before = Jumps.Position(Id(b)), a0 = withOneDraggedIn ? Jumps.Length(Id(Get("a"))) : 0;
            string untitled = Id(b);
            Assert.IsTrue(EditorSceneManager.SaveScene(b, PathOf("b")));
            Assert.AreNotEqual(untitled, Id(b));
            yield return Quiet(Own, Id(b));
            Assert.AreEqual(before, Jumps.Length(Id(b)), "the save is no step");
            SceneState saved = Live(b);
            yield return Move(b, "HS_1", 2);
            Assert.AreEqual(before + 1, Jumps.Length(Id(b)), "one move, one step");
            if (withOneDraggedIn) Assert.AreEqual(a0, Jumps.Length(Id(Get("a"))), "nothing in the other scene");
            SceneState head = Live(b);
            Jumps.JumpTo(Id(b), before);
            yield return null;
            AssertSame(saved, Live(b), "before the move");
            Jumps.JumpTo(Id(b), before + 1);
            yield return null;
            AssertSame(head, Live(b), "after the move");
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        /// <summary>The file was recorded before #661: its references are whole, and its text "ref:0" was recorded as "null".</summary>
        [UnityTest]
        public IEnumerator AHistoryFromBeforeTextsWereMarkedKeepsItsReferences()
        {
            string source = Path.Combine(UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(Hindsight.Data.HindsightEngine).Assembly).resolvedPath, "Tests/Editor/OtherVersion~/before-661/Old");
            int steps;
            using (var writer = new EngineStepWriter(Folder + "/count.journal", null, null, _ => source + ".hindsight"))
                steps = writer.StepCount(File.ReadAllLines(source + ".unity.meta").First(l => l.StartsWith("guid: ")).Substring(6).Trim());
            Assert.Greater(steps, 4);
            foreach (string end in new[] { ".unity", ".unity.meta", ".hindsight" }) File.Copy(source + end, Folder + "/old" + end);
            AssetDatabase.Refresh();
            Scene scene = EditorSceneManager.OpenScene(PathOf("old"));
            string id = Id(scene);
            yield return Quiet(Own, id);
            Assert.AreEqual(steps, Jumps.Length(id), "opening it is no step");
            Assert.AreEqual("ref:0", In(scene, "HS_text").GetComponent<TextMesh>().text, "the scene itself has the right text");
            void At(int step, bool body, bool mesh, string text)
            {
                Jumps.JumpTo(id, step);
                Transform joint = In(scene, "HS_joint");
                Assert.AreSame(body ? In(scene, "HS_other").GetComponent<Rigidbody>() : null, joint.GetComponent<FixedJoint>().connectedBody, "the object at " + step);
                Assert.AreEqual(mesh ? "Sphere" : null, joint.GetComponent<MeshFilter>().sharedMesh?.name, "the asset at " + step);
                Assert.AreEqual(text, In(scene, "HS_text").GetComponent<TextMesh>().text, "the text at " + step);
            }
            At(steps - 1, true, true, "null"); // the joint was deleted in the last step
            At(steps - 4, false, false, "before");
            At(steps - 3, true, false, "before");
            At(steps - 2, true, true, "before");
            yield return Quiet(Own, id);
            Assert.AreEqual(steps, Jumps.Length(id), "the jumps are no steps");
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        /// <summary>#661: a text is recorded and written back letter by letter, also when it looks like a recorded reference.</summary>
        [UnityTest]
        public IEnumerator ATextThatLooksLikeAReferenceStaysThatText([Values("ref:0", "ref:5", "ref:", "ref:99999999999", "text:", "text:ref:0",
            "null", "missing", "", "asset:x", "scene:x", "type:x", "lines", "long")] string text)
        {
            if (text == "lines") text = "ref:0\ntwo\r\nlines\n";
            if (text == "long") text = "ref:" + new string('x', 9996);
            yield return Make("a");
            string id = Id(Get("a"));
            var made = new GameObject("HS_text");
            TextMesh mesh = made.AddComponent<TextMesh>();
            mesh.text = "before";
            Undo.RegisterCreatedObjectUndo(made, "Create");
            yield return Quiet(Own, id);
            int before = Jumps.Position(id);
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(mesh, "Text");
            mesh.text = text;
            Undo.FlushUndoRecordObjects();
            yield return WaitUntil(() => Jumps.Position(id) > before, "the text as a step");
            yield return Quiet(Own, id);
            int after = Jumps.Position(id);
            Undo.IncrementCurrentGroup();
            Undo.DestroyObjectImmediate(made);
            yield return WaitUntil(() => Jumps.Position(id) > after, "the deletion as a step");
            yield return Quiet(Own, id);
            string TextAt(int step) { Jumps.JumpTo(id, step); return In(Get("a"), "HS_text").GetComponent<TextMesh>().text; }
            Assert.AreEqual(text, TextAt(after), "made again after the deletion");
            Assert.AreEqual("before", TextAt(before));
            Assert.AreEqual(text, TextAt(after));
            yield return Quiet(Own, id);
            EditorSceneManager.SaveScene(Get("a"));
            Reopen("a");
            yield return Quiet(Own, id);
            Assert.AreEqual("before", TextAt(before), "after opening again");
            Assert.AreEqual(text, TextAt(after), "after opening again");
            Assert.IsNull(HindsightSceneCapture.LastError);
        }

        [Test]
        public void AHistoryFileOfAnyVersionWithWrongBytesNeverStopsOpening([Values("6000.0.56f1", "6000.7.1f1")] string version)
        {
            string root = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(Hindsight.Data.HindsightEngine).Assembly).resolvedPath;
            string source = Path.Combine(root, "Tests/Editor/OtherVersion~", version, "Smoke");
            byte[] good = File.ReadAllBytes(source + ".hindsight");
            string id = File.ReadAllLines(source + ".unity.meta").First(l => l.StartsWith("guid: ")).Substring(6).Trim();
            string folder = Path.Combine(Path.GetTempPath(), "hs320-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            var random = new System.Random(320);
            long longest = 0;
            LogAssert.ignoreFailingMessages = true;
            try
            {
                for (int i = 0; i <= 300; i++)
                {
                    byte[] bytes = (byte[])good.Clone();
                    int kind = i == 0 ? -1 : i % 5, at = random.Next(bytes.Length);
                    if (kind == 0) bytes[at] ^= (byte)(1 << random.Next(8));
                    else if (kind == 1) Array.Resize(ref bytes, at);
                    else if (kind == 2) BitConverter.GetBytes(random.Next(2) == 0 ? uint.MaxValue : (uint)random.Next()).CopyTo(bytes, 5);
                    else if (kind == 3) for (int k = 0; k < 16; k++) bytes[random.Next(9, bytes.Length)] = (byte)random.Next(256);
                    else if (kind == 4) Array.Copy(good, 0, bytes, at, good.Length - at);
                    string file = Path.Combine(folder, i + ".hindsight"), journal = Path.Combine(folder, i + ".journal");
                    File.WriteAllBytes(file, bytes);
                    var watch = System.Diagnostics.Stopwatch.StartNew();
                    using (var writer = new EngineStepWriter(journal, null, null, scene => scene == id ? file : null))
                    {
                        int steps = writer.StepCount(id);
                        for (int step = 0; step <= steps; step++)
                            try { writer.StateAt(id, step, out _); }
                            catch (Exception e) when (i > 0 && (e is InvalidOperationException || e is InvalidDataException)) { break; } // what a person is told: no checkpoint, or none undamaged
                        if (i == 0) Assert.AreEqual(6, steps, "the file as it was");
                    }
                    longest = Math.Max(longest, watch.ElapsedMilliseconds);
                }
            }
            finally { LogAssert.ignoreFailingMessages = false; Directory.Delete(folder, true); }
            Assert.Less(longest, 5000);
        }
    }
}
