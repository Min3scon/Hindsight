using System;
using System.Collections;
using System.Linq;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>An object Hindsight doesn't record is never removed or changed by a click on a step (#928).</summary>
    public class UnrecordedObjectTests
    {
        private static GameObject[] All() => Resources.FindObjectsOfTypeAll<GameObject>().Where(g => g.name.StartsWith("HS_", StringComparison.Ordinal)).OrderBy(g => g.name, StringComparer.Ordinal).ToArray();
        private static string[] Look() => All().Select(g => g.name + " in " + (g.transform.parent != null ? g.transform.parent.name : "-") + " at " + g.transform.GetSiblingIndex() + " " + g.transform.localPosition + " " + g.hideFlags).ToArray();
        private static void Move(Transform t, float x) { Undo.RecordObject(t, "Move"); t.localPosition = Vector3.one * x; Undo.FlushUndoRecordObjects(); }

        [TearDown] public void Clean() { foreach (GameObject g in All()) if (g != null) UnityEngine.Object.DestroyImmediate(g); }

        [UnityTest] public IEnumerator AClickOnAStepLeavesItAlone([Values("hidden", "hideAndDontSave", "dontSave", "notEditable", "child", "parent")] string kind,
            [Values("value", "order", "parent", "add", "delete")] string what)
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            double end = EditorApplication.timeSinceStartup + 15;
            while (!HindsightSceneCapture.IsRecording && EditorApplication.timeSinceStartup < end) yield return null;
            Transform Make(string name) => new GameObject(name).transform;
            Transform a = Make("HS_A"), h = Make("HS_H"), b = Make("HS_B"), d = Make("HS_D");
            if (kind == "child") h.SetParent(a, false);
            h.localPosition = Vector3.one * 7;
            h.gameObject.hideFlags = kind == "dontSave" ? HideFlags.DontSaveInEditor : kind == "notEditable" ? HideFlags.NotEditable : kind == "hideAndDontSave" ? HideFlags.HideAndDontSave : HideFlags.HideInHierarchy;
            bool recorded = kind == "dontSave" || kind == "notEditable";
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return CheckpointTests.Quiet(writer, id);
            Undo.IncrementCurrentGroup(); Move(d, 1);
            yield return CheckpointTests.Quiet(writer, id);
            if (kind == "parent") { Undo.IncrementCurrentGroup(); Undo.SetTransformParent(b, h, "Under"); yield return CheckpointTests.Quiet(writer, id); }
            string[] before = Look(); int steps = writer.StepCount(id);
            Undo.IncrementCurrentGroup();
            if (what == "value") { Move(b, 2); if (!recorded) Move(h, 8); }
            else if (what == "order") Undo.SetSiblingIndex(d, 0, "Order");
            else if (what == "parent") Undo.SetTransformParent(b, a, "Parent");
            else if (what == "add") Undo.RegisterCreatedObjectUndo(Make("HS_N").gameObject, "Add");
            else Undo.DestroyObjectImmediate(kind == "child" ? a.gameObject : b.gameObject);
            yield return CheckpointTests.Quiet(writer, id);
            string[] after = Look();
            Assert.AreEqual(steps + 1, writer.StepCount(id), "the change is one step");
            // Its own change isn't in the step; with its parent deleted Unity took it along, and only Unity's undo has it.
            string[] back = before.Where(l => recorded || !l.StartsWith("HS_H ", StringComparison.Ordinal))
                .Concat(what == "value" && !recorded ? after.Where(l => l.StartsWith("HS_H ", StringComparison.Ordinal))
                    : recorded || kind == "child" && what == "delete" ? new string[0] : before.Where(l => l.StartsWith("HS_H ", StringComparison.Ordinal)))
                .OrderBy(l => l.Split(' ')[0], StringComparer.Ordinal).ToArray();
            void Same(string[] wanted, string when) { Assert.AreEqual(string.Join("\n", wanted), string.Join("\n", Look()), when); Assert.AreEqual(steps + 1, writer.StepCount(id), when + ": steps"); }
            HindsightRestore.Instance.JumpTo(id, steps); yield return CheckpointTests.Quiet(writer, id); Same(back, "the step before");
            HindsightRestore.Instance.JumpTo(id, steps + 1); yield return CheckpointTests.Quiet(writer, id); Same(after, "forward again");
            Undo.PerformUndo(); yield return CheckpointTests.Quiet(writer, id); Same(back, "Ctrl+Z");
            Undo.PerformUndo(); yield return CheckpointTests.Quiet(writer, id); Same(after, "Ctrl+Z twice");
            Undo.PerformUndo(); yield return CheckpointTests.Quiet(writer, id); Same(before, "the change undone by Unity");
            if (recorded) yield break;
            Undo.IncrementCurrentGroup(); Move(All().First(g => g.name == "HS_H").transform, 9); yield return CheckpointTests.Quiet(writer, id);
            Assert.AreEqual(steps + 1, writer.StepCount(id), "it isn't recorded");
        }

        /// <summary>One made below a hidden parent, as by a tool or a script, is recorded: gone before its step, back below that parent after it.</summary>
        [UnityTest] public IEnumerator AnObjectMadeBelowAHiddenParentIsAStep()
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            double end = EditorApplication.timeSinceStartup + 15;
            while (!HindsightSceneCapture.IsRecording && EditorApplication.timeSinceStartup < end) yield return null;
            Transform h = new GameObject("HS_H").transform, was = new GameObject("HS_Was").transform, d = new GameObject("HS_D").transform;
            was.SetParent(h, false);
            h.gameObject.hideFlags = HideFlags.HideInHierarchy;
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            yield return CheckpointTests.Quiet(writer, id);
            Undo.IncrementCurrentGroup(); Move(d, 1);
            yield return CheckpointTests.Quiet(writer, id);
            string[] before = Look(); int steps = writer.StepCount(id);
            Undo.IncrementCurrentGroup();
            var made = new GameObject("HS_New"); made.transform.SetParent(h, false);
            Undo.RegisterCreatedObjectUndo(made, "Make");
            yield return CheckpointTests.Quiet(writer, id);
            string[] after = Look();
            Assert.AreEqual(steps + 1, writer.StepCount(id), "it is a step");
            HindsightRestore.Instance.JumpTo(id, steps); yield return CheckpointTests.Quiet(writer, id);
            Assert.AreEqual(string.Join("\n", before), string.Join("\n", Look()), "the step before: the hidden parent and the child it had stay");
            HindsightRestore.Instance.JumpTo(id, steps + 1); yield return CheckpointTests.Quiet(writer, id);
            Assert.AreEqual(string.Join("\n", after), string.Join("\n", Look()), "forward again");
            Assert.AreEqual(steps + 1, writer.StepCount(id), "no step more");
        }
    }
}
