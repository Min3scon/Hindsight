using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using Hindsight.Data;
using Hindsight.Tests.Fixtures;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor.Tests
{
    public class ReferenceHolder : ScriptableObject
    {
        public static int Made;
        [SerializeReference] public HindsightFieldFixture.Shape shape;
        [SerializeReference] public object any;
        [SerializeReference] public IOf<int> generic;

        public interface IOf<T> { }
        [Serializable] public class OfInt : IOf<int> { public int value; }
        [Serializable] public class Counted { public int value; public Counted() => Made++; }
        public class Plain { public int value; public Plain() => Made++; }
        [Serializable] public class Failing { public Failing() => throw new InvalidOperationException(); }
    }

    /// <summary>Hand-crafted hostile inputs, a few per reader (#182): each gives a clear error and a safe state, never
    /// another exception, a hang or memory sized by what the input claims. <see cref="FuzzTests"/> mutates real files.</summary>
    public class HostileInputTests
    {
        private string folder;
        private string Journal => Path.Combine(folder, "engine.journal");

        [SetUp]
        public void SetUp()
        {
            folder = Path.Combine(Path.GetTempPath(), "hs182-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
        }

        [TearDown]
        public void TearDown()
        {
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
        }

        /// <summary>The clear errors a reader may give: damaged data, or no checkpoint to jump from.</summary>
        internal static bool Clear(Exception e) =>
            e is InvalidDataException || (e is InvalidOperationException && e.Message.StartsWith("Hindsight has no checkpoint", StringComparison.Ordinal));

        // A step's payload nested deeper than Hindsight writes is refused before Unity parses it.
        [Test]
        public void ADeeplyNestedPayloadIsRefused()
        {
            byte[] payload = System.Text.Encoding.UTF8.GetBytes("{\"objects\":[{\"objectId\":\"a\",\"change\":\"added\"}],\"x\":" + new string('[', 80) + new string(']', 80) + "}");
            Assert.Throws<System.IO.InvalidDataException>(() => SceneState.ObjectIds(payload));
            var structural = new System.Collections.Generic.HashSet<string>();
            SceneState.ValuesOf(payload, true, new System.Collections.Generic.Dictionary<string, System.Collections.Generic.Dictionary<string, System.Collections.Generic.Dictionary<string, string>>>(), structural);
            Assert.IsEmpty(structural);
        }

        // A managed reference is made only when its field can hold the stored type, and before anything of that type runs.
        [Test]
        public void AManagedReferenceIsMadeOnlyOfATypeItsFieldHolds()
        {
            var holder = ScriptableObject.CreateInstance<ReferenceHolder>();
            try
            {
                var data = new SerializedObject(holder);
                bool Write(string field, Type type) => HindsightPropertyValues.TryWrite(data, field, "type:" + type.Assembly.GetName().Name + " " + type.FullName.Replace('+', '/'), null, out _);
                ReferenceHolder.Made = 0;
                Assert.IsFalse(Write("shape", typeof(ReferenceHolder.Counted)), "not a Shape");
                Assert.IsFalse(Write("any", typeof(HindsightFieldFixture.Shape)), "abstract");
                foreach (Type type in new[] { typeof(int), typeof(int[]), typeof(string), typeof(Action), typeof(System.Collections.Generic.List<>), typeof(ReferenceHolder.Failing) })
                    Assert.IsFalse(Write("any", type), type.Name);
                Assert.AreEqual(0, ReferenceHolder.Made, "no constructor ran");
                Assert.IsTrue(Write("shape", typeof(HindsightFieldFixture.Circle)));
                Assert.IsTrue(Write("any", typeof(ReferenceHolder.Plain)), "Unity takes a type without [Serializable] too");
                Assert.IsTrue(Write("any", typeof(ReferenceHolder.Counted)));
                Assert.IsTrue(Write("generic", typeof(ReferenceHolder.OfInt)));
                data.ApplyModifiedPropertiesWithoutUndo();
                Assert.IsInstanceOf<HindsightFieldFixture.Circle>(holder.shape);
                Assert.IsInstanceOf<ReferenceHolder.Counted>(holder.any);
                Assert.IsInstanceOf<ReferenceHolder.OfInt>(holder.generic);
            }
            finally { UnityEngine.Object.DestroyImmediate(holder); }
        }

        // The review on #173, problem 8: a stored asset version is read back with a cap, as the engine's codec reads.
        [Test]
        public void AStoredAssetVersionUnpacksToNoMoreThanTheCap()
        {
            long saved = AssetBlobStore.MaxUnpacked;
            try
            {
                byte[] packed = AssetBlobStore.Encode(new byte[4 << 20]);
                AssetBlobStore.MaxUnpacked = 1 << 20;
                Assert.Less(packed.Length, 64 << 10, "4 MiB of zeros pack into a few KiB");
                Assert.Throws<InvalidDataException>(() => AssetBlobStore.Decode(packed), "unpacking past the cap is damage");
                byte[] stored = AssetBlobStore.Encode(new byte[2 << 20]);
                Assert.AreEqual(0, stored[0], "a version past the cap is stored unpacked");
                Assert.AreEqual(2 << 20, AssetBlobStore.Decode(stored).Length, "so every version kept reads back");
            }
            finally { AssetBlobStore.MaxUnpacked = saved; }
        }

        [TestCase(false)]
        [TestCase(true)]
        public void ACheckpointClaimingAnImpossibleSizeIsDamagedWithoutAllocatingIt(bool engine)
        {
            ICheckpointCodec codec = engine ? (ICheckpointCodec)new EngineCheckpointCodec() : new ZlibCheckpointCodec();
            byte[] raw = HindsightFileTests.Grid(3).ToBytes();
            byte[] blob = codec.Compress(raw);
            Assert.AreEqual(raw, codec.Decompress(blob, raw.Length));
            foreach (int claimed in new[] { -2, -1, int.MaxValue, int.MaxValue - 1, 1 << 30, 300 << 20, blob.Length * 2000 })
            {
                long before = GC.GetTotalMemory(false);
                Assert.Throws<InvalidDataException>(() => codec.Decompress(blob, claimed), "raw " + claimed);
                Assert.Less(GC.GetTotalMemory(false) - before, 64 << 20, "raw " + claimed + ": nothing sized by the claim");
            }
        }

        [Test]
        public void CheckpointsArePackedWithTheEnginesZstdAndTheZlibOnesWrittenBeforeStillRead()
        {
            byte[] raw = HindsightFileTests.Grid(3).ToBytes();
            Assert.AreEqual(3, EngineStepWriter.Codec.Compress(raw)[0], "the engine's codec 3, zstd (#199)");
            Assert.AreEqual(raw, EngineStepWriter.Codec.Decompress(new ZlibCheckpointCodec().Compress(raw), raw.Length));
        }

        [Test]
        public void ACheckpointWithABadStringLengthIsDamaged()
        {
            byte[] good = HindsightFileTests.Grid(2).ToBytes();
            // The magic, one object, then a string length whose 7-bit encoding never ends.
            byte[] bad = good.Take(4).Concat(BitConverter.GetBytes(1)).Concat(new byte[] { 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF }).ToArray();
            Assert.Throws<InvalidDataException>(() => SceneState.FromBytes(bad));
            byte[] many = good.Take(4).Concat(BitConverter.GetBytes(good.Length - 8)).ToArray(); // more objects than bytes left
            Assert.Throws<InvalidDataException>(() => SceneState.FromBytes(many));
        }

        [Test]
        public void DeeplyNestedJsonIsDamagedNotAStackOverflow()
        {
            // JsonUtility overflowed the stack on this (found by FuzzTests.AStepPayload).
            byte[] deep = Encoding.UTF8.GetBytes("{\"objects\":" + new string('[', 100000));
            Assert.Throws<InvalidDataException>(() => HindsightFileTests.Grid(1).Apply(deep));
            byte[] fine = Encoding.UTF8.GetBytes("{\"objects\":[],\"x\":\"\\\"" + new string('[', 100) + "\"}");
            Assert.DoesNotThrow(() => HindsightFileTests.Grid(1).Apply(fine), "brackets inside a string are not nesting");
        }

        [Test]
        public void CraftedJournalRecordsAreSkippedOrDamagedNeverAnotherError()
        {
            using (var writer = new EngineStepWriter(Journal, null, null, _ => null))
                for (int i = 1; i <= 3; i++) writer.Write(JournalTests.Move("s", "o1", i));
            byte[] blob = EngineStepWriter.Codec.Compress(HindsightFileTests.Grid(2).ToBytes());
            uint crc = HindsightEngine.Crc32(blob);
            string Header(int step, int raw) => "{\"kind\":\"checkpoint\",\"scene\":\"s\",\"step\":" + step + ",\"crc\":" + crc + ",\"raw\":" + raw + "}";
            using (var journal = new EngineJournal(Journal))
            {
                foreach (string header in new[] { "null", "", "[1,2]", "{\"id\":7}", "{\"scene\":null,\"kind\":null}" })
                    journal.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes(header), Encoding.UTF8.GetBytes("{}"));
                journal.Append(6, Encoding.UTF8.GetBytes(Header(-5, HindsightFileTests.Grid(2).ToBytes().Length)), blob);
                journal.Append(6, Encoding.UTF8.GetBytes(Header(1, int.MaxValue)), blob);
                journal.Append(6, Encoding.UTF8.GetBytes(Header(2, -7)), blob);
                journal.Append(6, Encoding.UTF8.GetBytes("{\"kind\":\"checkpoint\",\"scene\":null,\"step\":0}"), new byte[0]);
                journal.Flush(true);
            }
            using (var writer = new EngineStepWriter(Journal, null, null, _ => null))
            {
                Assert.AreEqual(3, writer.StepCount("s"));
                for (int k = 0; k <= 4; k++)
                    try { writer.StateAt("s", k, out _); }
                    catch (Exception e) when (Clear(e)) { }
            }
        }

        [Test]
        public void ADamagedOldJournalOrItsDeletionPolicyIsKeptAndRecordingStarts()
        {
            string old = Path.Combine(folder, "history.hnd");
            string scene = Guid.NewGuid().ToString("N");
            using (var journal = new HistoryJournal(old)) journal.Append(JournalStepWriter.ToRecord(JournalTests.Move(scene, "o1", 1)));
            byte[] good = File.ReadAllBytes(old);

            // A frame whose checksum is right but whose scene is not UTF-8.
            byte[] bad = (byte[])good.Clone();
            int at = IndexOf(bad, Encoding.ASCII.GetBytes(scene));
            bad[at] = 0xFF;
            int length = BitConverter.ToInt32(bad, 8);
            Buffer.BlockCopy(BitConverter.GetBytes(HindsightEngine.Crc32(bad.Skip(20).Take(length).ToArray())), 0, bad, 16, 4);
            File.WriteAllBytes(old, bad);
            using (var writer = new EngineStepWriter(Journal, null, old, _ => null)) Assert.AreEqual(0, writer.StepCount(scene));
            Assert.IsTrue(File.Exists(old), "an old journal that could not be read is kept");

            // Its deletion policy names something that is not an asset.
            File.WriteAllBytes(old, good);
            File.WriteAllText(old + ".deleted-assets", "HINDSIGHT-DELETED-ASSETS-1\n0\nnot-a-guid\n");
            using (var writer = new EngineStepWriter(Journal, null, old, _ => null)) Assert.AreEqual(0, writer.StepCount(scene));
            Assert.IsTrue(File.Exists(old));
            File.WriteAllBytes(old + ".deleted-assets", new byte[] { 0xFF, 0xFE, 0x0A, 0xC3 });
            using (var writer = new EngineStepWriter(Journal, null, old, _ => null)) Assert.AreEqual(0, writer.StepCount(scene));
            Assert.IsTrue(File.Exists(old));
        }

        [Test]
        public void AnOldStepTheEngineJournalCannotHoldStaysInTheOldJournal()
        {
            // Found by FuzzTests.TheMoveOfAnOldJournal: a kind with a NUL in it does not come back from the meta JSON,
            // so the move threw and recording could not start.
            string old = Path.Combine(folder, "history.hnd");
            string scene = AssetDatabase.AssetPathToGUID("Packages/com.hindsight/package.json");
            HistoryRecord a = JournalStepWriter.ToRecord(JournalTests.Move(scene, "o1", 1)), b = JournalStepWriter.ToRecord(JournalTests.Move(scene, "o1", 2));
            using (var journal = new HistoryJournal(old)) { journal.Append(a); journal.Append(b); }
            byte[] bytes = File.ReadAllBytes(old);
            int second = 8 + 12 + BitConverter.ToInt32(bytes, 8), length = BitConverter.ToInt32(bytes, second);
            int at = second + IndexOf(bytes.Skip(second).ToArray(), Encoding.UTF8.GetBytes(b.Kind));
            bytes[at] = 0;
            Buffer.BlockCopy(BitConverter.GetBytes(HindsightEngine.Crc32(bytes.Skip(second + 12).Take(length).ToArray())), 0, bytes, second + 8, 4);
            File.WriteAllBytes(old, bytes);
            using (var writer = new EngineStepWriter(Journal, null, old, _ => null)) Assert.AreEqual(1, writer.StepCount(scene), "the step that can move moved");
            Assert.IsTrue(File.Exists(old), "the old journal keeps the step that could not move");
        }

        [Test]
        public void ARebuildNeverGrowsAnArrayPastTheCap()
        {
            var state = new SceneState();
            var step = new SceneStep { SceneId = "s" };
            var change = new ObjectChange
            {
                ObjectId = "r", Type = ObjectChangeType.Created, AssetGuids = new string[0],
                After = new SceneObjectState { name = "r", localRotation = Quaternion.identity, localScale = Vector3.one, componentTypes = new[] { "UnityEngine.Transform", "UnityEngine.MeshRenderer" } }
            };
            change.Properties.Add(new PropertyChange { Component = "UnityEngine.MeshRenderer#0", Path = "m_Materials.Array.size", Before = "", After = ((1 << 20) + 1).ToString() }); // one past HindsightPropertyValues.MostArrayElements
            step.Objects.Add(change);
            state.Apply(step);
            using (var rebuild = new SceneRebuild())
            {
                rebuild.SyncTo(state);
                Assert.LessOrEqual(rebuild.Find("r").GetComponent<MeshRenderer>().sharedMaterials.Length, 1, "an array size past the cap is not written");
            }
        }

        [Test]
        public void ACraftedOutputFolderIsRefusedWithoutAnError()
        {
            MethodInfo normalize = typeof(HindsightPreferences).Assembly.GetType("Hindsight.Editor.HindsightTimelapseExport")
                .GetMethod("TryNormalizeProjectFolder", BindingFlags.NonPublic | BindingFlags.Static);
            foreach (string folder in new[] { "Assets/a:b", "Assets/a\0b", "Assets/a|b", "Assets/" + new string('a', 40000), "Assets/../../x", "/etc", Path.GetPathRoot(Path.GetTempPath()) + "Windows", "Assets/a/../../../x" })
            {
                object[] args = { folder, null, null };
                Assert.IsFalse((bool)normalize.Invoke(null, args), folder.Length > 60 ? "a long name" : folder);
            }
        }

        [Test]
        public void ADamagedStepPartKeepsTheStepsBeforeIt()
        {
            // 300 incompressible steps of 64 KiB: about five step parts of 4 MiB.
            string scene = Guid.NewGuid().ToString("N");
            string path = Path.Combine(folder, "Level.hindsight");
            using (var writer = new EngineStepWriter(Journal, null, null, id => id == scene ? path : null))
            {
                for (int i = 1; i <= 300; i++) writer.Write(JournalTests.Move(scene, "o1", i));
                writer.Saved(scene);
            }
            HindsightFileContents real = HindsightFile.Read(path);
            var contents = new HindsightFileContents { SceneId = scene };
            var random = new System.Random(182);
            for (int i = 0; i < real.Steps.Count; i++)
            {
                var payload = new byte[64 << 10];
                random.NextBytes(payload);
                contents.Steps.Add(payload);
                contents.Metas.Add(real.Metas[i]);
            }
            byte[] good = HindsightFile.Build(contents);
            byte[] bad = (byte[])good.Clone();
            bad[bad.Length / 2] ^= 0x5A;
            File.WriteAllBytes(path, bad);

            HindsightFileContents read = HindsightFile.Read(bad);
            Assert.IsNotNull(read.Damage, "the damage is reported");
            Assert.Greater(read.Steps.Count, 0, "the steps before the damaged part are kept");
            Assert.Less(read.Steps.Count, 300);
            for (int i = 0; i < read.Steps.Count; i++) Assert.AreEqual(contents.Steps[i], read.Steps[i], "step " + i);

            UnityEngine.TestTools.LogAssert.ignoreFailingMessages = true;
            using (var writer = new EngineStepWriter(Journal, null, null, id => id == scene ? path : null))
            {
                Assert.AreEqual(read.Steps.Count, writer.StepCount(scene), "the timeline shows what survived");
                writer.Write(JournalTests.Move(scene, "o1", 301));
                writer.Saved(scene);
            }
            UnityEngine.TestTools.LogAssert.ignoreFailingMessages = false;
            CollectionAssert.AreEqual(bad, File.ReadAllBytes(path), "a damaged file is never overwritten");
        }

        private static int IndexOf(byte[] haystack, byte[] needle)
        {
            for (int i = 0; i + needle.Length <= haystack.Length; i++)
                if (haystack.Skip(i).Take(needle.Length).SequenceEqual(needle)) return i;
            return -1;
        }
    }
}
