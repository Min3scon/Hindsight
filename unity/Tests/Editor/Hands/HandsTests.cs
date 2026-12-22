using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEditorInternal;
using UnityEngine;
using UnityEngine.TestTools;
using UnityEngine.UIElements;

namespace Hindsight.Editor.Tests
{
    /// <summary>Hindsight's windows used the way a person uses them. Needs an editor with windows: in batch mode there
    /// is nothing to press, so these are ignored there. Pictures go to HS_HANDS_OUT.</summary>
    public class HandsTests
    {
        public enum Place { Timeline, Preferences, Settings, SceneView, Menu }
        public enum Kind { Button, Toggle, Text, Slider, Track, Drop, Fold }
        public enum Way { Once, TwiceFast, Cancelled, Undone, NothingSelected, SavedAndReopened }

        public sealed class Control
        {
            public Place Place; public string Key; public Kind Kind; public string Dialog; public bool Quiet;
            public override string ToString() => Place + "." + Key;
        }

        private const string Folder = "Assets/HandsTmp", ScenePath = Folder + "/A.unity", OtherPath = Folder + "/B.unity";
        private const string Tools = "Tools/Hindsight/";

        /// <summary>Quiet: pressing it need not change anything a test can read (only the picture shows it).</summary>
        private static Control C(Place p, Kind k, string key, string dialog = null, bool quiet = false) => new Control { Place = p, Kind = k, Key = key, Dialog = dialog, Quiet = quiet };

        public static readonly Control[] Fixed =
        {
            C(Place.Timeline, Kind.Button, "◀"), C(Place.Timeline, Kind.Button, "▶"), C(Place.Timeline, Kind.Track, "hit"),
            C(Place.Preferences, Kind.Button, "Remove Hindsight data...", "Cancel", true), C(Place.Preferences, Kind.Button, "Copy diagnostics"),
            C(Place.Preferences, Kind.Button, "Run self-check", "OK", true),
            C(Place.Settings, Kind.Fold, "Preferences Setup"), C(Place.Settings, Kind.Fold, "Timeline Export"), C(Place.Settings, Kind.Fold, "Clear Timeline"),
            C(Place.Settings, Kind.Fold, "Performance"), C(Place.Settings, Kind.Toggle, "Show Timeline"), C(Place.Settings, Kind.Toggle, "Show Position"),
            C(Place.Settings, Kind.Slider, "Preview Batch Size"), C(Place.Settings, Kind.Slider, "Preview Roots Per Update"), C(Place.Settings, Kind.Slider, "Timelapse Frames"),
            C(Place.Settings, Kind.Button, "…", "Cancel", true), C(Place.Settings, Kind.Button, "Capture Timelapse"),
            C(Place.Settings, Kind.Button, "Clear Recorded Timeline", "Cancel", true),
            C(Place.Settings, Kind.Drop, "Format"), C(Place.Settings, Kind.Drop, "Codec"), C(Place.Settings, Kind.Drop, "Resolution"), C(Place.Settings, Kind.Drop, "Capture Camera"),
            C(Place.Settings, Kind.Text, "Output Folder"), C(Place.Settings, Kind.Text, "Keep Last Steps (optional)"),
            C(Place.Settings, Kind.Toggle, HindsightSettings.RecordLabel.text), C(Place.Settings, Kind.Drop, "Leave Out Layers"),
            C(Place.Settings, Kind.Fold, "Leave Out Tags", null, true), C(Place.Settings, Kind.Fold, "Leave Out Names", null, true),
            C(Place.Settings, Kind.Fold, "Leave Out Components", null, true), C(Place.Settings, Kind.Fold, "Leave Out Folders", null, true),
            C(Place.SceneView, Kind.Button, "Hindsight", null, true),
            C(Place.Menu, Kind.Button, "Window/Hindsight/Timeline", null, true), C(Place.Menu, Kind.Button, "Window/Hindsight Settings", null, true),
            C(Place.Menu, Kind.Button, "Window/Hindsight/Remove Hindsight Data...", "Cancel", true),
            C(Place.Menu, Kind.Button, Tools + "Global history (all objects)"), C(Place.Menu, Kind.Button, Tools + "Go to step..."),
            C(Place.Menu, Kind.Button, Tools + "Delete earlier steps", "Cancel", true), C(Place.Menu, Kind.Button, Tools + "Clear history", "Cancel", true),
            C(Place.Menu, Kind.Button, Tools + "Pause recording"), C(Place.Menu, Kind.Button, Tools + "Remove Hindsight data...", "Cancel", true),
            C(Place.Menu, Kind.Button, Tools + "Copy diagnostics"), C(Place.Menu, Kind.Button, Tools + "Run self-check", "OK", true),
        };

        /// <summary>Every setting on the preferences page, from the class itself, so a new one is tested the day it exists.</summary>
        public static IEnumerable<Control> Controls() => Fixed.Concat(typeof(HindsightPreferences).GetFields(BindingFlags.Public | BindingFlags.Instance)
            .Where(f => f.GetCustomAttribute<HideInInspector>() == null && !Unreachable.ContainsKey(f.Name))
            .Select(f => C(Place.Preferences, f.FieldType == typeof(bool) ? Kind.Toggle : f.FieldType.IsEnum || f.FieldType == typeof(LayerMask) ? Kind.Drop
                : f.GetCustomAttribute<UnityEngine.RangeAttribute>() != null ? Kind.Slider : typeof(IList).IsAssignableFrom(f.FieldType) ? Kind.Fold : Kind.Text,
                f.Name == "recordingEnabled" ? HindsightSettings.RecordLabel.text : ObjectNames.NicifyVariableName(f.Name), null,
                typeof(IList).IsAssignableFrom(f.FieldType))));

        /// <summary>What these hands can't press, and why. MenuEntriesAndButtons_AreAllCovered fails on anything in neither list.</summary>
        public static readonly Dictionary<string, string> Unreachable = new Dictionary<string, string>
        {
            ["colours"] = "opens Unity's object picker, a window of Unity's own",
            ["Center Point (Optional)"] = "takes an object from Unity's own picker or a drag from the Hierarchy",
            ["Report a bug"] = "opens the web browser",
        };

        private EditorWindow window;
        private int skinWas;
        private string prefsWere;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            if (Application.isBatchMode) Assert.Ignore("needs an editor with windows; run it without -batchmode");
            NativeHands.Start();
            yield return Hands.CheckCamera();
            skinWas = EditorGUIUtility.isProSkin ? 1 : 0;
            prefsWere = EditorJsonUtility.ToJson(HindsightSettings.Preferences);
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HandsTmp");
            foreach (string path in new[] { OtherPath, ScenePath })
            {
                var scene = EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);
                for (int i = 0; i < 3; i++) GameObject.CreatePrimitive(PrimitiveType.Cube).name = "Cube " + i;
                EditorSceneManager.SaveScene(scene, path);
            }
            yield return Hands.Settle(20);
            for (int i = 0; i < 5; i++) yield return Edit(i);
            Assert.That(HindsightSceneCapture.LastError, Is.Null);
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            if (Application.isBatchMode) yield break;
            if (HindsightTimelapseExport.IsRunning) HindsightTimelapseExport.Cancel();
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            EditorJsonUtility.FromJsonOverwrite(prefsWere, HindsightSettings.Preferences);
            yield return Skin(skinWas);
            if (window != null && !(window is SceneView)) window.Close();
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Folder);
            yield return Hands.Settle();
        }

        private static IEnumerator Edit(int i)
        {
            var go = GameObject.Find("Cube " + i % 3);
            Assert.That(go, Is.Not.Null, "Cube " + i % 3 + " is gone from the scene");
            Selection.activeGameObject = go;
            Undo.RecordObject(go.transform, "Move");
            go.transform.position += Vector3.right * (i + 1);
            Undo.FlushUndoRecordObjects();
            Undo.IncrementCurrentGroup();
            yield return Hands.Settle(8);
        }

        /// <summary>Unity switches the theme some frames after it is asked to.</summary>
        private static IEnumerator Skin(int dark)
        {
            if (EditorGUIUtility.isProSkin == (dark == 1)) yield break;
            InternalEditorUtility.SwitchSkinAndRepaintAllViews();
            for (int i = 0; i < 120 && EditorGUIUtility.isProSkin != (dark == 1); i++) yield return null;
        }

        private IEnumerator Open(Place place, float width = 420, float height = 640)
        {
            switch (place)
            {
                case Place.Timeline: case Place.Menu:
                    HindsightTimelineWindow.Open();
                    window = EditorWindow.GetWindow<HindsightTimelineWindow>(); break;
                case Place.Preferences: window = SettingsService.OpenUserPreferences("Preferences/Hindsight"); break;
                case Place.Settings: HindsightSettingsWindow.Open(); window = EditorWindow.GetWindow<HindsightSettingsWindow>();
                    foreach (string fold in new[] { "showPreferencesSetup", "showTimelineExport", "showClearTimeline", "showPerformance" })   // all open, so every control can be found
                        typeof(HindsightSettingsWindow).GetField(fold, BindingFlags.NonPublic | BindingFlags.Instance).SetValue(window, true);
                    break;
                case Place.SceneView: window = EditorWindow.GetWindow<SceneView>(); break;
            }
            window.position = new Rect(60, 60, Mathf.Max(width, window.minSize.x), height);
            window.Focus();
            yield return Hands.Settle(12);
            if (place != Place.Timeline && place != Place.Menu) yield break;
            // two steps back from the newest, on the whole scene, so every button has somewhere to go
            var view = ((HindsightTimelineWindow)window).View;
            Assert.That(view, Is.Not.Null, "the timeline window is empty");
            // the counter knows fewer than SetUp's five edits: it shows one object, so turn on the global history
            if (!System.Text.RegularExpressions.Regex.Matches(view.Counter.text, @"\d+").Cast<System.Text.RegularExpressions.Match>().Any(m => int.Parse(m.Value) >= 5))
                Assert.That(EditorApplication.ExecuteMenuItem(Tools + TimelineTexts.GlobalToggle));
            yield return Hands.Settle();
            if (Now("◀")) yield return Hands.Click(window, "◀", times: 2);   // reopened at step 0 there is nothing before it
        }

        /// <summary>What a person could tell apart: settings, clipboard, preview, export, and (all) every text on show.</summary>
        private string State(bool all) => string.Join("\n", EditorJsonUtility.ToJson(HindsightSettings.Preferences), EditorGUIUtility.systemCopyBuffer,
            HindsightTimelineReplay.IsPreviewing, HindsightTimelapseExport.IsRunning, window is HindsightTimelineWindow t && t.View != null ? t.View.Counter.text : "",
            all ? Hands.Texts(window) : "");

        private IEnumerator Use(Control c, Way way)
        {
            int times = way == Way.TwiceFast ? 2 : 1;
            bool cancel = way == Way.Cancelled;
            if (c.Place == Place.Menu)
            {
                for (int i = 0; i < times; i++)
                {
                    if (c.Dialog != null) NativeHands.Expect(c.Dialog);
                    Assert.That(EditorApplication.ExecuteMenuItem(c.Key), "the menu has no '" + c.Key + "'");
                }
                yield return Hands.Settle();
                yield break;
            }
            if (c.Dialog != null && !cancel) for (int i = 0; i < times; i++) NativeHands.Expect(c.Dialog);
            switch (c.Kind)
            {
                case Kind.Track: yield return Hands.Drag(window, c.Key, false, 0.7f, 0.2f, cancel); break;
                case Kind.Slider: for (int i = 0; i < times; i++) yield return Hands.Drag(window, c.Key, true, 0.6f, 0.75f - i * 0.1f); break;
                case Kind.Drop:
                    for (int i = 0; i < times; i++) { if (!cancel) NativeHands.Expect("*last"); yield return Hands.Click(window, c.Key, true, cancel); }
                    break;
                case Kind.Text:
                    yield return Hands.Click(window, c.Key, true);
                    Hands.Type(window, "37");
                    Hands.Key(window, cancel ? KeyCode.Escape : KeyCode.Return);
                    yield return Hands.Settle();
                    break;
                default: yield return Hands.Click(window, c.Key, c.Kind == Kind.Toggle, cancel, times); break;
            }
        }

        [UnityTest, Timeout(120000)]
        public IEnumerator Control_WorksInAPersonsHands([ValueSource(nameof(Controls))] Control c, [Values] Way way)
        {
            yield return Open(c.Place);
            if (way == Way.NothingSelected) { Selection.objects = new UnityEngine.Object[0]; yield return Hands.Settle(); }
            EditorGUIUtility.systemCopyBuffer = "";
            Undo.IncrementCurrentGroup();
            string all = State(true), kept = State(false);
            yield return Use(c, way);
            if (window == null) Assert.Fail(c + " closed the window");
            Hands.Picture(window, c + " " + way);
            NativeHands.Check();
            switch (way)
            {
                case Way.Once: case Way.NothingSelected:
                    if (!c.Quiet) Assert.AreNotEqual(all, State(true), "nothing changed");
                    break;
                case Way.TwiceFast:
                    if (c.Kind == Kind.Toggle || c.Kind == Kind.Fold) Assert.AreEqual(kept, State(false), "on and off again should end where it began");
                    break;
                case Way.Cancelled:
                    if (c.Place != Place.Menu && c.Kind != Kind.Slider) Assert.AreEqual(kept, State(false), "it was cancelled, but it still took effect");
                    break;
                case Way.Undone:
                    Undo.PerformUndo();
                    yield return Hands.Settle();
                    if (c.Kind != Kind.Button && c.Kind != Kind.Track) Assert.AreEqual(kept, State(false), "undo didn't take it back");
                    Hands.Picture(window, c + " after undo");
                    break;
                case Way.SavedAndReopened:
                    if (HindsightTimelapseExport.IsRunning) HindsightTimelapseExport.Cancel();
                    string prefs = EditorJsonUtility.ToJson(HindsightSettings.Preferences);
                    if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
                    EditorSceneManager.SaveScene(EditorSceneManager.GetActiveScene());
                    if (!(window is SceneView)) window.Close();
                    EditorSceneManager.OpenScene(OtherPath);
                    yield return Hands.Settle(20);
                    EditorSceneManager.OpenScene(ScenePath);
                    yield return Open(c.Place);
                    Assert.AreEqual(prefs, EditorJsonUtility.ToJson(HindsightSettings.Preferences), "the settings changed over a save and reopen");
                    Hands.Picture(window, c + " reopened");
                    break;
            }
        }

        [UnityTest]
        public IEnumerator GoToStep_EnterJumpsAndEscapeCloses([Values(KeyCode.Return, KeyCode.KeypadEnter, KeyCode.Escape)] KeyCode key)
        {
            yield return Open(Place.Timeline);
            Assert.That(EditorApplication.ExecuteMenuItem(Tools + "Go to step..."));
            yield return Hands.Settle();
            string before = ((HindsightTimelineWindow)window).View.Counter.text;
            yield return Hands.Click(window, "go-to-step", true);
            Hands.Type(window, "1");
            Hands.Key(window, key);
            yield return Hands.Settle(12);
            Hands.Picture(window, "Go to step " + key);
            string after = ((HindsightTimelineWindow)window).View.Counter.text;
            if (key == KeyCode.Escape) Assert.AreEqual(before, after); else Assert.AreNotEqual(before, after);
        }

        [UnityTest]
        public IEnumerator Window_LooksRight([Values(Place.Timeline, Place.Preferences, Place.Settings, Place.SceneView)] Place place,
            [Values(240, 420, 1800)] int width, [Values(0, 1)] int dark)
        {
            yield return Skin(dark);
            yield return Open(place, width, 420);
            Assert.AreEqual(dark == 1, EditorGUIUtility.isProSkin, "the theme didn't switch");
            Hands.Picture(window, $"{place} {width} {(dark == 1 ? "dark" : "light")}");
            var bad = new List<string>();
            foreach (Control c in Controls().Where(x => x.Place == place))
            {
                string no = null;
                IEnumerator reach = Hands.Reach(window, c.Key, c.Kind != Kind.Button && c.Kind != Kind.Track && c.Kind != Kind.Fold, _ => { });
                while (true)
                {
                    try { if (!reach.MoveNext()) break; } catch (AssertionException e) { no = e.Message; break; }
                    yield return null;
                }
                if (no != null) bad.Add(no);
            }
            Assert.That(bad, Is.Empty, string.Join("\n", bad));
        }

        private static string Cubes() => string.Join(" ", GameObject.FindObjectsByType<MeshFilter>(FindObjectsSortMode.None)
            .OrderBy(m => m.name).Select(m => m.name + m.transform.position));

        /// <summary>The questions that delete steps, answered yes: steps go, the scene stays as it is.
        /// "Remove Hindsight data" is not answered yes: it takes the package's data away under the other tests.</summary>
        [UnityTest]
        public IEnumerator DeletingSteps_Accepted([Values("Delete earlier steps", "Clear history", "Clear Recorded Timeline")] string what)
        {
            yield return Open(Place.Timeline);
            if (what != "Delete earlier steps" && HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            yield return Hands.Settle();
            int steps = Steps(); string cubes = Cubes();
            if (what == "Clear Recorded Timeline")
            {
                window.Close();
                yield return Open(Place.Settings);
                NativeHands.Expect("Clear history", "OK");
                yield return Hands.Click(window, what);
                Hands.Picture(window, what + " accepted, settings");
                window.Close();
                HindsightTimelineWindow.Open();
                window = EditorWindow.GetWindow<HindsightTimelineWindow>();
            }
            else
            {
                NativeHands.Expect(what);
                Assert.That(EditorApplication.ExecuteMenuItem(Tools + what), "the menu entry is greyed out");
            }
            yield return Hands.Settle(20);
            NativeHands.Check();
            Hands.Picture(window, what + " accepted");
            Assert.That(Steps(), Is.LessThan(steps), "no step went");
            Assert.AreEqual(cubes, Cubes(), "the scene changed");
            Assert.That(HindsightSceneCapture.LastError, Is.Null);
        }

        /// <summary>The last number of the counter ("4 / 6"), 0 when there is none.</summary>
        private int Steps() => System.Text.RegularExpressions.Regex.Matches(((HindsightTimelineWindow)window).View.Counter.text, @"\d+")
            .Cast<System.Text.RegularExpressions.Match>().Select(m => int.Parse(m.Value)).LastOrDefault();

        [UnityTest]
        public IEnumerator StepRow_GoesToItsStep()
        {
            yield return Open(Place.Timeline);
            string row = window.rootVisualElement.Q("steps").Query<TextElement>().ToList().Select(t => t.text).FirstOrDefault(t => t.EndsWith("Start"));
            Assert.That(row, Is.Not.Null, "no Start row; it shows: " + Hands.Texts(window));
            yield return Hands.Click(window, row);
            Hands.Picture(window, "Step row Start");
            Assert.That(((HindsightTimelineWindow)window).View.Counter.text, Does.StartWith("0"));
            Assert.That(HindsightTimelineReplay.IsPreviewing);
        }

        [UnityTest]
        public IEnumerator Inspector_StepsBackAndForward([Values(280, 420)] int width)
        {
            Selection.activeGameObject = GameObject.Find("Cube 0");
            window = EditorWindow.GetWindow(typeof(EditorWindow).Assembly.GetType("UnityEditor.InspectorWindow"));
            window.position = new Rect(60, 60, width, 640);
            yield return Hands.Settle(20);
            Hands.Picture(window, $"Inspector {width}");
            string newest = Hands.Texts(window);
            yield return Hands.Click(window, TimelineTexts.StepBack);
            Hands.Picture(window, $"Inspector {width} step back");
            Assert.AreNotEqual(newest, Hands.Texts(window), "Step back did nothing");
            yield return Hands.Click(window, TimelineTexts.StepForward);
            Assert.AreEqual(newest, Hands.Texts(window), "Step forward didn't come back");
        }

        [UnityTest]
        public IEnumerator SceneViewStrip_ScrubsAndEscapeLeaves()
        {
            yield return Open(Place.SceneView, 900);
            Vector2 label = default;
            yield return Hands.Reach(window, "Hindsight", false, x => label = x);
            Vector2 at = label + new Vector2(70, 0);   // the strip starts right of its name
            Hands.Send(window, EventType.MouseDown, at);
            Hands.Send(window, EventType.MouseDrag, at + new Vector2(60, 0), 1, new Vector2(60, 0));
            Hands.Send(window, EventType.MouseUp, at + new Vector2(60, 0));
            yield return Hands.Settle();
            Hands.Picture(window, "Scene view scrubbed");
            Assert.That(HindsightTimelineReplay.IsPreviewing, "the strip didn't react");
            Hands.Key(window, KeyCode.Escape);
            yield return Hands.Settle();
            Hands.Picture(window, "Scene view after Escape");
            Assert.That(HindsightTimelineReplay.IsPreviewing, Is.False, "Escape didn't leave the past");
        }

        [UnityTest]
        public IEnumerator MenuEntriesAndButtons_AreAllCovered()
        {
            var known = new HashSet<string>(Controls().Select(c => c.Key).Concat(Unreachable.Keys));
            var missing = TypeCache.GetMethodsWithAttribute<MenuItem>().Where(m => m.DeclaringType.Assembly == typeof(HindsightSettings).Assembly)
                .SelectMany(m => m.GetCustomAttributes<MenuItem>()).Where(a => !a.validate).Select(a => a.menuItem).Where(k => !known.Contains(k)).ToList();
            foreach (Place p in new[] { Place.Timeline, Place.Preferences })
            {
                yield return Open(p);
                VisualElement root = p == Place.Preferences ? window.rootVisualElement.Q("hindsight-preferences") : window.rootVisualElement;
                missing.AddRange(root.Query<Button>().ToList().Where(b => !string.IsNullOrEmpty(b.text) && Hands.Above(b, x => x.name == "steps" || x is UnityEditor.UIElements.PropertyField) == null)
                    .Select(b => b.text).Where(k => !known.Contains(k)).Select(k => p + ": " + k));
                window.Close();
            }
            Assert.That(missing, Is.Empty, "nobody presses these: " + string.Join(", ", missing));
        }

        /// <summary>Thirty things in a row from somebody in a hurry. The same seed does the same things.</summary>
        [UnityTest, Timeout(600000)]
        public IEnumerator Session_OfThirtyImpatientActions([Values(1, 2, 3, 4)] int seed)
        {
            var dice = new System.Random(seed);
            var log = new List<string>();
            EnterPlayModeOptions were = EditorSettings.enterPlayModeOptions; bool wereOn = EditorSettings.enterPlayModeOptionsEnabled;
            EditorSettings.enterPlayModeOptionsEnabled = true;
            EditorSettings.enterPlayModeOptions = EnterPlayModeOptions.DisableDomainReload;   // this method must live through Play
            try
            {
                yield return Open(Place.Timeline);
                // each of the ten three times, in the seed's order
                foreach (int what in Enumerable.Range(0, 30).OrderBy(_ => dice.Next()).Select(i => i % 10).ToList())
                {
                    if (window == null) yield return Open(Place.Timeline);
                    switch (what)
                    {
                        case 0: log.Add("scrub"); yield return Hands.Drag(window, "hit", false, (float)dice.NextDouble(), (float)dice.NextDouble()); break;
                        case 1: log.Add("scrub, Escape"); yield return Hands.Drag(window, "hit", false, 0.8f, 0.1f, true); break;
                        case 2: log.Add("edit from the past"); if (Now("◀")) yield return Hands.Click(window, "◀"); yield return Edit(dice.Next(3)); break;
                        case 3: log.Add("step back twice"); if (Now("◀")) yield return Hands.Click(window, "◀", times: 2); break;
                        case 4: log.Add("step forward"); if (Now("▶")) yield return Hands.Click(window, "▶"); break;
                        case 5:
                            log.Add("other scene and back");
                            EditorSceneManager.SaveOpenScenes();
                            EditorSceneManager.OpenScene(OtherPath);
                            yield return Hands.Settle(2);
                            EditorSceneManager.OpenScene(ScenePath);
                            yield return Hands.Settle(12);
                            break;
                        case 6: log.Add("close and open the window"); window.Close(); yield return Open(Place.Timeline); break;
                        case 7:
                            log.Add("Play, scrub, stop");
                            yield return new EnterPlayMode(false);
                            NativeHands.Start();
                            if (Now("hit")) yield return Hands.Drag(window, "hit", false, 0.9f, 0.3f);
                            yield return new ExitPlayMode();
                            break;
                        case 8:
                            log.Add("export a time lapse, cancel it");
                            EditorWindow timeline = window;
                            yield return Open(Place.Settings);
                            yield return Hands.Click(window, "Capture Timelapse");
                            if (HindsightTimelapseExport.IsRunning) yield return Hands.Click(window, "Cancel");
                            Assert.That(HindsightTimelapseExport.IsRunning, Is.False, "Cancel didn't stop the export");
                            window.Close();
                            window = timeline;
                            break;
                        case 9: log.Add("undo"); Undo.PerformUndo(); yield return Hands.Settle(3); break;
                    }
                    Debug.Log($"hands: seed {seed}, {log.Count}: {log[log.Count - 1]}");
                    Assert.That(HindsightSceneCapture.LastError, Is.Null, string.Join(", ", log));
                    Hands.Picture(window, $"Session {seed} {log.Count:00} {log[log.Count - 1]}");
                }
                NativeHands.Check();
                if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
                long before = HindsightSceneCapture.RecordCount;
                yield return Edit(0);
                yield return Hands.Settle(20);
                Assert.That(HindsightSceneCapture.RecordCount, Is.GreaterThan(before), "it stopped recording after: " + string.Join(", ", log));
            }
            finally { EditorSettings.enterPlayModeOptions = were; EditorSettings.enterPlayModeOptionsEnabled = wereOn; }
        }

        private bool Now(string key) { try { Hands.Find(window, key, false); return true; } catch (AssertionException e) when (e.Message.Contains("greyed") || HindsightHidden(e)) { return false; } }

        /// <summary>Without steps or in Play Mode the timeline takes its buttons away; that is allowed in a session.</summary>
        private static bool HindsightHidden(AssertionException e) => e.Message.Contains("is hidden") || e.Message.Contains("has no size");
    }
}
