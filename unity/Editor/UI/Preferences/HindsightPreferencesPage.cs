using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEditor.UIElements;
using UnityEngine;
using UnityEngine.UIElements;

namespace Hindsight.Editor.Preferences
{
    /// <summary>The body of Edit > Preferences > Hindsight (<see cref="HindsightSettingsProvider"/>, #176) in UI
    /// Toolkit (Blender's add-on preferences). It edits the settings through #176's API (<see cref="HindsightSettings"/>),
    /// whatever fields they have: a field it doesn't list yet is placed by its name, so a new preference shows up
    /// without a change here.</summary>
    public static class HindsightPreferencesPage
    {
        public const string MoreTitle = "More";

        public sealed class Section
        {
            public readonly string Title;
            public readonly List<string> Fields = new List<string>();
            public Section(string title) => Title = title;
        }

        /// <summary>The sections in order, each with the fields it lists first and the name prefixes it takes.</summary>
        private static readonly (string title, string[] fields, string[] prefixes)[] Known =
        {
            ("Recording", new[] { "recordingEnabled" }, new[] { "record", "leaveOut" }),
            ("History", new[] { "limitHistory", "maxStepsPerScene", "diskBudgetMB" }, new[] { "maxSteps", "disk" }),
            ("Timeline", new[] { "showTimeline", "showPosition", "keepLastTimelineSteps" }, new[] { "timeline", "show", "scrub" }),
            ("Preview", new[] { "previewOperationsPerUpdate", "previewRootsPerUpdate" }, new[] { "preview" }),
            ("Time-lapse", new[] { "timelapseFormat", "timelapseResolution", "timelapseFrameCount", "captureCamera",
                "timelapseCenterPointId", "timelapseOutputFolder" }, new[] { "timelapse", "capture", "movie", "video" }),
            ("Colours", new[] { "colours" }, new[] { "colour", "color" }),
        };

        /// <summary>Groups the preference fields into sections: listed fields in their listed order, then the others
        /// by name prefix, then the rest under "More". Empty sections are left out.</summary>
        public static List<Section> Layout(IEnumerable<string> fieldNames)
        {
            var present = new List<string>(fieldNames);
            var placed = new HashSet<string>();
            var sections = new List<Section>();
            foreach (var k in Known) sections.Add(new Section(k.title));
            var more = new Section(MoreTitle);
            for (int i = 0; i < Known.Length; i++)
                foreach (var f in Known[i].fields)
                    if (present.Contains(f) && placed.Add(f)) sections[i].Fields.Add(f);
            foreach (var f in present)
            {
                if (placed.Contains(f)) continue;
                int at = Array.FindIndex(Known, k => Array.Exists(k.prefixes, p => f.StartsWith(p, StringComparison.OrdinalIgnoreCase)));
                (at >= 0 ? sections[at] : more).Fields.Add(f);
                placed.Add(f);
            }
            sections.Add(more);
            sections.RemoveAll(s => s.Fields.Count == 0);
            return sections;
        }

        /// <summary>The page for these preferences.</summary>
        public static VisualElement Build(HindsightPreferences prefs)
        {
            var root = new ScrollView(ScrollViewMode.Vertical) { name = "hindsight-preferences" };
            root.style.paddingLeft = 10;
            root.style.paddingRight = 6;
            root.style.paddingTop = 2;
            var title = new Label("Hindsight");
            title.style.fontSize = 19;
            title.style.unityFontStyleAndWeight = FontStyle.Bold;
            title.style.marginBottom = 6;
            root.Add(title);
            root.Add(HindsightNotice.Create());

            var so = new SerializedObject(prefs);
            var names = new List<string>();
            var it = so.GetIterator();
            for (bool enter = true; it.NextVisible(enter); enter = false)
                if (it.propertyPath != "m_Script") names.Add(it.propertyPath);

            foreach (var section in Layout(names))
            {
                root.Add(Header(section.Title));
                foreach (var field in section.Fields)
                {
                    if (field == "colours" && prefs.colours != null)
                    {
                        AddColours(root, prefs.colours);
                        continue;
                    }
                    var prop = so.FindProperty(field);
                    var pf = field == "recordingEnabled" ? new PropertyField(prop, HindsightSettings.RecordLabel.text) : new PropertyField(prop);
                    pf.BindProperty(prop);
                    root.Add(pf);
                    if (field == nameof(prefs.timelapseOutputFolder) && HindsightTimelapseExport.OutsideFolder != null)
                    {
                        var outside = new Label("Time lapses are saved in " + HindsightTimelapseExport.OutsideFolder + " until you change this folder.");
                        root.Add(outside);
                        outside.TrackPropertyValue(prop, _ => { HindsightTimelapseExport.OutsideFolder = null; outside.style.display = DisplayStyle.None; });
                    }
                }
                if (section.Title == "History") root.Add(HindsightHistoryLimits.ReadoutLabel());
            }
            root.TrackSerializedObjectValue(so, _ => HindsightSettings.Save());
            var store = new Label("Kept for this project in " + HindsightSettings.StorePath + ".");
            store.style.marginTop = 8;
            store.style.unityFontStyleAndWeight = FontStyle.Italic;
            root.Add(store);
            var remove = new Button(() => HindsightData.Remove()) { text = HindsightData.ButtonText,
                tooltip = "Deletes the recorded history of every Scene in this project, after asking." };
            remove.style.alignSelf = Align.FlexStart;
            remove.style.marginTop = 8;
            root.Add(remove);
            // Help (#274), at any time.
            var help = new VisualElement { name = "help" };
            help.style.flexDirection = FlexDirection.Row;
            help.style.marginTop = 8;
            help.Add(new Button(HindsightHelp.CopyDiagnostics) { text = Timeline.TimelineTexts.CopyDiagnostics,
                tooltip = "Copies versions, settings, history sizes and recent errors for a bug report, without paths." });
            help.Add(new Button(HindsightHelp.RunSelfCheckAndShow) { text = Timeline.TimelineTexts.RunSelfCheck,
                tooltip = "Checks the engine, recording, the journal, checkpoints and history files, and shows the result." });
            root.Add(help);
            return root;
        }

        private static void AddColours(VisualElement root, HindsightColours colours)
        {
            var cso = new SerializedObject(colours);
            var group = new VisualElement { name = "colours" };
            foreach (var name in new[] { "elapsed", "remaining", "playhead" })
            {
                var prop = cso.FindProperty(name);
                var pf = new PropertyField(prop);
                pf.BindProperty(prop);
                group.Add(pf);
            }
            group.TrackSerializedObjectValue(cso, _ => HindsightSettings.Save());
            root.Add(group);
        }

        private static Label Header(string text)
        {
            var l = new Label(text);
            l.style.unityFontStyleAndWeight = FontStyle.Bold;
            l.style.marginTop = 10;
            l.style.marginBottom = 2;
            return l;
        }
    }
}
