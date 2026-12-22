using System;
using System.Collections.Generic;
using System.IO;

using System.Text;
using Hindsight.Data;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    public sealed class HindsightFileCheckpoint
    {
        public int Step;
        public byte[] Blob;  // codec 1, as the engine journal keeps it
        public long Crc;     // of the blob
        public int Raw;      // the state's bytes before packing
        public bool Damaged; // its blob failed its CRC-32 when read
    }

    /// <summary>What a .hindsight file holds: one scene's steps (each its meta JSON and payload) and checkpoints.</summary>
    public sealed class HindsightFileContents
    {
        public string SceneId;
        /// <summary>Why the steps stop short of what the file lists (a step part is damaged), or null.</summary>
        public string Damage;
        /// <summary>The file these were last read from or written to, as its length and CRC-32; null before there is one.</summary>
        internal long? Mark;
        public readonly List<string> Metas = new List<string>();
        public readonly List<byte[]> Steps = new List<byte[]>();
        public readonly List<HindsightFileCheckpoint> Checkpoints = new List<HindsightFileCheckpoint>();

        public HistoryRecord RecordAt(int index) => EngineStepWriter.RecordOf(Metas[index], Steps[index]);
    }

    /// <summary>The file on disk is not the one the history was last read from or written to: it is not overwritten.</summary>
    internal sealed class HistoryFileChangedException : IOException
    {
        public HistoryFileChangedException(string path) : base("Hindsight: the history file " + path + " changed on disk since Hindsight last read or wrote it; it is not overwritten.") { }
    }

    /// <summary>A scene's history in its own file next to it, <c>Level.unity</c> → <c>Level.hindsight</c> (#198). Format 5,
    /// as Blender keeps it: the engine's index part, then step parts, each packed whole with codec 1 (Optimal), then
    /// the checkpoints' codec 1 blobs. Header: <c>HSU5</c>, the file version (1), the index part's length (u32 LE).
    /// The index part's JSON lists each part's first step, steps, length, unpacked length and CRC-32.</summary>
    public static class HindsightFile
    {
        public const string Extension = "hindsight";
        public const byte Version = 1;
        private const int HeaderSize = 9;
        /// <summary>Steps go into a part until it holds this much before packing (Blender's parts are about 4 MiB).</summary>
        private const int PartRaw = 4 << 20;
        private static readonly byte[] Magic = Encoding.ASCII.GetBytes("HSU5");
        private static readonly ICheckpointCodec Pack = new ZlibCheckpointCodec(System.IO.Compression.CompressionLevel.Optimal);

        [Serializable] private sealed class Doc { public int format; public int file; public string writer; public string scene; public int steps; public int codec; public Part[] parts; public Blob[] checkpoints; }
        [Serializable] private sealed class Part { public long first; public int count; public int len; public int raw; public long crc; public long sig; }
        [Serializable] private sealed class Blob { public int step; public int len; public int raw; public long crc; }

        public static string SiblingOf(string scenePath) => Path.ChangeExtension(scenePath, Extension);

        /// <summary>The full path of a saved scene's history file, or null for a scene not saved under Assets.</summary>
        public static string PathOfScene(string sceneId)
        {
            if (!Guid.TryParseExact(sceneId ?? string.Empty, "N", out _)) return null;
            string scene = AssetDatabase.GUIDToAssetPath(sceneId);
            if (!File.Exists(scene)) return null; // Unity still names a deleted scene's path for a while (#310)
            if (!scene.StartsWith("Assets/", StringComparison.Ordinal) || !scene.EndsWith(".unity", StringComparison.OrdinalIgnoreCase)) return null;
            return Path.GetFullPath(SiblingOf(scene));
        }

        /// <summary>Test hook: how many steps <see cref="Build"/> packed (a reused part packs none).</summary>
        internal static long StepsPacked;

        public static byte[] Build(HindsightFileContents contents) => Build(contents, null);

        /// <summary>Format 5 as Blender saves it: parts the file already holds, whose steps and metas are unchanged (their
        /// signature matches), are copied as packed; only the steps after them are packed. A file that cannot be read
        /// as a previous version just means everything is packed (#181). The last parts are packed again with the new steps
        /// while they are no bigger than those: a step is packed about log2(saves) times, and few small parts are left.</summary>
        private static byte[] Build(HindsightFileContents contents, byte[] previous)
        {
            var blobs = new List<byte[]>();
            var parts = new List<Part>();
            List<KeyValuePair<Part, byte[]>> old = PackedParts(previous);
            int reuse = 0, first = 0;
            for (; reuse < old.Count; reuse++)
            {
                Part was = old[reuse].Key;
                if (was.first != first || was.sig == 0 || was.count > contents.Steps.Count - first
                    || Signature(contents, first, was.count, MetasOf(contents, first, was.count)) != (uint)was.sig) break; // the steps from here on are not the file's
                first += was.count;
            }
            long fresh = SizeOf(contents, first, contents.Steps.Count - first);
            for (; reuse > 0; reuse--)
            {
                int count = old[reuse - 1].Key.count;
                long last = SizeOf(contents, first - count, count); // not the part's raw size: that has the part's own tables in it, so equal steps never joined
                if (last > fresh || fresh + last > PartRaw) break;
                first -= count;
                fresh += last;
            }
            foreach (KeyValuePair<Part, byte[]> kept in old.GetRange(0, reuse))
            {
                parts.Add(kept.Key);
                blobs.Add(kept.Value);
            }
            while (first < contents.Steps.Count)
            {
                int n = 0;
                for (long raw = 0; first + n < contents.Steps.Count && raw < PartRaw; n++) raw += contents.Steps[first + n].Length + contents.Metas[first + n].Length;
                byte[] metas = MetasOf(contents, first, n);
                byte[] part = Format5.BuildPart((ulong)first, contents.Steps.GetRange(first, n), metas).Part;
                byte[] blob = Pack.Compress(part);
                StepsPacked += n;
                parts.Add(new Part { first = first, count = n, len = blob.Length, raw = part.Length, crc = HindsightEngine.Crc32(blob), sig = Signature(contents, first, n, metas) });
                blobs.Add(blob);
                first += n;
            }
            var checkpoints = new List<Blob>();
            foreach (HindsightFileCheckpoint c in contents.Checkpoints)
            {
                checkpoints.Add(new Blob { step = c.Step, len = c.Blob.Length, raw = c.Raw, crc = c.Crc });
                blobs.Add(c.Blob);
            }
            var doc = new Doc
            {
                format = 5, file = Version, writer = "Hindsight for Unity", scene = contents.SceneId, steps = contents.Steps.Count,
                codec = ZlibCheckpointCodec.Id, parts = parts.ToArray(), checkpoints = checkpoints.ToArray()
            };
            byte[] index = Format5.BuildIndex(Encoding.UTF8.GetBytes(JsonUtility.ToJson(doc)));
            var output = new MemoryStream();
            output.Write(Magic, 0, Magic.Length);
            output.WriteByte(Version);
            output.Write(LittleEndian(index.Length), 0, 4);
            output.Write(index, 0, index.Length);
            foreach (byte[] blob in blobs) output.Write(blob, 0, blob.Length);
            return output.ToArray();
        }

        private static long SizeOf(HindsightFileContents c, int first, int n)
        {
            long size = 0;
            for (int i = first; i < first + n; i++) size += c.Steps[i].Length + c.Metas[i].Length;
            return size;
        }

        private static byte[] MetasOf(HindsightFileContents c, int first, int n) => Encoding.UTF8.GetBytes("[" + string.Join(",", c.Metas.GetRange(first, n)) + "]");

        /// <summary>A CRC-32 over each step's CRC-32 and the metas: it changes when any step or meta of the part does.</summary>
        private static uint Signature(HindsightFileContents c, int first, int n, byte[] metas)
        {
            var bytes = new byte[n * 4 + metas.Length];
            for (int i = 0; i < n; i++) BitConverter.GetBytes(HindsightEngine.Crc32(c.Steps[first + i])).CopyTo(bytes, i * 4);
            metas.CopyTo(bytes, n * 4);
            return HindsightEngine.Crc32(bytes);
        }

        /// <summary>The step parts a previous file holds, each with its packed blob, up to the first that is not whole.</summary>
        private static List<KeyValuePair<Part, byte[]>> PackedParts(byte[] bytes)
        {
            var found = new List<KeyValuePair<Part, byte[]>>();
            try
            {
                if (bytes == null || bytes.Length < HeaderSize || bytes[0] != Magic[0] || bytes[1] != Magic[1] || bytes[2] != Magic[2] || bytes[3] != Magic[3] || bytes[4] != Version) return found;
                long indexLength = BitConverter.ToUInt32(bytes, 5);
                if (indexLength <= 0 || indexLength > bytes.Length - HeaderSize) return found;
                Doc doc = HindsightJson.FromJson<Doc>(Encoding.UTF8.GetString(Format5.ReadIndex(Slice(bytes, HeaderSize, (int)indexLength))));
                if (doc == null || doc.format != 5 || doc.file != Version || doc.codec != ZlibCheckpointCodec.Id || doc.parts == null) return found;
                long at = HeaderSize + indexLength;
                foreach (Part part in doc.parts)
                {
                    if (part == null || part.len <= 0 || part.len > bytes.Length - at) break;
                    byte[] blob = Slice(bytes, (int)at, part.len);
                    if (HindsightEngine.Crc32(blob) != (uint)part.crc) break;
                    found.Add(new KeyValuePair<Part, byte[]>(part, blob));
                    at += part.len;
                }
            }
            catch (Exception e) when (e is ArgumentException || e is InvalidDataException || e is OverflowException || e is IndexOutOfRangeException || e is FormatException) { }
            return found;
        }

        /// <summary>Writes the file crash-safely (a <c>.tmp</c> copy, synced, swapped in), after reading the bytes back
        /// and checking every step: a file that would not give the history back is never written. Throws
        /// <see cref="HistoryFileChangedException"/>, writing nothing, when another file has arrived there (#284).</summary>
        public static void Write(string path, HindsightFileContents contents)
        {
            byte[] previous = File.Exists(path) ? File.ReadAllBytes(path) : null;
            if (previous != null && MarkOf(previous) != contents.Mark) throw new HistoryFileChangedException(path);
            byte[] bytes = Build(contents, previous);
            HindsightFileContents back = Read(bytes);
            bool same = back.SceneId == contents.SceneId && back.Steps.Count == contents.Steps.Count && back.Checkpoints.Count == contents.Checkpoints.Count;
            for (int i = 0; same && i < back.Steps.Count; i++)
                same = back.Metas[i] == contents.Metas[i] && HindsightEngine.Crc32(back.Steps[i]) == HindsightEngine.Crc32(contents.Steps[i]) && back.Steps[i].Length == contents.Steps[i].Length;
            if (!same) throw new IOException("Hindsight: the history file built for " + path + " does not read back as written; the history is kept as it was.");
            string temporary = path + ".tmp"; // Unity skips *.tmp, so it is never imported
            using (var file = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                file.Write(bytes, 0, bytes.Length);
                file.Flush(true);
            }
            if (File.Exists(path)) File.Replace(temporary, path, null);
            else File.Move(temporary, path);
            contents.Mark = back.Mark;
        }

        internal static long MarkOf(byte[] bytes) => (long)bytes.Length << 32 | HindsightEngine.Crc32(bytes);

        /// <summary>A free name next to a history file for this editor's own history: <c>Level (yours).hindsight</c>.</summary>
        internal static string OwnPathBeside(string path)
        {
            string stem = Path.Combine(Path.GetDirectoryName(path), Path.GetFileNameWithoutExtension(path)) + " (yours", own = stem + ")." + Extension;
            for (int i = 2; File.Exists(own); i++) own = stem + " " + i + ")." + Extension;
            return own;
        }

        /// <summary>The other files under Assets that hold the history of the scene with this file: this editor's own ones
        /// (<see cref="OwnPathBeside"/>), also after the scene was renamed, and the <c>.tmp</c> copies a crash left.</summary>
        internal static List<string> OthersOf(string sceneId, string path)
        {
            var others = new List<string>();
            if (File.Exists(path + ".tmp")) others.Add(path + ".tmp");
            string beside = Path.GetFullPath(Path.ChangeExtension(path, null) + " (yours");
            foreach (string file in Directory.GetFiles(Application.dataPath, "* (yours*." + Extension, SearchOption.AllDirectories))
            {
                if (File.Exists(Path.ChangeExtension(file, ".unity"))) continue; // a scene with that name: its own history
                bool its;
                try { its = Read(file).SceneId == sceneId; }
                catch (Exception e) when (e is IOException || e is InvalidDataException || e is UnauthorizedAccessException)
                {
                    its = Path.GetFullPath(file).StartsWith(beside, StringComparison.OrdinalIgnoreCase);
                }
                if (!its) continue;
                others.Add(file);
                if (File.Exists(file + ".tmp")) others.Add(file + ".tmp");
            }
            return others;
        }

        public static HindsightFileContents Read(string path) => Read(File.ReadAllBytes(path));

        /// <summary>The file's history; <see cref="InvalidDataException"/> for anything damaged, cut short or crafted,
        /// before any memory is sized by what the file claims. A checkpoint failing its CRC-32 is kept, marked damaged;
        /// a damaged step part keeps the steps before it, with <see cref="HindsightFileContents.Damage"/> saying so.</summary>
        public static HindsightFileContents Read(byte[] bytes)
        {
            try
            {
                HindsightFileContents contents = Parse(bytes);
                contents.Mark = MarkOf(bytes);
                return contents;
            }
            catch (Exception e) when (e is ArgumentException || e is OverflowException || e is IndexOutOfRangeException || e is FormatException)
            {
                throw new InvalidDataException("the history file is damaged (" + e.Message + ")", e);
            }
        }

        private static HindsightFileContents Parse(byte[] bytes)
        {
            if (bytes.Length < HeaderSize || bytes[0] != Magic[0] || bytes[1] != Magic[1] || bytes[2] != Magic[2] || bytes[3] != Magic[3])
                throw new InvalidDataException("it is not a Hindsight history file");
            if (bytes[4] != Version)
                throw new InvalidDataException(bytes[4] > Version ? "it was written by a newer Hindsight (file version " + bytes[4] + ")" : "its file version " + bytes[4] + " is unknown");
            long indexLength = BitConverter.ToUInt32(bytes, 5);
            if (indexLength == 0 || indexLength > bytes.Length - HeaderSize) throw new InvalidDataException("its index part is cut short");
            Doc doc;
            try { doc = HindsightJson.FromJson<Doc>(Encoding.UTF8.GetString(Format5.ReadIndex(Slice(bytes, HeaderSize, (int)indexLength)))); }
            catch (ArgumentException e) { throw new InvalidDataException("its index part is damaged", e); }
            if (doc != null && doc.format > 5) throw new InvalidDataException("it was written by a newer Hindsight (format " + doc.format + ")");
            if (doc == null || doc.format != 5 || doc.file != Version || doc.codec != ZlibCheckpointCodec.Id || doc.steps < 0 || doc.parts == null || doc.checkpoints == null)
                throw new InvalidDataException("its index part is not a Unity history's");

            var contents = new HindsightFileContents { SceneId = doc.scene };
            long at = HeaderSize + indexLength, listed = 0;
            for (int p = 0; p < doc.parts.Length; p++)
            {
                Part part = doc.parts[p];
                if (part == null || part.first != listed || part.count <= 0 || part.count > doc.steps - listed)
                    throw new InvalidDataException("step part " + p + " does not follow the one before it");
                byte[] blob = Take(bytes, ref at, part.len, part.raw, "step part " + p);
                listed += part.count;
                if (contents.Damage != null) continue; // the steps after a damaged part change a state no longer known
                try
                {
                    if (HindsightEngine.Crc32(blob) != (uint)part.crc) throw new InvalidDataException("its checksum does not match");
                    var (first, steps, metas) = Format5.ReadPart(Pack.Decompress(blob, part.raw));
                    if ((long)first != part.first || steps.Count != part.count || metas == null)
                        throw new InvalidDataException("it does not hold what the index part says");
                    contents.Metas.AddRange(EngineStepWriter.SplitMetas(metas, steps.Count));
                    contents.Steps.AddRange(steps);
                }
                catch (InvalidDataException e)
                {
                    // As Blender's format 5 keeps what survives a damaged part (#69): the steps before it.
                    contents.Damage = "step part " + p + " is damaged (" + e.Message + "); the first " + contents.Steps.Count + " of " + doc.steps + " steps were read";
                }
            }
            if (listed != doc.steps) throw new InvalidDataException("it lists " + listed + " steps, not " + doc.steps);
            for (int c = 0; c < doc.checkpoints.Length; c++)
            {
                Blob checkpoint = doc.checkpoints[c];
                if (checkpoint == null || checkpoint.step < 0 || checkpoint.step > doc.steps) throw new InvalidDataException("full scene copy " + c + " is not at a step");
                byte[] blob = Take(bytes, ref at, checkpoint.len, checkpoint.raw, "full scene copy " + c);
                if (checkpoint.step > contents.Steps.Count) continue; // past the steps read
                contents.Checkpoints.Add(new HindsightFileCheckpoint
                {
                    Step = checkpoint.step, Blob = blob, Crc = checkpoint.crc, Raw = checkpoint.raw, Damaged = HindsightEngine.Crc32(blob) != (uint)checkpoint.crc
                });
            }
            if (at != bytes.Length) throw new InvalidDataException("it has " + (bytes.Length - at) + " bytes after its last part");
            return contents;
        }

        /// <summary>The next blob, checked to lie in the file and, when it is zlib, to unpack to no more than zlib can (about
        /// 1032:1); zstd checkpoints (#199) can pack tighter, and the engine refuses an implausible size itself.</summary>
        private static byte[] Take(byte[] bytes, ref long at, int length, int raw, string what)
        {
            if (length <= 0 || length > bytes.Length - at) throw new InvalidDataException(what + " is cut short");
            if (raw < 0 || raw > ZlibCheckpointCodec.MostRaw || (bytes[at] == ZlibCheckpointCodec.Id && raw > (long)length * 1032 + 64)) throw new InvalidDataException(what + " claims an impossible size");
            byte[] blob = Slice(bytes, (int)at, length);
            at += length;
            return blob;
        }

        private static byte[] Slice(byte[] bytes, int offset, int length)
        {
            var slice = new byte[length];
            Buffer.BlockCopy(bytes, offset, slice, 0, length);
            return slice;
        }

        private static byte[] LittleEndian(int value) => new[] { (byte)value, (byte)(value >> 8), (byte)(value >> 16), (byte)(value >> 24) };
    }
}
