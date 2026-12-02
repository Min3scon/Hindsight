using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using UnityEngine.Profiling;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>The fuzz tier (#182): every reader Unity has, fed seeded mutations of real files (bits flipped, cut
    /// short, huge lengths, spans repeated or dropped, paths in names, deep JSON), half of them repacked with valid
    /// checksums so they reach past the CRC-32s. Each input runs on its own thread with a time and allocation limit;
    /// it must read or give a clear error. HINDSIGHT_FUZZ_SECONDS sets each reader's time (default 3) and
    /// HINDSIGHT_FUZZ_SEED the seed (default 182); a failing input is saved under the temp folder's hs-fuzz.</summary>
    [Category("Fuzz")]
    public class FuzzTests
    {
        private const int InputMilliseconds = 10000;   // one input, on a heavily loaded machine
        private static readonly uint[] Huge32 = { 0xFFFFFFFF, 0x7FFFFFFF, 0x80000000, 0x40000000, 0x10000001, 0xFFFFFFFE };
        private static readonly ulong[] Huge64 = { ulong.MaxValue, long.MaxValue, 1UL << 40, 1UL << 32, 1UL << 63 };
        private static readonly string[] Names = { "../../../../outside", "..\\..\\..\\outside", Path.Combine(Path.GetPathRoot(Path.GetTempPath()), "outside"), "/outside", "Assets/../../outside", "\0", "", "con", "a:b" };
        private static readonly string[] Numbers = { "-1", "0", "2147483647", "-2147483648", "4294967296", "9223372036854775807", "-9223372036854775808", "1e309", "99999999999999999999" };
        private static readonly ZlibCheckpointCodec Zlib = new ZlibCheckpointCodec();

        private string folder, scene, fileDoc;
        private int seconds, seed, savedEvery;
        private byte[] fileBytes, journalBytes, oldBytes, policyBytes, stateBytes, payloadBytes, assetBytes, blobBytes;
        private List<EngineRecord> journalRecords;
        private AssetBlobStore blobs;
        private string blobHash;

        [Serializable] private sealed class AssetPayload { public int schemaVersion; public string objectId; public AssetChange[] assets; }

        [Serializable] private sealed class FileDoc { public int format; public int file; public string writer; public string scene; public int steps; public int codec; public FileBlob[] parts; public FileBlob[] checkpoints; }
        [Serializable] private sealed class FileBlob { public long first; public int count; public int step; public int len; public int raw; public long crc; }

        [OneTimeSetUp]
        public void Corpus()
        {
            seconds = int.TryParse(Environment.GetEnvironmentVariable("HINDSIGHT_FUZZ_SECONDS"), out int s) ? s : 3;
            seed = int.TryParse(Environment.GetEnvironmentVariable("HINDSIGHT_FUZZ_SEED"), out int d) ? d : 182;
            folder = Path.Combine(Path.GetTempPath(), "hs182fuzz-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(folder);
            savedEvery = EngineStepWriter.CheckpointEvery;
            EngineStepWriter.CheckpointEvery = 40;
            scene = Guid.NewGuid().ToString("N");
            string file = Path.Combine(folder, "Level.hindsight"), journal = Path.Combine(folder, "seed.journal");
            using (var writer = new EngineStepWriter(journal, null, null, id => id == scene ? file : null))
            {
                writer.Baseline(scene, HindsightFileTests.Grid(4));
                for (int i = 1; i <= 100; i++) writer.Write(JournalTests.Move(scene, "o" + (i % 4), i));
                writer.Saved(scene);
                for (int i = 101; i <= 130; i++) writer.Write(JournalTests.Move(scene, "o" + (i % 4), i)); // a checkpoint at 120
                for (int i = 1; i <= 5; i++) writer.Write(JournalTests.Move("session:x", "p", i));
            }
            fileBytes = File.ReadAllBytes(file);
            journalBytes = File.ReadAllBytes(journal);
            using (var engine = new EngineJournal(journal)) journalRecords = engine.Read();
            fileDoc = Encoding.UTF8.GetString(Format5.ReadIndex(fileBytes.Skip(9).Take(BitConverter.ToInt32(fileBytes, 5)).ToArray()));

            string old = Path.Combine(folder, "seed.hnd");
            string asset = AssetDatabase.AssetPathToGUID("Packages/com.hindsight/package.json"); // a missing scene's steps are asset-deleted markers
            using (var history = new HistoryJournal(old))
                for (int i = 1; i <= 12; i++) history.Append(JournalStepWriter.ToRecord(JournalTests.Move(asset, "o" + (i % 3), i)));
            oldBytes = File.ReadAllBytes(old);
            policyBytes = Encoding.UTF8.GetBytes("HINDSIGHT-DELETED-ASSETS-1\n0\n" + Guid.NewGuid().ToString("N") + "\n" + Guid.NewGuid().ToString("N") + "\n");
            stateBytes = HindsightFileTests.Grid(6).ToBytes();
            payloadBytes = JournalStepWriter.ToRecord(JournalTests.Move(scene, "o1", 3)).CopyPayload();

            // A step's asset changes and the versions they name (#195; the review on #173, problem 8).
            blobs = new AssetBlobStore(Path.Combine(folder, "assets"));
            string grass = blobs.Put(Utf8(string.Concat(Enumerable.Repeat("m_Color: {r: 0.2, g: 0.8, b: 0.1, a: 1}\n", 80))));
            string texture = blobs.Put(Utf8("old texture bytes"));
            string meta = blobs.Put(Utf8("fileFormatVersion: 2\nguid: " + Guid.NewGuid().ToString("N") + "\n"));
            blobs.Flush();
            blobHash = grass;
            blobBytes = File.ReadAllBytes(Path.Combine(blobs.Root, grass.Substring(0, 2), grass));
            assetBytes = Utf8(JsonUtility.ToJson(new AssetPayload
            {
                schemaVersion = 2, objectId = "o1",
                assets = new[]
                {
                    new AssetChange { guid = Guid.NewGuid().ToString("N"), path = "Assets/Fuzz/Grass.mat", before = texture, after = grass, metaBefore = meta, metaAfter = meta },
                    new AssetChange { guid = Guid.NewGuid().ToString("N"), path = "Assets/Fuzz/Old.png", before = texture, after = HindsightAssetHistory.Absent, metaBefore = meta, metaAfter = HindsightAssetHistory.Absent }
                }
            }));
        }

        [OneTimeTearDown]
        public void TearDown()
        {
            EngineStepWriter.CheckpointEvery = savedEvery;
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
        }

        [Test]
        public void TheHistoryFile() => Fuzz("hindsight-file", MutateFile, bytes =>
        {
            HindsightFileContents contents = HindsightFile.Read(bytes);
            for (int i = 0; i < contents.Steps.Count; i++) contents.RecordAt(i);
        });

        [Test]
        public void TheEngineJournalAndItsCheckpoints() => Fuzz("engine-journal", MutateJournal, bytes =>
        {
            string path = Case("engine.journal");
            File.WriteAllBytes(path, bytes);
            using (var writer = new EngineStepWriter(path, null, null, _ => null))
                foreach (string id in new[] { scene, "session:x" })
                {
                    int n = writer.StepCount(id);
                    for (int i = 0; i < n; i++) writer.RecordAt(id, i);
                    foreach (int k in new[] { 0, n / 2, n })
                        try { writer.StateAt(id, k, out _); }
                        catch (Exception e) when (HostileInputTests.Clear(e)) { }
                }
        }, opens: true);

        [Test]
        public void TheMoveOfAnOldJournal() => Fuzz("old-journal", MutateOld, bytes =>
        {
            string old = Case("history.hnd");
            File.WriteAllBytes(old, bytes);
            using (new EngineStepWriter(Case("engine.journal"), null, old, _ => null)) { }
        }, opens: true);

        [Test]
        public void TheOldJournalsDeletionPolicy() => Fuzz("deletion-policy", r => r.Next(2) == 0 ? Mutate(policyBytes, r) : Utf8(MutateText(Encoding.UTF8.GetString(policyBytes), r)), bytes =>
        {
            string old = Case("history.hnd");
            File.WriteAllBytes(old, oldBytes);
            File.WriteAllBytes(old + ".deleted-assets", bytes);
            using (new EngineStepWriter(Case("engine.journal"), null, old, _ => null)) { }
        }, opens: true);

        [Test]
        public void ACheckpoint() => Fuzz("checkpoint", MutateCheckpoint, bytes =>
        {
            int raw = bytes.Length >= 4 ? BitConverter.ToInt32(bytes, 0) : 0;
            SceneState.FromBytes(Zlib.Decompress(bytes.Skip(4).ToArray(), raw)).ToBytes();
        });

        [Test]
        public void AStepPayload() => Fuzz("step-payload", r => r.Next(2) == 0 ? Mutate(payloadBytes, r) : Utf8(MutateText(Encoding.UTF8.GetString(payloadBytes), r)), bytes =>
        {
            SceneState state = HindsightFileTests.Grid(3);
            state.Apply(bytes);
            SceneState.FromBytes(state.ToBytes());
        });

        // A step's asset changes as a walk reads them (the replay reads JSON it cannot parse as no payload), and the
        // stored versions they name; a missing version is FileNotFoundException, as AssetBlobStore.Get says.
        [Test]
        public void AStepsAssetChanges()
        {
            try
            {
                Fuzz("asset-change", r => r.Next(2) == 0 ? Mutate(assetBytes, r) : Utf8(MutateText(Encoding.UTF8.GetString(assetBytes), r)), bytes =>
                {
                    AssetPayload payload;
                    try { payload = HindsightJson.FromJson<AssetPayload>(Encoding.UTF8.GetString(bytes)); }
                    catch (ArgumentException) { return; }
                    if (payload?.assets == null) return;
                    HindsightAssetHistory.Walk(payload.assets, false, 1);
                    HindsightAssetHistory.Walk(payload.assets, true, 1);
                    foreach (AssetChange asset in payload.assets)
                        foreach (string hash in new[] { asset.before, asset.after, asset.metaBefore, asset.metaAfter })
                            if (!string.IsNullOrEmpty(hash) && hash != HindsightAssetHistory.Absent)
                                try { blobs.Get(hash); }
                                catch (FileNotFoundException) { }
                });
            }
            finally { HindsightAssetHistory.ShowLive(); } // forgets what the walks noted, writing nothing
        }

        [Test]
        public void AStoredAssetVersion() => Fuzz("asset-blob", r => Mutate(blobBytes, r), bytes =>
        {
            var store = new AssetBlobStore(Case("assets"));
            string path = Path.Combine(store.Root, blobHash.Substring(0, 2), blobHash);
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.WriteAllBytes(path, bytes);
            store.Get(blobHash);
        });

        // ---- The harness

        private int input;

        /// <summary>A fresh path for this input's files.</summary>
        private string Case(string name)
        {
            string dir = Path.Combine(folder, "case" + input);
            Directory.CreateDirectory(dir);
            return Path.Combine(dir, name);
        }

        /// <summary>Feeds <paramref name="read"/> mutated inputs for the tier's time. <paramref name="opens"/>: the
        /// reader must not throw at all (it reports damage and keeps going); otherwise only a clear error is allowed.</summary>
        private void Fuzz(string reader, Func<System.Random, byte[]> mutate, Action<byte[]> read, bool opens = false)
        {
            var clock = Stopwatch.StartNew();
            bool logs = Debug.unityLogger.logEnabled;
            Debug.unityLogger.logEnabled = false; // a warning for each damaged input would flood the log
            int runs = 0, errors = 0;
            long allocated = 0, most = 0;
            using (Process self = Process.GetCurrentProcess())
            try
            {
                for (input = 0; input == 0 || clock.Elapsed.TotalSeconds < seconds; input++, runs++)
                {
                    byte[] bytes = mutate(new System.Random(unchecked(seed * 1000003 + input)));
                    Exception thrown = null;
                    var thread = new Thread(() =>
                    {
                        try { read(bytes); }
                        catch (Exception e) { thrown = e; }
                    });
                    // Memory used while it reads, sampled: managed (the C# readers) and the process's own (the engine's).
                    long managed = Profiler.GetMonoUsedSizeLong(), native = Native(self), used = 0, usedNative = 0;
                    var timer = Stopwatch.StartNew();
                    thread.Start();
                    bool done;
                    while (!(done = thread.Join(5)) && timer.ElapsedMilliseconds < InputMilliseconds)
                    {
                        used = Math.Max(used, Profiler.GetMonoUsedSizeLong() - managed);
                        if (timer.ElapsedMilliseconds % 50 < 5) usedNative = Math.Max(usedNative, Native(self) - native);
                    }
                    used = Math.Max(used, Profiler.GetMonoUsedSizeLong() - managed);
                    usedNative = Math.Max(usedNative, Native(self) - native);
                    string failure = null;
                    // What a reader may hold: its input many times over, never what the input claims.
                    long budget = (64L << 20) + 512L * bytes.Length;
                    if (!done) { thread.Abort(); failure = "no answer in " + InputMilliseconds + " ms (a hang)"; }
                    else if (thrown != null && (opens || !HostileInputTests.Clear(thrown))) failure = thrown.GetType().Name + ": " + thrown.Message + "\n" + thrown.StackTrace;
                    else if (used > budget) failure = "it held " + used + " managed bytes for an input of " + bytes.Length;
                    else if (usedNative > budget + (256L << 20)) failure = "the process grew by " + usedNative + " bytes for an input of " + bytes.Length;
                    if (failure != null)
                    {
                        string saved = Path.Combine(Path.GetTempPath(), "hs-fuzz", reader + "-" + seed + "-" + input + ".bin");
                        Directory.CreateDirectory(Path.GetDirectoryName(saved));
                        File.WriteAllBytes(saved, bytes);
                        Assert.Fail(reader + ", seed " + seed + ", input " + input + " (saved to " + saved + "): " + failure);
                    }
                    if (thrown != null) errors++;
                    allocated += used;
                    most = Math.Max(most, used);
                    string dir = Path.Combine(folder, "case" + input);
                    if (Directory.Exists(dir)) Directory.Delete(dir, true);
                }
            }
            finally { Debug.unityLogger.logEnabled = logs; }
            Debug.Log("Hindsight fuzz " + reader + ": " + runs + " inputs (" + errors + " clear errors) in " + clock.Elapsed.TotalSeconds.ToString("F0")
                + " s, seed " + seed + "; managed memory held while reading: " + (allocated / Math.Max(1, runs) >> 10) + " KiB on average, " + (most >> 10) + " KiB at most.");
        }

        private static long Native(Process self)
        {
            self.Refresh();
            return self.PrivateMemorySize64;
        }

        // ---- Mutations

        internal static byte[] Mutate(byte[] seedBytes, System.Random r)
        {
            var b = new List<byte>(seedBytes);
            for (int ops = 1 + r.Next(4); ops > 0; ops--)
            {
                int at = b.Count == 0 ? 0 : r.Next(b.Count);
                switch (r.Next(8))
                {
                    case 0: if (b.Count > 0) b[at] ^= (byte)(1 << r.Next(8)); break;                         // a bit flipped
                    case 1: b.RemoveRange(at, b.Count - at); break;                                            // cut short
                    case 2: Put(b, at, BitConverter.GetBytes(Huge32[r.Next(Huge32.Length)])); break;          // a huge length
                    case 3: Put(b, at, BitConverter.GetBytes(Huge64[r.Next(Huge64.Length)])); break;
                    case 4: b.InsertRange(r.Next(b.Count + 1), b.GetRange(at, Math.Min(b.Count - at, 1 + r.Next(512)))); break; // a span twice
                    case 5: b.RemoveRange(at, Math.Min(b.Count - at, 1 + r.Next(64))); break;
                    case 6: Put(b, at, Encoding.UTF8.GetBytes(Names[r.Next(Names.Length)])); break;            // a path in a name
                    default: for (int n = r.Next(16); n >= 0 && at < b.Count; n--, at++) b[at] = (byte)r.Next(256); break;
                }
            }
            return b.ToArray();
        }

        /// <summary>A JSON text changed where it means something: numbers, names, repeated or dropped spans, deep nesting.</summary>
        internal static string MutateText(string text, System.Random r)
        {
            for (int ops = 1 + r.Next(3); ops > 0; ops--)
            {
                MatchCollection numbers = Regex.Matches(text, @"-?\d+"), strings = Regex.Matches(text, "\"[^\"]*\"");
                int at = text.Length == 0 ? 0 : r.Next(text.Length);
                switch (r.Next(6))
                {
                    case 0 when numbers.Count > 0:
                        Match n = numbers[r.Next(numbers.Count)];
                        text = text.Substring(0, n.Index) + Numbers[r.Next(Numbers.Length)] + text.Substring(n.Index + n.Length);
                        break;
                    case 1 when strings.Count > 0:
                        Match s = strings[r.Next(strings.Count)];
                        string name = Names[r.Next(Names.Length)].Replace("\\", "\\\\").Replace("\0", "\\u0000");
                        text = text.Substring(0, s.Index) + "\"" + name + "\"" + text.Substring(s.Index + s.Length);
                        break;
                    case 2:
                        string span = text.Substring(at, Math.Min(text.Length - at, 1 + r.Next(400)));
                        text = text.Insert(r.Next(text.Length + 1), span);
                        break;
                    case 3: text = text.Remove(at, Math.Min(text.Length - at, 1 + r.Next(40))); break;
                    case 4:
                        int depth = 1 + r.Next(100000);
                        text = text.Insert(at, new string('[', depth) + new string(']', r.Next(2) == 0 ? depth : 0));
                        break;
                    default: text = Encoding.UTF8.GetString(Mutate(Encoding.UTF8.GetBytes(text), r)); break;
                }
            }
            return text;
        }

        private static void Put(List<byte> b, int at, byte[] bytes)
        {
            for (int i = 0; i < bytes.Length; i++)
                if (at + i < b.Count) b[at + i] = bytes[i];
                else b.Add(bytes[i]);
        }

        private static byte[] Utf8(string text) => Encoding.UTF8.GetBytes(text);

        /// <summary>The file's bytes changed, or its index or one blob changed and the file put back together with
        /// valid lengths and CRC-32s.</summary>
        private byte[] MutateFile(System.Random r)
        {
            if (r.Next(2) == 0) return Mutate(fileBytes, r);
            int indexLength = BitConverter.ToInt32(fileBytes, 5);
            byte[] body = fileBytes.Skip(9 + indexLength).ToArray();
            string doc = fileDoc;
            if (r.Next(3) == 0) doc = MutateText(doc, r);
            else
            {
                FileDoc d = JsonUtility.FromJson<FileDoc>(fileDoc);
                List<FileBlob> blobs = d.parts.Concat(d.checkpoints).ToList();
                int pick = r.Next(blobs.Count), offset = blobs.Take(pick).Sum(b => b.len);
                FileBlob blob = blobs[pick];
                // Parts are zlib; checkpoints are the journal's, zstd since #199 (the engine's codec reads both).
                byte[] raw = Mutate(new EngineCheckpointCodec().Decompress(body.Skip(offset).Take(blob.len).ToArray(), blob.raw), r);
                byte[] packed = pick < d.parts.Length ? Zlib.Compress(raw) : EngineStepWriter.Codec.Compress(raw);
                body = body.Take(offset).Concat(packed).Concat(body.Skip(offset + blob.len)).ToArray();
                blob.len = packed.Length;
                blob.raw = raw.Length;
                blob.crc = HindsightEngine.Crc32(packed);
                doc = JsonUtility.ToJson(d);
            }
            byte[] index = Format5.BuildIndex(Utf8(doc));
            return Encoding.ASCII.GetBytes("HSU5").Concat(new byte[] { HindsightFile.Version }).Concat(BitConverter.GetBytes(index.Length)).Concat(index).Concat(body).ToArray();
        }

        /// <summary>The journal's bytes changed, or its records changed (headers, payloads, types, repeated, dropped)
        /// and written again as whole records.</summary>
        private byte[] MutateJournal(System.Random r)
        {
            if (r.Next(3) == 0) return Mutate(journalBytes, r);
            var records = new List<EngineRecord>(journalRecords);
            for (int ops = 1 + r.Next(2); ops > 0 && records.Count > 0; ops--)
            {
                int i = r.Next(records.Count);
                EngineRecord x = records[i];
                switch (r.Next(5))
                {
                    case 0: records[i] = new EngineRecord(x.Type, Utf8(MutateText(Encoding.UTF8.GetString(x.Header), r)), x.Payload); break;
                    case 1: records[i] = new EngineRecord(x.Type, x.Header, r.Next(2) == 0 ? Mutate(x.Payload, r) : Utf8(MutateText(Encoding.UTF8.GetString(x.Payload), r))); break;
                    case 2: records[i] = new EngineRecord((byte)(1 + r.Next(8)), x.Header, x.Payload); break;
                    case 3: records.Insert(r.Next(records.Count + 1), x); break;
                    default: records.RemoveAt(i); break;
                }
            }
            string path = Path.Combine(folder, "generated.journal");
            File.Delete(path);
            using (var journal = new EngineJournal(path))
            {
                foreach (EngineRecord record in records)
                    try { journal.Append(record.Type, record.Header, record.Payload); }
                    catch (ArgumentException) { journal.Append(record.Type, Utf8("{}"), record.Payload); } // the engine takes JSON headers only
                journal.Flush(true);
            }
            return File.ReadAllBytes(path);
        }

        /// <summary>The old journal's bytes changed, or one frame's body changed (or a frame repeated or dropped) and
        /// framed again with its length and CRC-32.</summary>
        private byte[] MutateOld(System.Random r)
        {
            if (r.Next(2) == 0) return Mutate(oldBytes, r);
            var bodies = new List<byte[]>();
            for (int at = 8; at + 12 <= oldBytes.Length;)
            {
                int length = BitConverter.ToInt32(oldBytes, at);
                bodies.Add(oldBytes.Skip(at + 12).Take(length).ToArray());
                at += 12 + length;
            }
            int i = r.Next(bodies.Count);
            switch (r.Next(3))
            {
                case 0: bodies[i] = Mutate(bodies[i], r); break;
                case 1: bodies.Insert(r.Next(bodies.Count + 1), bodies[i]); break;
                default: bodies.RemoveAt(i); break;
            }
            var output = new List<byte>(oldBytes.Take(8));
            foreach (byte[] body in bodies)
            {
                output.AddRange(BitConverter.GetBytes(body.Length));
                output.AddRange(BitConverter.GetBytes(~body.Length));
                output.AddRange(BitConverter.GetBytes(HindsightEngine.Crc32(body)));
                output.AddRange(body);
            }
            return output.ToArray();
        }

        /// <summary>A checkpoint blob with the unpacked length its header claims (4 bytes first): the bytes changed,
        /// or the state changed and packed again.</summary>
        private byte[] MutateCheckpoint(System.Random r)
        {
            if (r.Next(2) == 0) return Mutate(BitConverter.GetBytes(stateBytes.Length).Concat(Zlib.Compress(stateBytes)).ToArray(), r);
            byte[] raw = Mutate(stateBytes, r);
            int claimed = r.Next(4) == 0 ? (int)Huge32[r.Next(Huge32.Length)] : raw.Length;
            return BitConverter.GetBytes(claimed).Concat(Zlib.Compress(raw)).ToArray();
        }
    }
}
