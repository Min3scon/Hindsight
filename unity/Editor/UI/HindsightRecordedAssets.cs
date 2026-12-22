using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>Which versions of guarded assets this computer recorded itself. A history can come from anywhere, so a
    /// guarded asset is written back without a question only when its exact version was read from this path here before.
    /// The list is outside every project, so none can bring its own.</summary>
    internal static class HindsightRecordedAssets
    {
        // Their import or a build can run code or start another program: Unity's plug-in list, Gradle's files, wrappers
        // that are written as C#, and scenes of 3D programs Unity opens to convert them.
        private static readonly string[] Kinds =
        {
            ".winmd", ".so", ".dylib", ".bundle", ".framework", ".a", ".lib", ".jar", ".aar", ".androidlib", ".java", ".kt", ".jslib", ".jspre",
            ".c", ".cc", ".cpp", ".h", ".hpp", ".m", ".mm", ".swift", ".bc", ".def", ".xib", ".plugin", ".xcframework", ".prx", ".sprx", ".suprx", ".rpl", ".xex", ".nro", ".storyboard",
            ".inputactions", ".gradle", ".properties", ".config",
            ".blend", ".ma", ".mb", ".max", ".c4d", ".jas", ".lxo"
        };
        internal static readonly string UserFolder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData, Environment.SpecialFolderOption.Create), "Hindsight");
        // Tests put their own here (null: the user's again); it stays over a domain reload and ends with the editor.
        internal static string Folder
        {
            get => SessionState.GetString("Hindsight.RecordedAssets.Folder", UserFolder);
            set
            {
                Forget();
                if (value != null) SessionState.SetString("Hindsight.RecordedAssets.Folder", value);
                else SessionState.EraseString("Hindsight.RecordedAssets.Folder");
            }
        }
        private static string ListPath => Path.Combine(Folder, "recorded-assets.txt");
        // One line per version: SHA-256 of where it is, a space, SHA-256 of its file and .meta. Locked: Add's tasks write it.
        private static readonly HashSet<string> lines = new HashSet<string>(StringComparer.Ordinal);
        private static readonly List<Task> adding = new List<Task>();

        internal static bool Guards(string path) => IsKind(path) || ThroughLink(path);

        /// <summary>Also a version whose .meta can choose a project's or package's own importer. A backslash can spell the name.</summary>
        internal static bool Guards(string path, byte[] meta)
        {
            if (Guards(path)) return true;
            string text = meta == null ? "" : Encoding.UTF8.GetString(meta);
            return text.IndexOf("ScriptedImporter", StringComparison.Ordinal) >= 0 || text.IndexOf('\\') >= 0;
        }

        /// <summary>This version was at this path on this computer, or its user said yes to it. Null: no file.</summary>
        internal static void Add(string path, byte[] file, byte[] meta)
        {
            if (Guards(path, meta)) Later(Hash(Place(path)) + " ", place => new List<string> { place + Version(file, meta) });
        }

        // A yes for the whole history, while that is read. Only the main thread knows where an asset is now, so the task
        // can't add the versions itself: the first update after it does, or Flush.
        private static Task<List<AssetChange>> reading;
        private static Action whenRead;

        /// <summary>Adds each version these changes name in <paramref name="store"/> that is guarded only for the importer its .meta chooses.</summary>
        internal static void AddScriptImported(Task<List<AssetChange>> changes, Func<IEnumerable<AssetChange>, List<(string Path, string File, string Meta)>> versions, AssetBlobStore store)
        {
            FinishReading(); // the yes before this one
            reading = changes;
            whenRead = () => AddScriptImported(versions(changes.Result), store);
            EditorApplication.update += AfterReading;
        }

        private static void AfterReading() { if (reading == null || reading.IsCompleted) FinishReading(); }

        private static void FinishReading()
        {
            EditorApplication.update -= AfterReading;
            if (reading == null) return;
            reading = null;
            try { whenRead(); }
            catch (AggregateException e) { Debug.LogException(e); } // nothing is added: asked about
        }

        private static void AddScriptImported(List<(string Path, string File, string Meta)> versions, AssetBlobStore store) => Later("", _ =>
        {
            var added = new List<string>();
            foreach (var version in versions)
                try
                {
                    byte[] meta = store.Get(version.Meta);
                    if (!Guards(version.Path) && Guards(version.Path, meta)) added.Add(Hash(Place(version.Path)) + " " + Version(store.Get(version.File), meta));
                }
                catch (Exception e) when (e is IOException || e is InvalidDataException || e is UnauthorizedAccessException) { } // not on the list: asked about
            return added;
        });

        // Off the main thread, since hashing a big file takes a while. Until it is done the version counts as not recorded, and Has waits for it.
        private static void Later(string place, Func<string, List<string>> make)
        {
            string list = ListPath;
            adding.RemoveAll(t => t.IsCompleted);
            adding.Add(Task.Run(() => Write(list, make(place))));
        }

        /// <summary>Waits until every version added so far is on the list. Main thread.</summary>
        internal static void Flush()
        {
            FinishReading();
            Task.WaitAll(adding.ToArray());
        }

        internal static bool Has(string path, byte[] file, byte[] meta)
        {
            string line = Hash(Place(path)) + " " + Version(file, meta);
            if (IsListed(line)) return true;
            // The jump the user just said yes to doesn't wait for the rest of the history.
            foreach (Task task in adding.ToArray())
            {
                task.Wait();
                if (IsListed(line)) return true;
            }
            Flush();
            Read(); // another editor may have added it
            return IsListed(line);
        }

        /// <summary>An asset renamed or moved here keeps its recorded versions.</summary>
        internal static void Moved(string from, string to)
        {
            Flush();
            Read();
            string old = Hash(Place(from)) + " ", now = Hash(Place(to)) + " ";
            var moved = new List<string>();
            lock (lines) foreach (string line in lines) if (line.StartsWith(old, StringComparison.Ordinal)) moved.Add(now + line.Substring(old.Length));
            if (moved.Count > 0) Write(ListPath, moved);
        }

        internal static void Forget() // tests: as in a new session
        {
            Flush();
            lock (lines) lines.Clear();
            HindsightAssetHistory.ForgetSession();
        }

        private static bool IsListed(string line) { lock (lines) return lines.Contains(line); }

        private static bool IsKind(string path) => Array.Exists(Kinds, k => path.EndsWith(k, StringComparison.OrdinalIgnoreCase));

        private static string Version(byte[] file, byte[] meta) => Hash(Hash(file) + "\n" + Hash(meta));

        internal static string Hash(string text) => Hash(Encoding.UTF8.GetBytes(text));

        // An array read from a file is never changed, so its hash is kept for as long as the array is.
        private static readonly ConditionalWeakTable<byte[], string> hashes = new ConditionalWeakTable<byte[], string>();
        private static string Hash(byte[] bytes) => bytes == null ? "none" : hashes.GetValue(bytes, Digest);

        private const int Piece = 1 << 20;

        // A big file: SHA-256 of its pieces' SHA-256s, on every core. Its name says so, or the file of those hashes would have the same one.
        internal static string Digest(byte[] bytes)
        {
            if (bytes.Length <= Piece) return Hex(Sha(bytes, 0, bytes.Length));
            var pieces = new byte[((bytes.Length - 1) / Piece + 1) * 32];
            Parallel.For(0, pieces.Length / 32, i => Buffer.BlockCopy(Sha(bytes, i * Piece, Math.Min(Piece, bytes.Length - i * Piece)), 0, pieces, i * 32, 32));
            return "pieces " + Hex(Sha(pieces, 0, pieces.Length));
        }

        private static string Hex(byte[] bytes) => BitConverter.ToString(bytes).Replace("-", "");

        // The system's SHA-256: Unity's own C# one does about 45 MB a second. Used only where it gives the same answer.
        internal static readonly Lazy<bool> SystemSha = new Lazy<bool>(() =>
        {
            byte[] sample = Encoding.UTF8.GetBytes("Hindsight"), digest = new byte[32];
            try { return SystemHash(ref sample[0], sample.Length, digest) && Hex(digest) == Hex(ManagedSha(sample, 0, sample.Length)); }
            catch (Exception) { return false; } // the library or the function isn't there
        });

        private static byte[] Sha(byte[] bytes, int start, int count)
        {
            var digest = new byte[32];
            return count > 0 && SystemSha.Value && SystemHash(ref bytes[start], count, digest) ? digest : ManagedSha(bytes, start, count);
        }

        private static byte[] ManagedSha(byte[] bytes, int start, int count)
        {
            using (var sha = SHA256.Create()) return sha.ComputeHash(bytes, start, count);
        }

        private static bool SystemHash(ref byte start, int count, byte[] digest)
        {
            if (Path.DirectorySeparatorChar == '\\') return BCryptHash((IntPtr)0x41, IntPtr.Zero, 0, ref start, count, digest, 32) == 0; // BCRYPT_SHA256_ALG_HANDLE
            if (RuntimeInformation.IsOSPlatform(OSPlatform.OSX)) return CC_SHA256(ref start, (uint)count, digest) != IntPtr.Zero;
            return OpenSslSha256(ref start, (UIntPtr)count, digest) != IntPtr.Zero;
        }

        [DllImport("bcrypt.dll")]
        private static extern int BCryptHash(IntPtr algorithm, IntPtr secret, int secretSize, ref byte input, int inputSize, [Out] byte[] output, int outputSize);

        [DllImport("/usr/lib/libSystem.dylib")]
        private static extern IntPtr CC_SHA256(ref byte input, uint inputSize, [Out] byte[] output);

        [DllImport("libcrypto.so.3", EntryPoint = "SHA256")]
        private static extern IntPtr OpenSslSha256(ref byte input, UIntPtr inputSize, [Out] byte[] output);

        private static void Read()
        {
            try
            {
                string[] listed = File.ReadAllLines(ListPath);
                lock (lines) lines.UnionWith(listed);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { } // not on the list: asked about
        }

        private static void Write(string list, List<string> added)
        {
            try
            {
                lock (lines)
                {
                    added.RemoveAll(line => !lines.Add(line));
                    if (added.Count == 0) return;
                    Directory.CreateDirectory(Path.GetDirectoryName(list));
                    File.AppendAllLines(list, added);
                }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight could not note a recorded asset version, so it may ask before writing that version back: " + e.Message);
            }
        }

        // ---- Links

        // Behind a link, a place is also where the link leads: one pointed elsewhere later is another place.
        private static string Place(string path) => ThroughLink(path) ? path + "\n" + Real(path) + "\n" + Real(path + ".meta") : path;

        /// <summary>The file, its .meta or a folder on its path under Assets is a link, so a write lands where it leads.</summary>
        internal static bool ThroughLink(string path)
        {
            if (IsLink(path + ".meta")) return true;
            for (; !string.IsNullOrEmpty(path) && path != "Assets"; path = Path.GetDirectoryName(path)?.Replace('\\', '/')) if (IsLink(path)) return true;
            return false;
        }

        private static bool IsLink(string path)
        {
            try { return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0; }
            catch (Exception e) when (e is FileNotFoundException || e is DirectoryNotFoundException) { return false; } // nothing there yet
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { return true; } // can't tell
        }

        private static string Real(string path)
        {
            string gone = "";
            path = Path.GetFullPath(path);
            while (!File.Exists(path) && !Directory.Exists(path) && !IsLink(path))
            {
                gone = "/" + Path.GetFileName(path) + gone;
                path = Path.GetDirectoryName(path);
            }
            return (Resolve(path) ?? Guid.NewGuid().ToString()) + gone; // unknown: never the same place twice
        }

        private static string Resolve(string path)
        {
            if (Path.DirectorySeparatorChar == '/')
            {
                var bytes = new byte[4097]; // PATH_MAX, 4096 on Linux and 1024 on macOS
                return realpath(path, bytes) == IntPtr.Zero ? null : Encoding.UTF8.GetString(bytes, 0, Array.IndexOf(bytes, (byte)0));
            }
            using (SafeFileHandle handle = CreateFileW(path, 0, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero)) // share all, open existing, folders too
            {
                if (handle.IsInvalid) return null;
                var name = new StringBuilder(32768);
                uint length = GetFinalPathNameByHandleW(handle, name, (uint)name.Capacity, 0);
                return length == 0 || length >= name.Capacity ? null : name.ToString();
            }
        }

        [DllImport("libc")]
        private static extern IntPtr realpath(string path, byte[] resolved);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern uint GetFinalPathNameByHandleW(SafeFileHandle file, StringBuilder path, uint size, uint flags);
    }
}
