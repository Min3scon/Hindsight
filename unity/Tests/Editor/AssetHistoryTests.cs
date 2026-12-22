using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Hindsight.Data;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace Hindsight.Editor.Tests
{
    /// <summary>#195: changes to project assets are steps, their bytes stored once by content hash, and walking the
    /// timeline brings each asset's recorded bytes back, then the live ones when the preview closes.</summary>
    public partial class AssetHistoryTests
    {
        private const double TimeoutSeconds = 20;
        private const string Folder = "Assets/HS_AssetHistory";
        private readonly List<HistoryRecord> captured = new List<HistoryRecord>();
        private Scene scene;

        [Serializable] private class Payload { public AssetChange[] assets; }

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            AssetDatabase.CreateFolder("Assets", "HS_AssetHistory");
            yield return Quiet();
            captured.Clear();
            HindsightSceneCapture.RecordCaptured += OnCaptured;
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            HindsightSceneCapture.RecordCaptured -= OnCaptured;
            if (HindsightTimelineReplay.IsPreviewing)
            {
                HindsightTimelineReplay.EndPreview();
                yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            }
            AssetDatabase.DeleteAsset(Folder);
            yield return Quiet();
        }

        // ---- Each kind of asset: recorded, then walked back and forward byte for byte

        [UnityTest]
        public IEnumerator MaterialColourWalksBackAndForward()
        {
            string path = Folder + "/HS_Colour.mat";
            yield return Made(() => AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")) { color = Color.white }, path));
            yield return RecordAndWalk(path, () => Edit(Load<Material>(path), m => m.color = Color.red), () => Load<Material>(path).color);
        }

        [UnityTest]
        public IEnumerator TextureImportSettingWalksBackAndForward()
        {
            string path = Folder + "/HS_Texture.png";
            yield return Made(() => MakeTexture(path, 64));
            yield return RecordAndWalk(path, () =>
            {
                var importer = (TextureImporter)AssetImporter.GetAtPath(path);
                importer.filterMode = FilterMode.Point;
                importer.SaveAndReimport();
            }, () => ((TextureImporter)AssetImporter.GetAtPath(path)).filterMode);
        }

        [UnityTest]
        public IEnumerator ScriptableObjectFieldWalksBackAndForward()
        {
            string path = Folder + "/HS_Fields.asset";
            yield return Made(() => AssetDatabase.CreateAsset(ScriptableObject.CreateInstance<HindsightAssetFixture>(), path));
            yield return RecordAndWalk(path, () => Edit(Load<HindsightAssetFixture>(path), f => { f.count = 7; f.label = "seven"; }),
                () => Load<HindsightAssetFixture>(path).count + ":" + Load<HindsightAssetFixture>(path).label);
        }

        [UnityTest]
        public IEnumerator TerrainHeightWalksBackAndForward()
        {
            string path = Folder + "/HS_Terrain.asset";
            yield return Made(() => AssetDatabase.CreateAsset(new TerrainData { heightmapResolution = 33, size = new Vector3(10, 10, 10) }, path));
            yield return RecordAndWalk(path, () =>
            {
                // As the terrain tools do: a complete-object Undo record, then the new heights.
                var data = Load<TerrainData>(path);
                Undo.IncrementCurrentGroup();
                Undo.RegisterCompleteObjectUndo(data, "Sculpt");
                data.SetHeights(4, 4, new[,] { { 0.5f, 0.5f }, { 0.5f, 0.5f } });
                Undo.FlushUndoRecordObjects();
            }, () => Load<TerrainData>(path).GetHeight(4, 4));
        }

        [UnityTest]
        public IEnumerator LightingSettingsTheUserChangedWalkBackAndForward()
        {
            string path = Folder + "/HS_Lighting.lighting";
            yield return Made(() => AssetDatabase.CreateAsset(new LightingSettings { indirectScale = 1f }, path));
            yield return RecordAndWalk(path, () => Edit(Load<LightingSettings>(path), l => l.indirectScale = 2.5f), () => Load<LightingSettings>(path).indirectScale);
        }

        // ---- Stored once by content hash

        [UnityTest]
        public IEnumerator SameBytesAreStoredOnce()
        {
            AssetBlobStore store = HindsightAssetHistory.Store;
            byte[] bytes = Encoding.UTF8.GetBytes("hindsight " + Guid.NewGuid());
            string first = store.Put(bytes), second = store.Put(bytes);
            store.Flush();
            Assert.AreEqual(first, second, "the same bytes have one hash");
            Assert.AreEqual(1, Directory.GetFiles(store.Root, first, SearchOption.AllDirectories).Length, "and one copy");
            CollectionAssert.AreEqual(bytes, store.Get(first));

            // Through recording: a colour already recorded once costs nothing the second time.
            string path = Folder + "/HS_Dedup.mat";
            yield return Made(() => AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")) { color = Color.white }, path));
            yield return Step(() => Edit(Load<Material>(path), m => m.color = Color.green));
            AssetChange toGreen = OnlyAsset(path);
            store.Flush();
            int files = StoredFiles();
            yield return Step(() => Edit(Load<Material>(path), m => m.color = Color.white));
            AssetChange back = OnlyAsset(path);
            store.Flush();
            Assert.AreEqual(toGreen.before, back.after, "back to white is the version recorded before");
            Assert.AreEqual(files, StoredFiles(), "and no new bytes were stored");
        }

        // ---- Size and cost

        [UnityTest]
        public IEnumerator ImportSettingOnALargeTextureCostsItsMetaOnly()
        {
            string path = Folder + "/HS_Large.png";
            yield return Made(() => MakeTexture(path, 1024));
            AssetBlobStore store = HindsightAssetHistory.Store;
            store.Flush();
            long stored = StoredBytes();
            TimeSpan recorder = HindsightSceneCapture.RecorderTime;
            yield return Step(() =>
            {
                var importer = (TextureImporter)AssetImporter.GetAtPath(path);
                importer.wrapMode = TextureWrapMode.Clamp;
                importer.SaveAndReimport();
            });
            double ms = (HindsightSceneCapture.RecorderTime - recorder).TotalMilliseconds;
            store.Flush();
            long grown = StoredBytes() - stored;
            Debug.Log($"[#195] 4 MB texture import-setting step: recorder {ms:F1} ms, store grew {grown} bytes");
            Assert.Less(grown, 4096, "the unchanged texture bytes are not stored again; only the .meta is");
            Assert.Less(ms, 150, "the main-thread cost of a step on a 4 MB texture");
            AssetChange change = OnlyAsset(path);
            Assert.AreEqual(change.before, change.after, "the texture's own bytes did not change");
            Assert.AreNotEqual(change.metaBefore, change.metaAfter);
            Assert.Less(Encoding.UTF8.GetByteCount(Encoding.UTF8.GetString(captured[0].CopyPayload())), 1024, "an asset step's payload is small");
        }

        [UnityTest]
        public IEnumerator TextAssetsAreStoredCompressed()
        {
            string path = Folder + "/HS_Compressed.mat";
            yield return Made(() => AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")), path));
            yield return Step(() => Edit(Load<Material>(path), m => m.color = Color.blue));
            AssetChange change = OnlyAsset(path);
            HindsightAssetHistory.Store.Flush();
            long raw = new FileInfo(path).Length;
            long blob = new FileInfo(Directory.GetFiles(HindsightAssetHistory.Store.Root, change.after, SearchOption.AllDirectories)[0]).Length;
            Debug.Log($"[#195] material: {raw} bytes raw, {blob} stored");
            Assert.Less(blob, raw * 0.6, "a material's YAML is stored compressed");
        }

        [Test]
        public void ADamagedBlobIsReportedNotRestored()
        {
            AssetBlobStore store = HindsightAssetHistory.Store;
            string hash = store.Put(Encoding.UTF8.GetBytes("damaged " + Guid.NewGuid()));
            store.Flush();
            string file = Directory.GetFiles(store.Root, hash, SearchOption.AllDirectories)[0];
            byte[] blob = File.ReadAllBytes(file);
            blob[blob.Length - 1] ^= 0xFF;
            File.WriteAllBytes(file, blob);
            Assert.Throws<InvalidDataException>(() => store.Get(hash));
        }

        // "empty", "zeros": what a power cut leaves under the right name. "blocked": it can't be written (full disk, no rights).
        [TestCase("sound")] [TestCase("empty")] [TestCase("zeros")] [TestCase("blocked")]
        public void AJumpNeverLosesTheVersionItWritesOver(string how)
        {
            string path = Folder + "/kept.txt", hash, folder, block = null;
            AssetBlobStore store = HindsightAssetHistory.Store;
            byte[] old = Encoding.UTF8.GetBytes("old " + Guid.NewGuid()), now;
            do
            {
                now = Encoding.UTF8.GetBytes("now " + Guid.NewGuid());
                hash = AssetBlobStore.Hash(now);
                folder = Path.Combine(store.Root, hash.Substring(0, 2));
            } while (Directory.Exists(folder));
            try
            {
                if (how == "blocked") File.WriteAllBytes(block = folder, new byte[0]);
                else if (how != "sound")
                {
                    Directory.CreateDirectory(folder);
                    File.WriteAllBytes(Path.Combine(folder, hash), new byte[how == "zeros" ? 64 : 0]);
                }
                File.WriteAllBytes(path, now);
                AssetDatabase.ImportAsset(path);
                string guid = AssetDatabase.AssetPathToGUID(path), before = store.Put(old);
                HindsightAssetHistory.Restore(new Dictionary<string, AssetChange> { { guid, new AssetChange { guid = guid, path = path, after = before, metaAfter = "" } } });
                store.Flush();
                CollectionAssert.AreEqual(how == "blocked" ? now : old, File.ReadAllBytes(path), "the asset in the project");
                if (how != "blocked") CollectionAssert.AreEqual(now, store.Get(hash), "the version the jump wrote over");
            }
            finally { if (block != null) File.Delete(block); }
        }

        // The preview's side of #365. "empty": what a power cut leaves of the live version's copy. "blocked": the copy is gone
        // and can't be written again (a folder has its name).
        [UnityTest]
        public IEnumerator APreviewNeverLosesTheLiveVersion([Values("sound", "empty", "blocked")] string how)
        {
            string path = Folder + "/HS_Live.mat", block = null;
            yield return Made(() => AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")), path));
            byte[] old = File.ReadAllBytes(path);
            var random = new System.Random();
            yield return Step(() => Edit(Load<Material>(path), m => m.color = new Color((float)random.NextDouble(), (float)random.NextDouble(), 0.5f)));
            byte[] now = File.ReadAllBytes(path), shown;
            HindsightAssetHistory.Store.Flush();
            string copy = Directory.GetFiles(HindsightAssetHistory.Store.Root, OnlyAsset(path).after, SearchOption.AllDirectories)[0];
            int index = -1;
            yield return StepIndex(captured[0].Id, i => index = i);
            try
            {
                if (how == "empty") File.WriteAllBytes(copy, new byte[0]);
                if (how == "blocked") { File.Delete(copy); Directory.CreateDirectory(block = copy); }
                Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, index), "the preview should open");
                yield return Settled();
                shown = File.ReadAllBytes(path);
                HindsightTimelineReplay.EndPreview();
                yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
                yield return Quiet();
            }
            finally { if (block != null) Directory.Delete(block); }
            CollectionAssert.AreEqual(now, File.ReadAllBytes(path), "the live version is back after the preview");
            CollectionAssert.AreEqual(how == "blocked" ? now : old, shown, "the asset in the preview");
        }

        [Test]
        public void AStoredVersionIsReadAgainOnlyWhenItsSizeOrDateChanged()
        {
            AssetBlobStore store = HindsightAssetHistory.Store;
            byte[] bytes = Encoding.UTF8.GetBytes("stamp " + Guid.NewGuid());
            string hash = store.Put(bytes);
            store.Flush();
            string file = Directory.GetFiles(store.Root, hash, SearchOption.AllDirectories)[0];
            DateTime written = File.GetLastWriteTimeUtc(file);
            byte[] blob = File.ReadAllBytes(file);
            blob[blob.Length - 1] ^= 0xFF; // damage that only reading it can show
            File.WriteAllBytes(file, blob);
            File.SetLastWriteTimeUtc(file, written);
            Assert.IsTrue(store.Holds(hash), "the same size and date: not read again");
            File.SetLastWriteTimeUtc(file, written.AddMinutes(1));
            Assert.IsFalse(store.Holds(hash), "another date: read again");
            store.Put(bytes);
            store.Flush();
            CollectionAssert.AreEqual(bytes, store.Get(hash), "and written again");
        }

        // ---- Helpers

        private string Id => HindsightSceneCapture.GetSceneIdForHistory(scene);
        private int Position => HindsightRestore.Instance.Position(Id);
        private static void Write(string path, string text) { File.WriteAllText(path, text); AssetDatabase.ImportAsset(path); }

        // Another program changed it and Unity has not imported that (#423): the change is a step before the jump goes on.
        [UnityTest]
        public IEnumerator AJumpKeepsAChangeFromOutsideAsAStep([Values("file", "meta", "deleted", "renamed")] string what)
        {
            string a = Folder + "/A.txt", b = Folder + "/B.txt", target = what == "meta" ? a + ".meta" : a;
            yield return Made(() => Write(a, "a1"));
            int first = Position;
            yield return Step(() => Write(a, "a2"));
            int last = Position;
            captured.Clear();
            string unseen = what == "meta" ? File.ReadAllText(target).Replace("userData:", "userData: outside") : "from another program";
            if (what == "deleted") { File.Delete(a); File.Delete(a + ".meta"); }
            else if (what == "renamed") { File.Move(a, b); File.Move(a + ".meta", b + ".meta"); }
            else File.WriteAllText(target, unseen);
            HindsightRestore.Instance.JumpTo(Id, first);
            string at = what == "renamed" ? b : a;
            Assert.AreEqual("a1", File.ReadAllText(at), "the jump goes on");
            Assert.AreEqual(what != "renamed", File.Exists(a), "a renamed asset stays at its new path");
            yield return Quiet();
            if (what == "renamed") { Assert.AreEqual(first, Position); yield break; } // same bytes: no version to keep
            Assert.AreEqual(1, captured.Count, "one step");
            HindsightRestore.Instance.JumpTo(Id, last + 1);
            if (what == "deleted") Assert.IsFalse(File.Exists(a), "deleted again at its step");
            else Assert.AreEqual(unseen, File.ReadAllText(target), "the change from outside is back at its step");
            HindsightRestore.Instance.JumpTo(Id, last);
            Assert.AreEqual("a2", File.ReadAllText(a), "and the step before it");
        }

        // A git branch switch: many files at once are one step. Back in the history, that step starts a branch.
        [UnityTest]
        public IEnumerator ManyChangesFromOutsideAreOneStepAndTheJumpGoesOn()
        {
            string[] files = new string[40];
            for (int i = 0; i < files.Length; i++) files[i] = Folder + "/F" + i + ".txt";
            void All(string text) { foreach (string f in files) File.WriteAllText(f, text); }
            yield return Made(() => { All("one"); AssetDatabase.Refresh(); });
            int first = Position;
            yield return Step(() => { All("two"); AssetDatabase.Refresh(); });
            int last = Position;
            string main = HindsightRestore.Instance.Branch(Id);
            HindsightRestore.Instance.JumpTo(Id, first);
            yield return Quiet();
            captured.Clear();
            All("from outside");
            HindsightRestore.Instance.JumpTo(Id, last);
            foreach (string f in files) Assert.AreEqual("two", File.ReadAllText(f), "the jump goes to the step asked for");
            Assert.AreEqual(main, HindsightRestore.Instance.Branch(Id));
            yield return Quiet();
            Assert.AreEqual(1, captured.Count, "one step for all files");
            string other = HindsightRestore.Instance.Branches(Id)[HindsightRestore.Instance.Branches(Id).Count - 1];
            Assert.AreNotEqual(main, other, "the step is on a branch of its own");
            HindsightRestore.Instance.JumpTo(Id, int.MaxValue, other);
            foreach (string f in files) Assert.AreEqual("from outside", File.ReadAllText(f), "nothing is lost");
        }

        // Undo of a jump can't make a step, and a file that is being written can't be read: both are left and named.
        [UnityTest]
        public IEnumerator AChangeFromOutsideThatCannotBeAStepIsLeft([Values("undo", "being written")] string when)
        {
            LogAssert.ignoreFailingMessages = true;
            string a = Folder + "/A.txt";
            yield return Made(() => Write(a, "a1"));
            int first = Position;
            yield return Step(() => Write(a, "a2"));
            if (when == "undo")
            {
                HindsightRestore.Instance.JumpTo(Id, first);
                yield return Quiet();
                File.WriteAllText(a, "from another program");
                Undo.PerformUndo();
            }
            else
                using (var writer = new FileStream(a, FileMode.Create, FileAccess.Write, FileShare.ReadWrite))
                {
                    byte[] half = Encoding.UTF8.GetBytes("from another program");
                    writer.Write(half, 0, half.Length);
                    writer.Flush();
                    HindsightRestore.Instance.JumpTo(Id, first);
                }
            Assert.AreEqual("from another program", File.ReadAllText(a));
            yield return Quiet();
        }

        private IEnumerator RecordAndWalk(string path, Action edit, Func<object> read)
        {
            object valueBefore = read();
            byte[] fileBefore = File.ReadAllBytes(path), metaBefore = File.ReadAllBytes(path + ".meta");
            string guid = AssetDatabase.AssetPathToGUID(path);
            yield return Step(edit);
            AssetChange change = OnlyAsset(path);
            object valueAfter = read();
            byte[] fileAfter = File.ReadAllBytes(path), metaAfter = File.ReadAllBytes(path + ".meta");
            Assert.AreNotEqual(valueBefore, valueAfter, "the edit changed the value");
            CollectionAssert.AreEqual(fileBefore, HindsightAssetHistory.Store.Get(change.before), "the version before is stored");
            CollectionAssert.AreEqual(fileAfter, HindsightAssetHistory.Store.Get(change.after), "the version after is stored");

            int index = -1;
            yield return StepIndex(captured[0].Id, i => index = i);
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, index), "the preview should open");
            yield return Settled();
            Expect(path, fileBefore, metaBefore, valueBefore, read, "walked back");
            HindsightTimelineReplay.SetSelectedStep(index + 1);
            yield return Settled();
            Expect(path, fileAfter, metaAfter, valueAfter, read, "walked forward");
            HindsightTimelineReplay.SetSelectedStep(index);
            yield return Settled();
            Expect(path, fileBefore, metaBefore, valueBefore, read, "walked back again");
            Assert.AreEqual(guid, AssetDatabase.AssetPathToGUID(path), "the asset keeps its GUID");

            captured.Clear();
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            yield return Quiet();
            Expect(path, fileAfter, metaAfter, valueAfter, read, "the live version is back after the preview");
            Assert.AreEqual(0, captured.Count, "walking and closing the preview record nothing");
        }

        private static void Expect(string path, byte[] file, byte[] meta, object value, Func<object> read, string when)
        {
            CollectionAssert.AreEqual(file, File.ReadAllBytes(path), when + ": the asset's bytes");
            CollectionAssert.AreEqual(meta, File.ReadAllBytes(path + ".meta"), when + ": its .meta bytes");
            Assert.AreEqual(value, read(), when + ": its value");
        }

        private static T Load<T>(string path) where T : UnityEngine.Object => AssetDatabase.LoadAssetAtPath<T>(path);

        private static void Edit<T>(T target, Action<T> change) where T : UnityEngine.Object
        {
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(target, "Edit");
            change(target);
            Undo.FlushUndoRecordObjects();
        }

        private static void MakeTexture(string path, int size)
        {
            var texture = new Texture2D(size, size, TextureFormat.RGBA32, false);
            var random = new System.Random(195);
            var pixels = new Color32[size * size];
            for (int i = 0; i < pixels.Length; i++) pixels[i] = new Color32((byte)random.Next(256), (byte)random.Next(256), (byte)random.Next(256), 255);
            texture.SetPixels32(pixels);
            File.WriteAllBytes(path, texture.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(texture);
            AssetDatabase.ImportAsset(path);
        }

        private IEnumerator Made(Action make)
        {
            make();
            yield return Quiet();
            captured.Clear();
        }

        private IEnumerator Step(Action change)
        {
            captured.Clear();
            change();
            yield return WaitUntil(() => captured.Count > 0, "a step");
            yield return Quiet();
            Assert.AreEqual(1, captured.Count, "exactly one step per change: " + string.Join(", ", captured.ConvertAll(r => r.Kind)));
        }

        private AssetChange OnlyAsset(string path)
        {
            Payload payload = JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(captured[0].CopyPayload()));
            Assert.IsNotNull(payload.assets, "the step records assets");
            Assert.AreEqual(1, payload.assets.Length, "one asset in the step");
            Assert.AreEqual(AssetDatabase.AssetPathToGUID(path), payload.assets[0].guid);
            return payload.assets[0];
        }

        private IEnumerator StepIndex(Guid id, Action<int> found)
        {
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int index = -1;
            yield return WaitUntil(() =>
            {
                using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId))
                    for (int i = history.Count - 1; i >= 0 && index < 0; i--)
                        if (history.ReadAt(i).Id == id) index = i;
                return index >= 0;
            }, "the step in the journal");
            found(index);
        }

        // #218 x #224: saving a scene writes its .hindsight file under Assets, which is history, not an asset change.
        [Test]
        public void TheHistoryFileIsNeverAnAssetChange() => Assert.IsFalse(HindsightAssetHistory.Recordable(Folder + "/Level.hindsight"));

        // A step's asset is named as the disk names it, and is of a kind a recording stores.
        [TestCase("Name.txt.", false)]
        [TestCase("Name.txt ", false)]
        [TestCase("Sub./Name.txt", false)]
        [TestCase("Sub /Name.txt", false)]
        [TestCase(".Sub/Name.txt", false)]
        [TestCase("Name.txt.meta", false)]
        [TestCase("Name.so", true)]
        [TestCase("Name.xex", true)]
        [TestCase("Name.nro", true)]
        [TestCase("Name.storyboard", true)]
        [TestCase("Name.dll", false)]
        [TestCase("Name.cs", false)]
        [TestCase("Name.bundle/Contents/Name", false)]
        [TestCase("Name.txt\u00a0", false)]
        [TestCase("Name.xcframework/Info.plist", false)]
        [TestCase("Name.inputactions", true)]
        [TestCase("Name.gradle", true)]
        [TestCase("Name.config", true)]
        [TestCase("Name.blend", true)]
        [TestCase("Name.ma", true)]
        [TestCase("Name.max", true)]
        [TestCase("Name.v2.txt", true)]
        [TestCase("Name~1.txt", true)]
        [TestCase("Console.mat", true)]
        public void OnlyWhatARecordingStoresIsRecordable(string name, bool recordable)
            => Assert.AreEqual(recordable, HindsightAssetHistory.Recordable(Folder + "/" + name));

        [TestCase("Nul.txt")]
        [TestCase("com1.mat")]
        [TestCase("Aux")]
        [TestCase("Con .txt")]
        [Platform(Include = "Win")]
        public void ADeviceNameIsNotAnAsset(string name) => Assert.IsFalse(HindsightAssetHistory.Recordable(Folder + "/" + name));

        [Test]
        public void ARestoreWritesNoOtherNameThanTheStepGives()
        {
            string hash = HindsightAssetHistory.Store.Put(Encoding.UTF8.GetBytes("text"));
            string guid = Guid.NewGuid().ToString("N");
            HindsightAssetHistory.Restore(new Dictionary<string, AssetChange>
                { [guid] = new AssetChange { guid = guid, path = Folder + "/Other.txt.", after = hash, metaAfter = "" } });
            Assert.IsFalse(File.Exists(Folder + "/Other.txt"));
        }

        [Test]
        [Platform(Include = "Win")]
        public void ARestoreMakesNoFileThroughALink()
        {
            string target = Path.Combine(Path.GetTempPath(), "hs-" + Guid.NewGuid().ToString("N")), link = Path.GetFullPath(Folder + "/Link");
            Directory.CreateDirectory(target);
            try
            {
                using (var made = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe", "/c mklink /J \"" + link + "\" \"" + target + "\"") { UseShellExecute = false, CreateNoWindow = true }))
                    made.WaitForExit();
                Assert.IsTrue(Directory.Exists(link), "the link was made");
                RestoreText(Folder + "/Link/Name.txt");
                Assert.IsEmpty(Directory.GetFileSystemEntries(target));
                RestoreText(Folder + "/New/Name.txt");
                Assert.IsTrue(File.Exists(Folder + "/New/Name.txt"), "a new folder is no link");
            }
            finally
            {
                if (Directory.Exists(link)) Directory.Delete(link);
                Directory.Delete(target, true);
            }
        }

        private static void RestoreText(string path)
        {
            string guid = Guid.NewGuid().ToString("N");
            HindsightAssetHistory.Restore(new Dictionary<string, AssetChange>
                { [guid] = new AssetChange { guid = guid, path = path, after = HindsightAssetHistory.Store.Put(Encoding.UTF8.GetBytes("text")), metaAfter = "" } });
        }

        // One question per jump: canceled, it changes nothing; Undo and Redo of it ask nothing.
        [UnityTest]
        public IEnumerator AJumpAsksOnce()
        {
            string path = Folder + "/A.gradle", folder = HindsightRecordedAssets.Folder, sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Func<string, int> ask = HindsightAssetHistory.Ask;
            int asked = 0, answer = 1;
            foreach (string text in new[] { "one", "two" })
            {
                File.WriteAllText(path, text);
                AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                yield return Quiet();
            }
            int last = HindsightRestore.Instance.Position(sceneId);
            Assert.GreaterOrEqual(last, 2, "a step for each version");
            try
            {
                HindsightAssetHistory.Ask = files => { asked++; return answer; };
                HindsightRecordedAssets.Folder = OwnRecordedAssets.NewFolder(); // as on another computer
                HindsightRestore.Instance.JumpTo(sceneId, last - 1);
                Assert.AreEqual((1, last, "two"), (asked, HindsightRestore.Instance.Position(sceneId), File.ReadAllText(path)), "canceled");
                answer = 2;
                HindsightRestore.Instance.JumpTo(sceneId, last - 1);
                Assert.AreEqual((2, last - 1, "one"), (asked, HindsightRestore.Instance.Position(sceneId), File.ReadAllText(path)), "written back");
                Undo.PerformUndo();
                Assert.AreEqual((2, last, "two"), (asked, HindsightRestore.Instance.Position(sceneId), File.ReadAllText(path)), "undone");
                HindsightRecordedAssets.Folder = OwnRecordedAssets.NewFolder();
                Undo.PerformRedo();
                Assert.AreEqual((2, last - 1, "two"), (asked, HindsightRestore.Instance.Position(sceneId), File.ReadAllText(path)), "redone on another computer: left, no question");
            }
            finally
            {
                HindsightAssetHistory.Ask = ask;
                HindsightRecordedAssets.Folder = folder;
            }
        }

        [Test]
        [Platform(Include = "Win")]
        public void AShortNameIsNotTheFilesOwnName()
        {
            string folder = Path.Combine(Path.GetTempPath(), "hs-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            try
            {
                File.WriteAllText(Path.Combine(folder, "LongFileName.txt"), "");
                Assume.That(File.Exists(Path.Combine(folder, "LONGFI~1.TXT")), "this drive makes no short names");
                Assert.IsTrue(HindsightAssetHistory.IsShortName(folder, "LONGFI~1.TXT"));
                File.WriteAllText(Path.Combine(folder, "Own~1.txt"), "");
                Assert.IsFalse(HindsightAssetHistory.IsShortName(folder, "own~1.txt"), "a file's own name may look like one");
                Assert.IsFalse(HindsightAssetHistory.IsShortName(folder, "New~1.txt"), "and so may a new file's");
            }
            finally { Directory.Delete(folder, true); }
        }

        // The review on #173, problem 8: a step's asset path and hashes come from a file that can be crafted or shared.
        [Test]
        public void AWalkNeverWritesOutsideTheProject()
        {
            string name = "hs-escape-" + Guid.NewGuid().ToString("N") + ".txt";
            string outside = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "..", name)); // where Unity's working folder takes it
            string hash = HindsightAssetHistory.Store.Put(Encoding.UTF8.GetBytes("crafted"));
            HindsightAssetHistory.Store.Flush();
            var crafted = new AssetChange
            {
                guid = Guid.NewGuid().ToString("N"), path = "Assets/../../" + name,
                before = hash, after = HindsightAssetHistory.Absent, metaBefore = "", metaAfter = HindsightAssetHistory.Absent
            };
            try
            {
                HindsightAssetHistory.Walk(new[] { crafted }, false, 0); // walked back past its "delete": made again where it says
                HindsightAssetHistory.ShowWalked(false);
                Assert.IsFalse(File.Exists(outside), "a crafted path never reaches the disk outside the project");
                foreach (string path in new[] { "Assets/../../x.txt", "Assets/..\\..\\x.txt", "Assets/./x.txt", "Assets//x.txt", "Assets/x.txt:stream", "Assets/x.txt/..", "Assets/x\0.txt" })
                    Assert.IsFalse(HindsightAssetHistory.Recordable(path), path);
                Assert.IsTrue(HindsightAssetHistory.Recordable(Folder + "/Fine.txt"));
                Assert.Throws<InvalidDataException>(() => HindsightAssetHistory.Store.Get("a"), "a hash too short to be one");
                Assert.Throws<InvalidDataException>(() => HindsightAssetHistory.Store.Get("../../" + name), "a hash that is a path");
            }
            finally
            {
                HindsightAssetHistory.ShowLive();
                if (File.Exists(outside)) File.Delete(outside);
            }
        }

        private static int StoredFiles() => Directory.GetFiles(HindsightAssetHistory.Store.Root, "*", SearchOption.AllDirectories).Length;

        private static long StoredBytes()
        {
            long total = 0;
            foreach (string file in Directory.GetFiles(HindsightAssetHistory.Store.Root, "*", SearchOption.AllDirectories)) total += new FileInfo(file).Length;
            return total;
        }

        private void OnCaptured(HistoryRecord record) => captured.Add(record);

        private static IEnumerator Settled() => WaitUntil(() => HindsightTimelineReplay.IsSettled, "the preview to settle");

        private static IEnumerator Quiet()
        {
            double end = EditorApplication.timeSinceStartup + 1.0;
            while (EditorApplication.timeSinceStartup < end) yield return null;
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
