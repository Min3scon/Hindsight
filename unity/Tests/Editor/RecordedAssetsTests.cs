using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>No test writes to the user's own list of recorded assets, or waits for an answer.</summary>
    [SetUpFixture]
    public class OwnRecordedAssets
    {
        internal static string NewFolder() => Path.Combine(Path.GetTempPath(), "hs-recorded-" + Guid.NewGuid().ToString("N"));

        [OneTimeSetUp]
        public void Make()
        {
            HindsightRecordedAssets.Folder = NewFolder();
            HindsightAssetHistory.Ask = files => 0;
        }
        // Not put back: what the last test deletes is recorded after the run, and would land in the user's list. It ends with the editor.
    }

    public class RecordedAssetsTests
    {
        private const string Folder = "Assets/HS_Recorded";
        private const string Missing = "0123456789abcdef0123456789abcdef";
        private const string Yaml = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n";
        private readonly List<string> asked = new List<string>();
        private readonly List<string> outside = new List<string>();
        private string before;
        private Func<string, int> askBefore;
        private int answer;

        private static string Put(string text) => HindsightAssetHistory.Store.Put(Encoding.UTF8.GetBytes(text));
        private static AssetChange To(string guid, string path, string after, string meta = "") => new AssetChange { guid = guid, path = path, after = after, metaAfter = meta };
        private static string NewGuid() => Guid.NewGuid().ToString("N");

        private static void Restore(params AssetChange[] steps)
        {
            var versions = new Dictionary<string, AssetChange>();
            foreach (AssetChange step in steps) versions[step.guid] = step;
            HindsightAssetHistory.Restore(versions);
        }

        private static void Restore(Func<IEnumerable<AssetChange>> history, AssetChange step) => Restore(() => Task.FromResult(new List<AssetChange>(history())), step);

        private static void Restore(Func<Task<List<AssetChange>>> history, AssetChange step)
            => HindsightAssetHistory.Restore(new Dictionary<string, AssetChange> { [step.guid] = step }, true, history);

        // Guarded only for its .meta, as a .shadergraph is. The name is in a value Unity ignores, so the import stays its own.
        private static AssetChange ScriptImported(string guid, string path, string text)
        {
            string meta = File.ReadAllText(path + ".meta");
            Assert.IsTrue(meta.Contains("userData: "), meta);
            return To(guid, path, Put(text), Put(meta.Contains("ScriptedImporter") ? meta : meta.Replace("userData: ", "userData: ScriptedImporter")));
        }

        private static string Asset(string path, string text)
        {
            File.WriteAllText(path, text);
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            return AssetDatabase.AssetPathToGUID(path);
        }

        // As a version read here: a restore to what is there now reads it.
        private static void Record(string guid, string path) => Restore(To(guid, path, AssetBlobStore.Hash(File.ReadAllBytes(path))));

        private string Outside()
        {
            string folder = Path.Combine(Path.GetTempPath(), "hs-" + NewGuid());
            Directory.CreateDirectory(folder);
            outside.Add(folder);
            return folder;
        }

        private static void Link(string link, string target)
        {
            using (var made = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe", "/c mklink /J \"" + Path.GetFullPath(link) + "\" \"" + target + "\"") { UseShellExecute = false, CreateNoWindow = true }))
                made.WaitForExit();
            AssetDatabase.Refresh();
        }

        [SetUp]
        public void Make()
        {
            before = HindsightRecordedAssets.Folder;
            HindsightRecordedAssets.Folder = OwnRecordedAssets.NewFolder();
            Assert.AreNotEqual(HindsightRecordedAssets.UserFolder, HindsightRecordedAssets.Folder, "the user's own list");
            Assert.AreNotEqual(HindsightRecordedAssets.UserFolder, before, "the user's own list");
            askBefore = HindsightAssetHistory.Ask;
            HindsightAssetHistory.Ask = files => { asked.Add(files); return answer; };
            asked.Clear();
            answer = 0;
            AssetDatabase.CreateFolder("Assets", "HS_Recorded");
        }

        [TearDown]
        public void Clean()
        {
            string link = Path.GetFullPath(Folder + "/Link");
            if (Directory.Exists(link)) Directory.Delete(link); // the link only
            foreach (string folder in outside) Directory.Delete(folder, true);
            outside.Clear();
            AssetDatabase.DeleteAsset(Folder);
            if (Directory.Exists(HindsightRecordedAssets.Folder)) Directory.Delete(HindsightRecordedAssets.Folder, true);
            HindsightRecordedAssets.Folder = before;
            HindsightAssetHistory.Ask = askBefore;
            // Either one left behind makes later tests fail, not this one: recording can't be turned on while a compile waits.
            Assert.IsFalse(Directory.Exists(Folder), "the test's folder is deleted");
            Assert.IsFalse(EditorApplication.isCompiling, "no compile is left waiting");
        }

        // ---- A file, its .meta and what Unity would do with them

        [TestCase("same")] [TestCase("")] [TestCase("absent")] [TestCase("zzz")]
        public void AJumpAsksWhateverTheMetaIsCalled(string named)
        {
            string path = Folder + "/A.hsown", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta");
            Assert.IsTrue(meta.Contains("ScriptedImporter"), meta);
            LogAssert.ignoreFailingMessages = true;
            Restore(To(guid, path, Put("other"), named == "same" ? Put(meta) : named));
            Assert.AreEqual("now", File.ReadAllText(path));
        }

        [TestCase("same")] [TestCase("")] [TestCase(null)] [TestCase("absent")]
        public void APreviewLeavesAnUnknownVersionWhateverTheMetaIsCalled(string named)
        {
            string path = Folder + "/A.hsown", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta"), shown;
            LogAssert.ignoreFailingMessages = true;
            var change = new AssetChange { guid = guid, path = path, before = Put("other"), after = Put("now"), metaBefore = named == "same" ? Put(meta) : named, metaAfter = Put(meta) };
            HindsightAssetHistory.Walk(new[] { change }, false, 1);
            try { HindsightAssetHistory.ShowWalked(false); shown = File.ReadAllText(path); }
            finally { HindsightAssetHistory.ShowLive(); }
            Assert.AreEqual("now", shown);
        }

        [TestCase("utf8")] [TestCase("utf16le")] [TestCase("utf16be")] [TestCase("cut")]
        public void AMetaThatNamesAnotherImporterIsAskedAbout(string how)
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now");
            AssetDatabase.SetImporterOverride<OwnKindImporter>(path);
            string meta = File.ReadAllText(path + ".meta");
            AssetDatabase.ClearImporterOverride(path);
            Assert.IsFalse(AssetImporter.GetAtPath(path) is OwnKindImporter, "cleared");
            LogAssert.ignoreFailingMessages = true;
            if (how == "cut") meta = meta.Substring(0, meta.IndexOf("TextScriptImporter:", StringComparison.Ordinal));
            Encoding code = how == "utf16le" ? Encoding.Unicode : how == "utf16be" ? Encoding.BigEndianUnicode : new UTF8Encoding(false);
            var bytes = new List<byte>(code.GetPreamble());
            bytes.AddRange(code.GetBytes(meta));
            Restore(To(guid, path, Put("other"), HindsightAssetHistory.Store.Put(bytes.ToArray())));
            bool own = AssetImporter.GetAtPath(path) is OwnKindImporter;
            Assert.IsFalse(own && asked.Count == 0);
        }

        [Test]
        public void EveryKindUnityRunsIsGuarded()
        {
            LogAssert.ignoreFailingMessages = true;
            var open = new List<string>();
            foreach (string kind in ("exe pdb mdb so.1 so.debug js mjs kts gradle.kts srcaar pom xml plist entitlements html php css json py lua bat cmd ps1 sh tlb ocx lib o wasm symbols hxx cxx c++ inl inc mk cmake targets props csproj "
                + "tt uxml uss tss skp sbsar spm xaml metal modulemap tbd xcprivacy strings pro aidl dex apk rs jsproj jsextern so jslib").Split(' '))
            {
                string path = Folder + "/K_" + kind.Replace('.', '_').Replace('+', 'p') + "." + kind;
                File.WriteAllText(path, "x");
                AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                Type type = AssetDatabase.GetImporterType(path);
                if (type != typeof(PluginImporter) && type != typeof(MonoImporter) && !typeof(UnityEditor.AssetImporters.ScriptedImporter).IsAssignableFrom(type) && File.Exists(path + ".meta")
                    && !HindsightRecordedAssets.Guards(path) && HindsightRecordedAssets.Guards(path, File.ReadAllBytes(path + ".meta"))) open.Add(kind + " is only data");
                bool free = HindsightAssetHistory.Recordable(path) && !HindsightRecordedAssets.Guards(path);
                if (free && (type == typeof(PluginImporter) || type == typeof(MonoImporter))) open.Add(kind);
            }
            foreach (string file in new[] { "index.html", "a.js", "a.css", "a.php" })
                if (!HindsightRecordedAssets.Guards("Assets/WebGLTemplates/T/" + file)) open.Add(file);
            // Not imported here: Unity would compile the scripts, for a .winmd when it is deleted, and in a test run that waits until its end.
            foreach (string kind in new[] { "ruleset", "winmd" })
                if (!HindsightRecordedAssets.Guards(Folder + "/a." + kind)) open.Add(kind);
            Assert.IsEmpty(open);
        }

        [Test]
        public void OnlyPlainPathsUnderAssetsAreRecorded()
        {
            var taken = new List<string>();
            foreach (string path in new[] { "Assets/x.cs ", "Assets/x.cs.", "Assets/x.txt::$DATA", "Assets/x.CS", "Assets/x.DLL", "Assets/x.dll\u00a0", "Assets/CON.txt", "Assets/com1 .txt", "Assets/../x.txt", "../x.txt", "//srv/s/x.txt",
                "Assets//x.txt", "Assets/a/../../x.txt", "Assets\\x.txt", "Assets/a\\..\\x.txt", "assets/x.txt", "Assets/.x/a.txt", "Assets/x.txt.meta", "Assets/p.androidlib/a.txt", "Assets/x.txt\n", "Packages/a/x.txt", "ProjectSettings/x.asset", "Assets/" + new string('a', 40000) + ".cs", "Assets/a\u202Ex.txt" })
                try { if (HindsightAssetHistory.Recordable(path)) taken.Add(path.Length > 60 ? "long" : path.Replace("\u202E", "<RLO>")); }
                catch (Exception e) { taken.Add(e.GetType().Name + " " + path.Length); }
            Assert.IsEmpty(taken);
        }

        [Test]
        public void AShortNameInAPathIsNotRecorded()
        {
            string target = Outside(); // in the temp folder: the project's own drive may make no short names
            File.WriteAllText(Path.Combine(target, "LongFileName.txt"), "");
            Assume.That(File.Exists(Path.Combine(target, "LONGFI~1.TXT")), "this drive makes no short names");
            Link(Folder + "/Link", target);
            Assert.IsTrue(HindsightAssetHistory.Recordable(Folder + "/Link/LongFileName.txt"));
            Assert.IsFalse(HindsightAssetHistory.Recordable(Folder + "/Link/LONGFI~1.TXT"));
        }

        [Test]
        public void TheQuestionNamesEveryFile()
        {
            answer = 2;
            var steps = new List<AssetChange>();
            for (int i = 0; i < 9; i++) { string path = Folder + "/F" + i + ".gradle"; steps.Add(To(Asset(path, "now"), path, Put("then" + i))); }
            Restore(steps.ToArray());
            StringAssert.Contains("F8.gradle", asked[0]);
        }

        [TestCase(20)] [TestCase(3000000)]
        public void AFileSavedDuringTheQuestionIsKept(int size)
        {
            string path = Folder + "/A.gradle", guid = Asset(path, new string('n', size)), mine = new string('m', size + 5);
            LogAssert.ignoreFailingMessages = true;
            HindsightAssetHistory.Ask = files => { File.WriteAllText(path, mine); return 2; };
            Restore(To(guid, path, Put("then")));
            bool there = File.ReadAllText(path) == mine, stored;
            try { stored = HindsightAssetHistory.Store.Get(AssetBlobStore.Hash(Encoding.UTF8.GetBytes(mine))) != null; } catch (IOException) { stored = false; }
            Assert.IsTrue(there || stored);
        }

        [Test]
        public void AMetaWithAnotherAssetsGuidIsNotWritten()
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), other = Folder + "/B.txt", otherGuid = Asset(other, "b");
            LogAssert.ignoreFailingMessages = true;
            Restore(To(guid, path, Put("other"), Put(File.ReadAllText(path + ".meta").Replace(guid, otherGuid))));
            AssetDatabase.Refresh();
            Assert.AreEqual((other, path), (AssetDatabase.GUIDToAssetPath(otherGuid), AssetDatabase.GUIDToAssetPath(guid)));
        }

        [TestCase(0)] [TestCase(4)] [TestCase(12)]
        public void OneVersionWithManyPathsIsReadOnce(int count)
        {
            answer = 2;
            string path = Folder + "/A.hsown", guid = Asset(path, "now"), meta = Put(File.ReadAllText(path + ".meta")), big = HindsightAssetHistory.Store.Put(new byte[256 << 20]);
            HindsightAssetHistory.Store.Flush();
            var history = new List<AssetChange>();
            for (int i = 0; i < count; i++) history.Add(To(NewGuid(), Folder + "/N" + i + ".hsown", big, meta));
            Restore(() => history, To(guid, path, Put("then"), meta));
            var watch = System.Diagnostics.Stopwatch.StartNew();
            HindsightRecordedAssets.Flush(); // what quitting and a recompile wait for
            Assert.Less(watch.ElapsedMilliseconds, 3000);
        }

        // The .meta there stays or is made complete by the import: that is no edit, so closing brings the file back.
        [TestCase("")] [TestCase(null)] [TestCase("short")]
        public void APreviewPutsTheFileBackWhateverItsMetaWas(string named)
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta"), shown;
            var change = new AssetChange { guid = guid, path = path, before = Put("other"), after = Put("now"), metaBefore = named == "short" ? Put("fileFormatVersion: 2\nguid: " + guid + "\n") : named, metaAfter = Put(meta) };
            foreach (string own in new[] { meta, "fileFormatVersion: 2\nguid: " + guid + "\n" }) HindsightRecordedAssets.Add(path, Encoding.UTF8.GetBytes("other"), Encoding.UTF8.GetBytes(own));
            try
            {
                HindsightAssetHistory.Walk(new[] { change }, false, 1);
                HindsightAssetHistory.ShowWalked(false);
                shown = File.ReadAllText(path);
                HindsightAssetHistory.Walk(new[] { change }, false, 1);
                HindsightAssetHistory.ShowWalked(false);
            }
            finally { HindsightAssetHistory.ShowLive(); }
            Assert.AreEqual(("other", "now", meta), (shown, File.ReadAllText(path), File.ReadAllText(path + ".meta")));
        }

        [Test]
        public void QuittingDoesNotWaitForTheRestOfTheHistory()
        {
            answer = 2;
            string path = Folder + "/A.hsown", guid = Asset(path, "now"), meta = Put(File.ReadAllText(path + ".meta"));
            var late = Task.Run(() => { System.Threading.Thread.Sleep(5000); return new List<AssetChange>(); });
            Restore(() => late, To(guid, path, Put("then"), meta));
            var watch = System.Diagnostics.Stopwatch.StartNew();
            HindsightRecordedAssets.Stop();
            Assert.Less(watch.ElapsedMilliseconds, 2000);
            HindsightRecordedAssets.Forget();
            Restore(To(guid, path, Put("now"), meta));
            Restore(To(guid, path, Put("then"), meta));
            Assert.AreEqual(1, asked.Count, "the version the yes was for is noted");
        }

        [Test]
        public void CharactersThatCantBeSeenAreWrittenOut()
            => Assert.AreEqual("a<U+202E>b<U+200B>c<U+E0041>\n<U+0009>d", HindsightAssetHistory.Shown("a\u202Eb\u200Bc\U000E0041\n\td"));

        [Test]
        public void OnlyPicturesAndSoundsAreWrittenBackUnasked()
        {
            LogAssert.ignoreFailingMessages = true;
            foreach (string name in new[] { "a.exe", "a.bat", "a.ps1", "a.sh", "a.py", "a.lnk", "noending", "a.srcaar", "AndroidManifest.xml", "a.txt", "a.json", "a.neverheardof", "a.shader" })
            {
                string path = Folder + "/" + name, guid = Asset(path, "now");
                asked.Clear();
                Restore(To(guid, path, Put("then " + name)));
                Assert.AreEqual((1, "now"), (asked.Count, File.ReadAllText(path)), name);
                SessionState.EraseBool("Hindsight.LeftScriptImported");
            }
            byte[] Meta(string importer) => Encoding.UTF8.GetBytes("fileFormatVersion: 2\nguid: " + NewGuid() + "\n" + importer + ":\n  userData: \n");
            Assert.IsFalse(HindsightRecordedAssets.Guards(Folder + "/a.png", Meta("TextureImporter")) || HindsightRecordedAssets.Guards(Folder + "/a.WAV", Meta("AudioImporter")));
            Assert.IsTrue(HindsightRecordedAssets.Guards(Folder + "/a.png", Meta("ModelImporter")) && HindsightRecordedAssets.Guards(Folder + "/a.png.x", Meta("TextureImporter")));
        }

        // ---- Every file, .meta and deletion passes one rule

        [Test]
        public void EverydayWorkOnThisComputerNeverAsks([Values("a.png", "a.wav", "a.mat", "a.prefab", "a.txt")] string name)
        {
            LogAssert.ignoreFailingMessages = true; // Unity can't read these as a picture or a sound
            // Unity renames a material or prefab only if it can read it, and a prefab's ids can't be small.
            string Text(string value) => name.EndsWith(".mat") ? Yaml + "--- !u!21 &2100000\nMaterial:\n  m_Name: " + value + "\n"
                : name.EndsWith(".prefab") ? Yaml + "--- !u!1 &4611686018427387905\nGameObject:\n  m_Component:\n  - component: {fileID: 4611686018427387909}\n  m_Name: " + value + "\n--- !u!4 &4611686018427387909\nTransform:\n  m_GameObject: {fileID: 4611686018427387905}\n" : value;
            string path = Folder + "/" + name, renamed = Folder + "/renamed " + name, moved = Folder + "/Sub/" + name, guid = Asset(path, Text("one")), one = Put(Text("one"));
            Record(guid, path);
            string meta = File.ReadAllText(path + ".meta");
            File.WriteAllText(path + ".meta", meta.Replace("userData: ", "userData: mine"));
            Asset(path, Text("two"));
            Record(guid, path);
            AssetDatabase.CreateFolder(Folder, "Sub");
            Assert.IsEmpty(AssetDatabase.MoveAsset(path, renamed));
            Assert.IsEmpty(AssetDatabase.MoveAsset(renamed, moved));
            HindsightRecordedAssets.Forget(); // a new session
            asked.Clear();
            Restore(To(guid, moved, one, Put(meta)));
            Assert.AreEqual(Text("one"), File.ReadAllText(moved));
            Record(guid, moved);
            Assert.IsTrue(AssetDatabase.DeleteAsset(moved));
            AssetChange step = HindsightAssetHistory.Collect().Find(c => c.guid == guid && c.after == "absent");
            Assert.IsNotNull(step, "the deletion is recorded");
            for (int i = 0; i < 2; i++)
            {
                Restore(To(guid, moved, step.before, step.metaBefore));
                Assert.IsTrue(File.Exists(moved), "back");
                HindsightRecordedAssets.Forget();
                Restore(step);
                Assert.IsFalse(File.Exists(moved), "gone again");
            }
            Assert.IsEmpty(asked);
        }

        [Test]
        public void ADeletionNotRecordedHereIsAskedAbout([Values("a.png", "a.mat", "a.prefab", "a.txt")] string name, [Values(0, 2)] int reply)
        {
            LogAssert.ignoreFailingMessages = true;
            string path = Folder + "/" + name;
            Record(Asset(path, "another asset that was here"), path);
            Assert.IsTrue(AssetDatabase.DeleteAsset(path)); // recorded, but of another asset
            HindsightAssetHistory.Collect();
            AssetDatabase.Refresh();
            File.WriteAllText(path + ".meta", "fileFormatVersion: 2\nguid: " + NewGuid() + "\n");
            string guid = Asset(path, "mine"), told = "";
            void Hear(string text, string stack, LogType type) { if (text.StartsWith("Hindsight")) told += text; }
            answer = reply;
            asked.Clear();
            Application.logMessageReceived += Hear;
            try { Restore(To(guid, path, "absent", "absent")); }
            finally { Application.logMessageReceived -= Hear; }
            Assert.AreEqual((1, reply == 0), (asked.Count, File.Exists(path)));
            Assert.AreEqual("delete " + path, asked[0]);
            if (reply == 0) StringAssert.Contains(path + " (this computer didn't record that it was deleted)", told);
        }

        // As a yes to a version does. Nothing is lost by it: the step with what was there brings it back.
        [Test]
        public void AYesToADeletionCountsForThatAssetAtThatPlace([Values("a.mat", "a.txt")] string name)
        {
            LogAssert.ignoreFailingMessages = true;
            string path = Folder + "/" + name, guid = Asset(path, "mine"), meta = File.ReadAllText(path + ".meta");
            HindsightAssetHistory.Collect();
            answer = 2;
            asked.Clear();
            Restore(To(guid, path, "absent", "absent"));
            Assert.AreEqual((1, false), (asked.Count, File.Exists(path)), "asked, deleted");
            File.WriteAllText(path + ".meta", meta);
            File.WriteAllText(path, "new work");
            AssetDatabase.Refresh();
            AssetChange step = HindsightAssetHistory.Collect().Find(c => c.guid == guid);
            Assert.IsNotNull(step, "the same asset is back, and recorded");
            Restore(To(guid, path, "absent", "absent"));
            Assert.AreEqual((1, false), (asked.Count, File.Exists(path)), "deleted again without a second question");
            Restore(To(guid, path, step.after, step.metaAfter));
            Assert.AreEqual((1, "new work"), (asked.Count, File.ReadAllText(path)), "its content comes back");
        }

        [Test]
        public void ADeletionNotRecordedHereIsLeftByUndoAndAPreview()
        {
            LogAssert.ignoreFailingMessages = true;
            string path = Folder + "/a.png", guid = Asset(path, "mine");
            HindsightAssetHistory.Restore(new Dictionary<string, AssetChange> { [guid] = To(guid, path, "absent", "absent") }, false);
            Assert.IsTrue(File.Exists(path), "Undo");
            HindsightAssetHistory.Walk(new[] { new AssetChange { guid = guid, path = path, before = "absent", metaBefore = "absent", after = "absent", metaAfter = "absent" } }, false, 1);
            try { HindsightAssetHistory.ShowWalked(false); Assert.IsTrue(File.Exists(path), "preview"); }
            finally { HindsightAssetHistory.ShowLive(); }
            Assert.IsEmpty(asked);
        }

        [Test]
        public void APicturesImportSettingsNotRecordedHereAreAskedAboutAndItsPixelsAreNot()
        {
            LogAssert.ignoreFailingMessages = true;
            string path = Folder + "/a.png", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta");
            Restore(To(guid, path, Put("then")));
            Assert.AreEqual((0, "then"), (asked.Count, File.ReadAllText(path)));
            Restore(To(guid, path, Put("later"), Put(meta.Replace("userData: ", "userData: theirs"))));
            Assert.AreEqual((1, "then", meta), (asked.Count, File.ReadAllText(path), File.ReadAllText(path + ".meta")));
        }

        [TestCase("a.txt", "a.json")] [TestCase("a.txt", "a.bat")] [TestCase("a.txt", "a.mat")]
        public void AVersionOfAnotherKindIsAskedAbout(string was, string name)
        {
            LogAssert.ignoreFailingMessages = true;
            string old = Folder + "/" + was, path = Folder + "/" + name, guid = Asset(old, "then"), then = Put("then");
            Record(guid, old);
            Assert.IsEmpty(AssetDatabase.MoveAsset(old, path));
            Asset(path, "now");
            asked.Clear();
            Restore(To(guid, path, then));
            Assert.AreEqual((1, "now"), (asked.Count, File.ReadAllText(path)));
        }

        [TestCase("a.gradle", "mainTemplate.gradle", false)] [TestCase("a.properties", "gradleTemplate.properties", false)]
        [TestCase("a.xml", "AndroidManifest.XML", false)] [TestCase("StreamingAssets/a.java", "a.java", false)] [TestCase("a.js", "WebGLTemplates/Mine/a.js", false)]
        [TestCase("a.txt", "Sub/b.TXT", true)] [TestCase("StreamingAssets/a.json", "StreamingAssets/Sub/a.json", true)]
        public void OnlyAFileUnityReadsAsBeforeKeepsItsVersions(string from, string to, bool keeps)
        {
            byte[] file = Encoding.UTF8.GetBytes("then"), meta = Encoding.UTF8.GetBytes("meta");
            HindsightRecordedAssets.AddNow(new List<string> { HindsightRecordedAssets.Line("Assets/" + from, file, meta) });
            HindsightRecordedAssets.Moved("Assets/" + from, "Assets/" + to);
            Assert.AreEqual((true, keeps), (HindsightRecordedAssets.Has("Assets/" + from, file, meta), HindsightRecordedAssets.Has("Assets/" + to, file, meta)));
        }

        [Test]
        public void ClosingAPreviewPutsBackWhatWasRenamedToAnotherKindMeanwhile()
        {
            LogAssert.ignoreFailingMessages = true;
            string old = Folder + "/a.txt", path = Folder + "/a.json", guid = Asset(old, "then"), then = Put("then"), meta;
            Record(guid, old);
            meta = Put(File.ReadAllText(old + ".meta"));
            Asset(old, "mine");
            HindsightAssetHistory.Walk(new[] { new AssetChange { guid = guid, path = old, before = then, metaBefore = meta, after = Put("mine"), metaAfter = meta } }, false, 1);
            try
            {
                HindsightAssetHistory.ShowWalked(false);
                Assert.AreEqual("then", File.ReadAllText(old));
                Assert.IsEmpty(AssetDatabase.MoveAsset(old, path));
            }
            finally { HindsightAssetHistory.ShowLive(); }
            Assert.AreEqual("mine", File.ReadAllText(path));
        }

        // 1,500 do Unity no harm, so this can fail without ending it.
        [Test]
        public void AMetaWithVeryManyThingsInsideEachOtherIsLeftAlsoAfterAYes([Values("[", "{a: ", "[ ']', ", "- ", "? ")] string opens, [Values("a.png", "a.txt")] string name)
        {
            LogAssert.ignoreFailingMessages = true;
            string path = Folder + "/" + name, guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta"), deep = meta.TrimEnd() + "\n  hs:\n    " + string.Concat(Enumerable.Repeat(opens, 1500)) + "\n";
            HindsightRecordedAssets.Add(path, Encoding.UTF8.GetBytes("then"), Encoding.UTF8.GetBytes(deep));
            answer = 2;
            Restore(To(guid, path, Put("then"), Put(deep)));
            Assert.AreEqual(("now", meta), (File.ReadAllText(path), File.ReadAllText(path + ".meta")));
            string sprites = meta.TrimEnd() + "\n" + string.Concat(Enumerable.Repeat("  - pivot: {x: 0, y: 0}\n    name: 'a[0'\n    outline: []\n", 900));
            Assert.IsTrue(HindsightRecordedAssets.IsMetaOf(Encoding.UTF8.GetBytes(sprites), guid), "many sprites");
        }

        [Test]
        public void WithoutAUserFolderNoListIsReadOrWritten()
        {
            Assert.AreEqual("", HindsightRecordedAssets.Under(""), "the system names no folder");
            HindsightRecordedAssets.Folder = "";
            string path = Folder + "/a.txt", guid = Asset(path, "now");
            try
            {
                File.WriteAllText("recorded-assets.txt", HindsightRecordedAssets.Line(path, Encoding.UTF8.GetBytes("then"), File.ReadAllBytes(path + ".meta")) + "\n");
                long size = new FileInfo("recorded-assets.txt").Length;
                Restore(To(guid, path, Put("then")));
                HindsightRecordedAssets.Flush();
                Assert.AreEqual((1, "now", size), (asked.Count, File.ReadAllText(path), new FileInfo("recorded-assets.txt").Length));
            }
            finally { File.Delete("recorded-assets.txt"); }
        }

        [Test]
        public void WorkingAloneNeverAsks([Values("a.txt", "a.exe", "noending", "a.json", "a.neverheardof", "a.gradle")] string name, [Values(false, true)] bool deleted)
        {
            string path = Folder + "/" + name, guid = Asset(path, "one"), one = AssetBlobStore.Hash(File.ReadAllBytes(path));
            Record(guid, path);
            File.WriteAllText(path, "two");
            AssetDatabase.ImportAsset(path);
            Record(guid, path);
            if (deleted)
            {
                // Deleted and undone: only a step like this has a version without the file (a new asset's step has none before it).
                Assert.IsTrue(AssetDatabase.DeleteAsset(path));
                AssetChange step = HindsightAssetHistory.Collect().Find(c => c.path == path && c.after == "absent"); // not A.txt of the test before: the same GUID
                Assert.IsNotNull(step, "the deletion is recorded");
                Restore(To(guid, path, step.before, step.metaBefore));
                Assert.AreEqual("two", File.ReadAllText(path));
            }
            HindsightRecordedAssets.Forget();
            asked.Clear();
            Restore(deleted ? To(guid, path, "absent", "absent") : To(guid, path, one));
            Assert.AreEqual((0, !deleted), (asked.Count, File.Exists(path)));
            if (!deleted) Assert.AreEqual("one", File.ReadAllText(path));
        }

        [Test]
        public void AJumpDoesNotStartWhileTheVersionOfNowIsStillBeingWritten()
        {
            string path = Folder + "/A.txt", now = "now " + NewGuid(), hash = AssetBlobStore.Hash(Encoding.UTF8.GetBytes(now)), folder = Path.Combine(HindsightAssetHistory.Store.Root, hash.Substring(0, 2));
            TimeSpan most = HindsightAssetHistory.MostStoring;
            answer = 2;
            try
            {
                HindsightAssetHistory.MostStoring = TimeSpan.FromMilliseconds(50);
                Directory.CreateDirectory(folder);
                string guid;
                using (new FileStream(Path.Combine(folder, hash + ".tmp"), FileMode.Create, FileAccess.Write, FileShare.None)) // it can't be written yet
                {
                    guid = Asset(path, now);
                    LogAssert.Expect(LogType.Warning, new Regex("is still being written"));
                    Restore(To(guid, path, Put("then")));
                    Assert.AreEqual((0, now), (asked.Count, File.ReadAllText(path)), "the jump doesn't start");
                }
                HindsightAssetHistory.Store.Flush();
                Assert.IsTrue(HindsightAssetHistory.Store.Holds(hash), "the writing went on");
                HindsightAssetHistory.MostStoring = most;
                Restore(To(guid, path, Put("then")));
                Assert.AreEqual("then", File.ReadAllText(path), "the next jump");
            }
            finally { HindsightAssetHistory.MostStoring = most; }
        }

        [Test]
        public void AnIdInCapitalsMakesNoSecondFile()
        {
            string a = Folder + "/A.txt", b = Folder + "/B.txt", guid = Asset(a, "mine"), meta = File.ReadAllText(a + ".meta");
            answer = 2;
            Restore(To(guid.ToUpperInvariant(), b, Put("theirs"), Put(meta)));
            Assert.IsFalse(File.Exists(b));
        }

        [TestCase("a|b.txt")] [TestCase("a<b>.txt")] [TestCase("a\"b.txt")] [TestCase("../../a.txt")]
        public void ANameThatCannotBeUsedLeavesTheOthersGoingOn(string name)
        {
            string good = Folder + "/Good.txt", guid = Asset(good, "now");
            answer = 2;
            Restore(To(NewGuid(), Folder + "/" + name, Put("x")), To(guid, good, Put("then")));
            Assert.AreEqual("then", File.ReadAllText(good));
        }

        [Test]
        public void AMetaThatUnpacksToVeryMuchIsLeftSoon()
        {
            string path = Folder + "/A.txt", good = Folder + "/Good.txt", guid = Asset(path, "now"), other = Asset(good, "now");
            var text = new StringBuilder("fileFormatVersion: 2\nguid: " + guid + "\n");
            for (int i = 0; i < 6000000; i++) text.Append("ab:\n");
            string big = Put(text.ToString()), many = Put(text.ToString(0, 9000000));
            HindsightAssetHistory.Store.Flush();
            answer = 2;
            var watch = System.Diagnostics.Stopwatch.StartNew();
            Restore(To(guid, path, Put("then"), big), To(other, good, Put("then")));
            Restore(To(guid, path, Put("then"), many));
            Assert.Less(watch.ElapsedMilliseconds, 3000);
            Assert.AreEqual(("now", "then"), (File.ReadAllText(path), File.ReadAllText(good)));
        }

        [Test]
        public void WhatTheTimeLimitLeavesIsWrittenTheNextTime()
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), then = Put("then");
            TimeSpan most = HindsightAssetHistory.MostReading;
            answer = 2;
            HindsightAssetHistory.MostReading = TimeSpan.FromTicks(-1);
            try { Restore(To(guid, path, then)); }
            finally { HindsightAssetHistory.MostReading = most; }
            Assert.AreEqual("now", File.ReadAllText(path));
            Restore(To(guid, path, then));
            Assert.AreEqual("then", File.ReadAllText(path));
        }

        [TestCase(' ')] [TestCase('\u3164')] [TestCase('\u2800')] [TestCase('\u00a0')] [TestCase('x')]
        public void TheEndOfALongNameIsInSight(char filler)
        {
            string shown = HindsightAssetHistory.ShownPath(Folder + "/stone.png" + new string(filler, 120) + "x\n.gradle");
            Assert.IsTrue(shown.EndsWith(".gradle") && shown.Length <= 100 && (filler == 'x' || shown.IndexOf(new string(filler, 2), StringComparison.Ordinal) < 0) && shown.IndexOf('\n') < 0, shown);
        }

        [Test]
        public void AVersionGoneDuringTheQuestionLeavesOnlyThatAsset()
        {
            string path = Folder + "/A.gradle", good = Folder + "/B.gradle", guid = Asset(path, "now"), other = Asset(good, "now"), meta = Put(File.ReadAllText(path + ".meta") + "\n");
            HindsightAssetHistory.Store.Flush();
            HindsightAssetHistory.Ask = files => { File.Delete(Path.Combine(HindsightAssetHistory.Store.Root, meta.Substring(0, 2), meta)); return 2; };
            Restore(To(guid, path, Put("then"), meta), To(other, good, Put("then")));
            Assert.AreEqual(("now", "then"), (File.ReadAllText(path), File.ReadAllText(good)));
        }

        // ---- Versions this computer didn't record

        [TestCase(".gradle", 0, "now")] [TestCase(".gradle", 1, "now")] [TestCase(".gradle", 2, "then")] [TestCase(".xex", 0, "now")] [TestCase(".nro", 0, "now")] [TestCase(".storyboard", 0, "now")]
        public void AnotherComputersVersionIsWrittenOnlyAfterAYes(string kind, int reply, string expected)
        {
            answer = reply;
            string path = Folder + "/A" + kind, guid = Asset(path, "now"), other = Folder + "/B" + kind, otherGuid = Asset(other, "now"), text = Folder + "/C.txt", textGuid = Asset(text, "now");
            AssetChange[] steps = { To(guid, path, Put("then")), To(otherGuid, other, Put("then")), To(textGuid, text, Put("then")) };
            HindsightRecordedAssets.Add(text, Encoding.UTF8.GetBytes("then"), File.ReadAllBytes(text + ".meta")); // C is this computer's own
            Restore(steps);
            Assert.AreEqual(expected, File.ReadAllText(path));
            Assert.AreEqual(expected, File.ReadAllText(other));
            Assert.AreEqual(reply == 1 ? "now" : "then", File.ReadAllText(text), "Cancel stops all of it, Leave only those files");
            Assert.AreEqual(1, asked.Count, "one question for both");
            StringAssert.Contains(path, asked[0]);
            StringAssert.DoesNotContain(text, asked[0]);
        }

        // The question's own window, for many files; -1 closes it without an answer. Which key or button gives which answer is tried by hand.
        [TestCase(0, "now", "then")] [TestCase(1, "now", "now")] [TestCase(2, "then", "then")] [TestCase(-1, "now", "now")]
        public void TheWindowsAnswerIsWhatTheJumpDoes(int given, string unknown, string own)
        {
            const System.Reflection.BindingFlags Its = System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance;
            HindsightAssetHistory.Ask = files =>
            {
                var window = ScriptableObject.CreateInstance<HindsightWriteBackWindow>();
                try { if (given >= 0) typeof(HindsightWriteBackWindow).GetMethod("Answer", Its).Invoke(window, new object[] { given }); }
                catch (System.Reflection.TargetInvocationException) { } // Answer ends by throwing, which leaves OnGUI
                int answered = (int)typeof(HindsightWriteBackWindow).GetField("answer", Its).GetValue(window);
                if (window) UnityEngine.Object.DestroyImmediate(window);
                return answered;
            };
            string path = Folder + "/A.gradle", guid = Asset(path, "now"), text = Folder + "/C.txt", textGuid = Asset(text, "now");
            AssetChange[] steps = { To(guid, path, Put("then")), To(textGuid, text, Put("then")) };
            HindsightRecordedAssets.Add(text, Encoding.UTF8.GetBytes("then"), File.ReadAllBytes(text + ".meta")); // this computer's own
            Restore(steps);
            Assert.AreEqual(unknown, File.ReadAllText(path));
            Assert.AreEqual(own, File.ReadAllText(text));
        }

        [Test]
        public void UndoAndAFailedJumpNeverAsk()
        {
            string path = Folder + "/A.gradle", guid = Asset(path, "now");
            HindsightAssetHistory.Restore(new Dictionary<string, AssetChange> { [guid] = To(guid, path, Put("then")) }, false);
            Assert.AreEqual("now", File.ReadAllText(path));
            Assert.IsEmpty(asked);
        }

        [Test]
        public void AVersionRecordedHereNeedsNoQuestionAlsoAfterARename()
        {
            string path = Folder + "/A.sh", moved = Folder + "/B.sh", guid = Asset(path, "then"), then = Put("then");
            Record(guid, path);
            Asset(path, "now");
            HindsightRecordedAssets.Forget(); // a new session
            Restore(To(guid, path, then));
            Assert.AreEqual("then", File.ReadAllText(path));
            Assert.IsEmpty(AssetDatabase.MoveAsset(path, moved));
            Asset(moved, "now");
            Restore(To(guid, moved, then));
            Assert.AreEqual("then", File.ReadAllText(moved), "renamed");
            Assert.IsEmpty(asked);
            string other = Folder + "/C.sh", otherGuid = Asset(other, "now");
            Restore(To(otherGuid, other, then));
            Assert.AreEqual("now", File.ReadAllText(other), "the same bytes at another path");
            Assert.AreEqual(1, asked.Count);
        }

        // Only a size or date that changed is read again: an edit is still seen.
        [TestCase(".dat")] [TestCase(".gradle")]
        public void ABigAssetAJumpWroteIsReadAgainOnlyWhenItsSizeOrDateChanged(string kind)
        {
            answer = 2;
            string path = Folder + "/Big" + kind, guid = Asset(path, "now"), two = Put(new string('2', 2 << 20)), other = new string('3', 2 << 20);
            Restore(To(guid, path, two));
            Assert.AreEqual('2', File.ReadAllText(path)[0]);
            DateTime written = File.GetLastWriteTimeUtc(path);
            File.WriteAllText(path, other); // only reading it can show this
            File.SetLastWriteTimeUtc(path, written);
            Restore(To(guid, path, two));
            Assert.AreEqual('3', File.ReadAllText(path)[0], "the same size and date: not read again, so nothing to write");
            File.SetLastWriteTimeUtc(path, written.AddMinutes(1));
            Restore(To(guid, path, two));
            Assert.AreEqual('2', File.ReadAllText(path)[0], "another date: read again");
        }

        [Test]
        public void AnEditToAGuardedAssetIsReadAgain()
        {
            string path = Folder + "/A.gradle", guid = Asset(path, "one");
            Record(guid, path);
            Asset(path, "two");
            File.SetLastWriteTimeUtc(path, DateTime.UtcNow.AddSeconds(5));
            Record(guid, path);
            Restore(To(guid, path, Put("one")));
            Restore(To(guid, path, Put("two")));
            Assert.AreEqual("two", File.ReadAllText(path));
            Assert.IsEmpty(asked, "both were read here");
        }

        // ---- Links

        // Outside the project or onto another asset: a yes doesn't allow it, and there is no question about what is never written.
        [TestCase("theirs", true)] [TestCase("absent", true)] [TestCase("theirs", false)]
        [Platform(Include = "Win")]
        public void AFileBehindALinkIsNeverWritten(string version, bool outOfTheProject)
        {
            string target = outOfTheProject ? Outside() : Path.GetFullPath(Folder + "/Real"), path = Folder + "/Link/Name.txt", other = Folder + "/B.txt", otherGuid = Asset(other, "now");
            Directory.CreateDirectory(target);
            if (outOfTheProject) File.WriteAllText(target + "/Name.txt", "mine");
            Link(Folder + "/Link", target);
            string guid = outOfTheProject ? AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets) : NewGuid();
            Assert.IsNotEmpty(guid, "Unity imports through the link");
            string[] files = Directory.GetFiles(target);
            string before = string.Join("|", Array.ConvertAll(files, File.ReadAllText));
            answer = 2;
            LogAssert.Expect(LogType.Warning, new Regex(Regex.Escape(path) + ".*linked to another place"));
            Restore(version == "absent" ? To(guid, path, "absent", "absent") : To(guid, path, Put(version)), To(otherGuid, other, Put("then")));
            CollectionAssert.AreEqual(files, Directory.GetFiles(target));
            Assert.AreEqual(before, string.Join("|", Array.ConvertAll(files, File.ReadAllText)));
            Assert.AreEqual("then", File.ReadAllText(other), "the jump goes on");
            Assert.IsFalse(asked.Exists(files_ => files_.Contains("Name.txt")), "no question about it");
        }

        // A folder shared between projects is linked into Assets on purpose: work there isn't lost.
        [TestCase("the same place")] [TestCase("turned to another place")] [TestCase("another computer")]
        [Platform(Include = "Win")]
        public void AFolderLinkedOnPurposeTakesBackWhatWasRecordedThere(string now)
        {
            string target = Outside(), path = Folder + "/Link/Name.txt", made = Folder + "/Link/New.txt";
            File.WriteAllText(target + "/Name.txt", "one");
            Link(Folder + "/Link", target);
            string guid = AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets);
            Assert.IsNotEmpty(guid, "Unity imports through the link");
            HindsightAssetHistory.Collect();
            File.WriteAllText(path, "two");
            AssetDatabase.ImportAsset(path);
            HindsightAssetHistory.Collect();
            string madeGuid = Asset(made, "new"), madeMeta = File.ReadAllText(made + ".meta");
            HindsightAssetHistory.Collect();
            AssetDatabase.DeleteAsset(made); // only a deletion records "no file"; a new asset's first step names no version before it
            HindsightAssetHistory.Collect();
            Restore(To(madeGuid, made, Put("new"), Put(madeMeta)));
            Assert.IsTrue(File.Exists(target + "/New.txt"), "back to before it was deleted");
            HindsightRecordedAssets.Flush();
            if (now == "turned to another place")
            {
                string elsewhere = Outside();
                foreach (string file in Directory.GetFiles(target)) File.Copy(file, elsewhere + "/" + Path.GetFileName(file));
                Directory.Delete(Path.GetFullPath(Folder + "/Link")); // the link only
                Link(Folder + "/Link", target = elsewhere);
            }
            if (now == "another computer")
            {
                Directory.Delete(HindsightRecordedAssets.Folder, true);
                HindsightRecordedAssets.Forget();
            }
            var named = new List<string>();
            Application.LogCallback hear = (text, stack, type) => { if (text.Contains("linked to another place")) named.Add(text); };
            Application.logMessageReceived += hear;
            answer = 2;
            try { Restore(To(guid, path, Put("one"))); }
            finally { Application.logMessageReceived -= hear; }
            bool same = now == "the same place";
            Assert.AreEqual(same ? "one" : "two", File.ReadAllText(target + "/Name.txt"), "back");
            Assert.AreEqual(same ? 0 : 1, named.Count, "named once");
            Restore(To(guid, path, Put("two")));
            Assert.AreEqual("two", File.ReadAllText(target + "/Name.txt"), "forward");
            Restore(To(madeGuid, made, "absent", "absent"));
            Assert.AreEqual(!same, File.Exists(target + "/New.txt"), "forward to after it was deleted");
            Restore(To(madeGuid, made, Put("new"), Put(madeMeta)));
            Assert.AreEqual("new", File.ReadAllText(target + "/New.txt"), "and back");
            Assert.AreEqual(0, asked.Count, "no question");
        }

        [Test]
        [Platform(Include = "Win")]
        public void ALinkMadeWhileTheQuestionIsOpenIsNotWrittenThrough()
        {
            string target = Outside(), path = Folder + "/Link/Name.gradle";
            HindsightAssetHistory.Ask = files => { Link(Folder + "/Link", target); return 2; };
            LogAssert.Expect(LogType.Warning, new Regex("linked to another place"));
            Restore(To(NewGuid(), path, Put("theirs")));
            Assert.IsTrue(Directory.Exists(Folder + "/Link"), "the link was made");
            Assert.IsEmpty(Directory.GetFiles(target));
        }

        // A hard link: two names of one file, so a write to one changes the other.
        [TestCase("")] [TestCase(".meta")]
        [Platform(Include = "Win")]
        public void AFileWithASecondNameIsNotWritten(string half)
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta"), second = Path.GetFullPath("Temp/hs-" + NewGuid());
            using (var made = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe", "/c mklink /H \"" + second + "\" \"" + Path.GetFullPath(path + half) + "\"") { UseShellExecute = false, CreateNoWindow = true }))
                made.WaitForExit();
            Assert.IsTrue(File.Exists(second), "the second name was made");
            try
            {
                answer = 2;
                LogAssert.Expect(LogType.Warning, new Regex("linked to another place"));
                Restore(To(guid, path, Put("then")));
                Assert.AreEqual(half == "" ? "now" : meta, File.ReadAllText(second), "the other name");
                Assert.AreEqual("now", File.ReadAllText(path));
                Assert.AreEqual(0, asked.Count);
            }
            finally { File.Delete(second); }
            Restore(To(guid, path, Put("then")));
            Assert.AreEqual("then", File.ReadAllText(path), "one name again: written");
        }

        // ---- An asset and its .meta: both or neither, and the others go on

        [Test]
        public void AMissingVersionLeavesTheMetaAsItIs()
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta");
            Restore(To(guid, path, Missing, Put(meta + " # older\n")));
            Assert.AreEqual(meta, File.ReadAllText(path + ".meta"), ".meta");
            Assert.AreEqual("now", File.ReadAllText(path), "file");
        }

        [TestCase("")] [TestCase(".meta")]
        [Platform(Include = "Win")]
        public void ALockedHalfLeavesBothAndTheOthersGoOn(string locked)
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta"), other = Folder + "/B.txt", otherGuid = Asset(other, "now");
            answer = 2;
            using (new FileStream(path + locked, FileMode.Open, FileAccess.Read, FileShare.Read))
                Assert.DoesNotThrow(() => Restore(To(guid, path, Put("then"), Put(meta + " # older\n")), To(otherGuid, other, Put("then"))));
            Assert.AreEqual(meta, File.ReadAllText(path + ".meta"), ".meta");
            Assert.AreEqual("now", File.ReadAllText(path), "file");
            Assert.AreEqual("then", File.ReadAllText(other), "the other asset");
        }

        [TestCase("Missing.txt", Missing)] [TestCase("a*b.txt", null)]
        [Platform(Include = "Win")]
        public void OneFailedAssetDoesNotStopTheRest(string name, string hash)
        {
            string path = Folder + "/B.txt", guid = Asset(path, "now");
            answer = 2;
            Assert.DoesNotThrow(() => Restore(To(NewGuid(), Folder + "/" + name, hash ?? Put("text")), To(guid, path, Put("then"))));
            Assert.AreEqual("then", File.ReadAllText(path), "the other asset");
        }

        // A .meta can choose an importer that the project or a package brings, for any kind of file.
        [TestCase("ScriptedImporter:\n  script: {fileID: 11500000}\n", 1)]
        [TestCase("\"Scripted\\x49mporter\":\n  script: {fileID: 11500000}\n", 0)] // not how Unity writes it: refused, a yes can't allow it
        public void AMetaThatChoosesAnImporterIsAskedAbout(string importer, int questions)
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta");
            Restore(To(guid, path, Put("then"), Put("fileFormatVersion: 2\nguid: " + guid + "\n" + importer)));
            Assert.AreEqual(questions, asked.Count, "asked");
            Assert.AreEqual(("now", meta), (File.ReadAllText(path), File.ReadAllText(path + ".meta")), "left");
        }

        // ---- One question for all versions of the assets that a script's importer reads

        [Test]
        public void AYesIsForEveryVersionOfScriptImportedAssetsInTheHistory()
        {
            answer = 2;
            string path = Folder + "/A.hlsl", guid = Asset(path, "now"), gradle = Folder + "/B.gradle", gradleGuid = Asset(gradle, "now");
            AssetChange one = ScriptImported(guid, path, "one"), two = ScriptImported(guid, path, "two"), later = ScriptImported(guid, path, "later"), other = To(gradleGuid, gradle, Put("then"), Put(File.ReadAllText(gradle + ".meta")));
            Restore(() => new[] { one, two, other }, one);
            Assert.AreEqual(("one", 1), (File.ReadAllText(path), asked.Count), "asked once");
            answer = 0;
            Restore(two);
            Assert.AreEqual(("two", 1), (File.ReadAllText(path), asked.Count), "the yes was for this version too");
            Restore(other);
            Assert.AreEqual(("now", 2), (File.ReadAllText(gradle), asked.Count), "a .gradle is always asked about");
            HindsightRecordedAssets.Forget(); // a new session
            Restore(one);
            Assert.AreEqual(("one", 2), (File.ReadAllText(path), asked.Count), "the yes stays");
            Restore(later);
            Assert.AreEqual(("one", 3), (File.ReadAllText(path), asked.Count), "a version that came into the history after the yes");
        }

        [Test]
        public void AYesIsAlsoForTheFilesOfScenesNotOpenedYet()
        {
            answer = 2;
            string scene = NewGuid(), journals = Outside(), path = Folder + "/A.hlsl", guid = Asset(path, "now"), file = Path.GetFullPath(Folder + "/Other.hindsight");
            AssetChange one = ScriptImported(guid, path, "one"), two = ScriptImported(guid, path, "two");
            using (var writer = new EngineStepWriter(Path.Combine(journals, "a.journal"), null, null, id => file))
            {
                writer.Baseline(scene, HindsightFileTests.Grid(1));
                SceneStep step = JournalTests.Move(scene, "o0", 1);
                step.Assets.Add(two);
                writer.Write(step);
                writer.Saved(scene);
            }
            Assert.IsTrue(File.Exists(file), "the scene's history file");
            using (var writer = new EngineStepWriter(Path.Combine(journals, "b.journal"), null, null, id => null)) Restore(() => writer.AllAssets(), one);
            answer = 0;
            Restore(two);
            Assert.AreEqual(("two", 1), (File.ReadAllText(path), asked.Count));
        }

        [Test]
        public void AYesDoesNotWaitForTheRestOfTheHistory()
        {
            answer = 2;
            string path = Folder + "/A.hlsl", renamed = Folder + "/C.hlsl", guid = Asset(path, "now");
            AssetChange one = ScriptImported(guid, path, "one"), two = ScriptImported(guid, path, "two");
            using (var read = new ManualResetEventSlim())
            {
                // Every worker is busy when the yes comes: the jump needs none of them.
                HindsightAssetHistory.Ask = files =>
                {
                    asked.Add(files);
                    for (int i = 0; i < 1000; i++) // with a limit: asked after `read` is gone, no worker stays busy
                    {
                        var running = new ManualResetEventSlim();
                        Task.Run(() => { running.Set(); read.Wait(20000); });
                        if (!running.Wait(200)) break;
                    }
                    return answer;
                };
                Task<List<AssetChange>> history = Task.Run(() => { read.Wait(20000); return new List<AssetChange> { one, two }; });
                Restore(() => history, one);
                Assert.IsFalse(history.IsCompleted, "the jump waited for it");
                Assert.AreEqual(("one", 1), (File.ReadAllText(path), asked.Count));
                read.Set();
                Assert.IsTrue(history.Wait(20000));
            }
            Assert.AreEqual("", AssetDatabase.MoveAsset(path, renamed)); // before the rest was added
            answer = 0;
            Restore(two);
            Assert.AreEqual(("two", 1), (File.ReadAllText(renamed), asked.Count), "the yes was for this version too, where the asset is now");
        }

        [Test]
        public void AJumpAlwaysEnds([Values("never answers", "fails", "is disposed")] string reader)
        {
            answer = 2;
            string path = Folder + "/A.hlsl", guid = Asset(path, "now");
            AssetChange one = ScriptImported(guid, path, "one"), two = ScriptImported(guid, path, "two");
            var gone = new ManualResetEventSlim();
            gone.Dispose();
            Task<List<AssetChange>> history = Task.Run(() =>
            {
                if (reader == "fails") throw new InvalidOperationException("planted");
                if (reader == "is disposed") gone.Wait();
                Thread.Sleep(30000); // far longer than a jump may take
                return new List<AssetChange> { one, two };
            });
            var watch = System.Diagnostics.Stopwatch.StartNew();
            Restore(() => history, one);
            Assert.AreEqual(("one", 1), (File.ReadAllText(path), asked.Count));
            if (reader != "never answers") LogAssert.Expect(LogType.Exception, new Regex(reader == "fails" ? "planted" : "disposed"));
            Restore(two);
            Assert.AreEqual(("two", 2), (File.ReadAllText(path), asked.Count), "asked about, since the rest isn't there");
            Assert.Less(watch.Elapsed.TotalSeconds, 10);
            watch.Restart();
            for (int i = 0; i < 5; i++) Restore(i % 2 == 0 ? one : two);
            Assert.Less(watch.Elapsed.TotalSeconds, 5, "waited for once, not in every jump");
        }

        [Test]
        public void AHistoryThatCannotBeReadAfterAYesIsAskedAboutAgain()
        {
            answer = 2;
            string path = Folder + "/A.hlsl", guid = Asset(path, "now");
            AssetChange one = ScriptImported(guid, path, "one"), two = ScriptImported(guid, path, "two");
            Restore(() => Task.FromException<List<AssetChange>>(new InvalidOperationException("planted")), one);
            LogAssert.Expect(LogType.Exception, new Regex("planted"));
            HindsightRecordedAssets.Flush();
            Assert.AreEqual(("one", 1), (File.ReadAllText(path), asked.Count));
            answer = 0;
            Restore(two);
            Assert.AreEqual(("one", 2), (File.ReadAllText(path), asked.Count));
        }

        [Test]
        public void ASceneIsSavedWhileItsHistoryFileIsRead()
        {
            string scene = NewGuid(), file = Path.GetFullPath(Folder + "/Other.hindsight");
            using (var writer = new EngineStepWriter(Path.Combine(Outside(), "a.journal"), null, null, id => file))
            {
                writer.Baseline(scene, HindsightFileTests.Grid(1));
                writer.Write(JournalTests.Move(scene, "o0", 1));
                writer.Saved(scene);
                using (HindsightFile.Open(file))
                {
                    writer.Write(JournalTests.Move(scene, "o0", 2));
                    writer.Saved(scene);
                }
            }
            Assert.AreEqual(2, HindsightFile.Read(file).Steps.Count);
        }

        [Test]
        public void LeaveHoldsForScriptImportedAssetsUntilUnityStartsAgain()
        {
            string path = Folder + "/A.hlsl", guid = Asset(path, "now"), gradle = Folder + "/B.gradle", gradleGuid = Asset(gradle, "now");
            AssetChange one = ScriptImported(guid, path, "one"), two = ScriptImported(guid, path, "two"), other = To(gradleGuid, gradle, Put("then"));
            Restore(() => new[] { one, two }, one);
            Assert.AreEqual(("now", 1), (File.ReadAllText(path), asked.Count), "left");
            LogAssert.Expect(LogType.Warning, new Regex(Regex.Escape(path)));
            Restore(() => new[] { one, two }, two);
            Assert.AreEqual(("now", 1), (File.ReadAllText(path), asked.Count), "left and named, with no second question");
            Restore(two, other);
            Assert.AreEqual(("now", "now", 2), (File.ReadAllText(path), File.ReadAllText(gradle), asked.Count), "a .gradle is always asked about");
            StringAssert.Contains(gradle, asked[1]);
            StringAssert.DoesNotContain(path, asked[1]);
            HindsightRecordedAssets.Forget(); // a new session
            Restore(one);
            Assert.AreEqual(("now", 3), (File.ReadAllText(path), asked.Count), "asked again");
        }

        // ---- The hash of a version

        [Test]
        public void ABigFilesHashIsOfEveryByteAndNoOtherFileHasIt()
        {
            if (Path.DirectorySeparatorChar == '\\') Assert.IsTrue(HindsightRecordedAssets.SystemSha.Value, "Windows' own SHA-256");
            const int piece = 1 << 20;
            using (var sha = SHA256.Create())
                foreach (int length in new[] { 0, 1, piece - 1, piece, piece + 1, 3 * piece, 3 * piece + 5 })
                {
                    var bytes = new byte[length];
                    new System.Random(length).NextBytes(bytes);
                    var pieces = new List<byte>();
                    for (int i = 0; i < length; i += piece) pieces.AddRange(sha.ComputeHash(bytes, i, Math.Min(piece, length - i)));
                    string digest = HindsightRecordedAssets.Digest(bytes), plain = BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "");
                    Assert.AreEqual(length <= piece ? plain : "pieces " + BitConverter.ToString(sha.ComputeHash(pieces.ToArray())).Replace("-", ""), digest, "SHA-256 of " + length);
                    if (length > piece) Assert.AreNotEqual(digest, HindsightRecordedAssets.Digest(pieces.ToArray()), "the file of the pieces' hashes");
                    foreach (int at in new[] { 0, piece - 1, piece, 2 * piece, length - 1 })
                    {
                        if (at < 0 || at >= length) continue;
                        bytes[at] ^= 1;
                        Assert.AreNotEqual(digest, HindsightRecordedAssets.Digest(bytes), "byte " + at + " of " + length);
                        bytes[at] ^= 1;
                    }
                }
        }

        // Its hash is made off the main thread: a question about it waits for that, and so do a rename and a reload.
        [Test]
        public void ABigVersionIsOnTheListOnlyOnceItsHashIsKnown()
        {
            string path = Folder + "/A.sh", moved = Folder + "/B.sh";
            byte[] big = new byte[64 << 20], other = new byte[64 << 20], third = new byte[64 << 20];
            other[other.Length - 1] = 1;
            third[0] = 1;
            HindsightRecordedAssets.Add(path, big, null);
            Assert.IsFalse(HindsightRecordedAssets.Has(path, other, null), "one byte differs");
            Assert.IsTrue(HindsightRecordedAssets.Has(path, (byte[])big.Clone(), null), "added just now");
            HindsightRecordedAssets.Add(path, other, null);
            HindsightRecordedAssets.Moved(path, moved);
            Assert.IsTrue(HindsightRecordedAssets.Has(moved, (byte[])other.Clone(), null), "renamed while it was added");
            HindsightRecordedAssets.Add(path, third, null);
            HindsightRecordedAssets.Flush(); // before a reload or quit
            Assert.AreEqual(5, File.ReadAllLines(Path.Combine(HindsightRecordedAssets.Folder, "recorded-assets.txt")).Length, "two versions at two paths and the third");
        }

        // ---- The list of a closed preview's assets

        [Test]
        public void AClosedPreviewsListInTheProjectIsNotRead()
        {
            string inside = Path.Combine(HindsightAssetHistory.Store.Root, "live.json"), path = Folder + "/Closed.txt";
            string list = "{\"owner\":\"" + EditorPrefs.GetString("Hindsight.Owner") + "\",\"assets\":[{\"guid\":\"" + NewGuid() + "\",\"path\":\"" + path + "\",\"after\":\"" + Put("text") + "\",\"metaAfter\":\"\"}]}";
            HindsightRecordedAssets.Add(path, Encoding.UTF8.GetBytes("text"), null); // as the preview did
            Assert.IsFalse(File.Exists(inside), "no preview is open");
            try
            {
                File.WriteAllText(inside, list);
                HindsightAssetHistory.RecoverLive();
                Assert.IsFalse(File.Exists(path), "one that came with the project");
            }
            finally { File.Delete(inside); }
            Directory.CreateDirectory(HindsightRecordedAssets.Folder);
            File.WriteAllText(HindsightAssetHistory.LivePath, list);
            HindsightAssetHistory.RecoverLive();
            Assert.IsTrue(File.Exists(path), "this computer's own");
        }

        // A preview over a step whose asset isn't here, recorded here or not, is a look: nobody deleted the asset. When it comes
        // later, from version control for example, a jump to a step without it asks first.
        [TestCase("E.png", false)] [TestCase("E.prefab", false)] [TestCase("E.png", true)] [TestCase("E.prefab", true)]
        public void APreviewIsNoDeletion(string name, bool recorded)
        {
            LogAssert.ignoreFailingMessages = true; // neither is a real picture or prefab
            string path = Folder + "/" + name, id = NewGuid(), meta = MetaText(id);
            Assert.AreEqual(recorded, Preview(path, id, meta, recorded, out _, out _, out _), "shown in the preview");
            Assert.IsFalse(File.Exists(path), "gone again when the preview closes");
            Arrives(path, id, "%YAML 1.1\nmine", meta);
            answer = 0;
            Restore(To(id, path, "absent", "absent"));
            Assert.AreEqual(1, asked.Count, "asked");
            Assert.IsTrue(File.Exists(path), "left as answered");
        }

        // After a crash or reload in the middle of a preview: what the preview made goes, what came since stays.
        [TestCase(true)] [TestCase(false)]
        public void AfterACrashOnlyWhatThePreviewMadeIsDeleted(bool made)
        {
            LogAssert.ignoreFailingMessages = true;
            string path = Folder + "/" + NewGuid() + ".txt", id = NewGuid(), meta = MetaText(id);
            Assert.AreEqual(made, Preview(path, id, meta, made, out string list, out string shown, out string shownMeta));
            string other = NewGuid(); // one this session knows nothing of, as after a reload
            if (made) Arrives(path, id, shown, shownMeta);
            else { list = list.Replace(id, other); Arrives(path, id = other, "mine", MetaText(other)); }
            // Emptied as by a reload: what this session showed last would make the file look changed since.
            ((System.Collections.IDictionary)typeof(HindsightAssetHistory).GetField("known", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static).GetValue(null)).Clear();
            File.WriteAllText(HindsightAssetHistory.LivePath, list);
            HindsightAssetHistory.RecoverLive();
            Assert.AreEqual(!made, File.Exists(path));
        }

        private static string MetaText(string id) => "fileFormatVersion: 2\nguid: " + id + "\n";

        // Walks back over a step that deleted the asset, and closes the preview. True: the asset was there in between.
        private static bool Preview(string path, string id, string meta, bool recorded, out string list, out string shown, out string shownMeta)
        {
            const string Text = "%YAML 1.1\ntheirs";
            Directory.CreateDirectory(Folder);
            if (recorded) HindsightRecordedAssets.Add(path, Encoding.UTF8.GetBytes(Text), Encoding.UTF8.GetBytes(meta));
            HindsightAssetHistory.Walk(new[] { new AssetChange { guid = id, path = path, before = Put(Text), after = "absent", metaBefore = Put(meta), metaAfter = "absent" } }, false, 1);
            try
            {
                HindsightAssetHistory.ShowWalked(false);
                list = File.ReadAllText(HindsightAssetHistory.LivePath);
                bool there = File.Exists(path);
                shown = there ? File.ReadAllText(path) : null;
                shownMeta = there ? File.ReadAllText(path + ".meta") : null;
                return there;
            }
            finally { HindsightAssetHistory.ShowLive(); }
        }

        private static void Arrives(string path, string id, string text, string meta)
        {
            File.WriteAllText(path + ".meta", meta);
            File.WriteAllText(path, text);
            AssetDatabase.Refresh();
            Assert.AreEqual(id, AssetDatabase.AssetPathToGUID(path));
        }

        // An asset that could not be put back when its preview closed is put back later, never over a later edit.
        [TestCase("shown", "live")] [TestCase("edited", "edited")]
        public void AnAssetLeftBehindIsPutBackUnlessEdited(string onDisk, string expected)
        {
            // Its own name: Unity gives a deleted asset's GUID to the next one at its path, and what was known of it.
            string path = Folder + "/" + NewGuid() + ".txt", guid = Asset(path, onDisk), meta = HindsightAssetHistory.Store.Put(File.ReadAllBytes(path + ".meta"));
            HindsightRecordedAssets.Add(path, Encoding.UTF8.GetBytes("live"), File.ReadAllBytes(path + ".meta")); // as the preview did
            Directory.CreateDirectory(HindsightRecordedAssets.Folder);
            File.WriteAllText(HindsightAssetHistory.LivePath, "{\"assets\":[{\"guid\":\"" + guid + "\",\"path\":\"" + path + "\",\"before\":\"" + Put("shown") + "\",\"metaBefore\":\"" + meta
                + "\",\"after\":\"" + Put("live") + "\",\"metaAfter\":\"" + meta + "\"}]}");
            HindsightAssetHistory.RecoverLive();
            Assert.AreEqual(expected, File.ReadAllText(path));
        }
    }
}
