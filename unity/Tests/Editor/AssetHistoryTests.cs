using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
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

        // Unity 6000.0 to 6000.2 can name a null path in a save (its UUM-122775).
        [Test]
        public void ASaveThatNamesNoPathIsNoError()
        {
            Assert.IsTrue(HindsightSceneCapture.IsRecording);
            const System.Reflection.BindingFlags Its = System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static;
            string[] paths = { null, "", Folder + "/HS_Saved.mat" };
            Assert.AreSame(paths, typeof(HindsightAssetHistory).GetNestedType("Saves", Its).GetMethod("OnWillSaveAssets", Its).Invoke(null, new object[] { paths }));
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

        // Bytes that don't pack are refused by their size on the disk, bytes that pack well while they are unpacked.
        [TestCase(false, "is larger than")] [TestCase(true, "unpacks to more than")]
        public void AVersionLargerThanAskedForIsRefused(bool packs, string why)
        {
            AssetBlobStore store = HindsightAssetHistory.Store;
            var bytes = new byte[200000];
            if (!packs) new System.Random(354).NextBytes(bytes);
            string hash = store.Put(bytes);
            store.Flush();
            long onDisk = new FileInfo(Directory.GetFiles(store.Root, hash, SearchOption.AllDirectories)[0]).Length;
            Assert.AreEqual(packs, onDisk < bytes.Length / 2, onDisk + " bytes on the disk");
            Assert.AreEqual(bytes.Length, store.Get(hash, bytes.Length).Length, "exactly the limit");
            StringAssert.Contains(why, Assert.Throws<InvalidDataException>(() => store.Get(hash, bytes.Length - 1)).Message);
        }

        // "empty", "zeros": what a power cut leaves under the right name. "blocked": it can't be written (full disk, no rights).
        [TestCase("sound")] [TestCase("empty")] [TestCase("zeros")] [TestCase("blocked")]
        public void AJumpNeverLosesTheVersionItWritesOver(string how)
        {
            AssetBlobStore store = HindsightAssetHistory.Store;
            byte[] old = Encoding.UTF8.GetBytes("old " + Guid.NewGuid()), now = Encoding.UTF8.GetBytes("now " + Guid.NewGuid());
            string path = Folder + "/kept.txt", hash = AssetBlobStore.Hash(now), folder = Path.Combine(store.Root, hash.Substring(0, 2)), aside = folder + ".aside";
            store.Flush();
            Func<string, int> ask = HindsightAssetHistory.Ask;
            HindsightAssetHistory.Ask = files => 2;
            try
            {
                if (how == "blocked")
                {
                    if (Directory.Exists(folder)) Directory.Move(folder, aside); // a project in use can have all 256
                    File.WriteAllBytes(folder, new byte[0]);
                }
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
            finally
            {
                HindsightAssetHistory.Ask = ask;
                if (File.Exists(folder)) File.Delete(folder);
                if (Directory.Exists(aside)) Directory.Move(aside, folder);
            }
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
            Func<string, int> ask = HindsightAssetHistory.Ask;
            HindsightAssetHistory.Ask = files => 2;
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
                HindsightAssetHistory.Ask = ask;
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

        // Two files from one archive can have the same size and date, and a copy keeps the date.
        [UnityTest]
        public IEnumerator ABigAssetReplacedByAFileOfTheSameSizeAndDateIsNotLost([Values("jump", "reimport")] string then)
        {
            string path = Folder + "/Big.dat", other = Path.GetTempFileName(), sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            foreach (char version in "12")
            {
                File.WriteAllText(path, new string(version, 2 << 20));
                AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                yield return Quiet();
            }
            File.WriteAllText(other, new string('3', 2 << 20));
            File.SetLastWriteTimeUtc(other, File.GetLastWriteTimeUtc(path));
            File.Copy(other, path, true);
            File.Delete(other);
            if (then == "jump")
            {
                LogAssert.Expect(LogType.Warning, new Regex(Regex.Escape(path)));
                HindsightRestore.Instance.JumpTo(sceneId, HindsightRestore.Instance.Position(sceneId) - 1);
                Assert.AreEqual('3', File.ReadAllText(path)[0], "written over, and in no step");
            }
            captured.Clear();
            if (then == "reimport") AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            yield return Quiet();
            Assert.AreEqual(AssetBlobStore.Hash(File.ReadAllBytes(path)), OnlyAsset(path).after);
            int step = HindsightRestore.Instance.Position(sceneId);
            HindsightRestore.Instance.JumpTo(sceneId, step - 1);
            Assert.AreNotEqual('3', File.ReadAllText(path)[0]);
            HindsightRestore.Instance.JumpTo(sceneId, step);
            Assert.AreEqual('3', File.ReadAllText(path)[0], "its step brings it back");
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

        // A yes to a deletion counts the next time too, so what was made in between must not be lost by it.
        [UnityTest]
        public IEnumerator WhatAJumpDeletesAfterAnEarlierYesComesBack()
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/A.txt", folder = HindsightRecordedAssets.Folder, sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene), line = jumps.Branch(sceneId);
            Func<string, int> ask = HindsightAssetHistory.Ask;
            int asked = 0;
            File.WriteAllText(path, "one");
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            yield return Quiet();
            int made = jumps.Position(sceneId);
            Assert.IsTrue(AssetDatabase.DeleteAsset(path));
            yield return Quiet();
            int gone = jumps.Position(sceneId);
            Assert.AreEqual(made + 1, gone, "the deletion is a step");
            try
            {
                HindsightAssetHistory.Ask = files => { asked++; return 2; };
                jumps.JumpTo(sceneId, made);
                HindsightRecordedAssets.Folder = OwnRecordedAssets.NewFolder(); // as on another computer
                jumps.JumpTo(sceneId, gone);
                Assert.AreEqual((1, false), (asked, File.Exists(path)), "asked, deleted");
                jumps.JumpTo(sceneId, made);
                File.WriteAllText(path, "new work");
                AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                yield return Quiet();
                int work = jumps.Position(sceneId);
                string own = jumps.Branch(sceneId);
                asked = 0;
                jumps.JumpTo(sceneId, gone, line);
                Assert.AreEqual((0, false), (asked, File.Exists(path)), "deleted without a second question");
                jumps.JumpTo(sceneId, work, own);
                Assert.AreEqual((0, "new work"), (asked, File.ReadAllText(path)), "its step brings it back");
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

        // ---- Changed on disk and not imported by Unity yet (#423, #540): a jump records it before it writes over it

        private static void ForgetKnown() => ((System.Collections.IDictionary)typeof(HindsightAssetHistory).GetField("known", // as after a script reload
            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static).GetValue(null)).Clear();

        private sealed class Imports : AssetPostprocessor
        {
            internal static Action Seen;
            private static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] from) => Seen?.Invoke();
        }

        private static void Import(string path, string text)
        {
            File.WriteAllText(path, text);
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
        }

        [UnityTest]
        public IEnumerator AChangeUnityHasNotSeenComesBackAfterAJump([Values("write", "meta", "reload", "during", "delete", "undo", "undone")] string how)
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/A.txt", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene), main = jumps.Branch(sceneId);
            Import(path, "one");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            if (how == "delete") AssetDatabase.DeleteAsset(path);
            else Import(path, "the second");
            yield return Quiet();
            int then = jumps.Position(sceneId);
            bool past = how == "delete" || how == "undo"; // changed at the older step: its own step starts a branch there
            if (past) jumps.JumpTo(sceneId, made);
            string file = how == "meta" ? path + ".meta" : path, mine = how == "meta" ? File.ReadAllText(file).Replace("userData:", "userData: mine") : "new work";
            File.WriteAllText(file, mine); // Unity has not noticed
            if (how == "reload") ForgetKnown();
            Action<HistoryRecord> again = _ => File.WriteAllText(path, mine = "newer work");
            if (how == "during")
            {
                LogAssert.ignoreFailingMessages = true;
                HindsightSceneCapture.RecordCaptured += again;
            }
            try
            {
                if (how == "undo") Undo.PerformUndo();
                else jumps.JumpTo(sceneId, past ? then : made);
            }
            finally { HindsightSceneCapture.RecordCaptured -= again; }
            if (how == "during")
            {
                Assert.AreEqual("newer work", File.ReadAllText(path), "changed while the jump ran: left as it is");
                yield return Quiet();
                int own = jumps.Position(sceneId);
                jumps.JumpTo(sceneId, made - 1);
                jumps.JumpTo(sceneId, own);
                Assert.AreEqual("newer work", File.ReadAllText(path), "and a step of its own");
                yield break;
            }
            Assert.AreEqual(how == "delete" ? "gone" : how == "undo" ? "the second" : "one", File.Exists(path) ? File.ReadAllText(path) : "gone", "the jump goes on");
            Assert.AreEqual(past ? then : then + 1, jumps.Length(sceneId), "one step more, and none where the jump went");
            if (how == "undone")
            {
                Undo.PerformUndo();
                Assert.AreEqual(mine, File.ReadAllText(file), "Undo goes back to what was there before the jump");
                yield break;
            }
            IReadOnlyList<string> branches = jumps.Branches(sceneId);
            jumps.JumpTo(sceneId, past ? made + 1 : then + 1, past ? branches[branches.Count - 1] : main);
            Assert.AreEqual(mine, File.ReadAllText(file), "brought back");
        }

        [UnityTest]
        public IEnumerator TwoHundredChangesUnityHasNotSeenAreOneStep()
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            string[] all = Enumerable.Range(0, 200).Select(i => Folder + "/F" + i + ".txt").ToArray();
            void WriteAll(string text)
            {
                foreach (string path in all) File.WriteAllText(path, text + path);
                AssetDatabase.Refresh();
            }
            WriteAll("one");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            WriteAll("the second");
            yield return Quiet();
            int then = jumps.Position(sceneId);
            var times = new List<long>();
            for (int i = 0; i < 10; i++)
            {
                var watch = System.Diagnostics.Stopwatch.StartNew();
                jumps.JumpTo(sceneId, i % 2 == 0 ? made : then);
                times.Add(watch.ElapsedMilliseconds);
            }
            times.Sort();
            TestContext.WriteLine("PRICE of a jump over 200 files, ms: " + string.Join(" ", times));
            foreach (string path in all) File.WriteAllText(path, "new work" + path);
            jumps.JumpTo(sceneId, made);
            Assert.IsTrue(all.All(path => File.ReadAllText(path) == "one" + path), "the jump goes on");
            Assert.AreEqual(then + 1, jumps.Length(sceneId), "one step for all");
            jumps.JumpTo(sceneId, then + 1);
            Assert.IsTrue(all.All(path => File.ReadAllText(path) == "new work" + path), "brought back");
        }

        [UnityTest]
        public IEnumerator AnEditDuringAPreviewIsKeptAndBecomesAStep([Values("closed", "reloaded", "untouched", "half")] string how)
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/A.txt", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Import(path, "one");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            Import(path, "the second");
            yield return Quiet();
            int then = jumps.Position(sceneId);
            string during = null; // the list as it is while the preview writes
            if (how == "half") Imports.Seen = () => during = during ?? File.ReadAllText(HindsightAssetHistory.LivePath);
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, made), "the preview should open");
            yield return Settled();
            Imports.Seen = null;
            Assert.AreEqual("one", File.ReadAllText(path));
            string list = File.ReadAllText(HindsightAssetHistory.LivePath);
            if (how == "half") Assert.IsNotNull(list = during, "the preview imports what it writes");
            if (how == "closed") Import(path, "new work");
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            if (how != "closed") // as the disk is after a script reload or a crash in the middle of the preview
            {
                File.WriteAllText(path, how == "untouched" ? "one" : how == "half" ? "o" : "new work");
                ForgetKnown();
                File.WriteAllText(HindsightAssetHistory.LivePath, list);
                HindsightAssetHistory.RecoverLive();
            }
            bool back = how == "untouched" || how == "half"; // nobody's work lies there
            Assert.AreEqual(back ? "the second" : "new work", File.ReadAllText(path));
            yield return Quiet();
            if (back) yield break;
            Assert.AreEqual(then + 1, jumps.Length(sceneId), "a step of its own");
            jumps.JumpTo(sceneId, made);
            Assert.AreEqual("one", File.ReadAllText(path));
            jumps.JumpTo(sceneId, then + 1);
            Assert.AreEqual("new work", File.ReadAllText(path), "brought back");
        }

        // Changed on disk before the preview opened: closing it brings that back, and the next jump doesn't lose it.
        [UnityTest]
        public IEnumerator AChangeFromBeforeAPreviewIsKept([Values("meta", "reload", "walked")] string how)
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/A.txt", file = how == "meta" ? path + ".meta" : path, sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Import(path, "one");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            Import(path, "the second");
            yield return Quiet();
            int then = jumps.Position(sceneId);
            string mine = how == "meta" ? File.ReadAllText(file).Replace("userData:", "userData: mine") : "new work";
            File.WriteAllText(file, mine); // Unity has not noticed
            if (how == "reload") ForgetKnown();
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, made), "the preview should open");
            yield return Settled();
            if (how == "walked")
            {
                HindsightTimelineReplay.SetSelectedStep(then); // back to where it shows what lay on disk
                yield return Settled();
                Assert.AreEqual(mine, File.ReadAllText(file), "after its last step its own version shows");
            }
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            Assert.AreEqual(mine, File.ReadAllText(file), "the preview puts it back");
            yield return Quiet();
            jumps.JumpTo(sceneId, made);
            Assert.AreEqual("one", File.ReadAllText(path), "the jump goes on");
            jumps.JumpTo(sceneId, then + 1);
            Assert.AreEqual(mine, File.ReadAllText(file), "brought back");
        }

        [UnityTest]
        public IEnumerator AJumpLeavesAChangeItCouldNotRecord()
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/A.txt", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene), main = jumps.Branch(sceneId);
            Import(path, "one");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            Import(path, "the second");
            yield return Quiet();
            int then = jumps.Position(sceneId);
            File.WriteAllText(path, "new work"); // Unity has not noticed
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            var error = typeof(HindsightSceneCapture).GetField("captureError", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static);
            LogAssert.Expect(LogType.Warning, new Regex(@"left these assets as they are: .*A\.txt \(its file holds a version that is not in this scene's history; that version could not be recorded, so nothing was changed\)"));
            error.SetValue(null, new IOException("the history can't be written")); // as a full disk leaves it
            try { HindsightAssetHistory.Restore(writer.AssetsBetween(sceneId, main, then, main, made), false, null, sceneId, () => writer.AssetsBetween(sceneId, main, made, main, then)); }
            finally { error.SetValue(null, null); }
            Assert.AreEqual("new work", File.ReadAllText(path));
        }

        // Storing what lies on disk takes too long (a slow disk): the jump doesn't start, and the next one still knows of every change.
        [UnityTest]
        public IEnumerator AJumpThatDoesNotStartForgetsNoChange()
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string a = Folder + "/A.txt", b = Folder + "/B.txt", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene), main = jumps.Branch(sceneId);
            Import(a, "one");
            Import(b, "one b");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            Import(a, "the second");
            Import(b, "the second b");
            yield return Quiet();
            int then = jumps.Position(sceneId);
            File.WriteAllText(a, "new work"); // Unity has not noticed
            File.WriteAllText(b, "new work b");
            ForgetKnown(); // so the jump asks for the steps when the first file is stored: from there on storing takes too long
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            var storing = (List<System.Threading.Tasks.Task>)typeof(AssetBlobStore).GetField("tasks",
                System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance).GetValue(HindsightAssetHistory.Store);
            TimeSpan most = HindsightAssetHistory.MostStoring;
            bool went;
            try
            {
                went = HindsightAssetHistory.Restore(writer.AssetsBetween(sceneId, main, then, main, made), false, null, sceneId, () =>
                {
                    storing.Add(System.Threading.Tasks.Task.Delay(3000));
                    HindsightAssetHistory.MostStoring = TimeSpan.Zero;
                    return writer.AssetsBetween(sceneId, main, made, main, then);
                });
            }
            finally { HindsightAssetHistory.MostStoring = most; }
            Assert.IsFalse(went, "the jump should not start");
            Assert.AreEqual("new work", File.ReadAllText(a));
            Assert.AreEqual("new work b", File.ReadAllText(b));
            jumps.JumpTo(sceneId, made);
            Assert.AreEqual("one", File.ReadAllText(a), "the next jump goes on");
            Assert.AreEqual("one b", File.ReadAllText(b), "the next jump goes on");
            jumps.JumpTo(sceneId, jumps.Length(sceneId));
            Assert.AreEqual("new work", File.ReadAllText(a), "brought back");
            Assert.AreEqual("new work b", File.ReadAllText(b), "brought back");
        }

        // Saved in Unity while a preview was open, then a step without an asset: a later change on disk is still kept.
        [UnityTest]
        public IEnumerator ASaveDuringAPreviewHidesNoLaterChangeOnDisk()
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/Both.mat", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")) { renderQueue = 2200 }, path);
            yield return Quiet();
            int then = jumps.Position(sceneId);
            Undo.RegisterCreatedObjectUndo(new GameObject("Thing"), "Make Thing");
            yield return Quiet();
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, then), "the preview should open");
            yield return Settled();
            var material = Load<Material>(path);
            material.renderQueue = 2250;
            EditorUtility.SetDirty(material);
            AssetDatabase.SaveAssets();
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            Undo.RegisterCreatedObjectUndo(new GameObject("Another"), "Make Another");
            yield return Quiet();
            string mine = File.ReadAllText(path).Replace("2250", "2300");
            StringAssert.Contains("2300", mine);
            File.WriteAllText(path, mine); // Unity has not noticed
            Edit(material, m => m.renderQueue = 2400);
            yield return Quiet();
            jumps.JumpTo(sceneId, jumps.Length(sceneId) - 1);
            Assert.AreEqual(mine, File.ReadAllText(path), "the version on disk");
        }

        // Our own save of an edit still in Unity's memory wrote over the version on disk before anything read that.
        [UnityTest]
        public IEnumerator AnEditInUnityAndAChangeOnDiskAreBothKept([Values("commit", "jump", "preview", "saved", "savedbefore", "samedate", "samedatebig", "older")] string how)
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/Both.mat", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            var first = new Material(Shader.Find("Unlit/Color")) { renderQueue = 2100 };
            if (how == "samedatebig") first.SetOverrideTag("Big", new string('x', 2 << 20)); // of a big file the size and date are remembered
            AssetDatabase.CreateAsset(first, path);
            yield return Quiet();
            int made = jumps.Position(sceneId);
            string older = File.ReadAllText(path);
            var material = Load<Material>(path);
            Edit(material, m => m.renderQueue = 2200);
            if (how == "savedbefore") AssetDatabase.SaveAssets(); // that save is over when the file changes
            yield return Quiet();
            int then = jumps.Position(sceneId);
            Assert.Greater(then, made);
            DateTime date = File.GetLastWriteTimeUtc(path);
            string mine = how == "older" ? older : File.ReadAllText(path).Replace("2200", "2300");
            StringAssert.Contains(how == "older" ? "2100" : "2300", mine);
            if (how == "samedatebig") Assert.Greater(new FileInfo(path).Length, 1 << 20);
            if (how == "saved")
            {
                Edit(material, m => m.renderQueue = 2300);
                AssetDatabase.SaveAssets(); // the user's Ctrl+S, then on with the same edit
            }
            else File.WriteAllText(path, mine); // Unity has not noticed
            if (how.StartsWith("samedate")) File.SetLastWriteTimeUtc(path, date); // as a copying tool does
            if (how == "commit" || how == "saved") Edit(material, m => m.renderQueue = 2400);
            else
            {
                material.renderQueue = 2400; // as a script edits it: no Undo, so no step yet
                EditorUtility.SetDirty(material);
            }
            if (how == "older") ForgetKnown(); // the file is back at an old step after a script reload: only the steps tell
            if (how == "preview" || how == "older")
            {
                LogAssert.Expect(LogType.Warning, new Regex(@"leaves these assets as they are in this preview: .*Both\.mat \(it has unsaved changes, and its file holds a version that is not in this scene's history; go to this step"));
                Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, made), "the preview should open");
                yield return Settled();
                Assert.AreEqual(mine, File.ReadAllText(path), "a preview saves nothing over it");
                Assert.AreEqual(2400, material.renderQueue);
                HindsightTimelineReplay.EndPreview();
                yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
                Assert.AreEqual(mine, File.ReadAllText(path));
                Assert.AreEqual(2400, material.renderQueue);
            }
            if (how == "commit" || how == "saved") yield return Quiet();
            else jumps.JumpTo(sceneId, made);
            if (how == "saved")
            {
                Assert.AreEqual(then + 1, jumps.Length(sceneId), "their own save is no change from outside");
                yield break;
            }
            Assert.AreEqual(then + 2, jumps.Length(sceneId), "the version on disk, then the edit in Unity");
            jumps.JumpTo(sceneId, then + 1);
            Assert.AreEqual(mine, File.ReadAllText(path), "the version on disk");
            jumps.JumpTo(sceneId, then + 2);
            StringAssert.Contains("2400", File.ReadAllText(path), "the edit in Unity");
        }

        // After a script reload only the steps tell which version was recorded last (the review on #552).
        [UnityTest]
        public IEnumerator APreviewAfterAScriptReloadLosesNeitherTheDiskNorTheEdit([Values("last", "earlier")] string position)
        {
            const string Key = "Hindsight.Tests.Recorded552", path = Folder + "/Reload.mat";
            AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")) { renderQueue = 2100 }, path);
            yield return Quiet();
            Edit(Load<Material>(path), m => m.renderQueue = 2200);
            yield return Quiet();
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            if (position == "earlier")
            {
                Edit(Load<Material>(path), m => m.renderQueue = 2250);
                yield return Quiet();
                HindsightRestore.Instance.JumpTo(sceneId, HindsightRestore.Instance.Position(sceneId) - 1);
                yield return Quiet();
            }
            SessionState.SetString(Key, HindsightRecordedAssets.Folder);
            EditorUtility.RequestScriptReload();
            yield return new WaitForDomainReload();
            // Fields, locals and what the fixture set don't survive the reload; the scene and the files do.
            HindsightRecordedAssets.Folder = SessionState.GetString(Key, "");
            HindsightAssetHistory.Ask = files => 0;
            yield return WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start after the reload");
            yield return Quiet();
            HindsightRestore jumps = HindsightRestore.Instance;
            scene = SceneManager.GetActiveScene();
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            int at = jumps.Position(sceneId);
            var material = Load<Material>(path);
            string mine = File.ReadAllText(path).Replace("2200", "2300");
            StringAssert.Contains("2300", mine);
            File.WriteAllText(path, mine); // Unity has not noticed
            material.renderQueue = 2400; // as a script edits it: no Undo, so no step yet
            EditorUtility.SetDirty(material);
            LogAssert.Expect(LogType.Warning, new Regex(@"leaves these assets as they are in this preview: .*Reload\.mat \(it has unsaved changes, and its file holds a version that is not in this scene's history; go to this step"));
            Assert.IsTrue(HindsightTimelineReplay.BeginPreview(scene, at - 1), "the preview should open");
            yield return Settled();
            Assert.AreEqual(mine, File.ReadAllText(path), "a preview saves nothing over it");
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            Assert.AreEqual(mine, File.ReadAllText(path));
            Assert.AreEqual(2400, material.renderQueue);
            jumps.JumpTo(sceneId, at - 1);
            StringAssert.Contains("2100", File.ReadAllText(path), "the jump goes on");
            IReadOnlyList<string> branches = jumps.Branches(sceneId);
            string own = branches[branches.Count - 1]; // changed at an earlier step: a branch of its own
            jumps.JumpTo(sceneId, at + 1, own);
            Assert.AreEqual(mine, File.ReadAllText(path), "the version on disk");
            jumps.JumpTo(sceneId, at + 2, own);
            StringAssert.Contains("2400", File.ReadAllText(path), "the edit in Unity");
        }

        [UnityTest]
        [Platform(Include = "Win")]
        public IEnumerator AJumpLeavesAFileOpenElsewhereAndNamesIt()
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/A.txt", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            Import(path, "one");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            Import(path, "the second");
            yield return Quiet();
            LogAssert.Expect(LogType.Warning, new System.Text.RegularExpressions.Regex(@"left these assets as they are: .*A\.txt \(it could not be read\)"));
            using (new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None)) jumps.JumpTo(sceneId, made);
            Assert.AreEqual("the second", File.ReadAllText(path));
        }

        // The person's ways to a step that says "no file before it" (#423). "shared": the history came from another computer,
        // without its list of the deletes that are steps.
        [UnityTest]
        public IEnumerator AssetsComeBackAtEveryJumpForward([Values("one", "folder", "new", "shared")] string how)
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene), folder = Folder + "/Ten-" + how; // its own: Unity gives a path the id of the asset deleted there before
            var texts = new Dictionary<string, string>();
            for (int i = 0; i < (how == "folder" ? 10 : 1); i++) texts[folder + "/" + i + ".txt"] = "text " + i;
            int There() => new List<string>(texts.Keys).FindAll(p => File.Exists(p) && (p.EndsWith(".meta") || File.ReadAllText(p) == texts[p])).Count;
            void Write() { Directory.CreateDirectory(folder); foreach (KeyValuePair<string, string> file in texts) File.WriteAllText(file.Key, file.Value); AssetDatabase.Refresh(); }
            int before = jumps.Position(sceneId);
            Write();
            yield return Quiet();
            if (how != "new")
            {
                foreach (string path in new List<string>(texts.Keys)) texts[path + ".meta"] = File.ReadAllText(path + ".meta");
                Assert.IsTrue(AssetDatabase.DeleteAsset(how == "folder" ? folder : folder + "/0.txt"));
                yield return Quiet();
                before = jumps.Position(sceneId);
                Write(); // brought back with the old .meta, as version control does
                yield return Quiet();
            }
            int back = jumps.Position(sceneId);
            Assert.AreEqual(before + 1, back, "one step brings them");
            if (how == "shared")
            {
                File.Delete(Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight", "walkable-deletes.txt"));
                Hindsight.Data.AssetHistoryCleanup.Reset();
            }
            string seen = "";
            for (int round = 0; round < 3; round++)
            {
                jumps.JumpTo(sceneId, before);
                seen += There() + " ";
                jumps.JumpTo(sceneId, back);
                seen += There() + " ";
            }
            string away = how == "new" ? "1 " : "0 ", all = texts.Count + " "; // an asset nothing is known of before its first step is kept
            Assert.AreEqual(away + all + away + all + away + all, seen, "files there after back, forward, back, forward, back, forward");
        }

        [UnityTest]
        public IEnumerator AJumpNamesWhatItLeavesOut([Values("taken", "again", "unrecorded")] string how)
        {
            HindsightRestore jumps = HindsightRestore.Instance;
            string path = Folder + "/A.txt", sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            if (how == "unrecorded")
            {
                string guid = Guid.NewGuid().ToString("N");
                LogAssert.Expect(LogType.Warning, new Regex(@"left these assets as they are: .*A\.cs \(Hindsight doesn't record it\)"));
                HindsightAssetHistory.Restore(new Dictionary<string, AssetChange> { [guid] = new AssetChange { guid = guid, path = Folder + "/A.cs", after = "x", metaAfter = "x" } });
                yield break;
            }
            Import(path, "one");
            yield return Quiet();
            int made = jumps.Position(sceneId);
            string id = AssetDatabase.AssetPathToGUID(path);
            Assert.IsTrue(AssetDatabase.DeleteAsset(path));
            yield return Quiet();
            if (how == "taken") File.WriteAllText(path + ".meta", "fileFormatVersion: 2\nguid: " + Guid.NewGuid().ToString("N") + "\n"); // as a file copied in with its .meta
            Import(path, "another asset");
            yield return Quiet();
            Assert.AreEqual(how == "again", AssetDatabase.AssetPathToGUID(path) == id, "Unity gives a new file the id of the asset deleted at its path");
            if (how == "again") // one asset to Unity, so nothing is left as it is: each text is a version of it
            {
                int now = jumps.Position(sceneId);
                jumps.JumpTo(sceneId, made);
                Assert.AreEqual("one", File.ReadAllText(path));
                jumps.JumpTo(sceneId, now);
                Assert.AreEqual("another asset", File.ReadAllText(path));
                yield break;
            }
            LogAssert.Expect(LogType.Warning, new Regex(@"left these assets as they are: .*A\.txt \(another asset is at its path now\)"));
            jumps.JumpTo(sceneId, made);
            Assert.AreEqual("another asset", File.ReadAllText(path));
        }

        // Nothing was changed outside Unity here: another scene's history has the version on disk.
        [UnityTest]
        public IEnumerator AVersionAnotherSceneMadeIsNotCalledAChangeOutsideUnity()
        {
            const string Unsaved = @" \(it has unsaved changes, and its file holds a version that is not in this scene's history; ";
            HindsightRestore jumps = HindsightRestore.Instance;
            string a = Folder + "/SceneA.unity", path = Folder + "/Two.mat";
            EditorSceneManager.SaveScene(scene, a);
            yield return Quiet();
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            AssetDatabase.CreateAsset(new Material(Shader.Find("Unlit/Color")) { renderQueue = 2100 }, path);
            yield return Quiet();
            int first = jumps.Position(sceneId);
            Edit(Load<Material>(path), m => m.renderQueue = 2200);
            yield return Quiet();
            AssetDatabase.SaveAssets();
            EditorSceneManager.SaveScene(scene);
            yield return Quiet();
            Scene b = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.SaveScene(b, Folder + "/SceneB.unity");
            yield return Quiet();
            Edit(Load<Material>(path), m => m.renderQueue = 2250);
            yield return Quiet();
            AssetDatabase.SaveAssets();
            EditorSceneManager.SaveScene(b);
            yield return Quiet();
            scene = EditorSceneManager.OpenScene(a);
            yield return Quiet();
            sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            ForgetKnown();
            var material = Load<Material>(path);
            material.renderQueue = 2400;
            EditorUtility.SetDirty(material);

            LogAssert.Expect(LogType.Warning, new Regex(@"in this preview: .*Two\.mat" + Unsaved + @"go to this step instead of previewing it, which keeps both\)"));
            HindsightTimelineReplay.BeginPreview(scene, first);
            yield return Settled();
            HindsightTimelineReplay.EndPreview();
            yield return WaitUntil(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");

            string guid = AssetDatabase.AssetPathToGUID(path);
            LogAssert.Expect(LogType.Warning, new Regex(@"left these assets as they are: .*Two\.mat" + Unsaved + @"that version could not be recorded, so nothing was changed\)"));
            HindsightAssetHistory.Restore(new Dictionary<string, AssetChange> { [guid] = new AssetChange { guid = guid, path = path, after = "x", metaAfter = "x" } },
                false, null, null, () => new Dictionary<string, AssetChange>()); // no scene to record it in
            StringAssert.Contains("m_CustomRenderQueue: 2250", File.ReadAllText(path));

            jumps.JumpTo(sceneId, first);
            StringAssert.Contains("m_CustomRenderQueue: 2100", File.ReadAllText(path));
            List<string> names = StepNames(sceneId);
            Assert.AreEqual("Changed Outside This Scene, asset-changed", string.Join(", ", names.GetRange(names.Count - 2, 2)), "the other scene's version, then the edit made here");
            Assert.AreEqual(1, names.FindAll(name => name.Contains("Outside")).Count);
            jumps.JumpTo(sceneId, names.Count - 1);
            StringAssert.Contains("m_CustomRenderQueue: 2250", File.ReadAllText(path));
            jumps.JumpTo(sceneId, names.Count);
            StringAssert.Contains("m_CustomRenderQueue: 2400", File.ReadAllText(path));
        }

        // As the timeline shows them.
        private static List<string> StepNames(string sceneId)
        {
            var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            var names = new List<string>();
            for (int i = 0; i < writer.StepCount(sceneId); i++) names.Add(Timeline.SceneHistorySource.Label(writer.RecordAt(sceneId, i)));
            return names;
        }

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
