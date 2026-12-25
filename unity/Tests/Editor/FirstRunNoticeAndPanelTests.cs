using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using Hindsight.Editor.Preferences;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.UIElements;
using UnityEngine;
using UnityEngine.UIElements;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#186: the first-run notice (Blender's status-bar line) and the Inspector panel (Blender's Undo History panel).</summary>
    public class FirstRunNoticeAndPanelTests
    {
        [Test]
        public void TheFirstRunNoticeShowsOnceAndIsRemembered()
        {
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            try
            {
                var shown = new List<string>();
                Assert.IsTrue(HindsightWelcome.ShowOnce(prefs, shown.Add));
                Assert.IsFalse(HindsightWelcome.ShowOnce(prefs, shown.Add));
                CollectionAssert.AreEqual(new[] { HindsightWelcome.Text }, shown);
                Assert.IsTrue(prefs.welcomed);
                StringAssert.StartsWith("Hindsight is on. ", HindsightWelcome.Text, "Blender's wording");
                StringAssert.Contains(HindsightTimelineWindow.MenuPath.Replace("/", " > "), HindsightWelcome.Text);
            }
            finally { Object.DestroyImmediate(prefs); }
        }

        [Test]
        public void TheNoticeIsRememberedForTheProjectButIsNotASetting()
        {
            string path = "Temp/FirstRunNoticeTests/" + Guid.NewGuid().ToString("N") + "/Settings.asset";
            HindsightPreferences prefs = HindsightSettingsStore.Load(path, null), again = null;
            try
            {
                Assert.IsFalse(prefs.welcomed, "a new project hasn't seen it");
                prefs.welcomed = true;
                HindsightSettingsStore.Save(prefs, path);
                again = HindsightSettingsStore.Load(path, null);
                Assert.IsTrue(again.welcomed);
                VisualElement page = HindsightPreferencesPage.Build(again);
                Assert.IsFalse(page.Query<PropertyField>().ToList().Any(f => f.bindingPath == nameof(HindsightPreferences.welcomed)));
            }
            finally
            {
                foreach (HindsightPreferences p in new[] { prefs, again })
                    if (p != null) { Object.DestroyImmediate(p.colours); Object.DestroyImmediate(p); }
                Directory.Delete(Path.GetDirectoryName(path), true);
            }
        }

        [Test]
        public void ThePanelIsOnSceneObjectsOnly()
        {
            var go = new GameObject("HS_Panel");
            try
            {
                Assert.IsTrue(HindsightInspectorPanel.ShowsFor(go));
                Assert.IsFalse(HindsightInspectorPanel.ShowsFor(go.transform));
                Assert.IsFalse(HindsightInspectorPanel.ShowsFor(HindsightSettings.Preferences));
                Assert.IsFalse(HindsightInspectorPanel.ShowsFor(null));
            }
            finally { Object.DestroyImmediate(go); }
        }

        [Test]
        public void ThePanelFollowsTheSelectedObject()
        {
            const BindingFlags Its = BindingFlags.NonPublic | BindingFlags.Static;
            Type panel = typeof(HindsightInspectorPanel);
            GameObject first = new GameObject("HS_PanelA"), second = new GameObject("HS_PanelB");
            panel.GetMethod("Reset", Its).Invoke(null, null);
            try
            {
                foreach (GameObject go in new[] { first, second, first })
                {
                    UnityEditor.Editor editor = UnityEditor.Editor.CreateEditor(go);
                    try { panel.GetMethod("OnHeaderGUI", Its).Invoke(null, new object[] { editor }); }
                    catch (TargetInvocationException) { } // the object is chosen first; drawing works only in the Inspector
                    finally { Object.DestroyImmediate(editor); }
                    Assert.AreEqual(go.name, ((TimelineViewModel)panel.GetField("vm", Its).GetValue(null)).Scope.ObjectName);
                }
            }
            finally
            {
                panel.GetMethod("Reset", Its).Invoke(null, null);
                Object.DestroyImmediate(first);
                Object.DestroyImmediate(second);
            }
        }

        [Test]
        public void ThePanelShowsTheObjectsPlaceInItsHistory()
        {
            var source = new StubTimelineSource().AddStep("a", "Cube", "Moved Cube").AddStep("b", "Lamp", "Moved Lamp")
                .AddStep("a", "Cube", "Renamed Cube");
            using (var vm = new TimelineViewModel(source))
            {
                vm.SelectObject("a", "Cube");
                CollectionAssert.AreEqual(new[] { (MessageType.None, "Step 2 of 2, this object"), (MessageType.None, "2  Renamed Cube") },
                    HindsightInspectorPanel.Lines(vm));
            }
        }

        [Test]
        public void ThePanelSaysWhyThereIsNoHistory()
        {
            var source = new StubTimelineSource();
            using (var vm = new TimelineViewModel(source))
            {
                vm.SelectObject("a", "Cube");
                CollectionAssert.AreEqual(new[] { (MessageType.Info, TimelineTexts.NoHistoryObject) }, HindsightInspectorPanel.Lines(vm));
                vm.RecordingEnabled = false;
                CollectionAssert.AreEqual(new[] { (MessageType.Warning, TimelineTexts.RecordingOff) }, HindsightInspectorPanel.Lines(vm));
                source.SetState(TimelineSourceState.EngineMissing, "no native plugin");
                vm.Refresh();
                CollectionAssert.AreEqual(new[] { (MessageType.Error, TimelineTexts.EngineMissing) }, HindsightInspectorPanel.Lines(vm));
            }
        }
    }
}
