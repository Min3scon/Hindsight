using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>#468: no recorded step ever goes by itself, not by number, size or memory.</summary>
    public class NeverDropTests
    {
        [Test]
        public void TenThousandAndOneStepsAreAllThereAfterASaveAReopenAndAKill()
        {
            const string id = "hs468-level";
            const int steps = 10001;
            string root = Path.Combine(Path.GetTempPath(), "hs468-" + Guid.NewGuid().ToString("N")), killed = root + "-killed";
            Func<string, EngineStepWriter> open = at => new EngineStepWriter(Path.Combine(at, ".hindsight", "engine.journal"), null, null,
                s => s == id ? Path.Combine(at, "Assets", "Level.hindsight") : null);
            int[] looked = { 0, 1, 2, 5000, 5001, steps };
            var states = new List<SceneState>();
            var ids = new List<Guid>();
            Action<EngineStepWriter, string> same = (writer, when) =>
            {
                Assert.AreEqual(steps, writer.StepCount(id), when);
                for (int i = 0; i < steps; i++) Assert.AreEqual(ids[i], writer.RecordAt(id, i).Id, when + ": step " + (i + 1));
                for (int k = 0; k < looked.Length; k++)
                    Assert.IsEmpty(states[k].Differences(writer.StateAt(id, looked[k], out _), 3), when + ": position " + looked[k]);
            };
            try
            {
                Directory.CreateDirectory(Path.Combine(root, "Assets"));
                using (EngineStepWriter writer = open(root))
                {
                    writer.Baseline(id, HindsightFileTests.Grid(5));
                    for (int i = 1; i <= steps; i++)
                    {
                        writer.Write(JournalTests.Move(id, "o" + (i % 5), i));
                        if (i == 5000) writer.Saved(id);
                    }
                    for (int i = 0; i < steps; i++) ids.Add(writer.RecordAt(id, i).Id);
                    foreach (int k in looked) states.Add(writer.StateAt(id, k, out _).Clone());
                    foreach (string file in Directory.GetFiles(root, "*", SearchOption.AllDirectories))   // what a kill leaves
                    {
                        string to = killed + file.Substring(root.Length);
                        Directory.CreateDirectory(Path.GetDirectoryName(to));
                        using (var from = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                        using (var copy = File.Create(to)) from.CopyTo(copy);
                    }
                    writer.Saved(id);
                }
                using (EngineStepWriter writer = open(root)) same(writer, "saved and reopened");
                using (EngineStepWriter writer = open(killed)) same(writer, "after a kill");
            }
            finally
            {
                foreach (string folder in new[] { root, killed }) if (Directory.Exists(folder)) Directory.Delete(folder, true);
            }
        }

        // An earlier build's preferences: Limit History on, at 3 steps and 16 MB, with 20 MB of history on disk.
        [UnityTest]
        public IEnumerator AProjectThatHadTheLimitOnKeepsEveryStep()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            string saved = EditorJsonUtility.ToJson(prefs);
            string big = Path.Combine(Path.GetDirectoryName(Application.dataPath), HindsightData.Folder, "hs468-big");
            GameObject cube = null;
            try
            {
                EditorJsonUtility.FromJsonOverwrite("{\"MonoBehaviour\":{\"limitHistory\":true,\"maxStepsPerScene\":3,\"diskBudgetMB\":16}}", prefs);
                Assert.AreEqual(16, prefs.diskBudgetMB, "the old preferences were read");
                Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                yield return CheckpointTests.WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
                using (FileStream file = File.Create(big)) file.SetLength(20L << 20);
                var writer = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
                string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
                cube = new GameObject("HS468");
                Undo.RegisterCreatedObjectUndo(cube, "Create");
                var steps = new List<Guid>();
                for (int i = 1; i <= 6; i++)
                {
                    Undo.IncrementCurrentGroup();
                    Undo.RecordObject(cube.transform, "Move");
                    cube.transform.localPosition = new Vector3(i, 0, 0);
                    double end = EditorApplication.timeSinceStartup + 6;   // long enough for the recorder's settle pass
                    while (EditorApplication.timeSinceStartup < end) yield return null;
                    int count = writer.StepCount(id);
                    Assert.Greater(count, steps.Count, "a step after move " + i);
                    for (int s = 0; s < steps.Count; s++) Assert.AreEqual(steps[s], writer.RecordAt(id, s).Id, "step " + (s + 1) + " after move " + i);
                    for (int s = steps.Count; s < count; s++) steps.Add(writer.RecordAt(id, s).Id);
                }
            }
            finally
            {
                EditorJsonUtility.FromJsonOverwrite(saved, prefs);
                HindsightSettings.Save();
                if (File.Exists(big)) File.Delete(big);
                if (cube != null) Object.DestroyImmediate(cube);
            }
        }
    }
}
