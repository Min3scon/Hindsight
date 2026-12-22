using System;
using System.IO;
using System.Linq;
using System.Reflection;
using Hindsight.Data;
using Hindsight.Editor.Timeline;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>Unity keeps a loaded native library until it restarts: after an update in an open editor nothing may run on the old engine.</summary>
    public class EngineUpdateTests
    {
        private const string Sentence = "Restart Unity to finish updating Hindsight.", Key = "Hindsight.EngineFile";
        private string was;
        private bool recording;

        [SetUp]
        public void SetUp()
        {
            was = SessionState.GetString(Key, "");
            recording = HindsightSettings.Preferences.recordingEnabled;
            HindsightSettings.Preferences.recordingEnabled = true;
            Call(typeof(HindsightSceneCapture), "StopCapture");
            SessionState.SetString(Key, "the engine from before the update");
            Call(typeof(HindsightEngine), "CheckEngineFile");
        }

        [TearDown]
        public void TearDown()
        {
            if (was == "") SessionState.EraseString(Key); else SessionState.SetString(Key, was);
            Call(typeof(HindsightEngine), "CheckEngineFile");
            HindsightSettings.Preferences.recordingEnabled = recording;
            Call(typeof(HindsightSceneCapture), "StopCapture");
            Call(typeof(HindsightSceneCapture), "Configure");
        }

        private static void Call(Type type, string method) =>
            type.GetMethod(method, BindingFlags.NonPublic | BindingFlags.Static)?.Invoke(null, null);

        [Test]
        public void AnotherEngineThanTheLoadedOneIsNotUsed()
        {
            Assert.AreEqual(Sentence, Assert.Catch(() => HindsightEngine.EnsureLoaded()).Message);
            Assert.AreEqual(Sentence, Assert.Catch(() => HindsightEngine.Crc32(new byte[1])).Message);
        }

        [Test]
        public void RecordingSaysSoAndLeavesTheHistoryAlone()
        {
            string root = Path.GetDirectoryName(Application.dataPath);
            string[] Files() => HindsightData.Files(root).OrderBy(f => f).Select(f => f + " " + Hash128.Compute(File.ReadAllBytes(f))).ToArray();
            string[] before = Files();
            LogAssert.Expect(LogType.Warning, Sentence);
            Call(typeof(HindsightSceneCapture), "Configure");
            Assert.IsFalse(HindsightSceneCapture.IsRecording);
            Assert.AreEqual(Sentence, HindsightSceneCapture.LastError?.Message);
            CollectionAssert.AreEqual(before, Files());
        }

        [Test]
        public void TheTimelineAndTheSelfCheckSayOnlyThat()
        {
            using (var source = new SceneHistorySource())
            using (var vm = new TimelineViewModel(source))
                Assert.AreEqual(Sentence, vm.Messages.Single().Text);
            Assert.AreEqual(Sentence, HindsightHelp.SelfCheck().First(c => c.Name == "Engine").Detail);
        }
    }
}
