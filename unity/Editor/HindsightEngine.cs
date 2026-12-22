using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using Microsoft.Win32.SafeHandles;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Data
{
    /// <summary>The shared Rust engine's C ABI (native/cabi/include/hindsight.h, made by cbindgen), one declaration
    /// per function; EngineBridgeTests checks every one against the header. Pointers the caller owns are pinned
    /// arrays; handles are SafeHandles, so a handle is released once, also when its owner is only collected.</summary>
    internal static class HindsightNative
    {
        private const string Lib = "hindsight";

        [DllImport(Lib)] internal static extern nuint hs_last_error(byte[] out_, nuint cap);
        [DllImport(Lib)] internal static extern void hs_buf_free(HsBuf b);
        [DllImport(Lib)] internal static extern uint hs_crc32(byte[] data, nuint n);
        [DllImport(Lib)] internal static extern int hs_journal_open(byte[] path, [MarshalAs(UnmanagedType.U1)] bool discard, out JournalHandle out_, out RecordsHandle records);
        [DllImport(Lib)] internal static extern int hs_journal_append(JournalHandle j, byte rtype, byte[] header, nuint header_len, byte[] payload, nuint payload_len);
        [DllImport(Lib)] internal static extern int hs_journal_flush(JournalHandle j, [MarshalAs(UnmanagedType.U1)] bool fsync);
        [DllImport(Lib)] internal static extern ulong hs_journal_size(JournalHandle j);
        [DllImport(Lib)] internal static extern int hs_journal_read(JournalHandle j, out RecordsHandle out_);
        [DllImport(Lib)] internal static extern int hs_journal_close(IntPtr j);
        [DllImport(Lib)] internal static extern nuint hs_records_count(RecordsHandle r);
        [DllImport(Lib)] internal static extern int hs_records_get(RecordsHandle r, nuint i, out byte rtype, out IntPtr header, out nuint header_len, out IntPtr payload, out nuint payload_len);
        [DllImport(Lib)] internal static extern void hs_records_free(IntPtr r);
        [DllImport(Lib)] internal static extern int hs_f5_index_build(byte[] doc, nuint len, out HsBuf out_);
        [DllImport(Lib)] internal static extern int hs_f5_index_read(byte[] part, nuint len, out nuint doc_off, out nuint doc_len);
        [DllImport(Lib)] internal static extern int hs_f5_part_build(ulong first, HsSlice[] steps, uint[] crcs, nuint n, byte[] metas, nuint metas_len, out HsBuf out_, out nuint begin, out uint crc);
        [DllImport(Lib)] internal static extern int hs_f5_part_read(byte[] part, nuint len, out PartHandle out_);
        [DllImport(Lib)] internal static extern int hs_f5_part_salvage(byte[] part, nuint len, nuint n, nuint begin, out PartHandle out_);
        [DllImport(Lib)] internal static extern ulong hs_part_first(PartHandle p);
        [DllImport(Lib)] internal static extern nuint hs_part_count(PartHandle p);
        [DllImport(Lib)] internal static extern int hs_part_step(PartHandle p, nuint i, out nuint off, out ulong len, out uint crc);
        [DllImport(Lib)] internal static extern int hs_part_metas(PartHandle p, out nuint off, out nuint len);
        [DllImport(Lib)] internal static extern void hs_part_free(IntPtr p);
        [DllImport(Lib)] internal static extern HistoryHandle hs_history_new();
        [DllImport(Lib)] internal static extern void hs_history_free(IntPtr h);
        [DllImport(Lib)] internal static extern int hs_history_push(HistoryHandle h, byte[] step, nuint len);
        [DllImport(Lib)] internal static extern nuint hs_history_len(HistoryHandle h);
        [DllImport(Lib)] internal static extern nuint hs_history_cursor(HistoryHandle h);
        [DllImport(Lib)] internal static extern int hs_history_step(HistoryHandle h, nuint i, out IntPtr data, out nuint len);
        [DllImport(Lib)] internal static extern int hs_history_goto(HistoryHandle h, nuint pos, out nuint from, out nuint to);
        [DllImport(Lib)] internal static extern nuint hs_history_drop_oldest(HistoryHandle h, nuint n);
        // The delta codec, the codec and the step container (#203); a buffer the engine writes into is passed as ref to its first byte.
        [DllImport(Lib)] internal static extern int hs_delta_diff(byte[] old, byte[] new_, nuint n, nuint isz, nuint w, out HsBuf out_idx, out HsBuf out_vals);
        [DllImport(Lib)] internal static extern int hs_delta_apply(ref byte arr, nuint arr_len, byte[] idx, nuint idx_len, byte[] vals, nuint vals_len, nuint isz, nuint w, [MarshalAs(UnmanagedType.U1)] bool xor, [MarshalAs(UnmanagedType.U1)] bool forward);
        [DllImport(Lib)] internal static extern int hs_delta_pack(byte[] idx, nuint idx_len, byte[] vals, nuint vals_len, nuint isz, nuint w, [MarshalAs(UnmanagedType.U1)] bool predict, out byte out_code, out HsBuf out_index, out HsBuf out_vals);
        [DllImport(Lib)] internal static extern int hs_delta_unpack(byte[] index, nuint index_len, byte code, nuint k, byte[] vals, nuint vals_len, nuint isz, nuint w, [MarshalAs(UnmanagedType.U1)] bool add, ref byte idx_out, nuint idx_out_len, ref byte vals_out, nuint vals_out_len);
        [DllImport(Lib)] internal static extern int hs_codec_compress(byte[] data, nuint n, byte[] name, [MarshalAs(UnmanagedType.U1)] bool strong, out HsBuf out_);
        [DllImport(Lib)] internal static extern int hs_codec_decompress(byte[] blob, nuint n, long expected, out HsBuf out_);
        [DllImport(Lib)] internal static extern int hs_step_encoding(byte[] blob, nuint n, out byte out_);
        [DllImport(Lib)] internal static extern int hs_steps_apply(HsSlice[] blobs, nuint n, ref HsArray arrays, nuint narr, [MarshalAs(UnmanagedType.U1)] bool forward, nuint threads, out nuint out_done);
    }

    /// <summary>Bytes the engine allocated (hs_buf_free gives them back).</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct HsBuf { public IntPtr data; public nuint len; }

    /// <summary>Bytes the caller owns.</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct HsSlice { public IntPtr data; public nuint len; }

    /// <summary>One channel array for hs_steps_apply; `changed` is a byte so the struct stays blittable and `ref arrays[0]` passes the whole array.</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct HsArray { public IntPtr key; public nuint key_len; public IntPtr data; public nuint len; public nuint isz; public byte changed; }

    /// <summary>Hindsight was updated while its engine was loaded.</summary>
    public sealed class EngineOutdatedException : DllNotFoundException
    {
        public const string Sentence = "Restart Unity to finish updating Hindsight.";
        public EngineOutdatedException() : base(Sentence) { }
    }

    internal abstract class EngineHandle : SafeHandleZeroOrMinusOneIsInvalid
    {
        protected EngineHandle() : base(true) { }

        protected override bool ReleaseHandle()
        {
            Free(handle);
            HindsightEngine.Released();
            return true;
        }

        protected abstract void Free(IntPtr h);
    }

    // The journal's close flushes and syncs; its error is lost here, so writers flush (and see errors) after each append.
    internal sealed class JournalHandle : EngineHandle { protected override void Free(IntPtr h) => HindsightNative.hs_journal_close(h); }
    internal sealed class RecordsHandle : EngineHandle { protected override void Free(IntPtr h) => HindsightNative.hs_records_free(h); }
    internal sealed class PartHandle : EngineHandle { protected override void Free(IntPtr h) => HindsightNative.hs_part_free(h); }
    internal sealed class HistoryHandle : EngineHandle { protected override void Free(IntPtr h) => HindsightNative.hs_history_free(h); }

    /// <summary>Loading the engine and turning its error codes into exceptions; no exception or panic crosses the
    /// boundary (the engine catches its panics and returns <see cref="ErrPanic"/>).</summary>
    public static class HindsightEngine
    {
        public const int Ok = 0, ErrArg = 1, ErrIo = 2, ErrClosed = 3, ErrDamaged = 4, ErrPanic = 5;

        private static long released;
        private static bool loaded, outdated;

        private const string EngineFileKey = "Hindsight.EngineFile";

        /// <summary>Native handles released so far in this domain (disposed or finalized).</summary>
        public static long HandlesReleased => Interlocked.Read(ref released);

        internal static void Released() => Interlocked.Increment(ref released);

        /// <summary>This platform's engine plugin in the package (tools/build_unity_plugins.sh builds all three, #201).</summary>
        public static string PluginFile =>
            RuntimeInformation.IsOSPlatform(OSPlatform.Windows) ? "Plugins/x86_64/hindsight.dll (Windows x64)"
            : RuntimeInformation.IsOSPlatform(OSPlatform.OSX) ? (RuntimeInformation.ProcessArchitecture == Architecture.Arm64
                ? "Plugins/macOS/arm64/libhindsight.dylib (macOS, Apple Silicon)" : "Plugins/macOS/x86_64/libhindsight.dylib (macOS, Intel)")
            : "Plugins/Linux/x86_64/libhindsight.so (Linux x64)";

        /// <summary>The exception for an engine error code, with the engine's words.</summary>
        public static Exception ToException(int code, string words)
        {
            switch (code)
            {
                case ErrArg: return new ArgumentException(words);
                case ErrIo: return new IOException(words);
                case ErrClosed: return new ObjectDisposedException("journal", words);
                case ErrDamaged: return new InvalidDataException(words);
                case ErrPanic: return new InvalidOperationException("Hindsight's engine hit a bug: " + words);
                default: return new InvalidOperationException("Hindsight's engine failed with error " + code + ": " + words);
            }
        }

        /// <summary>Unity keeps a loaded engine until it restarts. SessionState lives just as long, so a file that differs
        /// from the session's first one means these scripts could run on an older engine.</summary>
        [InitializeOnLoadMethod]
        private static void CheckEngineFile()
        {
            outdated = false;
            string scripts = UnityEditor.Compilation.CompilationPipeline.GetAssemblyDefinitionFilePathFromAssemblyName("Hindsight.Data");
            if (string.IsNullOrEmpty(scripts)) return;
            string root = Path.GetDirectoryName(Path.GetDirectoryName(FileUtil.GetPhysicalPath(scripts)));
            string now;
            try { now = Hash128.Compute(File.ReadAllBytes(Path.Combine(root, PluginFile.Substring(0, PluginFile.IndexOf(" ("))))).ToString(); }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { return; } // EnsureLoaded names a missing file
            string first = SessionState.GetString(EngineFileKey, now);
            SessionState.SetString(EngineFileKey, first);
            outdated = first != now;
            if (outdated) loaded = false;
        }

        /// <summary>Throws a clear error when the plugin is missing or does not load, naming its file and platform,
        /// and <see cref="EngineOutdatedException"/> after an update until Unity restarts.</summary>
        public static void EnsureLoaded()
        {
            if (loaded) return;
            if (outdated) throw new EngineOutdatedException();
            try { HindsightNative.hs_crc32(null, 0); }
            catch (Exception e) when (e is DllNotFoundException || e is EntryPointNotFoundException || e is BadImageFormatException)
            {
                throw new DllNotFoundException("Hindsight can't record: its engine didn't load. The file " + PluginFile
                    + " is missing or doesn't work on this computer (" + e.Message + "). Reinstall the package.", e);
            }
            loaded = true;
        }

        /// <summary>The self-check's (#274): the plugin loads and has every function <paramref name="declarations"/>
        /// (this package's, by default) calls, so it was built from the same header as the scripts.</summary>
        public static void CheckPlugin(Type declarations = null)
        {
            EnsureLoaded();
            foreach (System.Reflection.MethodInfo m in (declarations ?? typeof(HindsightNative)).GetMethods(
                         System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic))
            {
                try { Marshal.Prelink(m); }
                catch (EntryPointNotFoundException e)
                {
                    throw new EntryPointNotFoundException("Hindsight's engine file " + PluginFile + " has no " + m.Name
                        + ": it comes from another version of Hindsight. Reinstall the package.", e);
                }
            }
        }

        /// <summary>CRC-32 (zlib's), as format 5 and the journal check it.</summary>
        public static uint Crc32(byte[] data)
        {
            EnsureLoaded();
            return HindsightNative.hs_crc32(data, Len(data));
        }

        /// <summary>A blob of the engine's codec <paramref name="codec"/> ("zstd", "lz4" or "zlib"): its id byte, then the data.</summary>
        public static byte[] Compress(byte[] raw, string codec)
        {
            EnsureLoaded();
            Check(HindsightNative.hs_codec_compress(raw, Len(raw), Encoding.UTF8.GetBytes(codec + "\0"), false, out HsBuf blob));
            return Take(blob);
        }

        /// <summary>A blob of any engine codec, which must unpack to <paramref name="expected"/> bytes;
        /// <see cref="InvalidDataException"/> when it is damaged or doesn't.</summary>
        public static byte[] Decompress(byte[] blob, long expected)
        {
            EnsureLoaded();
            Check(HindsightNative.hs_codec_decompress(blob, Len(blob), expected, out HsBuf raw));
            return Take(raw);
        }

        internal static void Check(int code)
        {
            if (code != Ok) throw ToException(code, LastError());
        }

        private static string LastError()
        {
            var words = new byte[512];
            int n = (int)HindsightNative.hs_last_error(words, (nuint)words.Length);
            if (n >= words.Length)
            {
                words = new byte[n + 1];
                n = Math.Min(n, (int)HindsightNative.hs_last_error(words, (nuint)words.Length));
            }
            return Encoding.UTF8.GetString(words, 0, n);
        }

        internal static nuint Len(byte[] bytes) => (nuint)(bytes?.Length ?? 0);

        internal static byte[] Copy(IntPtr data, nuint len)
        {
            var bytes = new byte[checked((int)len)];
            if (bytes.Length > 0) Marshal.Copy(data, bytes, 0, bytes.Length);
            return bytes;
        }

        /// <summary><paramref name="len"/> bytes of <paramref name="source"/> from <paramref name="off"/>, checked
        /// again here since the offsets come from a file.</summary>
        internal static byte[] Slice(byte[] source, nuint off, ulong len)
        {
            if ((ulong)off > (ulong)source.Length || len > (ulong)source.Length - (ulong)off)
                throw new InvalidDataException("it points outside its own data");
            var bytes = new byte[(int)len];
            Buffer.BlockCopy(source, (int)off, bytes, 0, bytes.Length);
            return bytes;
        }

        internal static byte[] Take(HsBuf buf)
        {
            try { return Copy(buf.data, buf.len); }
            finally { HindsightNative.hs_buf_free(buf); }
        }
    }

    /// <summary>One journal record: its type (1 STEP to 8), header JSON and payload.</summary>
    public readonly struct EngineRecord
    {
        public readonly byte Type;
        public readonly byte[] Header;
        public readonly byte[] Payload;

        public EngineRecord(byte type, byte[] header, byte[] payload)
        {
            Type = type;
            Header = header;
            Payload = payload;
        }
    }

    /// <summary>The engine's journal (the crash journal of #180): records appended, flushed and read back. A broken
    /// tail is cut off when it opens. One thread at a time.</summary>
    public sealed class EngineJournal : IDisposable
    {
        public const byte StepRecord = 1;
        private readonly JournalHandle handle;

        public EngineJournal(string path)
        {
            HindsightEngine.EnsureLoaded();
            int code = HindsightNative.hs_journal_open(Encoding.UTF8.GetBytes(path + "\0"), false, out handle, out RecordsHandle records);
            records.Dispose(); // shortcut: Read() gives the same records (torn tail cut); handing these back would save a pass at capture start
            HindsightEngine.Check(code);
        }

        /// <summary>Appends a record (buffered until <see cref="Flush"/>); a null header is {}.</summary>
        public void Append(byte type, byte[] header, byte[] payload) =>
            HindsightEngine.Check(HindsightNative.hs_journal_append(handle, type, header, HindsightEngine.Len(header), payload, HindsightEngine.Len(payload)));

        public void Flush(bool fsync) => HindsightEngine.Check(HindsightNative.hs_journal_flush(handle, fsync));

        /// <summary>The records on the disk now (flush first for buffered ones).</summary>
        public List<EngineRecord> Read()
        {
            HindsightEngine.Check(HindsightNative.hs_journal_read(handle, out RecordsHandle records));
            using (records) return Copy(records);
        }

        /// <summary>Flushes, syncs and closes it.</summary>
        public void Dispose() => handle.Dispose();

        private static List<EngineRecord> Copy(RecordsHandle records)
        {
            int count = (int)HindsightNative.hs_records_count(records);
            var list = new List<EngineRecord>(count);
            for (int i = 0; i < count; i++)
            {
                HindsightEngine.Check(HindsightNative.hs_records_get(records, (nuint)i, out byte type, out IntPtr header, out nuint headerLen, out IntPtr payload, out nuint payloadLen));
                list.Add(new EngineRecord(type, HindsightEngine.Copy(header, headerLen), HindsightEngine.Copy(payload, payloadLen)));
            }
            return list;
        }
    }

    /// <summary>Format 5's step parts: steps with their CRC-32s and the metas JSON, bounds-checked when read.</summary>
    public static class Format5
    {
        /// <summary>A step part of <paramref name="steps"/> numbered from <paramref name="first"/> on; where its steps
        /// begin and the whole part's CRC-32 go in the index part.</summary>
        public static (byte[] Part, long Begin, uint Crc) BuildPart(ulong first, IReadOnlyList<byte[]> steps, byte[] metas)
        {
            HindsightEngine.EnsureLoaded();
            var pins = new GCHandle[steps.Count];
            var slices = new HsSlice[steps.Count];
            var crcs = new uint[steps.Count];
            try
            {
                for (int i = 0; i < steps.Count; i++)
                {
                    pins[i] = GCHandle.Alloc(steps[i], GCHandleType.Pinned);
                    slices[i] = new HsSlice { data = pins[i].AddrOfPinnedObject(), len = (nuint)steps[i].Length };
                    crcs[i] = HindsightEngine.Crc32(steps[i]);
                }
                HindsightEngine.Check(HindsightNative.hs_f5_part_build(first, slices, crcs, (nuint)steps.Count, metas, HindsightEngine.Len(metas),
                    out HsBuf part, out nuint begin, out uint crc));
                return (HindsightEngine.Take(part), (long)begin, crc);
            }
            finally
            {
                foreach (GCHandle pin in pins) if (pin.IsAllocated) pin.Free();
            }
        }

        /// <summary>The index part around <paramref name="doc"/> (its JSON).</summary>
        public static byte[] BuildIndex(byte[] doc)
        {
            HindsightEngine.EnsureLoaded();
            HindsightEngine.Check(HindsightNative.hs_f5_index_build(doc, HindsightEngine.Len(doc), out HsBuf part));
            return HindsightEngine.Take(part);
        }

        /// <summary>The JSON an index part holds; <see cref="InvalidDataException"/> when it is damaged or not an index part.</summary>
        public static byte[] ReadIndex(byte[] part)
        {
            HindsightEngine.EnsureLoaded();
            HindsightEngine.Check(HindsightNative.hs_f5_index_read(part, HindsightEngine.Len(part), out nuint off, out nuint len));
            return HindsightEngine.Slice(part, off, len);
        }

        /// <summary>A step part's steps, each checked against its CRC-32, and its metas (null when they are damaged).
        /// <see cref="InvalidDataException"/> when the part or a step is damaged.</summary>
        public static (ulong First, List<byte[]> Steps, byte[] Metas) ReadPart(byte[] part)
        {
            HindsightEngine.EnsureLoaded();
            HindsightEngine.Check(HindsightNative.hs_f5_part_read(part, HindsightEngine.Len(part), out PartHandle handle));
            using (handle)
            {
                ulong first = HindsightNative.hs_part_first(handle);
                int count = (int)HindsightNative.hs_part_count(handle);
                var steps = new List<byte[]>(count); // the engine checked that the step table fits in the part
                for (int i = 0; i < count; i++)
                {
                    HindsightEngine.Check(HindsightNative.hs_part_step(handle, (nuint)i, out nuint off, out ulong len, out uint crc));
                    byte[] step = HindsightEngine.Slice(part, off, len);
                    if (HindsightEngine.Crc32(step) != crc) throw new InvalidDataException("step " + (first + (ulong)i) + " is damaged");
                    steps.Add(step);
                }
                int code = HindsightNative.hs_part_metas(handle, out nuint metasOff, out nuint metasLen);
                if (code == HindsightEngine.ErrDamaged) return (first, steps, null);
                HindsightEngine.Check(code);
                return (first, steps, HindsightEngine.Slice(part, metasOff, metasLen));
            }
        }
    }

    /// <summary>The engine's history of step blobs (the rules #179 jumps with): push at the cursor, go to a step,
    /// drop the oldest.</summary>
    public sealed class EngineHistory : IDisposable
    {
        private readonly HistoryHandle handle;

        public EngineHistory()
        {
            HindsightEngine.EnsureLoaded();
            handle = HindsightNative.hs_history_new();
        }

        public int Count => (int)HindsightNative.hs_history_len(handle);
        public int Cursor => (int)HindsightNative.hs_history_cursor(handle);

        /// <summary>A new step at the cursor (copied): the steps after the cursor go.</summary>
        public void Push(byte[] step) => HindsightEngine.Check(HindsightNative.hs_history_push(handle, step, HindsightEngine.Len(step)));

        public byte[] Step(int index)
        {
            if (index < 0) throw new ArgumentOutOfRangeException(nameof(index));
            HindsightEngine.Check(HindsightNative.hs_history_step(handle, (nuint)index, out IntPtr data, out nuint len));
            return HindsightEngine.Copy(data, len);
        }

        /// <summary>Moves the cursor (clamped); forward the caller redoes steps From..To-1, backward it undoes From-1
        /// down to To.</summary>
        public (int From, int To) Goto(int position)
        {
            HindsightEngine.Check(HindsightNative.hs_history_goto(handle, (nuint)Math.Max(position, 0), out nuint from, out nuint to));
            return ((int)from, (int)to);
        }

        public int DropOldest(int count) => (int)HindsightNative.hs_history_drop_oldest(handle, (nuint)Math.Max(count, 0));

        public void Dispose() => handle.Dispose();
    }
}
