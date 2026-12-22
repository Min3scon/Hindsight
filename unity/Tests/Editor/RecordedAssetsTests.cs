using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using NUnit.Framework;
using UnityEditor;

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

        [OneTimeTearDown]
        public void Clean() => HindsightRecordedAssets.Folder = null;
    }

    public class RecordedAssetsTests
    {
        private const string Folder = "Assets/HS_Recorded";
        private const string Missing = "0123456789abcdef0123456789abcdef";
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
        }

        // ---- Versions this computer didn't record

        [TestCase(".gradle", 0, "now")] [TestCase(".gradle", 1, "now")] [TestCase(".gradle", 2, "then")] [TestCase(".xex", 0, "now")] [TestCase(".nro", 0, "now")] [TestCase(".storyboard", 0, "now")]
        public void AnotherComputersVersionIsWrittenOnlyAfterAYes(string kind, int reply, string expected)
        {
            answer = reply;
            string path = Folder + "/A" + kind, guid = Asset(path, "now"), other = Folder + "/B" + kind, otherGuid = Asset(other, "now"), text = Folder + "/C.txt", textGuid = Asset(text, "now");
            AssetChange[] steps = { To(guid, path, Put("then")), To(otherGuid, other, Put("then")), To(textGuid, text, Put("then")) };
            Restore(steps);
            Assert.AreEqual(expected, File.ReadAllText(path));
            Assert.AreEqual(expected, File.ReadAllText(other));
            Assert.AreEqual(reply == 1 ? "now" : "then", File.ReadAllText(text), "Cancel stops all of it, Leave only those files");
            Assert.AreEqual(1, asked.Count, "one question for both");
            StringAssert.Contains(path, asked[0]);
            StringAssert.DoesNotContain(text, asked[0]);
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
            string path = Folder + "/A.gradle", moved = Folder + "/B.gradle", guid = Asset(path, "then"), then = Put("then");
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
            string other = Folder + "/C.gradle", otherGuid = Asset(other, "now");
            Restore(To(otherGuid, other, then));
            Assert.AreEqual("now", File.ReadAllText(other), "the same bytes at another path");
            Assert.AreEqual(1, asked.Count);
        }

        // Only a size or date that changed is read again: an edit is still seen.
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

        [Test]
        [Platform(Include = "Win")]
        public void AFileBehindALinkIsWrittenOnlyWhereItWasRecorded()
        {
            string target = Outside(), elsewhere = Outside(), path = Folder + "/Link/Name.txt";
            File.WriteAllText(target + "/Name.txt", "mine");
            Link(Folder + "/Link", target);
            string guid = AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets);
            Assert.IsNotEmpty(guid, "Unity imports through the link");
            Restore(To(guid, path, Put("theirs")));
            Assert.AreEqual("mine", File.ReadAllText(target + "/Name.txt"));
            Assert.AreEqual(1, asked.Count);
            File.WriteAllText(path, "later"); // "mine" was read here by the restore above
            Restore(To(guid, path, Put("mine")));
            Assert.AreEqual("mine", File.ReadAllText(target + "/Name.txt"), "an own version");
            Assert.AreEqual(1, asked.Count, "an own version needs no question");
            File.Copy(target + "/Name.txt.meta", elsewhere + "/Name.txt.meta");
            File.WriteAllText(elsewhere + "/Name.txt", "other");
            Directory.Delete(Path.GetFullPath(Folder + "/Link"));
            Link(Folder + "/Link", elsewhere);
            Restore(To(guid, path, Put("mine")));
            Assert.AreEqual("other", File.ReadAllText(elsewhere + "/Name.txt"), "the link leads elsewhere now");
        }

        // ---- An asset and its .meta: both or neither, and the others go on

        [Test]
        public void AMissingVersionLeavesTheMetaAsItIs()
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta");
            Restore(To(guid, path, Missing, Put(meta + "# older\n")));
            Assert.AreEqual(meta, File.ReadAllText(path + ".meta"), ".meta");
            Assert.AreEqual("now", File.ReadAllText(path), "file");
        }

        [TestCase("")] [TestCase(".meta")]
        [Platform(Include = "Win")]
        public void ALockedHalfLeavesBothAndTheOthersGoOn(string locked)
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta"), other = Folder + "/B.txt", otherGuid = Asset(other, "now");
            using (new FileStream(path + locked, FileMode.Open, FileAccess.Read, FileShare.Read))
                Assert.DoesNotThrow(() => Restore(To(guid, path, Put("then"), Put(meta + "# older\n")), To(otherGuid, other, Put("then"))));
            Assert.AreEqual(meta, File.ReadAllText(path + ".meta"), ".meta");
            Assert.AreEqual("now", File.ReadAllText(path), "file");
            Assert.AreEqual("then", File.ReadAllText(other), "the other asset");
        }

        [TestCase("Missing.txt", Missing)] [TestCase("a*b.txt", null)]
        [Platform(Include = "Win")]
        public void OneFailedAssetDoesNotStopTheRest(string name, string hash)
        {
            string path = Folder + "/B.txt", guid = Asset(path, "now");
            Assert.DoesNotThrow(() => Restore(To(NewGuid(), Folder + "/" + name, hash ?? Put("text")), To(guid, path, Put("then"))));
            Assert.AreEqual("then", File.ReadAllText(path), "the other asset");
        }

        // A .meta can choose an importer that the project or a package brings, for any kind of file.
        [TestCase("ScriptedImporter:\n  script: {fileID: 11500000}\n")] [TestCase("\"Scripted\\x49mporter\":\n  script: {fileID: 11500000}\n")]
        public void AMetaThatChoosesAnImporterIsAskedAbout(string importer)
        {
            string path = Folder + "/A.txt", guid = Asset(path, "now"), meta = File.ReadAllText(path + ".meta");
            Restore(To(guid, path, Put("then"), Put("fileFormatVersion: 2\nguid: " + guid + "\n" + importer)));
            Assert.AreEqual(1, asked.Count, "asked");
            Assert.AreEqual(("now", meta), (File.ReadAllText(path), File.ReadAllText(path + ".meta")), "left");
        }

        // ---- The list of a closed preview's assets

        [Test]
        public void AClosedPreviewsListInTheProjectIsNotRead()
        {
            string inside = Path.Combine(HindsightAssetHistory.Store.Root, "live.json"), path = Folder + "/Closed.txt";
            string list = "{\"owner\":\"" + EditorPrefs.GetString("Hindsight.Owner") + "\",\"assets\":[{\"guid\":\"" + NewGuid() + "\",\"path\":\"" + path + "\",\"after\":\"" + Put("text") + "\",\"metaAfter\":\"\"}]}";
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

        // An asset that could not be put back when its preview closed is put back later, never over a later edit.
        [TestCase("shown", "live")] [TestCase("edited", "edited")]
        public void AnAssetLeftBehindIsPutBackUnlessEdited(string onDisk, string expected)
        {
            // Its own name: Unity gives a deleted asset's GUID to the next one at its path, and what was known of it.
            string path = Folder + "/" + NewGuid() + ".txt", guid = Asset(path, onDisk), meta = HindsightAssetHistory.Store.Put(File.ReadAllBytes(path + ".meta"));
            Directory.CreateDirectory(HindsightRecordedAssets.Folder);
            File.WriteAllText(HindsightAssetHistory.LivePath, "{\"assets\":[{\"guid\":\"" + guid + "\",\"path\":\"" + path + "\",\"before\":\"" + Put("shown") + "\",\"metaBefore\":\"" + meta
                + "\",\"after\":\"" + Put("live") + "\",\"metaAfter\":\"" + meta + "\"}]}");
            HindsightAssetHistory.RecoverLive();
            Assert.AreEqual(expected, File.ReadAllText(path));
        }
    }
}
