using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;
using UnityEditor;
using UnityEditor.AssetImporters;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>What this computer recorded itself: which version of an asset, or its deletion, at which place. A history can
    /// come from anywhere, so a jump or preview does only what <see cref="Has"/> says was recorded here, or its user said yes to.
    /// The list is outside every project, so none can bring its own.</summary>
    internal static class HindsightRecordedAssets
    {
        // The only kinds whose content is written back without a question (never their .meta, nor a deletion). Unity's own TextureImporter and AudioImporter turn them into pixels
        // and samples: no object of a script's class can be in the file or its .meta, nothing is compiled, no other program is
        // started, and a build ships only the result. Every other kind is asked about, also one nobody has heard of. A scene,
        // prefab or .asset can hold any script's object, a text can be a template or a build's settings, a model can bring files.
        private static readonly string[] Media =
        {
            ".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp", ".gif", ".psd", ".exr", ".hdr", // pixels
            ".wav", ".mp3", ".ogg", ".aif", ".aiff", ".flac" // samples
        };
        // Asked about, but one answer is for all of them: everyday kinds of Unity's own importers. A kind that is missing here is asked about each time.
        private static readonly string[] Everyday =
        {
            ".prefab", ".asset", ".mat", ".anim", ".controller", ".overrideController", ".mask", ".playable", ".signal", ".mixer", ".preset", ".lighting", ".giparams",
            ".physicMaterial", ".physicsMaterial", ".physicsMaterial2D", ".terrainlayer", ".brush", ".guiskin", ".fontsettings", ".renderTexture", ".cubemap", ".flare",
            ".spriteatlas", ".spriteatlasv2", ".shadervariants", ".shader", ".hlsl", ".cginc", ".compute", ".fbx", ".obj", ".dae", ".ttf", ".otf", ".mp4", ".mov", ".webm"
        };
        private const string Wrapped = ".inputactions"; // its package's importer writes C#: each time
        // Read as a part of the build, or not at all, by their name or folder (mainTemplate.gradle, AndroidManifest.xml). Scripts and .rsp are no steps at all.
        private static readonly string[] Named = { ".gradle", ".properties", ".xml" };
        private static readonly string[] DataFolders = { "Assets/StreamingAssets/", "Assets/WebGLTemplates/" }; // Unity only copies what is in them, also a .java
        // What a line of a picture's or sound's .meta can start with. Any other importer is asked about.
        private static readonly Regex DataMeta = new Regex(@"^(-( |\z)|(fileFormatVersion|guid|timeCreated|licenseType|folderAsset|labels|AssetOrigin|(Default|Texture|Audio)Importer):)", RegexOptions.CultureInvariant);
        private static readonly Regex PlainMeta = new Regex(@"^(-( |\z)|\w+:)", RegexOptions.CultureInvariant);
        internal static readonly string UserFolder = Under(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData, Environment.SpecialFolderOption.Create));
        // Empty when the system names no folder for the user: a file of ours would then lie in the project, and could come with one.
        internal static string Under(string user) => Path.IsPathRooted(user) ? Path.Combine(user, "Hindsight") : "";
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
        /// <summary>Null: there is no folder for it, so it is neither read nor written.</summary>
        internal static string InFolder(string name) => Folder is { Length: > 0 } folder ? Path.Combine(folder, name) : null;
        private static string ListPath => InFolder("recorded-assets.txt");
        // One line per version: SHA-256 of where it is, a space, SHA-256 of its file and .meta. Locked: Add's tasks write it.
        private static readonly HashSet<string> lines = new HashSet<string>(StringComparer.Ordinal);
        private static readonly List<Task> adding = new List<Task>();

        /// <summary>Asked about each time: any kind that is on none of the lists above and that no importer here claims.</summary>
        internal static bool Guards(string path) => !(Is(Media, path) || Is(Everyday, path) || IsScriptRead(path)) || path.EndsWith(Wrapped, StringComparison.OrdinalIgnoreCase) || ThroughLink(path);

        /// <summary>Its content is asked about too: everything but a picture or a sound that Unity itself reads. Not one an importer of
        /// the project or a package claims, for its ending or in its .meta. A backslash can spell the name.</summary>
        internal static bool Guards(string path, byte[] meta) => !Is(Media, path) || IsScriptRead(path) || IsScriptMeta(meta) || ThroughLink(path);

        private static bool Is(string[] kinds, string path) => Array.Exists(kinds, k => path.EndsWith(k, StringComparison.OrdinalIgnoreCase));

        private static string[] scriptEndings;

        // The first call is the main thread's: it asks Unity for its importers.
        private static bool IsScriptRead(string path)
        {
            if (scriptEndings == null)
            {
                var found = new List<string>();
                foreach (Type type in TypeCache.GetTypesWithAttribute<ScriptedImporterAttribute>())
                    foreach (ScriptedImporterAttribute importer in type.GetCustomAttributes(typeof(ScriptedImporterAttribute), false))
                        if (importer.fileExtensions != null) foreach (string ending in importer.fileExtensions) found.Add("." + ending.TrimStart('.'));
                scriptEndings = found.ToArray();
            }
            return Array.Exists(scriptEndings, ending => path.EndsWith(ending, StringComparison.OrdinalIgnoreCase));
        }

        private static bool IsScriptMeta(byte[] meta)
        {
            if (meta == null) return false;
            string text = Encoding.UTF8.GetString(meta);
            return text.IndexOf("ScriptedImporter", StringComparison.OrdinalIgnoreCase) >= 0 || text.IndexOf("importerOverride", StringComparison.OrdinalIgnoreCase) >= 0
                || text.IndexOf('\\') >= 0 || !(TopLines(text)?.TrueForAll(DataMeta.IsMatch) ?? false);
        }

        /// <summary>A .meta as Unity writes it, with this GUID and no other.</summary>
        internal static bool IsMetaOf(byte[] meta, string guid)
        {
            List<string> top = TopLines(Encoding.UTF8.GetString(meta)), guids = top?.FindAll(line => line.StartsWith("guid:", StringComparison.Ordinal));
            return top != null && guids.Count == 1 && guids[0].Substring(5).Trim() == guid && top.TrueForAll(PlainMeta.IsMatch);
        }

        private static readonly char[] Breaks = { '\n', '\r', '\u0085', '\u2028', '\u2029' };

        // Unity itself ends on a .meta with very many things inside each other (2,000 do no harm). No less than the real depth: a
        // bracket counts as closed only with nothing but plain text in it, since one in quotes closes nothing, and a line's
        // depth is at most the spaces, dashes, question marks and colons it starts with.
        // shortcut: a .meta with over 1,000 objects of JSON in a text is left and named too. Read the quotes if one turns up.
        private static bool IsDeep(string text)
        {
            int open = 0, lead = 0;
            bool plain = false;
            foreach (char c in text)
            {
                if (Array.IndexOf(Breaks, c) >= 0) lead = 0;
                else if (lead >= 0) lead = c == ' ' || c == '\t' || c == '\uFEFF' || c == '-' || c == '?' || c == ':' ? lead + 1 : -1;
                if (c == '[' || c == '{') { open++; plain = true; }
                else if (c == ']' || c == '}') { if (plain) open--; plain = false; }
                else if (c == '\'' || c == '"' || c == '#') plain = false;
                if (open > 1000 || lead > 250) return true;
            }
            return false;
        }

        // An alias (*a) stands for what is named &a, also around itself: a .meta without an end. Unity writes none, and no name in a text is after both.
        private static readonly Regex Anchor = new Regex("[&*][0-9A-Za-z_-]+", RegexOptions.CultureInvariant);

        private static bool HasAlias(string text)
        {
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (Match name in Anchor.Matches(text)) names.Add(name.Value);
            foreach (string name in names) if (name[0] == '*' && names.Contains("&" + name.Substring(1))) return true;
            return false;
        }

        // The lines that aren't empty and don't start with a space. Null: over 1,000, which no .meta of Unity's has, and which would take long to look at.
        private static List<string> TopLines(string text)
        {
            if (IsDeep(text) || HasAlias(text)) return null;
            var top = new List<string>();
            for (int start = text.StartsWith("\uFEFF", StringComparison.Ordinal) ? 1 : 0, end; start < text.Length; start = end + 1)
            {
                end = text.IndexOfAny(Breaks, start);
                if (end < 0) end = text.Length;
                if (end == start || text[start] == ' ') continue;
                if (top.Count == 1000) return null;
                top.Add(text.Substring(start, end - start));
            }
            return top;
        }

        /// <summary>This version was at this path on this computer, or was deleted there: no file, and <see cref="Gone"/> for its .meta.</summary>
        internal static void Add(string path, byte[] file, byte[] meta)
        {
            bool free = IsFree(path, file, meta);
            Later(Hash(Place(path)) + " ", place => new List<string> { place + Version(free, file, meta) });
        }

        /// <summary>What stands in the place of the .meta for a deletion: of this asset, not of another that is at its path later.</summary>
        internal static byte[] Gone(string guid) => Encoding.UTF8.GetBytes("deleted " + guid);

        /// <summary>The versions a yes is for. The jump writes them next, so they don't wait for a free worker as <see cref="Add"/> does.</summary>
        internal static void AddNow(List<string> versions) => Write(ListPath, versions);

        internal static string Line(string path, byte[] file, byte[] meta) => Hash(Place(path)) + " " + Version(IsFree(path, file, meta), file, meta);

        /// <summary>A yes is for the asset's own place, never for where a link leads, also one made while the question was open.</summary>
        internal static string LineOfYes(string path, byte[] file, byte[] meta) => Hash(path) + " " + Version(IsFree(path, file, meta), file, meta);

        // A yes for the whole history, while that is read. Only the main thread knows where an asset is now, so the task
        // can't add the versions itself: the first update after it does, or Flush.
        private static Task<List<AssetChange>> reading;
        private static Action whenRead;
        private static bool waitedForReading;

        /// <summary>Adds each version these changes name in <paramref name="store"/> of a kind that one answer is for. No deletion.</summary>
        internal static void AddScriptImported(Task<List<AssetChange>> changes, Func<IEnumerable<AssetChange>, List<(string Path, string File, string Meta)>> versions, AssetBlobStore store)
        {
            FinishReading(); // the yes before this one
            reading = changes;
            waitedForReading = false;
            whenRead = () => AddScriptImported(versions(changes.Result), store);
            EditorApplication.update += AfterReading;
        }

        private static void AfterReading() { if (reading == null || reading.IsCompleted) FinishReading(); }

        private static void FinishReading()
        {
            if (reading != null && !reading.IsCompleted)
            {
                // Waited for once: a history that takes longer is added by AfterReading when it is there, and asked about until then.
                bool wait = !waitedForReading;
                waitedForReading = true;
                if (!wait || !Ended(reading, MostReading)) return;
            }
            EditorApplication.update -= AfterReading;
            if (reading == null) return;
            reading = null;
            try { whenRead(); }
            catch (Exception e) { Debug.LogException(e); } // nothing is added: asked about
        }

        // shortcut: 3 seconds of reading for one yes, since a jump right after it waits for this; what is left is asked about. Raise it if a big project is asked twice.
        private static readonly TimeSpan MostReading = TimeSpan.FromSeconds(3);
        // All waits of one jump, preview or import together, however many assets it has: they hold the editor. What isn't on the list by then is asked about.
        private static readonly TimeSpan MostWaiting = TimeSpan.FromSeconds(10);
        private static readonly System.Diagnostics.Stopwatch waiting = new System.Diagnostics.Stopwatch();

        internal static void NewWait() => waiting.Reset();

        // False: it still runs. A task that failed has ended too, and put nothing on the list.
        private static bool Ended(Task task, TimeSpan most)
        {
            TimeSpan left = MostWaiting - waiting.Elapsed;
            if (left > most) left = most;
            waiting.Start();
            try { return task.Wait(left > TimeSpan.Zero ? left : TimeSpan.Zero); }
            catch (AggregateException) { return true; }
            finally { waiting.Stop(); }
        }
        private static CancellationTokenSource stopping = new CancellationTokenSource();
        private static readonly List<Task> rests = new List<Task>(); // those of `adding` that read the rest of a history

        private static void AddScriptImported(List<(string Path, string File, string Meta)> versions, AssetBlobStore store)
        {
            IsScriptRead(""); // here, on the main thread
            CancellationToken stop = stopping.Token;
            rests.RemoveAll(t => t.IsCompleted);
            rests.Add(Later("", _ =>
            {
                var added = new List<string>();
                // Each stored version is unpacked once, however many paths name it. Null: it can't be read.
                var files = new Dictionary<string, string>(StringComparer.Ordinal);
                var metas = new Dictionary<string, (string Hash, bool Script)>(StringComparer.Ordinal);
                var watch = System.Diagnostics.Stopwatch.StartNew();
                foreach (var version in versions)
                {
                    if (stop.IsCancellationRequested || watch.Elapsed > MostReading) break;
                    try
                    {
                        if (!metas.TryGetValue(version.Meta, out (string Hash, bool Script) meta))
                        {
                            metas[version.Meta] = default;
                            byte[] bytes = store.Get(version.Meta, HindsightAssetHistory.MostMeta);
                            metas[version.Meta] = meta = (Hash(bytes), IsScriptMeta(bytes));
                        }
                        if (meta.Hash == null || Guards(version.Path)) continue;
                        string file = Any;
                        if ((meta.Script || Guards(version.Path, null)) && !files.TryGetValue(version.File, out file))
                        {
                            files[version.File] = null;
                            files[version.File] = file = Hash(store.Get(version.File));
                        }
                        if (file != null) added.Add(Hash(version.Path) + " " + Hash(file + "\n" + meta.Hash)); // as LineOfYes
                    }
                    catch (Exception) { } // not on the list: asked about
                }
                return added;
            }));
        }

        /// <summary>Unity quits or recompiles: what a yes still reads is given up, and asked about later. Only versions
        /// that were at their path are waited for.</summary>
        internal static void Stop()
        {
            EditorApplication.update -= AfterReading;
            reading = null;
            stopping.Cancel();
            stopping = new CancellationTokenSource();
            NewWait();
            foreach (Task task in adding) if (!rests.Contains(task)) Ended(task, MostWaiting);
            foreach (Task task in rests) Ended(task, TimeSpan.FromMilliseconds(250)); // to note what it has
        }

        // Off the main thread, since hashing a big file takes a while. Until it is done the version counts as not recorded, and Has waits for it.
        private static Task Later(string place, Func<string, List<string>> make)
        {
            string list = ListPath;
            adding.RemoveAll(t => t.IsCompleted);
            Task task = Task.Run(() => Write(list, make(place)));
            adding.Add(task);
            return task;
        }

        /// <summary>Waits until every version added so far is on the list, <see cref="MostWaiting"/> at most. Main thread.</summary>
        internal static void Flush()
        {
            FinishReading();
            adding.RemoveAll(task => !Ended(task, MostWaiting)); // one that takes longer still adds its version, but isn't waited for again
        }

        internal static bool Has(string path, byte[] file, byte[] meta)
        {
            string line = Line(path, file, meta);
            if (IsListed(line)) return true;
            // The jump the user just said yes to doesn't wait for the rest of the history.
            foreach (Task task in adding.ToArray())
            {
                Ended(task, MostWaiting);
                if (IsListed(line)) return true;
            }
            Flush();
            Read(); // another editor may have added it
            return IsListed(line);
        }

        /// <summary>An asset renamed or moved here keeps its recorded versions. Not as another kind: a harmless text can be a program there.</summary>
        internal static void Moved(string from, string to)
        {
            if (!string.Equals(Path.GetExtension(from), Path.GetExtension(to), StringComparison.OrdinalIgnoreCase) || Is(Named, to)
                || Array.Exists(DataFolders, f => from.StartsWith(f, StringComparison.OrdinalIgnoreCase) != to.StartsWith(f, StringComparison.OrdinalIgnoreCase))) return;
            Flush();
            Read();
            string old = Hash(Place(from)) + " ", now = Hash(Place(to)) + " ";
            var moved = new List<string>();
            lock (lines) foreach (string line in lines) if (line.StartsWith(old, StringComparison.Ordinal)) moved.Add(now + line.Substring(old.Length));
            if (moved.Count > 0) Write(ListPath, moved);
        }

        internal static void Forget() // tests: as in a new session
        {
            NewWait();
            Flush();
            lock (lines) lines.Clear();
            HindsightAssetHistory.ForgetSession();
        }

        private static bool IsListed(string line) { lock (lines) return lines.Contains(line); }

        private const string Any = "any"; // where only the .meta counts
        private static bool IsFree(string path, byte[] file, byte[] meta) => file != null && !Guards(path, meta);
        private static string Version(bool free, byte[] file, byte[] meta) => Hash((free ? Any : Hash(file)) + "\n" + Hash(meta));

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
            if (ListPath == null) return;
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
                    if (added.Count == 0 || list == null) return;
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

        /// <summary>A write to the file or its .meta lands somewhere else: a link on its path under Assets leads away, or the
        /// file has a second name (a hard link). Assets itself may be a link. The mark alone says nothing: OneDrive sets it too.</summary>
        internal static bool ThroughLink(string path) => LeadsAway(path) || LeadsAway(path + ".meta");

        private static bool LeadsAway(string path)
        {
            bool marked = false;
            for (string at = path; !string.IsNullOrEmpty(at) && at != "Assets"; at = Path.GetDirectoryName(at)?.Replace('\\', '/')) marked |= IsLink(at);
            if (!marked) return HasSecondName(path);
            string own = Real("Assets") + path.Substring("Assets".Length);
            bool exact = RuntimeInformation.IsOSPlatform(OSPlatform.Linux); // elsewhere a and A are one file
            return !string.Equals(Real(path).Replace('\\', '/'), own.Replace('\\', '/'), exact ? StringComparison.Ordinal : StringComparison.OrdinalIgnoreCase) || HasSecondName(path);
        }

        // shortcut: only on Windows; macOS and Linux need stat, whose layout differs per system. Add it if hard links turn up there.
        private static bool HasSecondName(string path)
        {
            if (Path.DirectorySeparatorChar == '/') return false;
            using (SafeFileHandle handle = CreateFileW(path, 0, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero))
            {
                var about = new uint[13]; // BY_HANDLE_FILE_INFORMATION; 10 is nNumberOfLinks
                return handle.IsInvalid || !GetFileInformationByHandle(handle, about) ? File.Exists(path) : about[10] > 1;
            }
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
                gone = Path.DirectorySeparatorChar + Path.GetFileName(path) + gone; // as Resolve writes it: a file is at the same place before and after it is made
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

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool GetFileInformationByHandle(SafeFileHandle file, [Out] uint[] about);
    }
}
