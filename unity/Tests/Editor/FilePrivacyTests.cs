using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace Hindsight.Editor.Tests
{
    /// <summary>What was deleted or cleared is gone from the bytes of every file a project shares, not only unlinked.</summary>
    public sealed class FilePrivacyTests
    {
        private const string Folder = "Assets/HsPrivacy", Scene = Folder + "/Level.unity", History = Folder + "/Level.hindsight";
        private const string Deleted = "HsSecretObjectName", Asset = "0123456789abcdef0123456789abcdef";
        private static string Damaged => HindsightSceneCapture.OldJournalPath + ".damaged";
        private string guid, copy;

        [SetUp]
        public void SetUp()
        {
            Directory.CreateDirectory(Folder);
            EditorSceneManager.SaveScene(EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single), Scene);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            guid = AssetDatabase.AssetPathToGUID(Scene);
            HindsightSceneCapture.WhileStopped(() =>
            {
                copy = HindsightAssetHistory.Store.Put(Encoding.UTF8.GetBytes(Deleted + Guid.NewGuid()));
                HindsightAssetHistory.Store.Flush();
                string old = HindsightSceneCapture.OldJournalPath;
                Directory.CreateDirectory(Path.GetDirectoryName(old));
                if (File.Exists(old)) File.Delete(old);
                using (var journal = new HistoryJournal(old))
                    journal.Append(new HistoryRecord(Guid.NewGuid(), DateTime.UtcNow.Ticks, guid, "main", "object-state-changed", 1,
                        Encoding.UTF8.GetBytes("{\"name\":\"" + Deleted + "\",\"assets\":[{\"before\":\"" + copy + "\"}]}"), new[] { Asset }));
                File.Copy(old, Damaged, true); // as an earlier session set it aside
                using (new EngineStepWriter(HindsightSceneCapture.EngineJournalPath, null, old)) { }
                return 0;
            });
            AssetDatabase.Refresh();
            Assert.IsTrue(Holds(History) && Holds(Damaged) && File.Exists(CopyPath), "the history holds the name and the asset's bytes");
        }

        [TearDown]
        public void TearDown()
        {
            AssetDatabase.DeleteAsset(Folder);
            File.Delete(Damaged);
            File.Delete(CopyPath);
        }

        [Test]
        public void DeletingASceneTakesThisEditorsOwnCopiesOfItsHistory()
        {
            Own("Level (yours)");
            Own("Its old name (yours 2)");
            File.Copy(History, History + ".tmp");
            Assert.IsTrue(AssetDatabase.DeleteAsset(Scene));
            CollectionAssert.IsEmpty(Directory.GetFiles(Folder).Where(Holds).ToArray());
        }

        [Test]
        public void AnotherScenesHistoryStaysWhenASceneIsDeleted()
        {
            Own("Other (yours)");
            Assert.IsTrue(AssetDatabase.CopyAsset(Scene, Folder + "/Other (yours).unity"));
            Assert.IsTrue(AssetDatabase.DeleteAsset(Scene));
            Assert.IsTrue(File.Exists(Folder + "/Other (yours).hindsight"));
        }

        [Test]
        public void ClearingASceneLeavesNothingOfItsHistory()
        {
            Own("Level (yours)");
            Assert.AreEqual(1, HindsightSceneCapture.ClearSceneHistory(guid));
            CollectionAssert.IsEmpty(Everything().Where(Holds).ToArray());
            Assert.IsFalse(File.Exists(CopyPath), "the stored asset copy only its steps named");
        }

        [Test]
        public void ClearingWorksWithOnlyTheScenesFile()
        {
            HindsightSceneCapture.WhileStopped(() => { File.Delete(HindsightSceneCapture.EngineJournalPath); return 0; });
            Assert.AreEqual(1, HindsightSceneCapture.ClearSceneHistory(guid));
            Assert.IsFalse(File.Exists(History));
        }

        [Test]
        public void ADeletedAssetIsGoneFromEveryFile()
        {
            Own("Level (yours)");
            HindsightSceneCapture.PurgeAssets(new[] { Asset });
            CollectionAssert.IsEmpty(Everything().Where(Holds).ToArray());
            Assert.IsFalse(File.Exists(CopyPath), "the asset's stored bytes");
        }

        [Test]
        public void RemovingTheDataFindsTheCopyACrashLeft()
        {
            File.Copy(History, History + ".tmp");
            Assert.IsTrue(HindsightData.Files(Path.GetFullPath(".")).Any(f => f.EndsWith(".hindsight.tmp")));
        }

        private string CopyPath => Path.GetFullPath(Path.Combine(".hindsight", "assets", copy.Substring(0, 2), copy));

        private static void Own(string name)
        {
            File.Copy(History, Folder + "/" + name + ".hindsight");
            AssetDatabase.Refresh();
        }

        private static IEnumerable<string> Everything()
            => Directory.GetFiles(Folder).Concat(Directory.GetFiles(".hindsight", "*", SearchOption.AllDirectories));

        /// <summary>The name is in the file's bytes, or in the steps packed in it.</summary>
        private static bool Holds(string file)
        {
            if (file.EndsWith(".lock")) return false;
            byte[] bytes;
            using (var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var memory = new MemoryStream()) { stream.CopyTo(memory); bytes = memory.ToArray(); }
            return Has(bytes) || file.Contains(".hindsight") && bytes.Length > 4 && bytes[0] == 'H' && bytes[1] == 'S' && bytes[2] == 'U'
                && HindsightFile.Read(bytes).Steps.Any(Has);
        }

        private static bool Has(byte[] bytes) => Encoding.GetEncoding(28591).GetString(bytes).Contains(Deleted);
    }
}
