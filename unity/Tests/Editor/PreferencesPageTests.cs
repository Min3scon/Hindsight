using System.Collections.Generic;
using System.Linq;
using Hindsight.Editor.Preferences;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.UIElements;
using UnityEngine;
using UnityEngine.UIElements;

namespace Hindsight.Editor.Tests
{
    /// <summary>The Hindsight preferences page (Edit > Preferences > Hindsight), built without a window.</summary>
    public class PreferencesPageTests
    {
        [Test]
        public void Layout_GroupsEveryPreferenceOnce()
        {
            var names = FieldNames(ScriptableObject.CreateInstance<HindsightPreferences>());
            var layout = HindsightPreferencesPage.Layout(names);
            var placed = layout.SelectMany(s => s.Fields).ToList();
            CollectionAssert.AreEquivalent(names, placed);
            CollectionAssert.AreEqual(new[] { "Recording", "History", "Timeline", "Preview", "Time-lapse", "Colours" },
                layout.Select(s => s.Title), "the baseline's preferences need no 'More' section");
        }

        [Test]
        public void Layout_PlacesPreferencesItDoesNotKnowYet()
        {
            // #176 adds the Record choice to the preferences; it shows up without a change here.
            var layout = HindsightPreferencesPage.Layout(new[] { "recordingEnabled", "recordScope", "previewFoo", "somethingNew" });
            CollectionAssert.AreEqual(new[] { "recordingEnabled", "recordScope" }, layout.Single(s => s.Title == "Recording").Fields);
            CollectionAssert.AreEqual(new[] { "previewFoo" }, layout.Single(s => s.Title == "Preview").Fields);
            CollectionAssert.AreEqual(new[] { "somethingNew" }, layout.Single(s => s.Title == HindsightPreferencesPage.MoreTitle).Fields);
            Assert.IsFalse(layout.Any(s => s.Fields.Count == 0), "empty sections are left out");
        }

        [Test]
        public void Build_ShowsTheNoticeSectionsAndAFieldPerPreference()
        {
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            prefs.colours = ScriptableObject.CreateInstance<HindsightColours>();
            try
            {
                var root = HindsightPreferencesPage.Build(prefs);
                var labels = root.Query<Label>().ToList().Select(l => l.text).ToList();
                Assert.Contains(HindsightNotice.Note, labels);
                Assert.IsTrue(root.Query<Button>().ToList().Any(b => b.text == HindsightNotice.ReportButton));
                foreach (var title in new[] { "Recording", "Timeline", "Preview", "Time-lapse", "Colours" })
                    Assert.Contains(title, labels);
                var paths = root.Query<PropertyField>().ToList().Select(f => f.bindingPath).ToList();
                foreach (var name in FieldNames(prefs).Where(n => n != "colours"))
                    Assert.Contains(name, paths);
                foreach (var colour in new[] { "elapsed", "remaining", "playhead" })
                    Assert.Contains(colour, paths, "the colours are edited in place, not as an asset reference");
            }
            finally
            {
                Object.DestroyImmediate(prefs.colours);
                Object.DestroyImmediate(prefs);
            }
        }

        [Test]
        public void Build_LabelsTheRecordChoiceRecordEverything()
        {
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            try
            {
                var root = HindsightPreferencesPage.Build(prefs);
                var record = root.Query<PropertyField>().ToList().Single(f => f.bindingPath == "recordingEnabled");
                Assert.AreEqual(HindsightSettings.RecordLabel.text, record.label, "#176's name for it");
            }
            finally
            {
                Object.DestroyImmediate(prefs);
            }
        }

        [Test]
        public void Provider_IsEditPreferencesHindsight_AndShowsThePage()
        {
            // #176's page (Edit > Preferences > Hindsight) is extended, not duplicated under Project Settings.
            var provider = HindsightSettingsProvider.Create();
            Assert.AreEqual("Preferences/Hindsight", provider.settingsPath);
            Assert.AreEqual(SettingsScope.User, provider.scope);
            Assert.IsTrue(provider.HasSearchInterest("Record everything"));
            Assert.IsTrue(provider.HasSearchInterest("timeline"));
            Assert.IsNotNull(provider.activateHandler, "the page is UI Toolkit");
            var root = new VisualElement();
            provider.activateHandler(string.Empty, root);
            Assert.IsNotNull(root.Q("hindsight-preferences"));
            Assert.IsTrue(root.Query<Label>().ToList().Any(l => l.text.Contains(HindsightSettings.StorePath)),
                "it still says where the settings are kept");
        }

        private static List<string> FieldNames(Object o)
        {
            var names = new List<string>();
            using (var so = new SerializedObject(o))
            {
                var it = so.GetIterator();
                for (bool enter = true; it.NextVisible(enter); enter = false)
                    if (it.propertyPath != "m_Script") names.Add(it.propertyPath);
            }
            return names;
        }
    }
}
