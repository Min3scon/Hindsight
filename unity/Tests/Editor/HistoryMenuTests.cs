using System;
using System.Collections;
using System.Linq;
using System.Runtime.InteropServices;
using Hindsight.Data;
using Hindsight.Editor.Preferences;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.UIElements;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#274: the History Menu in the timeline window and Tools > Hindsight, Go to step, and Help (Copy
    /// diagnostics and Run self-check) at any time.</summary>
    public class HistoryMenuTests
    {
        private const double TimeoutSeconds = 300;
        private static readonly string[] Checks = { "Engine", "Recording", "Scene history", "Full scene copies", "History files" };

        [Test]
        public void TimelineWindow_MenuHasTheHistoryMenuAndRunsAToolsItemOnceItsViewIsBuilt()
        {
            // Batchmode has no graphics device to show a window, so this one is built by hand, as Unity would.
            var stub = StubTimelineSource.Demo(5);
            stub.BranchList.Add("main");
            ITimelineSource was = TimelineSources.Current;
            TimelineSources.Use(stub);
            var window = ScriptableObject.CreateInstance<HindsightTimelineWindow>();
            try
            {
                window.RunAction(TimelineMessageAction.UseGlobal);   // from Tools > Hindsight, before the view exists
                window.CreateGUI();
                var menu = new GenericMenu();
                window.AddItemsToMenu(menu);
                Assert.AreEqual(1 + 8 + 1, menu.GetItemCount(), "the preferences, the History Menu and one item per branch");
                Assert.AreEqual("5 / 5", window.View.Counter.text, "the Tools item ran: the global history is shown");

                window.RunAction(TimelineMessageAction.GoToStep);
                Assert.AreEqual(DisplayStyle.Flex, window.View.GoToRow.style.display.value);
                window.RunAction(TimelineMessageAction.UseGlobal);
                window.View.HideGoTo();
                window.RunAction(TimelineMessageAction.GoToStep);
                Assert.AreEqual(DisplayStyle.None, window.View.GoToRow.style.display.value, "no history shown: nothing to go to");
            }
            finally
            {
                Object.DestroyImmediate(window);
                TimelineSources.Use(was is SceneHistorySource ? null : was);
            }
        }

        private static class NotInThePlugin
        {
            [DllImport("hindsight")] internal static extern void hs_no_such_function();
        }

        [Test]
        public void CheckPlugin_NamesAFunctionThePluginLacks()
        {
            // The self-check's "plugin matches the header": every function the scripts call is in the plugin.
            var e = Assert.Throws<EntryPointNotFoundException>(() => HindsightEngine.CheckPlugin(typeof(NotInThePlugin)));
            StringAssert.Contains("hs_no_such_function", e.Message);
            StringAssert.Contains(HindsightEngine.PluginFile, e.Message);
            Assert.DoesNotThrow(() => HindsightEngine.CheckPlugin(), "this package's plugin has every function it calls");
        }

        [Test]
        public void ToolsMenu_CopiesDiagnosticsAtAnyTime()
        {
            EditorGUIUtility.systemCopyBuffer = string.Empty;
            Assert.IsTrue(EditorApplication.ExecuteMenuItem(HindsightHelp.ToolsMenu + TimelineTexts.CopyDiagnostics));
            StringAssert.StartsWith("Hindsight diagnostics", EditorGUIUtility.systemCopyBuffer);
        }

        [Test]
        public void PreferencesPage_HasHelp()
        {
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            try
            {
                var buttons = HindsightPreferencesPage.Build(prefs).Query<Button>().ToList().Select(b => b.text).ToList();
                Assert.Contains(TimelineTexts.CopyDiagnostics, buttons);
                Assert.Contains(TimelineTexts.RunSelfCheck, buttons);
            }
            finally
            {
                Object.DestroyImmediate(prefs);
            }
        }

        [UnityTest]
        public IEnumerator SelfCheck_PassesOnAGoodInstall()
        {
            string sceneId = null;
            yield return SceneWithAStep(id => sceneId = id);
            try
            {
                var results = HindsightHelp.SelfCheck();
                CollectionAssert.AreEqual(Checks, results.Select(r => r.Name));
                Assert.IsFalse(results.Any(r => r.Ok == false), string.Join("\n", results));
                Assert.AreEqual(true, results.Single(r => r.Name == "Scene history").Ok, string.Join("\n", results));
                Assert.AreEqual(true, results.Single(r => r.Name == "Full scene copies").Ok, string.Join("\n", results));
                StringAssert.StartsWith("All 5 checks passed", HindsightHelp.Summary);
                StringAssert.Contains(HindsightHelp.Summary, HindsightHelp.Diagnostics(null), "the last self-check is in the diagnostics");
            }
            finally
            {
                HindsightSceneCapture.ClearSceneHistory(sceneId);
            }
        }

        [Test]
        public void SelfCheck_NamesTheFaultOnAMissingPlugin()
        {
            var results = HindsightHelp.SelfCheck(() => throw new DllNotFoundException("hindsight"));
            CollectionAssert.AreEqual(Checks, results.Select(r => r.Name));
            var plugin = results[0];
            Assert.AreEqual(false, plugin.Ok);
            StringAssert.Contains(HindsightEngine.PluginFile, plugin.Detail, "it names the file");
            foreach (var needsEngine in results.Where(r => r.Name == "Scene history" || r.Name == "Full scene copies" || r.Name == "History files"))
                Assert.IsNull(needsEngine.Ok, needsEngine + ": not checked without the engine");
            StringAssert.Contains("failed", HindsightHelp.Summary);
        }

        [UnityTest]
        public IEnumerator SelfCheck_NamesADamagedCheckpoint()
        {
            string sceneId = null;
            yield return SceneWithAStep(id => sceneId = id);
            try
            {
                var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
                int step = writer.CheckpointSteps(sceneId)[0];
                writer.DamageCheckpoint(sceneId, step);
                var check = HindsightHelp.SelfCheck().Single(r => r.Name == "Full scene copies");
                Assert.AreEqual(false, check.Ok);
                StringAssert.Contains("step " + step, check.Detail);
            }
            finally
            {
                HindsightSceneCapture.ClearSceneHistory(sceneId);
            }
        }

        /// <summary>A new scene, recorded, with one step in it.</summary>
        private static IEnumerator SceneWithAStep(Action<string> sceneId)
        {
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            sceneId(id);
            int start = HindsightSceneCapture.GetSceneHistory(id).Count;
            Undo.IncrementCurrentGroup();
            Undo.RegisterCreatedObjectUndo(new GameObject("HS_SelfCheck"), "Create HS_SelfCheck");
            yield return WaitUntil(() => HindsightSceneCapture.GetSceneHistory(id).Count > start, "the creation step");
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
