using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#176: Record everything is on by default, the choice is stored for the project (never in the
    /// package, which is read-only when installed from git), it survives package updates, an old editable
    /// DefaultPreferences asset is migrated, and turning Record off and on keeps the history.</summary>
    public class HindsightSettingsTests
    {
        private const double TimeoutSeconds = 15;
        private const string Root = "Temp/HindsightSettingsTests";
        private readonly List<Object> made = new List<Object>();
        private string path;

        [SetUp]
        public void SetUp() => path = Root + "/" + Guid.NewGuid().ToString("N") + "/Settings.asset";

        [TearDown]
        public void TearDown()
        {
            foreach (Object o in made)
                if (o != null && !EditorUtility.IsPersistent(o) && o != HindsightSettings.Preferences) Object.DestroyImmediate(o);
            made.Clear();
            if (Directory.Exists(Root)) Directory.Delete(Root, true);
        }

        [Test]
        public void AFreshProjectRecordsEverythingAndStoresTheChoice()
        {
            HindsightPreferences prefs = Load(path, null);

            Assert.IsTrue(prefs.recordingEnabled, "Record everything is on by default");
            Assert.IsNotNull(prefs.colours);
            Assert.IsFalse(EditorUtility.IsPersistent(prefs), "the settings are not a package asset");
            FileAssert.Exists(path);
        }

        [Test]
        public void EverySettingCanBeEdited() => AssertEditable(Load(path, null));   // #431

        [UnityTest]
        public IEnumerator SettingsMadeByAnOlderVersionCanBeEditedAfterTheReload()   // #431: an update in an open editor
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            prefs.hideFlags = prefs.colours.hideFlags = HideFlags.HideAndDontSave;
            SessionState.SetInt("HS_OldFrames", prefs.timelapseFrameCount);
            prefs.timelapseFrameCount = 777;     // not saved, so only this same object has it
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();
            prefs = HindsightSettings.Preferences;
            int frames = prefs.timelapseFrameCount;
            prefs.timelapseFrameCount = SessionState.GetInt("HS_OldFrames", frames);
            Assert.AreEqual(777, frames, "the same object is used again");
            AssertEditable(prefs);
        }

        private static void AssertEditable(HindsightPreferences prefs)
        {
            foreach (Object o in new Object[] { prefs, prefs.colours })
                using (var serialized = new SerializedObject(o))
                {
                    SerializedProperty property = serialized.GetIterator();
                    for (bool enter = true; property.NextVisible(enter); enter = false)
                        if (property.propertyPath != "m_Script") Assert.IsTrue(property.editable, o.name + ": " + property.propertyPath + " is greyed out");
                }
        }

        [UnityTest]
        public IEnumerator AClickInTheSettingsWindowChangesTheSetting()   // #431
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            bool was = prefs.recordingEnabled;
            var window = ScriptableObject.CreateInstance<HindsightSettingsWindow>();
            try
            {
                window.ShowPopup();     // no tab, so the window's own coordinates
                window.position = new Rect(50, 50, 420, 600);
                yield return null;
                yield return null;
                // Record Everything is the first tick box under the "Preferences Setup" heading; its exact row depends on the recorder's state.
                for (float y = 36; y < 160 && prefs.recordingEnabled == was; y += 6)
                    foreach (EventType type in new[] { EventType.MouseDown, EventType.MouseUp })
                        window.SendEvent(new Event { type = type, mousePosition = new Vector2(160, y), button = 0, clickCount = 1 });
                Assert.AreNotEqual(was, prefs.recordingEnabled, "a click on Record Everything changes it");
            }
            finally
            {
                window.Close();
                prefs.recordingEnabled = was;
                HindsightSettings.Save();
            }
        }

        [Test]
        public void TheShippedDefaultsSeedAFreshStoreWithoutBeingShared()
        {
            var shipped = AssetDatabase.LoadAssetAtPath<HindsightPreferences>(HindsightSettings.PreferencesPath);
            Assert.IsNotNull(shipped, "the package ships DefaultPreferences.asset");

            HindsightPreferences prefs = Load(path, shipped);

            Assert.IsTrue(prefs.recordingEnabled);
            Assert.AreEqual(shipped.timelapseResolution, prefs.timelapseResolution);
            Assert.AreEqual(shipped.captureCamera, prefs.captureCamera);
            Assert.AreNotSame(shipped, prefs);
            Assert.AreNotSame(shipped.colours, prefs.colours);
            Assert.AreEqual(shipped.colours.elapsed, prefs.colours.elapsed);
        }

        [Test]
        public void AStoredChoiceSurvivesAPackageUpdate()
        {
            HindsightPreferences first = Load(path, null);
            first.recordingEnabled = false;
            first.keepLastTimelineSteps = 7;
            first.colours.elapsed = Color.red;
            HindsightSettingsStore.Save(first, path);
            Object.DestroyImmediate(first.colours);
            Object.DestroyImmediate(first);

            HindsightPreferences newerPackage = Make();
            newerPackage.recordingEnabled = true;
            HindsightPreferences prefs = Load(path, newerPackage);

            Assert.IsFalse(prefs.recordingEnabled, "the stored choice wins over the package's default");
            Assert.AreEqual(7, prefs.keepLastTimelineSteps);
            Assert.AreEqual(Color.red, prefs.colours.elapsed, "colours are stored with the choice");
        }

        [Test]
        public void AnOldEditablePreferencesAssetIsMigrated()
        {
            HindsightPreferences old = Make();
            old.recordingEnabled = false;
            old.showPosition = true;
            old.timelapseOutputFolder = "Assets/Mine";
            old.colours = ScriptableObject.CreateInstance<HindsightColours>();
            made.Add(old.colours);
            old.colours.playhead = Color.green;

            HindsightPreferences prefs = Load(path, old);

            Assert.IsFalse(prefs.recordingEnabled);
            Assert.IsTrue(prefs.showPosition);
            Assert.AreEqual("Assets/Mine", prefs.timelapseOutputFolder);
            Assert.AreEqual(Color.green, prefs.colours.playhead);
            Assert.AreNotSame(old, prefs);
            Assert.AreNotSame(old.colours, prefs.colours);

            // The migrated choice is what comes back next time, also once the old asset is gone.
            Object.DestroyImmediate(prefs.colours);
            Object.DestroyImmediate(prefs);
            HindsightPreferences again = Load(path, null);
            Assert.IsFalse(again.recordingEnabled);
            Assert.AreEqual("Assets/Mine", again.timelapseOutputFolder);
            Assert.AreEqual(Color.green, again.colours.playhead);
        }

        [Test]
        public void AnUnreadableStoreFallsBackToTheDefaults()
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.WriteAllText(path, "not a settings file");
            LogAssert.ignoreFailingMessages = true;

            HindsightPreferences prefs = Load(path, null);

            Assert.IsTrue(prefs.recordingEnabled);
            Assert.IsNotNull(prefs.colours);
        }

        [Test]
        public void TheLiveSettingsAreStoredInUserSettingsNotInThePackage()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            StringAssert.StartsWith("UserSettings/", HindsightSettings.StorePath);
            Assert.IsFalse(EditorUtility.IsPersistent(prefs), "a git-installed package asset is read-only");

            bool was = prefs.showPosition;
            try
            {
                prefs.showPosition = !was;
                HindsightSettings.Save();
                HindsightPreferences stored = Load(HindsightSettings.StorePath, null);
                Assert.AreEqual(!was, stored.showPosition);
            }
            finally
            {
                prefs.showPosition = was;
                HindsightSettings.Save();
            }
        }

        [Test]
        public void TheRecordChoiceIsInPreferencesAndSaysItIsOnByDefault()
        {
            SettingsProvider provider = HindsightSettingsProvider.Create();
            Assert.AreEqual("Preferences/Hindsight", provider.settingsPath);
            Assert.IsTrue(provider.HasSearchInterest("Record Everything"));

            Assert.AreEqual("Record Everything", HindsightSettings.RecordLabel.text);
            StringAssert.Contains("On by default", HindsightSettings.RecordLabel.tooltip);
            var tooltip = (TooltipAttribute)Attribute.GetCustomAttribute(
                typeof(HindsightPreferences).GetField(nameof(HindsightPreferences.recordingEnabled)), typeof(TooltipAttribute));
            StringAssert.Contains("On by default", tooltip.tooltip);
        }

        [UnityTest]
        public IEnumerator UndoingAChangeStoresTheUndoneValue()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            bool was = prefs.showPosition;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(prefs, "Hindsight setting");
            prefs.showPosition = !was;
            Undo.FlushUndoRecordObjects();
            HindsightSettings.Save();

            Undo.PerformUndo();
            Assert.AreEqual(was, prefs.showPosition);
            bool saved = false;
            EditorApplication.delayCall += () => saved = true;   // runs after the Save the undo queued
            yield return WaitUntil(() => saved, "the undo to be stored");

            Assert.AreEqual(was, Load(HindsightSettings.StorePath, null).showPosition);
        }

        [UnityTest]
        public IEnumerator TurningRecordOffAndOnKeepsTheHistory()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            string name = "HS_OffOn_" + Guid.NewGuid().ToString("N");
            // The first reconcile after a new scene adopts it; wait for it so the capture knows the object.
            bool changed = false, settled = false;
            Action onChanged = () => changed = true;
            EditorApplication.hierarchyChanged += onChanged;
            var go = new GameObject(name);
            yield return WaitUntil(() => changed, "a hierarchy change");
            EditorApplication.hierarchyChanged -= onChanged;
            EditorApplication.delayCall += () => settled = true;
            yield return WaitUntil(() => settled, "the capture to adopt the object");

            try
            {
                // Move it and switch Record off at once: the move is still pending and must not be dropped.
                Undo.IncrementCurrentGroup();
                Undo.RecordObject(go.transform, "Move " + name);
                go.transform.localPosition = new Vector3(1, 2, 3);
                Undo.FlushUndoRecordObjects();
                prefs.recordingEnabled = false;
                HindsightSettings.Save();

                Assert.IsFalse(HindsightSceneCapture.IsRecording, "Record off stops the capture");
                Assert.AreEqual(1, Moves(sceneId, name), "the pending move reached the journal");
                int stepsWhenOff = Records(sceneId);

                prefs.recordingEnabled = true;
                HindsightSettings.Save();
                yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to restart");
                Assert.AreEqual(stepsWhenOff, Records(sceneId), "Record on keeps the history");

                Undo.IncrementCurrentGroup();
                Undo.RecordObject(go.transform, "Move " + name);
                go.transform.localPosition = new Vector3(4, 5, 6);
                Undo.FlushUndoRecordObjects();
                yield return WaitUntil(() => Moves(sceneId, name) == 2, "the second move in the journal");
                Assert.Greater(Records(sceneId), stepsWhenOff);
            }
            finally
            {
                if (!prefs.recordingEnabled)
                {
                    prefs.recordingEnabled = true;
                    HindsightSettings.Save();
                }
            }
        }

        private HindsightPreferences Load(string at, HindsightPreferences seed)
        {
            HindsightPreferences prefs = HindsightSettingsStore.Load(at, seed);
            made.Add(prefs);
            if (prefs != null) made.Add(prefs.colours);
            return prefs;
        }

        private HindsightPreferences Make()
        {
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            made.Add(prefs);
            return prefs;
        }

        private static int Records(string sceneId)
        {
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                return history.Count;
        }

        private static int Moves(string sceneId, string name)
        {
            int moves = 0;
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                for (int i = 0; i < history.Count; i++)
                {
                    var record = history.ReadAt(i);
                    if (record.Kind == "transform-changed" && Encoding.UTF8.GetString(record.CopyPayload()).Contains(name))
                        moves++;
                }
            return moves;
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
