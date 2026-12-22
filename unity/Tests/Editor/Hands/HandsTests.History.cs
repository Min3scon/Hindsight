using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>The eight worst gaps of #329's group "Unity 1: losing history or work". The numbers are the issue's.</summary>
    public partial class HandsTests
    {
        public enum Later { Reopened, PlayMode }

        private static string Id => HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());
        private static EngineStepWriter Writer => HindsightSceneCapture.DefaultWriter as EngineStepWriter ?? throw new AssertionException("Hindsight isn't recording");
        private static int Steps => Writer.StepCount(Id);
        private static string Where() => string.Join(" ", Enumerable.Range(0, 3).Select(i => GameObject.Find("Cube " + i)).Select(g => g == null ? "gone" : g.transform.position.ToString("F3")));

        /// <summary>Four more edits; the scene after each, the one before them first.</summary>
        private static IEnumerator FourEdits(List<string> looks)
        {
            looks.Add(Where());
            for (int i = 0; i < 4; i++) { yield return Edit(i); looks.Add(Where()); }
            yield return Hands.Settle(20);
        }

        private IEnumerator Press(string key, string look, string why)
        {
            yield return Hands.Click(window, key);
            Assert.AreEqual(look, Where(), why);
        }

        private static IEnumerator Menu(string entry, params string[] answers)
        {
            NativeHands.Expect(answers);
            Assert.That(EditorApplication.ExecuteMenuItem(Tools + entry), "the menu has no '" + entry + "', or it is greyed out");
            yield return Hands.Settle(20);
            NativeHands.Check();
        }

        private IEnumerator Reopen()
        {
            EditorSceneManager.SaveScene(SceneManager.GetActiveScene());
            if (!(window is SceneView)) window.Close();
            EditorSceneManager.OpenScene(OtherPath);
            yield return Hands.Settle(20);
            EditorSceneManager.OpenScene(ScenePath);
            yield return Hands.Settle(20);
        }

        [UnityTest, Timeout(300000)]
        public IEnumerator Gap25_ClearSceneTimeline([Values(-1, 2)] int keep)
        {
            var looks = new List<string>();
            yield return FourEdits(looks);
            int before = Steps;
            Assert.That(before, Is.GreaterThanOrEqualTo(9), "each edit should be a step");
            yield return Open(Place.Settings);
            Selection.objects = new UnityEngine.Object[0];
            string button = "Clear Recorded Timeline";
            if (keep > 0)
            {
                yield return Hands.Click(window, "Keep Last Steps (optional)", true);
                Hands.Type(window, keep.ToString());
                Hands.Key(window, KeyCode.Return);
                yield return Hands.Settle();
                button += " (" + keep + " steps)";
            }
            NativeHands.Expect("Cancel");
            yield return Hands.Click(window, button);
            NativeHands.Check();
            Assert.AreEqual(before, Steps, "Cancel must keep every step");
            NativeHands.Expect("Clear Timeline", "OK");
            yield return Hands.Click(window, button);
            yield return Hands.Settle(20);
            NativeHands.Check();
            Hands.Picture(window, "Gap25 cleared, keep " + keep);
            Assert.AreEqual(Math.Max(0, keep), Steps);
            Assert.AreEqual(looks[4], Where(), "clearing changed the scene");
            yield return Hands.Click(window, button);   // a second press has nothing to clear: no dialog
            NativeHands.Check();
            Assert.AreEqual(Math.Max(0, keep), Steps);
            window.Close();
            yield return Edit(0);
            yield return Edit(1);
            string last = Where();
            yield return Hands.Settle(20);
            Assert.AreEqual(Math.Max(0, keep) + 2, Steps, "it must go on recording after a clear");
            yield return Open(Place.Timeline);   // two steps back
            Assert.AreEqual(looks[4], Where());
            if (keep > 0) { yield return Press("◀", looks[3], "a kept step is wrong"); yield return Press("▶", looks[4], "a kept step is wrong"); }
            yield return Hands.Click(window, "▶", times: 2);
            Assert.AreEqual(last, Where());
        }

        [UnityTest, Timeout(600000)]
        public IEnumerator Gap26_CancelATimelapseHalfway()
        {
            var looks = new List<string>();
            yield return FourEdits(looks);
            HindsightSettings.Preferences.timelapseOutputFolder = Folder + "/Exports";
            EditorSceneManager.SaveScene(SceneManager.GetActiveScene());
            int steps = Steps;
            yield return Open(Place.Settings);
            Vector2 at = default;
            yield return Hands.Reach(window, "Capture Timelapse", false, p => at = p);
            Hands.Send(window, EventType.MouseDown, at);
            Hands.Send(window, EventType.MouseUp, at);
            yield return Hands.Settle(3);
            Assert.That(HindsightTimelapseExport.IsRunning, "the capture didn't start, or ended before anybody could cancel it");
            Hands.Picture(window, "Gap26 running");
            yield return Hands.Click(window, "Cancel");
            Assert.That(HindsightTimelapseExport.IsRunning, Is.False, "Cancel didn't stop it");
            yield return Hands.Settle(20);
            AssetDatabase.Refresh();
            Assert.AreEqual(looks[4], Where(), "the scene changed");
            Assert.That(SceneManager.GetActiveScene().isDirty, Is.False, "the scene was saved, and a cancelled capture made it unsaved");
            Assert.AreEqual(steps, Steps, "a cancelled capture made or lost steps");
            Assert.That(Left(), Is.Empty, "a cancelled capture left files");
            yield return Hands.Click(window, "Capture Timelapse");
            for (double end = EditorApplication.timeSinceStartup + 300; HindsightTimelapseExport.IsRunning && EditorApplication.timeSinceStartup < end;) yield return null;
            Assert.That(HindsightTimelapseExport.IsRunning, Is.False, "the capture after a cancelled one didn't end in 5 minutes");
            Assert.That(Left().Where(f => !f.EndsWith(".meta")).Sum(f => new FileInfo(f).Length), Is.GreaterThan(1000), "the capture after a cancelled one made no video");
            Assert.AreEqual(looks[4], Where());
            NativeHands.Check();
        }

        private static string[] Left() => Directory.Exists(Folder + "/Exports") ? Directory.GetFiles(Folder + "/Exports", "*", SearchOption.AllDirectories) : new string[0];

        [UnityTest, Timeout(600000)]
        public IEnumerator Gap27_DiskBudgetDropsOnlyTheOldest()
        {
            yield return Open(Place.Preferences);
            if (!HindsightSettings.Preferences.limitHistory) yield return Hands.Click(window, ObjectNames.NicifyVariableName("limitHistory"), true);
            yield return Hands.Click(window, ObjectNames.NicifyVariableName("diskBudgetMB"), true);
            Hands.Type(window, "16");
            Hands.Key(window, KeyCode.Return);
            yield return Hands.Settle();
            Assert.That(HindsightSettings.Preferences.limitHistory && HindsightSettings.Preferences.diskBudgetMB == 16, "the settings page didn't take the budget");
            typeof(HindsightHistoryLimits).GetField("toldBudget", BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, false);   // once per session
            var told = new List<string>();
            Application.LogCallback hear = (text, _, __) => told.Add(text);
            Application.logMessageReceived += hear;
            string file = Folder + "/Noise.bytes";
            var dice = new System.Random(1);
            var bytes = new byte[3 << 20];
            var made = new List<byte>();   // each version's first byte tells it apart
            int before = Steps;
            try
            {
                for (byte i = 0; i < 9; i++)
                {
                    dice.NextBytes(bytes);
                    bytes[0] = i;
                    File.WriteAllBytes(file, bytes);
                    AssetDatabase.ImportAsset(file);
                    yield return Hands.Settle(40);
                }
            }
            finally { Application.logMessageReceived -= hear; }
            Hands.Picture(window, "Gap27 budget");
            Assert.That(told.Any(t => t.Contains("reached its disk budget")), "nobody told the user; the log says: " + string.Join(" | ", told));
            long size = HindsightHistoryLimits.Measure(Path.GetDirectoryName(Application.dataPath)).Total;
            Assert.That(size, Is.LessThanOrEqualTo(16L << 20), "the history is still over the budget");
            Assert.That(Steps, Is.InRange(2, before + 8), "the oldest steps should go, the newest stay");
            window.Close();
            yield return Open(Place.Timeline);   // two steps back
            Assert.AreEqual(6, First(file), "the third newest version");
            yield return Hands.Click(window, "▶", times: 2);
            yield return Hands.Settle(20);
            Assert.AreEqual(8, First(file), "the newest version");
        }

        private static int First(string file) { using (var s = File.OpenRead(file)) return s.ReadByte(); }

        [UnityTest, Timeout(300000)]
        public IEnumerator Gap28_ALeftOutLayerMakesNoSteps()
        {
            GameObject.Find("Cube 0").layer = 5;   // UI, the last entry of the layer menu
            yield return Hands.Settle(20);
            yield return Open(Place.Settings);
            NativeHands.Expect("*last");
            yield return Hands.Click(window, "Leave Out Layers", true);
            NativeHands.Check();
            Assert.AreEqual(1 << 5, HindsightSettings.Preferences.leaveOutLayers.value, "the menu's last layer isn't UI, or it wasn't taken");
            Hands.Picture(window, "Gap28 left out");
            int before = Steps;
            yield return Edit(0);
            yield return Edit(0);
            yield return Hands.Settle(20);
            Assert.AreEqual(before, Steps, "a left-out object made a step");
            yield return Edit(1);
            yield return Hands.Settle(20);
            Assert.AreEqual(before + 1, Steps, "the other objects must still record");
            string now = Where();
            NativeHands.Expect("*last");
            yield return Hands.Click(window, "Leave Out Layers", true);
            NativeHands.Check();
            yield return Hands.Settle(20);
            Assert.AreEqual(0, HindsightSettings.Preferences.leaveOutLayers.value);
            Assert.AreEqual(before + 2, Steps, "included again, what changed meanwhile is one step");
            Assert.AreEqual(now, Where());
        }

        [UnityTest, Timeout(300000)]
        public IEnumerator Gap29_ADeletedAssetThatComesBack([Values] bool recording)
        {
            string[] paths = { Folder + "/Gone.mat", Folder + "/Stays.mat" };
            foreach (string p in paths) AssetDatabase.CreateAsset(new Material(Shader.Find("Standard")), p);
            yield return Hands.Settle(20);
            foreach (string p in paths)
            {
                var m = AssetDatabase.LoadAssetAtPath<Material>(p);
                Undo.RecordObject(m, "Colour");
                m.color = Color.red;
                Undo.FlushUndoRecordObjects();
                AssetDatabase.SaveAssets();
                yield return Hands.Settle(20);
            }
            string[] ids = paths.Select(p => AssetDatabase.AssetPathToGUID(p)).ToArray();
            foreach (string id in ids) Assert.That(Naming(id), Is.GreaterThan(0), "the colour made no step");
            byte[] file = File.ReadAllBytes(paths[0]), meta = File.ReadAllBytes(paths[0] + ".meta");
            if (!recording) yield return Menu(TimelineTexts.PauseRecording);
            Assert.That(AssetDatabase.MoveAssetToTrash(paths[0]));
            yield return Hands.Settle(20);
            File.WriteAllBytes(paths[0] + ".meta", meta);
            File.WriteAllBytes(paths[0], file);
            AssetDatabase.Refresh();
            yield return Hands.Settle(20);
            if (!recording) { HindsightSettings.Preferences.recordingEnabled = true; HindsightSettings.Save(); yield return Hands.Settle(20); }
            Assert.AreEqual(ids[0], AssetDatabase.AssetPathToGUID(paths[0]), "it came back under another id");
            Assert.That(Naming(ids[1]), Is.GreaterThan(0), "the other asset lost its history");
            if (recording) Assert.That(Naming(ids[0]), Is.GreaterThan(0), "deleted while recording, its delete is a step, so its history stays");
            else Assert.AreEqual(0, Naming(ids[0]), "deleted while paused, its history goes and must not come back with it");
        }

        private static int Naming(string guid) => Writer.Payloads().Count(p => Encoding.UTF8.GetString(p).Contains(guid));

        [UnityTest, Timeout(300000)]
        public IEnumerator Gap30_DeleteEarlierSteps([Values] Later later)
        {
            var looks = new List<string>();
            yield return FourEdits(looks);
            yield return Open(Place.Timeline);   // two steps back
            int before = Steps;
            Assert.AreEqual(looks[2], Where());
            yield return Menu(TimelineTexts.DeleteEarlierSteps, "Cancel");
            Assert.AreEqual(before, Steps, "Cancel must keep every step");
            yield return Menu(TimelineTexts.DeleteEarlierSteps, TimelineTexts.DeleteEarlierSteps);
            Assert.AreEqual(2, Steps, "only the steps after the current one stay");
            Assert.AreEqual(looks[2], Where(), "deleting changed the scene");
            yield return Hands.Click(window, "▶", times: 2);
            Assert.AreEqual(looks[4], Where());
            if (later == Later.Reopened) yield return Reopen();
            else
            {
                EnterPlayModeOptions were = EditorSettings.enterPlayModeOptions; bool wereOn = EditorSettings.enterPlayModeOptionsEnabled;
                EditorSettings.enterPlayModeOptionsEnabled = true;
                EditorSettings.enterPlayModeOptions = EnterPlayModeOptions.DisableDomainReload;   // this method must live through Play
                try
                {
                    yield return new EnterPlayMode(false);
                    yield return Hands.Settle(20);
                    yield return new ExitPlayMode();
                }
                finally { EditorSettings.enterPlayModeOptions = were; EditorSettings.enterPlayModeOptionsEnabled = wereOn; }
                yield return Hands.Settle(20);
                NativeHands.Start();
            }
            Assert.AreEqual(2, Steps, "the same steps must be left");
            yield return Open(Place.Timeline);
            Hands.Picture(window, "Gap30 " + later);
            Assert.AreEqual(looks[2], Where(), "the start is wrong");
            yield return Press("▶", looks[3], "the first kept step is wrong");
            yield return Press("▶", looks[4], "the last step is wrong");
        }

        [UnityTest, Timeout(300000)]
        public IEnumerator Gap31_ClearHistoryThenUndoAndRedo()
        {
            yield return Open(Place.Timeline);
            yield return Hands.Click(window, "▶", times: 2);
            string first = Where();
            yield return Edit(1);
            yield return Hands.Settle(20);
            string second = Where();
            yield return Menu(TimelineTexts.ClearHistory, TimelineTexts.ClearHistory);
            Assert.AreEqual(0, Steps);
            Assert.AreEqual(second, Where(), "clearing changed the scene");
            Undo.PerformUndo();
            yield return Hands.Settle(20);
            Assert.AreEqual(first, Where(), "undo must take the last edit back");
            Assert.AreEqual(1, Steps, "the timeline missed the undo");
            Hands.Picture(window, "Gap31 undone");
            yield return Press("◀", second, "the start is the scene as it was cleared");
            yield return Press("▶", first, "the undo's step is wrong");
            Undo.PerformRedo();
            yield return Hands.Settle(20);
            string now = Where();
            Assert.That(now == first || now == second, "redo made a scene that never was: " + now);
            yield return Edit(2);
            string last = Where();
            yield return Hands.Settle(20);
            yield return Press("◀", now, "one step back from the newest edit");
            yield return Press("▶", last, "and forward again");
        }

        /// <summary>The oldest layout: steps in .hindsight/history.hnd and no file beside the scene. Today's code writes
        /// it from today's steps; it is not a file an older release saved.</summary>
        [UnityTest, Timeout(300000)]
        public IEnumerator Gap32_TheOldestLayoutOpensWithEveryStep()
        {
            var looks = new List<string>();
            yield return FourEdits(looks);
            EditorSceneManager.SaveScene(SceneManager.GetActiveScene());
            yield return Hands.Settle(20);
            string id = Id, file = HindsightFile.PathOfScene(id);
            int before = Steps;
            List<HistoryRecord> records = Enumerable.Range(0, before).Select(i => Writer.RecordAt(id, i)).ToList();
            Assert.That(File.Exists(HindsightSceneCapture.OldJournalPath), Is.False, "this project already has an old history");
            EditorSceneManager.OpenScene(OtherPath);
            yield return Hands.Settle(20);
            HindsightSceneCapture.WhileStopped(() =>
            {
                File.Delete(file);
                using (var old = new HistoryJournal(HindsightSceneCapture.OldJournalPath)) foreach (HistoryRecord r in records) old.Append(r);
                return 0;
            });
            EditorSceneManager.OpenScene(ScenePath);
            yield return Hands.Settle(20);
            Assert.AreEqual(before, Steps, "steps are missing");
            yield return Open(Place.Timeline);   // two steps back
            Hands.Picture(window, "Gap32 old history");
            Assert.AreEqual(looks[2], Where());
            yield return Press("◀", looks[1], "an old step is wrong");
            yield return Press("◀", looks[0], "an old step is wrong");
            yield return Hands.Click(window, "▶", times: 4);
            Assert.AreEqual(looks[4], Where());
        }
    }
}
