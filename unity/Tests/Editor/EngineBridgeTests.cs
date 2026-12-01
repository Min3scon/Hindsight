using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>The engine bridge (#189): the managed layer over the shared Rust engine's C ABI.</summary>
    public class EngineBridgeTests
    {
        private string folder;

        [SetUp]
        public void SetUp() => folder = Path.Combine(Path.GetTempPath(), "hs-bridge-" + Guid.NewGuid().ToString("N"));

        [TearDown]
        public void TearDown()
        {
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
        }

        [Test]
        public void StepsWrittenThroughTheBridgeReadBackIdentical()
        {
            string path = Path.Combine(folder, "engine.journal");
            var written = new List<HistoryRecord>();
            using (var writer = new EngineStepWriter(path, written.Add))
            {
                foreach (SceneStep step in Steps()) writer.Write(step);
                Assert.AreEqual(3, written.Count, "records go on to the next writer");
                AssertSame(written, writer.ReadBack());
                AssertSame(written, EngineStepWriter.ReadPart(writer.BuildPart()));
            }
            using (var reopened = new EngineStepWriter(path))
                AssertSame(written, reopened.ReadBack());
        }

        [Test]
        public void DisposedHandlesRefuseUseAndDroppedOnesAreReleased()
        {
            string path = Path.Combine(folder, "engine.journal");
            var journal = new EngineJournal(path);
            journal.Dispose();
            journal.Dispose();
            Assert.Throws<ObjectDisposedException>(() => journal.Append(EngineJournal.StepRecord, null, new byte[] { 1 }));
            Assert.Throws<ObjectDisposedException>(() => journal.Read());
            var history = new EngineHistory();
            history.Dispose();
            Assert.Throws<ObjectDisposedException>(() => history.Push(new byte[] { 1 }));

            long released = HindsightEngine.HandlesReleased;
            List<WeakReference> dropped = DropHandles(path);
            GC.Collect();
            GC.WaitForPendingFinalizers();
            GC.Collect();
            Assert.IsTrue(dropped.All(w => !w.IsAlive), "dropped wrappers are collected");
            Assert.GreaterOrEqual(HindsightEngine.HandlesReleased - released, dropped.Count, "their native handles are released");
            using (new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static List<WeakReference> DropHandles(string path)
        {
            var dropped = new List<WeakReference>();
            for (int i = 0; i < 10; i++)
            {
                var history = new EngineHistory();
                history.Push(new[] { (byte)i });
                Assert.AreEqual(1, history.Count);
                dropped.Add(new WeakReference(history));
            }
            var journal = new EngineJournal(path);
            journal.Append(EngineJournal.StepRecord, null, new byte[] { 7 });
            journal.Flush(false);
            dropped.Add(new WeakReference(journal));
            return dropped;
        }

        [Test]
        public void HistoryPushesAndGoesToSteps()
        {
            using (var history = new EngineHistory())
            {
                for (byte i = 0; i < 4; i++) history.Push(new[] { i, i });
                Assert.AreEqual((4, 4), (history.Count, history.Cursor));
                Assert.AreEqual(new byte[] { 2, 2 }, history.Step(2));
                Assert.AreEqual((4, 1), history.Goto(1), "back: undo steps 3 down to 1");
                history.Push(new byte[] { 9 });
                Assert.AreEqual((2, 2), (history.Count, history.Cursor), "a push after the cursor drops the steps after it");
                Assert.AreEqual(1, history.DropOldest(1));
                Assert.AreEqual(new byte[] { 9 }, history.Step(0));
                Assert.Throws<ArgumentException>(() => history.Step(5));
            }
        }

        // ---- Domain reload: static fields are new after it, so the test keeps its state in statics and the path.

        private static string ReloadFolder => Path.Combine(Path.GetTempPath(), "hs-bridge-reload");
        private static string ReloadJournal => Path.Combine(ReloadFolder, "engine.journal");
        private static EngineStepWriter leftOpen;

        [UnityTest]
        public IEnumerator AJournalLeftOpenAcrossADomainReloadIsReleasedAndReopens()
        {
            if (Directory.Exists(ReloadFolder)) Directory.Delete(ReloadFolder, true);
            leftOpen = new EngineStepWriter(ReloadJournal);
            foreach (SceneStep step in Steps()) leftOpen.Write(step);
            Assert.Throws<IOException>(() => new FileStream(ReloadJournal, FileMode.Open, FileAccess.ReadWrite, FileShare.None).Dispose(), "the probe sees an open handle");

            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();

            Assert.IsNull(leftOpen, "a new domain");
            using (new FileStream(ReloadJournal, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
            using (var writer = new EngineStepWriter(ReloadJournal))
            {
                Assert.AreEqual(3, writer.ReadBack().Count);
                writer.Write(Steps()[0]);
                Assert.AreEqual(4, writer.ReadBack().Count);
            }
            Directory.Delete(ReloadFolder, true);
        }

        [Test]
        public void TheWindowsPluginLoadsInTheEditorOnly()
        {
            var plugin = (PluginImporter)AssetImporter.GetAtPath("Packages/com.hindsight/Plugins/x86_64/hindsight.dll");
            Assert.IsNotNull(plugin, "Plugins/x86_64/hindsight.dll");
            Assert.IsFalse(plugin.GetCompatibleWithAnyPlatform(), "not for every platform");
            Assert.IsTrue(plugin.GetCompatibleWithEditor(), "the editor loads it");
            Assert.AreEqual("Windows", plugin.GetEditorData("OS"));
            Assert.AreEqual("x86_64", plugin.GetEditorData("CPU"));
            foreach (BuildTarget player in new[] { BuildTarget.StandaloneWindows64, BuildTarget.StandaloneOSX, BuildTarget.StandaloneLinux64 })
                Assert.IsFalse(plugin.GetCompatibleWithPlatform(player), "an editor-only package: not in " + player);
            StringAssert.StartsWith("Plugins/x86_64/hindsight.dll", HindsightEngine.PluginFile);
        }

        [Test]
        public void EngineErrorsBecomeExceptionsWithTheEnginesWords()
        {
            using (var journal = new EngineJournal(Path.Combine(folder, "engine.journal")))
            {
                var arg = Assert.Throws<ArgumentException>(() => journal.Append(9, null, new byte[] { 1 }));
                StringAssert.Contains("no record type 9", arg.Message);
                arg = Assert.Throws<ArgumentException>(() => journal.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes("not json"), new byte[] { 1 }));
                StringAssert.Contains("not JSON", arg.Message);
                journal.Append(EngineJournal.StepRecord, null, new byte[] { 1 });
                journal.Flush(false);
                Assert.AreEqual(1, journal.Read().Count, "still usable after refused calls");
            }

            Directory.CreateDirectory(Path.Combine(folder, "a folder"));
            var io = Assert.Throws<IOException>(() => new EngineJournal(Path.Combine(folder, "a folder")));
            StringAssert.Contains("a folder", io.Message);

            var damaged = Assert.Throws<InvalidDataException>(() => Format5.ReadPart(Encoding.ASCII.GetBytes("HSP5 is not a part")));
            StringAssert.Contains("damaged", damaged.Message);

            Assert.IsInstanceOf<ObjectDisposedException>(HindsightEngine.ToException(3, "journal is closed"));
            Exception panic = HindsightEngine.ToException(5, "engine panic: boom");
            Assert.IsInstanceOf<InvalidOperationException>(panic);
            StringAssert.Contains("boom", panic.Message);
            Assert.IsInstanceOf<InvalidOperationException>(HindsightEngine.ToException(42, "a code from a newer engine"));
        }

        [Test]
        public void EveryFunctionInTheHeaderIsDeclaredWithItsTypes()
        {
            string root = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(HindsightEngine).Assembly).resolvedPath;
            string header = Path.GetFullPath(Path.Combine(root, "..", "native", "cabi", "include", "hindsight.h"));
            if (!File.Exists(header)) Assert.Ignore("the engine's header is not in this install: " + header);

            Type native = typeof(HindsightEngine).Assembly.GetType("Hindsight.Data.HindsightNative", true);
            Dictionary<string, MethodInfo> declared = native.GetMethods(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)
                .Where(m => m.Name.StartsWith("hs_", StringComparison.Ordinal)).ToDictionary(m => m.Name);
            string text = Regex.Replace(File.ReadAllText(header), @"/\*.*?\*/|//[^\n]*", "", RegexOptions.Singleline);
            MatchCollection functions = Regex.Matches(text, @"([\w \*]+?)\b(hs_\w+)\s*\(([^)]*)\)\s*;");
            Assert.GreaterOrEqual(functions.Count, 30);
            foreach (Match function in functions)
            {
                string name = function.Groups[2].Value;
                Assert.IsTrue(declared.TryGetValue(name, out MethodInfo method), name + " is not declared");
                Assert.IsTrue((method.Attributes & MethodAttributes.PinvokeImpl) != 0, name + " is not a P/Invoke");
                CheckType(name + " returns", function.Groups[1].Value.Trim(), method.ReturnType);
                string list = function.Groups[3].Value.Trim();
                string[] parameters = list == "void" ? new string[0] : list.Split(',');
                ParameterInfo[] mine = method.GetParameters();
                Assert.AreEqual(parameters.Length, mine.Length, name + "'s parameters");
                for (int i = 0; i < parameters.Length; i++)
                {
                    Match p = Regex.Match(parameters[i].Trim(), @"^(.*?)(\w+)$", RegexOptions.Singleline);
                    CheckType(name + "(" + p.Groups[2].Value + ")", p.Groups[1].Value, mine[i].ParameterType);
                }
            }
            Assert.AreEqual(functions.Count, declared.Count, "declared functions the header doesn't have");
        }

        private static void CheckType(string what, string c, Type cs)
        {
            c = Regex.Replace(c, @"\s+", " ").Replace(" *", "*").Trim();
            bool handle = Regex.IsMatch(c, @"^(const )?struct Hs(Journal|Records|Part|History)\*$");
            bool ok;
            if (c.EndsWith("**")) ok = cs.IsByRef;
            else if (handle) ok = typeof(SafeHandle).IsAssignableFrom(cs) || cs == typeof(IntPtr);
            else if (c.EndsWith("*")) ok = c.StartsWith("const ") || c == "char*" ? cs.IsArray : cs.IsByRef;
            else if (c == "struct HsBuf") ok = cs.IsValueType && cs.Name == "HsBuf";
            else
            {
                var scalars = new Dictionary<string, Type>
                {
                    ["void"] = typeof(void), ["bool"] = typeof(bool), ["uint8_t"] = typeof(byte), ["int32_t"] = typeof(int),
                    ["uint32_t"] = typeof(uint), ["uint64_t"] = typeof(ulong), ["int64_t"] = typeof(long), ["size_t"] = typeof(UIntPtr),
                };
                ok = scalars.TryGetValue(c, out Type expected) && cs == expected;
            }
            Assert.IsTrue(ok, what + ": C type " + c + " declared as " + cs);
        }

        [Test]
        public void CraftedFilesRaiseErrorsAndNeverCrash()
        {
            string path = Path.Combine(folder, "engine.journal");
            byte[] part;
            using (var writer = new EngineStepWriter(path))
            {
                foreach (SceneStep step in Steps().Take(2)) writer.Write(step);
                part = writer.BuildPart();
            }

            for (int cut = 0; cut < part.Length; cut++)
                Assert.Throws<InvalidDataException>(() => EngineStepWriter.ReadPart(part.Take(cut).ToArray()), "cut to " + cut);
            for (int at = 0; at < part.Length; at++)
            {
                byte[] flipped = (byte[])part.Clone();
                flipped[at] ^= 0x10;
                Assert.Throws<InvalidDataException>(() => EngineStepWriter.ReadPart(flipped), "byte " + at + " flipped");
            }
            byte[] hostile = (byte[])part.Clone();
            BitConverter.GetBytes(uint.MaxValue).CopyTo(hostile, 12);
            Assert.Throws<InvalidDataException>(() => Format5.ReadPart(hostile), "a step count of 2^32 - 1");

            // A journal whose tail is garbage opens with its whole records; one that isn't a Unity step is refused.
            using (var tail = new FileStream(path, FileMode.Append)) tail.Write(Enumerable.Repeat((byte)0xFF, 64).ToArray(), 0, 64);
            using (var writer = new EngineStepWriter(path)) Assert.AreEqual(2, writer.ReadBack().Count);
            using (var journal = new EngineJournal(path)) journal.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes("{\"id\":\"no\"}"), new byte[] { 1 });
            using (var writer = new EngineStepWriter(path)) Assert.Throws<InvalidDataException>(() => writer.ReadBack());
        }

#if !HINDSIGHT_BASELINE_WRITER
        [UnityTest]
        public IEnumerator RecordedStepsGoIntoTheEngine()
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            var engine = HindsightSceneCapture.DefaultWriter as EngineStepWriter;
            Assert.IsNotNull(engine, "the engine writer is the default; HINDSIGHT_BASELINE_WRITER selects the baseline one");
            int before = engine.ReadBack().Count;
            var captured = new List<HistoryRecord>();
            HindsightSceneCapture.RecordCaptured += captured.Add;
            try
            {
                Undo.IncrementCurrentGroup();
                var go = new GameObject("HS_Engine");
                Undo.RegisterCreatedObjectUndo(go, "Create HS_Engine");
                yield return WaitUntil(() => captured.Count > 0, "the step");
            }
            finally
            {
                HindsightSceneCapture.RecordCaptured -= captured.Add;
            }
            AssertSame(captured, engine.ReadBack().Skip(before).ToList());
        }
#endif

        private static IEnumerator WaitUntil(Func<bool> condition, string what)
        {
            double end = EditorApplication.timeSinceStartup + 10;
            while (!condition())
            {
                if (EditorApplication.timeSinceStartup > end) Assert.Fail("Timed out waiting for " + what);
                yield return null;
            }
        }

        private static SceneStep[] Steps()
        {
            var cube = new SceneObjectState { name = "Würfel ✓", active = true, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform" } };
            var created = new SceneStep { SceneId = "scene-a", UtcTicks = 638000000000000000 };
            created.Objects.Add(new ObjectChange { ObjectId = "obj-1", Type = ObjectChangeType.Created, After = cube, AssetGuids = new[] { "fedcba9876543210fedcba9876543210", "0123456789abcdef0123456789abcdef" } });
            var moved = new SceneStep { SceneId = "scene-a", UtcTicks = 638000000000000001 };
            var move = new ObjectChange { ObjectId = "obj-1", Type = ObjectChangeType.Changed, Before = cube, After = cube };
            move.Properties.Add(new PropertyChange { Component = "UnityEngine.Transform#0", Path = "m_LocalPosition.x", Before = "0", After = "2" });
            moved.Objects.Add(move);
            var light = new ObjectChange { ObjectId = "obj-2", Type = ObjectChangeType.Changed, Before = cube, After = cube };
            light.ComponentsAdded.Add("UnityEngine.Light");
            moved.Objects.Add(light);
            var deleted = new SceneStep { SceneId = "scene-b", UtcTicks = 638000000000000002 };
            deleted.Objects.Add(new ObjectChange { ObjectId = "obj-1", Type = ObjectChangeType.Deleted, Before = cube, AssetGuids = new string[0] });
            return new[] { created, moved, deleted };
        }

        private static void AssertSame(IList<HistoryRecord> expected, IList<HistoryRecord> actual)
        {
            Assert.AreEqual(expected.Count, actual.Count, "steps");
            for (int i = 0; i < expected.Count; i++)
            {
                HistoryRecord e = expected[i], a = actual[i];
                Assert.AreEqual(e.Id, a.Id, "id " + i);
                Assert.AreEqual(e.UtcTicks, a.UtcTicks, "ticks " + i);
                Assert.AreEqual(e.SceneId, a.SceneId, "scene " + i);
                Assert.AreEqual(e.BranchId, a.BranchId, "branch " + i);
                Assert.AreEqual(e.Kind, a.Kind, "kind " + i);
                Assert.AreEqual(e.PayloadVersion, a.PayloadVersion, "schema " + i);
                Assert.AreEqual(e.HasAssetManifest, a.HasAssetManifest, "manifest " + i);
                CollectionAssert.AreEqual(e.AssetGuids, a.AssetGuids, "assets " + i);
                CollectionAssert.AreEqual(e.CopyPayload(), a.CopyPayload(), "payload " + i);
            }
        }
    }
}
