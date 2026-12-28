using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor
{
    /// <summary>One asset a step changed: its GUID, its path then, and the content hashes of its file and its .meta
    /// before and after ("" when not known). Field names are the history format's.</summary>
    [Serializable]
    public sealed class AssetChange
    {
        public string guid;
        public string path;
        public string before;
        public string after;
        public string metaBefore;
        public string metaAfter;
    }

    /// <summary>Asset bytes stored once by content hash (#195): one file per distinct content, named by its Hash128,
    /// holding a blob in the engine's codec format (one codec id byte, then the payload: 0 stored, 5 zlib). Hashing
    /// is on the caller's thread; compressing and writing run on the thread pool.</summary>
    public sealed class AssetBlobStore
    {
        private const byte Stored = 0, Zlib = 5;
        /// <summary>The most a packed version unpacks to: the engine codec's MAX_RAW (1 GiB). A larger version is
        /// stored unpacked, so every version kept reads back (the review on #173, problem 8).</summary>
        internal static long MaxUnpacked = 1L << 30;
        public readonly string Root;
        private readonly Dictionary<string, byte[]> writing = new Dictionary<string, byte[]>(StringComparer.Ordinal);
        // hash -> the size and date its file had when it was read back whole in this session
        private readonly Dictionary<string, (long Size, long Date)> sound = new Dictionary<string, (long, long)>(StringComparer.Ordinal);
        private readonly List<Task> tasks = new List<Task>();

        public AssetBlobStore(string root)
        {
            Root = root;
            Directory.CreateDirectory(root);
        }

        public static string Hash(byte[] bytes) => Hash128.Compute(bytes).ToString();

        /// <summary>Stores the bytes unless the same content is already stored; returns their hash. A file that only has
        /// the right name is not trusted: the first time in a session, and when its size or date changed since, it is read
        /// back, and written again if damaged (#365).</summary>
        public string Put(byte[] bytes)
        {
            string hash = Hash(bytes);
            lock (writing)
            {
                if (Has(hash)) return hash;
                writing[hash] = bytes;
                tasks.RemoveAll(t => t.IsCompleted);
                tasks.Add(Task.Run(() => Write(hash, bytes)));
            }
            return hash;
        }

        /// <summary>The bytes stored under <paramref name="hash"/>; <see cref="InvalidDataException"/> when they are
        /// damaged and <see cref="FileNotFoundException"/> when they are missing.</summary>
        public byte[] Get(string hash) => Get(hash, long.MaxValue);

        /// <summary>Also <see cref="InvalidDataException"/> when it is, or unpacks to, more than <paramref name="most"/> bytes.</summary>
        internal byte[] Get(string hash, long most)
        {
            // A hash comes from a step, so from a file that can be crafted: 32 hex digits, never a path (#173 review, problem 8).
            if (hash == null || hash.Length != 32 || !System.Text.RegularExpressions.Regex.IsMatch(hash, "^[0-9a-f]{32}$"))
                throw new InvalidDataException("Hindsight's stored asset version " + hash + " is not named by a hash.");
            lock (writing)
                if (writing.TryGetValue(hash, out byte[] pending)) return pending;
            string file = PathOf(hash);
            // Also when its folder is missing (DirectoryNotFoundException otherwise), as this summary says.
            if (!File.Exists(file)) throw new FileNotFoundException("Hindsight has no stored asset version " + hash + ".", file);
            (long Size, long) stamp = Stamp(hash); // before the read, as in Holds
            if (stamp.Size - 1 > most) throw new InvalidDataException("Hindsight's stored asset version is larger than " + most + " bytes.");
            byte[] bytes = Decode(File.ReadAllBytes(file), most);
            if (Hash(bytes) != hash) throw new InvalidDataException("Hindsight's stored asset version " + hash + " is damaged.");
            lock (writing) sound[hash] = stamp;
            return bytes;
        }

        /// <summary>The version is being written, or was read back whole in this session and is still there.</summary>
        internal bool Has(string hash)
        {
            lock (writing) return writing.ContainsKey(hash) || (sound.TryGetValue(hash, out var was) && was == Stamp(hash));
        }

        /// <summary>Waits for every write started so far.</summary>
        public void Flush() => Flush(Timeout.InfiniteTimeSpan);

        // False: some are still being written, and that goes on.
        internal bool Flush(TimeSpan most)
        {
            Task[] pending;
            lock (writing) pending = tasks.ToArray();
            return Task.WaitAll(pending, most);
        }

        private (long Size, long Date) Stamp(string hash)
        {
            var file = new FileInfo(PathOf(hash));
            return file.Exists ? (file.Length, file.LastWriteTimeUtc.Ticks) : (-1, 0);
        }

        /// <summary>The version is on disk, whole: read back, unpacked and hashed, unless its file still has the size and date
        /// it had the last time (a 500 MB asset would hold up every jump).</summary>
        internal bool Holds(string hash)
        {
            bool whole = false;
            (long, long) stamp = Stamp(hash); // before the read: a change during it is seen the next time
            lock (writing)
                if (sound.TryGetValue(hash, out var was) && was == stamp) return true;
            try { whole = Hash(Decode(File.ReadAllBytes(PathOf(hash)))) == hash; }
            catch (Exception) { } // missing, damaged or not readable: not something to rely on
            lock (writing)
            {
                if (whole) sound[hash] = stamp;
                else sound.Remove(hash);
            }
            return whole;
        }

        private string PathOf(string hash) => Path.Combine(Root, hash.Substring(0, 2), hash);

        /// <summary>The bytes a stored version takes on disk; 0 when there is none (#273).</summary>
        internal long Length(string hash)
        {
            var file = new FileInfo(PathOf(hash));
            return file.Exists ? file.Length : 0;
        }

        /// <summary>Deletes a stored version, unless it is still being written (#273's limits). Whether it went.</summary>
        internal bool Remove(string hash)
        {
            lock (writing)
            {
                if (writing.ContainsKey(hash) || !File.Exists(PathOf(hash))) return false;
                File.Delete(PathOf(hash));
                return true;
            }
        }

        private void Write(string hash, byte[] bytes)
        {
            string why = "it did not read back whole";
            bool held = false;
            for (int attempt = 0; attempt < 3 && !(held = Holds(hash)); attempt++)
            {
                if (attempt > 0) Thread.Sleep(200 * attempt); // a virus scanner's lock is gone by then
                try
                {
                    string path = PathOf(hash), temp = path + ".tmp";
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    byte[] blob = Encode(bytes);
                    using (var file = new FileStream(temp, FileMode.Create, FileAccess.Write))
                    {
                        file.Write(blob, 0, blob.Length);
                        file.Flush(true); // on the disk before it gets its name: a power cut leaves no empty copy
                    }
                    File.Delete(path); // only a damaged copy can be there
                    File.Move(temp, path);
                }
                catch (Exception exception) { why = exception.Message; }
            }
            if (!held && !Holds(hash))
                Debug.LogWarning("Hindsight could not store a version of an asset, so the history can't go back to that version: " + why);
            lock (writing) writing.Remove(hash);
        }

        // shortcut: the C ABI has no codec yet, so this is zlib in C#; switch to the engine's zstd when the ABI exposes it.
        internal static byte[] Encode(byte[] raw)
        {
            var output = new MemoryStream(raw.Length / 2 + 16);
            output.WriteByte(Zlib);
            output.WriteByte(0x78);
            output.WriteByte(0xDA);
            using (var deflate = new DeflateStream(output, System.IO.Compression.CompressionLevel.Optimal, true)) deflate.Write(raw, 0, raw.Length);
            uint a = 1, b = 0;
            foreach (byte x in raw) { a = (a + x) % 65521; b = (b + a) % 65521; }
            uint adler = (b << 16) | a;
            for (int shift = 24; shift >= 0; shift -= 8) output.WriteByte((byte)(adler >> shift));
            if (output.Length <= raw.Length && raw.Length <= MaxUnpacked) return output.ToArray();
            var stored = new byte[raw.Length + 1];
            Buffer.BlockCopy(raw, 0, stored, 1, raw.Length);
            return stored;
        }

        internal static byte[] Decode(byte[] blob, long most = long.MaxValue)
        {
            most = Math.Min(most, MaxUnpacked);
            if (blob.Length > 0 && blob[0] == Stored)
            {
                var raw = new byte[blob.Length - 1];
                Buffer.BlockCopy(blob, 1, raw, 0, raw.Length);
                return raw;
            }
            if (blob.Length < 7 || (blob[0] != Zlib && blob[0] != 1)) throw new InvalidDataException("Hindsight cannot read a stored asset version: codec " + (blob.Length > 0 ? blob[0] : -1) + ".");
            try
            {
                using (var deflate = new DeflateStream(new MemoryStream(blob, 3, blob.Length - 7), CompressionMode.Decompress))
                using (var output = new MemoryStream())
                {
                    var buffer = new byte[81920];
                    for (int n; (n = deflate.Read(buffer, 0, buffer.Length)) > 0;)
                    {
                        if (output.Length + n > most) throw new InvalidDataException("Hindsight's stored asset version unpacks to more than " + most + " bytes.");
                        output.Write(buffer, 0, n);
                    }
                    return output.ToArray();
                }
            }
            catch (Exception exception) when (!(exception is InvalidDataException)) { throw new InvalidDataException("Hindsight's stored asset version is damaged.", exception); }
        }
    }

    /// <summary>Changes to project assets, stored by content hash (#195). An asset's version is the bytes of its file and
    /// its .meta (import settings). An edit made in memory (ObjectChangeEvents) is read before it and saved when its step
    /// is committed, as Ctrl+S would; Unity's own saves and imports (AssetModificationProcessor, AssetPostprocessor)
    /// report changes to the files. The scene capture commits them with the operation's step, in the active scene's
    /// history. Walking the timeline writes each asset's recorded bytes back and imports it, keeping its GUID; closing
    /// the preview brings back the versions that were live before it.</summary>
    [InitializeOnLoad]
    public static class HindsightAssetHistory
    {
        // Scenes have their own history; code would recompile on every walk, so it is left out.
        // A scene's .hindsight file is its history, not an asset change: walking it back would overwrite the history (#224).
        // A .meta is its asset's other half, never an asset.
        private static readonly string[] Unrecorded = { ".unity", "." + HindsightFile.Extension, ".meta", ".cs", ".asmdef", ".asmref", ".dll", ".rsp" };
        // As a folder, Unity takes the whole folder for the asset, so nothing in it is one.
        private static readonly string[] PluginFolders = { ".bundle", ".framework", ".xcframework", ".androidlib", ".plugin" };
        // Names Windows opens a device for, whatever follows the first dot.
        private static readonly System.Text.RegularExpressions.Regex Device = new System.Text.RegularExpressions.Regex(
            @"^(con|prn|aux|nul|com[0-9\u00b9\u00b2\u00b3]|lpt[0-9\u00b9\u00b2\u00b3]|conin\$|conout\$) *(\.|\z)",
            System.Text.RegularExpressions.RegexOptions.IgnoreCase | System.Text.RegularExpressions.RegexOptions.CultureInvariant);
        private static AssetBlobStore store;
        // guid -> the hashes of the asset's file and .meta on disk, as last recorded or shown
        private static readonly Dictionary<string, (string File, string Meta)> known = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        private static readonly HashSet<string> changed = new HashSet<string>(StringComparer.Ordinal);
        // Walking: the version each asset should show, and the versions that were live before the preview.
        private static readonly Dictionary<string, (string File, string Meta)> wanted = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        private static readonly Dictionary<string, (string File, string Meta)> live = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        // Shared assets whose users outside the walked scene were named in this preview.
        private static readonly HashSet<string> warned = new HashSet<string>(StringComparer.Ordinal);
        // guid of a prefab -> the loaded instances built on it, found once per preview.
        private static readonly Dictionary<string, List<string>> instancesOf = new Dictionary<string, List<string>>(StringComparer.Ordinal);
        // The hash a step names for "no file": the asset was deleted, or not yet made again (#184).
        internal const string Absent = "absent";
        // path -> the asset Unity is about to delete and its last version, until its step is committed.
        private static readonly Dictionary<string, (string Guid, (string File, string Meta) Last)> deleting = new Dictionary<string, (string, (string, string))>(StringComparer.Ordinal);
        // Walking: guid -> the version each step walked back over started from, by step; guid -> the path a step named.
        private static readonly Dictionary<string, SortedList<int, (string File, string Meta)>> befores = new Dictionary<string, SortedList<int, (string, string)>>(StringComparer.Ordinal);
        private static readonly Dictionary<string, string> paths = new Dictionary<string, string>(StringComparer.Ordinal);
        // Walking: guid -> its recorded version where the preview began, as the first step walked over has it.
        private static readonly Dictionary<string, (string File, string Meta)> began = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        // Walking: guid -> the version recorded last before the preview; null where only a step tells it (after a script reload).
        private static readonly Dictionary<string, (string File, string Meta)> recordedLast = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        // guids of the assets this preview made again. Only these may a closing preview delete: nobody deleted them here,
        // so that never goes on the list of what this computer recorded.
        private static readonly HashSet<string> made = new HashSet<string>(StringComparer.Ordinal);
        // guid -> an asset that could not be put back when a preview closed: before, the version left there; after, the live one.
        private static readonly Dictionary<string, AssetChange> leftover = new Dictionary<string, AssetChange>(StringComparer.Ordinal);
        // Set while Hindsight saves, writes or imports: those are not the user's changes.
        private static bool busy;

        static HindsightAssetHistory()
        {
            ObjectChangeEvents.changesPublished += OnChangesPublished;
            Undo.postprocessModifications += OnPostprocessModifications;
            EditorApplication.delayCall += RecoverLive;
            // A version a step names must reach the disk before a domain reload or quit ends its write.
            AssemblyReloadEvents.beforeAssemblyReload += Flush;
            EditorApplication.quitting += Flush;
        }

        private static void Flush()
        {
            store?.Flush();
            HindsightRecordedAssets.Stop();
        }

        internal static void ForgetSession() // tests: as in a new session
        {
            lastRead.Clear();
            SessionState.EraseBool(LeftScriptImported);
        }

        /// <summary>The versions held outside the steps: last recorded or shown, wanted and live while walking, about to be
        /// deleted. #273's limits never delete these.</summary>
        internal static IEnumerable<string> HeldVersions()
        {
            var versions = new List<(string File, string Meta)>(known.Values);
            versions.AddRange(wanted.Values);
            versions.AddRange(live.Values);
            foreach (var pending in deleting.Values) versions.Add(pending.Last);
            foreach (var steps in befores.Values) versions.AddRange(steps.Values);
            versions.AddRange(recordedLast.Values);
            foreach (var (file, meta) in versions) { yield return file; yield return meta; }
        }

        public static AssetBlobStore Store => store ??(store = new AssetBlobStore(Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight", "assets")));

        // Outside the project: a list that comes with one is never replayed.
        internal static string LivePath
        {
            get
            {
                string project = Path.GetFullPath(Path.GetDirectoryName(Application.dataPath));
                if (Path.DirectorySeparatorChar == '\\') project = project.ToUpperInvariant();
                return HindsightRecordedAssets.InFolder("live-" + HindsightRecordedAssets.Hash(project) + ".json");
            }
        }

        // The one question a jump asks, before it writes anything: 0 leaves these assets (Enter), 1 cancels the jump (Esc), 2 writes them back.
        // Every file is named, one per line; more than a dialog can show are in a window that scrolls.
        internal static Func<string, int> Ask = files =>
        {
            if (Application.isBatchMode) return 0;
            const string About = "Importing them can run other programs or code, or change files outside this project. "
                + "Write them back only if you trust whoever made this history. Leave them, and everything else still goes to that step. Cancel, and nothing changes.";
            int end = files.IndexOf("\n\n", StringComparison.Ordinal);
            string names = end < 0 ? files : files.Substring(0, end), more = end < 0 ? "" : files.Substring(end);
            bool deletes = ("\n" + names).Contains("\n" + Delete); // a path starts with Assets/
            string title = deletes ? "Write back or delete these files?" : "Write back these files?", yes = deletes ? "Write back and delete" : "Write them back";
            string about = (deletes ? "The files with \"" + Delete.Trim() + "\" in front of them will be deleted from your project. " : "") + About;
            return names.Length > 1000 || names.Split('\n').Length > 8 ? HindsightWriteBackWindow.Ask(names.Split('\n'), about + more, title, yes)
                : EditorUtility.DisplayDialogComplex(title, "This computer didn't record these changes:\n\n" + files + "\n\n" + about, "Leave them", "Cancel", yes);
        };

        internal const string Delete = "delete ";

        // Part of that question when it is about files a package or script of the project imports: older histories have many
        // versions of them, so one answer is for all. "Leave them" holds until Unity is started again.
        internal const string ForAll = "\n\nSome of them are everyday files (.prefab, .mat or .shadergraph, for example) that can hold objects of a script or are read by one, or pictures and sounds with other import settings. For those you are asked "
            + "only once: a yes also trusts every other version of such files, but no deletion, in this project's history as it is now, and \"Leave them\" leaves them all until you start Unity again. "
            + "A history made on this computer with an older Hindsight is asked about too: then they are your own files.";
        private const string LeftScriptImported = "Hindsight.LeftScriptImported";

        internal static bool Recordable(string path)
        {
            if (string.IsNullOrEmpty(path) || !path.StartsWith("Assets/", StringComparison.Ordinal) || !UnderAssets(path) || AssetDatabase.IsValidFolder(path)
                || HindsightRecordFilter.ExcludesAsset(path)) return false;
            foreach (string extension in Unrecorded)
                if (path.EndsWith(extension, StringComparison.OrdinalIgnoreCase)) return false;
            foreach (string extension in PluginFolders)
                if (path.IndexOf(extension + "/", StringComparison.OrdinalIgnoreCase) >= 0 || (path.EndsWith(extension, StringComparison.OrdinalIgnoreCase) && Directory.Exists(path))) return false;
            return true;
        }

        /// <summary>A step's asset path names a file under the project's Assets folder: a walk writes it, and a step can
        /// come from a crafted or shared .hindsight file (the review on #173, problem 8). No empty part, none that starts
        /// with a dot ("..", and names Unity never imports), no backslash, drive or control character, its full path under
        /// Assets, and the name the disk will really use: Windows drops a part's last dots and spaces.</summary>
        private static bool UnderAssets(string path)
        {
            foreach (char c in path) if (c < 32 || c == '\\' || c == ':' || (c >= '\u202A' && c <= '\u202E') || (c >= '\u2066' && c <= '\u2069')) return false; // the last two turn the text's direction
            string folder = Path.GetDirectoryName(Application.dataPath);
            foreach (string part in path.Split('/'))
            {
                if (part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) return false; // Path.Combine throws on them
                if (part.Length == 0 || part[0] == '.' || part[part.Length - 1] == '.' || char.IsWhiteSpace(part[part.Length - 1])) return false;
                if (Path.DirectorySeparatorChar == '\\' && (Device.IsMatch(part) || IsShortName(folder, part))) return false;
                folder = Path.Combine(folder, part);
            }
            string assets = Path.GetFullPath(Application.dataPath).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            try { return Path.GetFullPath(Path.Combine(Path.GetDirectoryName(Application.dataPath), path)).StartsWith(assets, StringComparison.OrdinalIgnoreCase); }
            catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is PathTooLongException) { return false; }
        }

        /// <summary>The name is there only as Windows' short name (LONGNA~1.TXT) of a file the folder lists under another.</summary>
        internal static bool IsShortName(string folder, string name)
        {
            string path = Path.Combine(folder, name);
            return name.IndexOf('~') >= 0 && (File.Exists(path) || Directory.Exists(path))
                && !Array.Exists(Directory.GetFileSystemEntries(folder), e => string.Equals(Path.GetFileName(e), name, StringComparison.OrdinalIgnoreCase));
        }

        // ---- Recording

        private static void OnChangesPublished(ref ObjectChangeEventStream stream)
        {
            for (int i = 0; i < stream.length; i++)
            {
                GUID guid;
                switch (stream.GetEventType(i))
                {
                    case ObjectChangeKind.ChangeAssetObjectProperties:
                        stream.GetChangeAssetObjectPropertiesEvent(i, out ChangeAssetObjectPropertiesEventArgs changedArgs);
                        guid = changedArgs.guid;
                        break;
                    case ObjectChangeKind.CreateAssetObject:
                        stream.GetCreateAssetObjectEvent(i, out CreateAssetObjectEventArgs createdArgs);
                        guid = createdArgs.guid;
                        break;
                    case ObjectChangeKind.DestroyAssetObject:
                        stream.GetDestroyAssetObjectEvent(i, out DestroyAssetObjectEventArgs destroyedArgs);
                        guid = destroyedArgs.guid;
                        break;
                    default:
                        continue;
                }
                Edited(AssetDatabase.GUIDToAssetPath(guid));
            }
        }

        private static UndoPropertyModification[] OnPostprocessModifications(UndoPropertyModification[] modifications)
        {
            foreach (UndoPropertyModification modification in modifications ?? new UndoPropertyModification[0])
            {
                UnityEngine.Object target = modification.currentValue?.target;
                // Unity leaves a ScriptableObject edited through Undo clean, so the step's save would skip it.
                if (target != null && EditorUtility.IsPersistent(target) && Edited(AssetDatabase.GetAssetPath(target)) && AssetDatabase.IsNativeAsset(target))
                    EditorUtility.SetDirty(target);
            }
            return modifications;
        }

        // shortcut: two operations on one asset less than a settle apart become one version (the step before saves the
        // asset with both edits); reading the bytes before each in-memory edit would split them.
        private static bool Edited(string path)
        {
            if (busy || !Recordable(path) || !HindsightSceneCapture.AssetChanged()) return false;
            // The edit is in memory: the file still holds the version before it.
            Baseline(path);
            changed.Add(path);
            return true;
        }

        private static void Baseline(string path)
        {
            string guid = AssetDatabase.AssetPathToGUID(path);
            if (!string.IsNullOrEmpty(guid) && !known.ContainsKey(guid) && File.Exists(path) && TryRead(path, out (string, string) version)) known[guid] = version;
        }

        private static void Changed(string path)
        {
            // The capture commits the operation before this one first, so the asset joins its own step.
            if (HindsightSceneCapture.AssetChanged()) changed.Add(path);
        }

        // Saved by Unity itself since the last step: what lies there is the user's own save, not a change from outside.
        private static readonly HashSet<string> savedHere = new HashSet<string>(StringComparer.Ordinal);

        // Changed outside Unity, or by another scene.
        private const string NotInHistory = "its file holds a version that is not in this scene's history";
        private const string NotRecorded = NotInHistory + "; that version could not be recorded, so nothing was changed";
        private const string Unsaved = "it has unsaved changes, and ";

        // Writes Unity's unsaved edit of an asset to its file. If the file was changed outside Unity since, that version becomes
        // a step of its own first, because the save writes over it. False: it could not, so nothing was saved.
        // With last, a version nothing is known of counts as changed outside: after a script reload it can be new work.
        // Edited: there was an unsaved edit.
        private static bool SaveEdit(string guid, string path, string sceneId, out bool edited, Func<string, (string File, string Meta)> last = null)
        {
            edited = false;
            if (!savedHere.Contains(path) && AssetDatabase.IsMainAssetAtPathLoaded(path) && File.Exists(path)
                && Array.Exists(AssetDatabase.LoadAllAssetsAtPath(path), asset => asset != null && EditorUtility.IsDirty(asset)))
            {
                edited = true;
                if (!known.TryGetValue(guid, out (string File, string Meta) was) && last != null) was = last(guid);
                if (last != null || (!string.IsNullOrEmpty(was.File) && was.File != Absent))
                {
                    lastRead.Remove(path);
                    if (!TryRead(path, out (string File, string Meta) disk)) return false;
                    if (disk.File != was.File) // the save leaves the .meta alone
                    {
                        var change = new AssetChange { guid = guid, path = path, before = was.File ?? "", after = disk.File, metaBefore = was.Meta ?? "", metaAfter = disk.Meta };
                        if (sceneId == null || !Kept(path, disk) || !HindsightSceneCapture.RecordAssets(sceneId, new List<AssetChange> { change })) return false;
                        known[guid] = disk;
                    }
                }
            }
            AssetDatabase.SaveAssetIfDirty(new GUID(guid));
            return true;
        }

        /// <summary>No step has these versions: the next change of each starts from the last one that a step has.</summary>
        internal static void NotInAnyStep(List<AssetChange> assets) => assets.ForEach(asset => known[asset.guid] = (asset.before == "" ? null : asset.before, asset.metaBefore));

        /// <summary>The version of each asset at the position Unity's undo or redo went to: its late report of it is no step.</summary>
        internal static readonly Dictionary<string, (string File, string Meta)> undone = new Dictionary<string, (string File, string Meta)>(StringComparer.Ordinal);

        /// <summary>The assets changed since the last step, as they are now; called by the scene capture as it commits. What a file
        /// held that was changed outside Unity too becomes a step of <paramref name="sceneId"/> before it.</summary>
        internal static List<AssetChange> Collect(string sceneId = null)
        {
            var result = new List<AssetChange>();
            if (changed.Count == 0) { savedHere.Clear(); return result; }
            busy = true;
            storing.Reset();
            try
            {
                foreach (string path in changed)
                {
                    if (deleting.TryGetValue(path, out (string Guid, (string File, string Meta) Last) gone) && !File.Exists(path))
                    {
                        // Deleted: the step keeps its last version, so walking back makes it again (#184).
                        known[gone.Guid] = (Absent, Absent);
                        HindsightRecordedAssets.Add(path, null, HindsightRecordedAssets.Gone(gone.Guid));
                        result.Add(new AssetChange
                        {
                            guid = gone.Guid, path = path, before = gone.Last.File, after = Absent, metaBefore = gone.Last.Meta, metaAfter = Absent
                        });
                        continue;
                    }
                    string guid = AssetDatabase.AssetPathToGUID(path);
                    if (string.IsNullOrEmpty(guid) || !File.Exists(path)) continue; // deleted since: not a new version
                    if (!SaveEdit(guid, path, sceneId, out _))
                    {
                        Tell("Hindsight left " + path + " as it is: " + Unsaved + NotRecorded + ".");
                        continue;
                    }
                    lastRead.Remove(path); // Unity says it changed, whatever its size and date say
                    if (!TryRead(path, out (string File, string Meta) after)) continue;
                    known.TryGetValue(guid, out (string File, string Meta) before);
                    if (before == after) continue;
                    known[guid] = after;
                    bool back = undone.Remove(guid, out (string File, string Meta) at);
                    if (back && at == after) continue;
                    // Edited again before Unity's report of the undo: it started from the version undone to. A file that Unity's undo leaves alone, from its own.
                    if (back && !string.IsNullOrEmpty(at.File) && at.File != Absent && AssetDatabase.LoadMainAssetAtPath(path) is UnityEngine.Object main && AssetDatabase.IsNativeAsset(main)) before = at;
                    result.Add(new AssetChange
                    {
                        guid = guid, path = path, before = before.File ?? "", after = after.File, metaBefore = before.Meta ?? "", metaAfter = after.Meta
                    });
                }
            }
            catch { NotInAnyStep(result); throw; }
            finally
            {
                busy = false;
                changed.Clear();
                savedHere.Clear();
                deleting.Clear();
            }
            return result;
        }

        // Big assets: path -> size and date of the file and its .meta when last read, and the version then.
        private static readonly Dictionary<string, (string Stamp, (string File, string Meta) Version)> lastRead = new Dictionary<string, (string, (string, string))>(StringComparer.Ordinal);

        // A small file is read every time: it costs nothing, and two quick edits of one length can share a date.
        private static bool IsBig(string path) => new FileInfo(path) is { Exists: true, Length: > 1 << 20 };

        private static string Stamp(string path)
        {
            FileInfo file = new FileInfo(path), meta = new FileInfo(path + ".meta");
            return (file.Exists ? file.Length + " " + file.LastWriteTimeUtc.Ticks : "") + "/" + (meta.Exists ? meta.Length + " " + meta.LastWriteTimeUtc.Ticks : "");
        }

        private static bool TryRead(string path, out (string File, string Meta) version)
        {
            version = default;
            try
            {
                string meta = path + ".meta", stamp = null;
                // Not through a link: its size and date can be the link's own. Before the read: a change during it is read next time.
                if (IsBig(path) && !HindsightRecordedAssets.ThroughLink(path))
                {
                    stamp = Stamp(path);
                    if (lastRead.TryGetValue(path, out (string Stamp, (string File, string Meta) Version) last) && last.Stamp == stamp
                        && Store.Has(last.Version.File) && (last.Version.Meta == "" || Store.Has(last.Version.Meta)))
                    {
                        version = last.Version;
                        return true;
                    }
                }
                byte[] bytes = File.ReadAllBytes(path), metaBytes = File.Exists(meta) ? File.ReadAllBytes(meta) : null;
                version = (Store.Put(bytes), metaBytes != null ? Store.Put(metaBytes) : "");
                HindsightRecordedAssets.Add(path, bytes, metaBytes);
                if (stamp != null) lastRead[path] = (stamp, version);
                return true;
            }
            catch (Exception exception) when (exception is IOException || exception is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight could not read " + Shown(path) + ", so this change to it is not in the history: " + exception.Message);
                return false;
            }
        }

        // Before a jump or preview writes over an asset, its version on disk is read back from the store, and stored once
        // more if it isn't whole there. If that fails too, the asset is left as it is and this is said (#365).
        // The writing holds the editor for so long at most, for a whole jump or preview step; it is never given up.
        internal static TimeSpan MostStoring = TimeSpan.FromSeconds(30);
        private static readonly System.Diagnostics.Stopwatch storing = new System.Diagnostics.Stopwatch();
        private static bool stillStoring;

        private static bool Kept(string path, (string File, string Meta) now)
        {
            for (int attempt = 0; attempt < 2; attempt++)
            {
                TimeSpan left = MostStoring - storing.Elapsed;
                storing.Start();
                stillStoring = !Store.Flush(left > TimeSpan.Zero ? left : TimeSpan.Zero);
                storing.Stop();
                if (stillStoring)
                {
                    Tell("Hindsight left " + path + " as it is: its version of now is still being written to " + Store.Root + ". That goes on; try again in a moment.");
                    return false;
                }
                if ((now.File == Absent || Store.Holds(now.File)) && (now.Meta == Absent || now.Meta == "" || Store.Holds(now.Meta))) return true;
                if (!TryRead(path, out (string, string) again) || again != now) break;
            }
            Tell("Hindsight left " + path + " as it is: its version of now could not be stored, so writing the older one over it would lose it. "
                + "Check the free space and your rights in " + Store.Root + ", then try again.");
            return false;
        }

        private sealed class Imports : AssetPostprocessor
        {
            private static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
            {
                HindsightRecordedAssets.NewWait();
                for (int i = 0; i < moved.Length; i++) HindsightRecordedAssets.Moved(movedFrom[i], moved[i]);
                if (busy) return;
                foreach (string path in imported)
                    if (Recordable(path)) Changed(path);
            }
        }

        private sealed class Saves : AssetModificationProcessor
        {
            // Unity is about to write an asset or its import settings (its .meta): read the version it replaces.
            private static string[] OnWillSaveAssets(string[] paths)
            {
                if (busy || !HindsightSceneCapture.IsRecording) return paths;
                foreach (string saved in paths)
                {
                    if (string.IsNullOrEmpty(saved)) continue; // Unity 6000.0 to 6000.2 can name a null path (its UUM-122775)
                    string path = saved.EndsWith(".meta", StringComparison.OrdinalIgnoreCase) ? saved.Substring(0, saved.Length - 5) : saved;
                    if (!Recordable(path)) continue;
                    Baseline(path);
                    savedHere.Add(path);
                }
                return paths;
            }

            // Unity is about to delete an asset, or a folder of them: the delete is a step (#184). Its history is kept,
            // not purged as a deleted asset's, so walking back past the delete makes the asset again.
            private static AssetDeleteResult OnWillDeleteAsset(string path, RemoveAssetOptions options)
            {
                if (busy || !HindsightSceneCapture.IsRecording) return AssetDeleteResult.DidNotDelete;
                string[] files = AssetDatabase.IsValidFolder(path) ? Array.ConvertAll(AssetDatabase.FindAssets("", new[] { path }), AssetDatabase.GUIDToAssetPath) : new[] { path };
                foreach (string file in files)
                {
                    string guid = AssetDatabase.AssetPathToGUID(file);
                    if (!Recordable(file) || string.IsNullOrEmpty(guid) || !File.Exists(file) || !HindsightSceneCapture.AssetChanged()) continue;
                    if (!TryRead(file, out (string File, string Meta) last)) continue;
                    deleting[file] = (guid, last);
                    changed.Add(file);
                    Hindsight.Data.AssetHistoryCleanup.KeepHistoryOf(guid);
                }
                return AssetDeleteResult.DidNotDelete;
            }
        }

        // ---- Walking

        /// <summary>Notes the versions a step's assets show once walked forward or back; <see cref="ShowWalked"/> writes
        /// them once per batch of steps, so scrubbing past many versions imports each asset once.</summary>
        internal static void Walk(AssetChange[] assets, bool forward, int step)
        {
            if (assets == null) return;
            for (int i = 0; i < assets.Length; i++)
            {
                AssetChange asset = assets[forward ? i : assets.Length - 1 - i];
                if (string.IsNullOrEmpty(asset?.guid)) continue; // a damaged or crafted step names no asset
                if (!string.IsNullOrEmpty(asset.path)) paths[asset.guid] = asset.path;
                if (!began.ContainsKey(asset.guid)) began[asset.guid] = forward ? (asset.before, asset.metaBefore) : (asset.after, asset.metaAfter);
                (string File, string Meta) version = (asset.before ?? "", asset.metaBefore);
                if (!forward)
                {
                    if (!befores.TryGetValue(asset.guid, out SortedList<int, (string, string)> steps)) befores[asset.guid] = steps = new SortedList<int, (string, string)>();
                    steps[step] = version;
                }
                else
                {
                    version = Next(asset.guid, step);
                    if (version.File == "") version = (asset.after ?? "", asset.metaAfter);
                }
                // Not known before its first recorded version: the asset stays as it is.
                if (version.File != "") wanted[asset.guid] = version;
            }
        }

        // A position shows each asset as this history's next change to it found it, so another history's edit made in
        // between is kept, never undone (#184); after this history's last change to it, the live version (null), as at
        // the live end. Every step after a position was walked back over first: a preview opens at the live end.
        private static (string File, string Meta) Next(string guid, int step)
        {
            if (befores.TryGetValue(guid, out SortedList<int, (string File, string Meta)> steps))
                foreach (KeyValuePair<int, (string File, string Meta)> later in steps)
                    if (later.Key > step) return string.IsNullOrEmpty(later.Value.File) ? ("", "") : later.Value;
            return default;
        }

        /// <summary>Shows the versions walked to. At the history's live end (now) every asset shown so far is back at its
        /// live version: the version this history's own last step left can be older than an edit another history, or
        /// anything outside Hindsight, made later (#184).</summary>
        internal static Dictionary<string, (string File, string Meta)> ShowWalked(bool atLiveEnd)
        {
            if (atLiveEnd)
            {
                wanted.Clear();
                foreach (string guid in live.Keys) wanted[guid] = default;
            }
            return Show(atLiveEnd);
        }

        /// <summary>When the preview closes: the versions that were live before it, or the user's own where they changed
        /// an asset while previewing.</summary>
        internal static void ShowLive()
        {
            foreach (KeyValuePair<string, (string File, string Meta)> left in ShowWalked(true))
                leftover[left.Key] = new AssetChange
                {
                    guid = left.Key, path = paths.TryGetValue(left.Key, out string path) ? path : "", before = left.Value.File, metaBefore = left.Value.Meta,
                    after = live[left.Key].File, metaAfter = live[left.Key].Meta
                };
            // Changed on disk before or during the preview, and in no step yet (#423, #540).
            foreach (KeyValuePair<string, (string File, string Meta)> pair in live)
                if (pair.Value.File != Absent && !leftover.ContainsKey(pair.Key) && recordedLast.TryGetValue(pair.Key, out var last) && last != pair.Value && paths.TryGetValue(pair.Key, out string at))
                    NotInAStep(pair.Key, at, last);
            recordedLast.Clear();
            live.Clear();
            made.Clear();
            warned.Clear();
            instancesOf.Clear();
            befores.Clear();
            began.Clear();
            paths.Clear();
            if (leftover.Count > 0) SaveLive(); // tried again after the next preview, or when the project opens
            else if (File.Exists(LivePath)) File.Delete(LivePath);
        }

        // The next commit makes the version on disk a step, or else the next jump, before it writes over it.
        private static void NotInAStep(string guid, string path, (string File, string Meta) last)
        {
            if (last.File == null) { known.Remove(guid); return; } // a jump compares it with the steps
            known[guid] = last;
            EditorApplication.delayCall += () => Changed(path);
        }

        // Returns what WriteVersions does.
        private static Dictionary<string, (string File, string Meta)> Show(bool toLive)
        {
            var writes = new List<(string Guid, string Path, string File, string Meta, (string File, string Meta) Now)>();
            if (wanted.Count == 0) return WriteVersions(writes);
            var leaves = new List<string>();
            busy = true;
            Reading(!toLive);
            try
            {
                foreach (KeyValuePair<string, (string File, string Meta)> pair in wanted) try
                {
                    string guid = pair.Key, path = AssetDatabase.GUIDToAssetPath(guid);
                    // A deleted asset is made again where a step last named it (#184).
                    bool exists = !string.IsNullOrEmpty(path) && AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets) == guid;
                    if (exists) paths[guid] = path;
                    else if (!paths.TryGetValue(guid, out path)) continue;
                    // A prefab is walked like any asset: its instances, variants and nested parents follow it (#184).
                    if (!Recordable(path)) continue;
                    (string File, string Meta) now = (Absent, Absent);
                    if (exists)
                    {
                        if (!SaveEdit(guid, path, null, out _, toLive ? null : (Func<string, (string, string)>)(id => began.TryGetValue(id, out var first) ? first : default)))
                        {
                            if (warned.Add("both:" + guid)) leaves.Add(ShownPath(path) + " (" + Unsaved + NotInHistory + (toLive ? "" : "; go to this step instead of previewing it, which keeps both") + ")");
                            continue;
                        }
                        if (!TryRead(path, out now)) continue;
                    }
                    if (!recordedLast.ContainsKey(guid)) recordedLast[guid] = known.TryGetValue(guid, out (string, string) last) ? last : default;
                    // Shown for the first time in this preview, changed by the user or come since: that is the live version.
                    if (!live.TryGetValue(guid, out var before) || (known.TryGetValue(guid, out (string, string) shown) && shown != now) || (exists && before.File == Absent && !made.Contains(guid)))
                    {
                        live[guid] = leftover.TryGetValue(guid, out AssetChange left) && now == (left.before, left.metaBefore) ? (left.after, left.metaAfter) : now;
                        if (exists && live[guid].File == Absent) made.Add(guid); // left there when that preview closed
                        else made.Remove(guid);
                        leftover.Remove(guid);
                        SaveLive();
                    }
                    bool ofNow = toLive || pair.Value.File == null;
                    (string File, string Meta) version = ofNow ? live[guid] : pair.Value;
                    string wrong = Pair(guid, path, ref version, now);
                    // Made again without its .meta it would be another asset, which stays when the preview closes.
                    if (wrong == null && !exists && version.File != Absent && version.Meta == "") wrong = "its .meta is not in the history";
                    if (!ofNow && wrong != null)
                    {
                        if (warned.Add("pair:" + guid)) leaves.Add(ShownPath(path) + " (" + wrong + ")");
                        version = now;
                    }
                    if (!toLive && version != now && Held(guid, path, now.File, version.File)) version = now;
                    if (!toLive && version != now && now == live[guid] && !Kept(path, now)) version = now;
                    if (!exists && version.File != Absent && File.Exists(path))
                    {
                        // Another asset was made at the deleted one's path since: never written over (#183).
                        if (warned.Add("taken:" + guid))
                            Tell("Hindsight can't make " + path + " again in this preview: another asset is at its path now, and it is left as it is.");
                        version = now;
                    }
                    if (version != now && !Recorded(guid, path, version.File, version.Meta))
                    {
                        // Closing puts back what was here, also where it was renamed to another kind since.
                        if (toLive) HindsightRecordedAssets.AddNow(new List<string> { LineOfYes(guid, path, version.File, version.Meta) });
                        else
                        {
                            if (warned.Add("asked:" + guid)) leaves.Add(ShownPath(path) + " (" + (version.File == Absent ? NotDeletedHere : "this computer didn't record the version walked to") + ")");
                            version = now;
                        }
                    }
                    known[guid] = version;
                    if (version == now) continue;
                    writes.Add((guid, path, version.File, version.Meta, now));
                    if (toLive) continue;
                    if (!exists) made.Add(guid);
                    NameUsersOutside(guid, path);
                }
                catch (Exception exception) when (!toLive) { leaves.Add(ShownPath(paths.TryGetValue(pair.Key, out string at) ? at : pair.Key) + " (" + exception.Message + ")"); } // the others go on
                leaves.Sort(StringComparer.OrdinalIgnoreCase);
                if (leaves.Count > 0) Tell("Hindsight leaves these assets as they are in this preview: " + Names(leaves) + ". A jump to a step asks about what this computer didn't record.");
                if (writes.Count > 0) SaveLive(writes);
                Dictionary<string, (string File, string Meta)> again = WriteVersions(writes);
                if (!toLive && writes.Count > 0) SaveLive(); // an import can have completed the .meta
                return again;
            }
            finally
            {
                wanted.Clear();
                checkedBytes.Clear();
                checkedSize = 0;
                busy = false;
            }
        }

        /// <summary>A jump (#187): each asset at the version of the step it went to, as the present (unlike a preview,
        /// no live version is kept to go back to). guid -> the change whose after is that version. Versions this computer
        /// didn't record are asked about once, or with <paramref name="ask"/> false (Undo, Redo, a jump that failed) left
        /// and named. False: the user canceled, and nothing was written. <paramref name="history"/>: every change in the
        /// project's histories, for a yes that is for all versions of script-imported assets. What was changed on disk and is
        /// in no step yet becomes one of <paramref name="sceneId"/> first (#423); <paramref name="last"/>: the versions at the position now.</summary>
        internal static bool Restore(Dictionary<string, AssetChange> versions, bool ask = true, Func<Task<List<AssetChange>>> history = null,
            string sceneId = null, Func<Dictionary<string, AssetChange>> last = null)
        {
            if (versions.Count == 0) return true;
            foreach (string guid in versions.Keys) undone.Remove(guid);
            var writes = new List<(string Guid, string Path, string File, string Meta, (string File, string Meta) Now)>();
            var refused = new List<string>();
            var unnoticed = new List<AssetChange>();
            var edits = new List<AssetChange>(); // unsaved in Unity: the user's own, so not "outside"
            Dictionary<string, AssetChange> atNow = null;
            (string File, string Meta) Last(string guid) => (atNow ??= last()).TryGetValue(guid, out AssetChange step) ? (step.after ?? "", step.metaAfter ?? "") : ("", "");
            void TakeIn()
            {
                var lost = new List<AssetChange>();
                if (unnoticed.Count > 0 && !HindsightSceneCapture.RecordAssets(sceneId, unnoticed)) lost.AddRange(unnoticed);
                if (edits.Count > 0 && !HindsightSceneCapture.RecordAssets(sceneId, edits, "Edit Assets")) lost.AddRange(edits);
                foreach (AssetChange change in lost)
                {
                    known.Remove(change.guid); // still in no step
                    writes.RemoveAll(w => w.Guid == change.guid);
                    refused.Add(ShownPath(change.path) + " (" + NotRecorded + ")");
                }
            }
            busy = true;
            Reading(true);
            try
            {
                foreach (AssetChange version in versions.Values) try
                {
                    if (string.IsNullOrEmpty(version.after)) continue; // not known before its first recorded version: kept
                    string path = AssetDatabase.GUIDToAssetPath(version.guid);
                    bool exists = !string.IsNullOrEmpty(path) && AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets) == version.guid;
                    if (!exists) path = version.path;
                    if (!exists && !string.IsNullOrEmpty(path) && !UnderAssets(path)) throw new InvalidDataException("this project can't have a file of that name");
                    if (!Recordable(path))
                    {
                        refused.Add(ShownPath(string.IsNullOrEmpty(path) ? version.guid : path) + " (Hindsight doesn't record it)");
                        continue;
                    }
                    (string File, string Meta) now = (Absent, Absent);
                    bool edited = false;
                    if (exists)
                    {
                        if (!SaveEdit(version.guid, path, sceneId, out edited, last == null ? null : (Func<string, (string, string)>)Last))
                        {
                            refused.Add(ShownPath(path) + " (" + Unsaved + NotRecorded + ")");
                            continue;
                        }
                        if (!TryRead(path, out now))
                        {
                            refused.Add(ShownPath(path) + " (it could not be read)");
                            continue;
                        }
                    }
                    else if (version.after != Absent && File.Exists(path))
                    {
                        refused.Add(ShownPath(path) + " (another asset is at its path now)"); // never written over (#183)
                        continue;
                    }
                    (string File, string Meta) then = (version.after, version.metaAfter);
                    if (Pair(version.guid, path, ref then, now) is string wrong)
                    {
                        refused.Add(path + " (" + wrong + ")");
                        continue;
                    }
                    if (now != then)
                    {
                        if (!Kept(path, now))
                        {
                            if (!stillStoring) continue;
                            foreach (var w in writes) known[w.Guid] = w.Now;
                            TakeIn();
                            Tell("Hindsight did not start this jump, so no asset was changed.");
                            return false;
                        }
                        if (exists && sceneId != null)
                        {
                            if (!known.TryGetValue(version.guid, out (string File, string Meta) was)) was = Last(version.guid);
                            if (was.Meta == "" && was.File == now.File) was.Meta = now.Meta; // an old step without its .meta
                            if (was != now)
                                (edited ? edits : unnoticed).Add(new AssetChange { guid = version.guid, path = path, before = was.File, after = now.File, metaBefore = was.Meta, metaAfter = now.Meta });
                        }
                        writes.Add((version.guid, path, then.File, then.Meta, now));
                    }
                    known[version.guid] = then;
                }
                catch (Exception exception) { refused.Add(ShownPath(version.path ?? version.guid ?? "") + " (" + exception.Message + ")"); } // the others go on
                TakeIn(); // before the question: it is about the versions to write, never about the user's own change
                var unknown = writes.FindAll(w => ask && !Recorded(w.Guid, w.Path, w.File, w.Meta));
                unknown.Sort((a, b) => string.Compare(a.Path, b.Path, StringComparison.OrdinalIgnoreCase));
                if (SessionState.GetBool(LeftScriptImported, false)) unknown.RemoveAll(w => w.File != Absent && !HindsightRecordedAssets.Guards(w.Path));
                bool scriptImported = unknown.Exists(w => w.File != Absent && !HindsightRecordedAssets.Guards(w.Path)); // one answer is for all of these
                int answer = unknown.Count == 0 ? 0 : Ask(string.Join("\n", unknown.ConvertAll(w => (w.File == Absent ? Delete : "") + ShownPath(w.Path))) + (scriptImported ? ForAll : ""));
                if (answer == 1)
                {
                    foreach (var w in writes) known[w.Guid] = w.Now;
                    return false;
                }
                if (answer == 2)
                {
                    var trusted = new List<string>();
                    foreach (var w in unknown)
                        try { trusted.Add(LineOfYes(w.Guid, w.Path, w.File, w.Meta)); }
                        catch (Exception) { } // gone or damaged since the question: WriteVersions leaves it and names it
                    HindsightRecordedAssets.AddNow(trusted);
                }
                if (scriptImported && answer == 2 && history != null)
                    try { HindsightRecordedAssets.AddScriptImported(history(), Versions, Store); }
                    catch (Exception exception) { Debug.LogWarning("Hindsight could not read the rest of the history, so it asks about it again: " + exception.Message); }
                if (scriptImported && answer == 0) SessionState.SetBool(LeftScriptImported, true);
                WriteVersions(writes);
                if (refused.Count > 0) Tell("Hindsight left these assets as they are: " + Names(refused) + ".");
                return true;
            }
            finally
            {
                checkedBytes.Clear();
                checkedSize = 0;
                busy = false;
            }
        }

        // A file and its .meta are one thing: this makes a version the pair that will lie on the disk, or says why it is
        // none, and then nothing of it is written. A .meta that isn't known is the one there now.
        private static string Pair(string guid, string path, ref (string File, string Meta) version, (string File, string Meta) now)
        {
            if (!Regex.IsMatch(guid, @"^[0-9a-f]{32}\z")) return "its id is not written as Unity writes one"; // Unity reads another spelling as the same id
            bool gone = version.File == Absent, known = !string.IsNullOrEmpty(version.Meta);
            if (known && gone != (version.Meta == Absent)) return "its file and its .meta are not from the same state";
            if (gone) version.Meta = Absent;
            else if (!known) version.Meta = now.Meta == Absent ? "" : now.Meta;
            else if (version.Meta != now.Meta)
                try { if (!HindsightRecordedAssets.IsMetaOf(Bytes(version.Meta, MostMeta), guid)) return "its .meta belongs to another asset or is damaged"; }
                catch (Exception e) { return "its .meta can't be read: " + e.Message; }
            if (!gone && version.Meta == "" && File.Exists(path + ".meta")) return "another .meta is at its path";
            return version != now && HindsightRecordedAssets.ThroughLink(path) && !Recorded(guid, path, version.File, version.Meta) ? Linked : null;
        }

        // A folder linked into Assets on purpose takes back what this computer recorded at that same real place, and nothing else.
        private const string Linked = "it is linked to another place, and this computer didn't record that version there";

        private const string NotDeletedHere = "this computer didn't record that it was deleted";

        // Each version these changes name, once, where a jump would write it.
        private static List<(string Path, string File, string Meta)> Versions(IEnumerable<AssetChange> changes)
        {
            var versions = new HashSet<(string, string, string)>();
            int looked = 0;
            foreach (AssetChange change in changes)
            {
                if (++looked > 50000) break; // shortcut: this holds the editor; the rest is asked about. Look on a task if a project gets there.
                string path = AssetDatabase.GUIDToAssetPath(change.guid);
                if (string.IsNullOrEmpty(path) || AssetDatabase.AssetPathToGUID(path, AssetPathToGUIDOptions.OnlyExistingAssets) != change.guid) path = change.path;
                if (!Recordable(path)) continue;
                foreach ((string file, string meta) in new[] { (change.before, change.metaBefore), (change.after, change.metaAfter) })
                    if (!string.IsNullOrEmpty(file) && file != Absent && !string.IsNullOrEmpty(meta) && meta != Absent) versions.Add((path, file, meta));
            }
            return new List<(string, string, string)>(versions);
        }

        // The one way to the disk for a jump and a preview: every file, .meta and deletion passes the check in here, also what was asked about.
        // While busy: the walk's or jump's own writes and deletes are not recorded. An asset and its .meta change together
        // or not at all; one that can't be written is named and the others go on. Returns those worth another try, with
        // the version left there: guid -> version.
        private static Dictionary<string, (string File, string Meta)> WriteVersions(List<(string Guid, string Path, string File, string Meta, (string File, string Meta) Now)> writes)
        {
            var again = new Dictionary<string, (string File, string Meta)>(StringComparer.Ordinal);
            if (writes.Count == 0) return again;
            var left = new List<string>();
            void Each(bool deletes)
            {
                foreach (var w in writes)
                {
                    if (w.File == Absent != deletes) continue;
                    try
                    {
                        // Both are read, and so checked, before either is written.
                        byte[] file = Bytes(w.File), meta = Bytes(w.Meta, MostMeta);
                        if (!(deletes && made.Contains(w.Guid)) && !HindsightRecordedAssets.Has(w.Path, file, deletes ? HindsightRecordedAssets.Gone(w.Guid) : meta))
                            throw new InvalidDataException(HindsightRecordedAssets.ThroughLink(w.Path) ? Linked : deletes ? NotDeletedHere : "this computer didn't record that version"); // a link can be made while the question is open
                        CheckNotChanged(w.Path, w.Now, meta);
                        if (!deletes) { WriteBoth(w.Path, file, meta, w.Now, (w.File, w.Meta)); continue; }
                        // First: Unity reports the delete at once, and the steps of an asset not listed are purged, so no later jump makes it again.
                        Hindsight.Data.AssetHistoryCleanup.KeepHistoryOf(w.Guid);
                        if (!AssetDatabase.DeleteAsset(w.Path)) throw new IOException("Unity could not delete it");
                    }
                    catch (Exception exception)
                    {
                        left.Add(w.Path + " (" + exception.Message + ")");
                        if (w.Now.File == Absent) made.Remove(w.Guid);
                        if (exception is InvalidDataException || exception is FileNotFoundException) known[w.Guid] = w.Now; // nothing was written
                        else
                        {
                            known.Remove(w.Guid);
                            again[w.Guid] = w.Now;
                        }
                    }
                }
            }
            Each(true);
            AssetDatabase.StartAssetEditing();
            try { Each(false); }
            finally { AssetDatabase.StopAssetEditing(); }
            // An import can complete the .meta. That is no edit of the user's.
            foreach (var w in writes)
                if (w.File != Absent && known.TryGetValue(w.Guid, out (string File, string Meta) written) && written == (w.File, w.Meta) && TryRead(w.Path, out var lies) && lies.File == w.File) known[w.Guid] = lies;
            if (left.Count > 0) Tell("Hindsight left these assets as they are, because their recorded versions could not be written back: " + Names(left) + ".");
            return again;
        }

        // Another program can save an asset while the question is open, and a copied file can have the same size and date. So
        // each one is read once more right before it is written over. A changed one is left, and imported after the jump: that makes it a step.
        private static void CheckNotChanged(string path, (string File, string Meta) now, byte[] meta)
        {
            if (now.File == Absent)
            {
                if (File.Exists(path) || (meta == null && File.Exists(path + ".meta"))) throw new InvalidDataException("another file is at its path now");
                return;
            }
            lastRead.Remove(path);
            if (!TryRead(path, out (string, string) found)) throw new IOException("it could not be read");
            if (found == now) return;
            EditorApplication.delayCall += () => AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            throw new InvalidDataException("it was changed or replaced in the meantime, which Hindsight records now");
        }

        private static void WriteBoth(string path, byte[] file, byte[] meta, (string File, string Meta) now, (string File, string Meta) version)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            try
            {
                // The .meta first: an asset made again keeps its GUID, so every reference to it reconnects.
                if (meta != null) File.WriteAllBytes(path + ".meta", meta);
                File.WriteAllBytes(path, file);
            }
            catch
            {
                PutBack(path, now.File);
                if (meta != null) PutBack(path + ".meta", now.Meta);
                throw;
            }
            // Known without reading it back. Before the import: a .meta the import changes is read next time.
            if (IsBig(path) && !HindsightRecordedAssets.ThroughLink(path)) lastRead[path] = (Stamp(path), version);
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
        }

        private static void PutBack(string path, string hash)
        {
            try
            {
                byte[] bytes = string.IsNullOrEmpty(hash) || hash == Absent ? null : Store.Get(hash); // the user's own: no limit
                if (bytes != null) File.WriteAllBytes(path, bytes);
                else File.Delete(path);
            }
            catch (Exception exception) { Debug.LogWarning("Hindsight could not put back " + Shown(path) + ": " + exception.Message); }
        }

        // Null for no file: a deleted asset, or one that had no .meta.
        private static byte[] Bytes(string hash, long most = long.MaxValue)
        {
            if (string.IsNullOrEmpty(hash) || hash == Absent) return null;
            if (checkedBytes.TryGetValue(hash, out byte[] bytes)) return bytes;
            if (!limited) return Store.Get(hash);
            if (reading.Elapsed > MostReading) throw new InvalidDataException("reading the others took too long: go to that step again for the rest");
            reading.Start();
            try { return Store.Get(hash, most); }
            finally { reading.Stop(); }
        }

        // A stored version can be small and unpack to very much. What a jump or preview reads has a limit in time, a .meta also in
        // size (4,000 sprites take about 4 MB). Not what closing a preview puts back: those are the user's own versions of now.
        internal const long MostMeta = 16 << 20;
        internal static TimeSpan MostReading = TimeSpan.FromSeconds(30);
        private static readonly System.Diagnostics.Stopwatch reading = new System.Diagnostics.Stopwatch();
        private static bool limited;
        private static void Reading(bool withLimits) { limited = withLimits; reading.Reset(); storing.Reset(); HindsightRecordedAssets.NewWait(); }

        // What Recorded read, until the jump or preview step has written it: read and hashed once. Above 1 GB in all it is read again.
        private static readonly Dictionary<string, byte[]> checkedBytes = new Dictionary<string, byte[]>(StringComparer.Ordinal);
        private static long checkedSize;

        // A version that can't be read is no question: writing it back fails, and that is said.
        private static bool Recorded(string guid, string path, string file, string meta)
        {
            if (file == Absent && made.Contains(guid)) return true;
            try
            {
                byte[] metaBytes = MetaOrGone(guid, file, meta), bytes = Bytes(file);
                if (bytes != null && (checkedSize += bytes.Length) <= 1 << 30) checkedBytes[file] = bytes;
                return HindsightRecordedAssets.Has(path, bytes, metaBytes);
            }
            catch (Exception) { return true; }
        }

        private static byte[] MetaOrGone(string guid, string file, string meta) => file == Absent ? HindsightRecordedAssets.Gone(guid) : Bytes(meta, MostMeta);
        private static string LineOfYes(string guid, string path, string file, string meta) => HindsightRecordedAssets.LineOfYes(path, Bytes(file), MetaOrGone(guid, file, meta));

        // A change to a shared asset belongs to the history that recorded it; walking that history shows the asset's
        // version to everything that uses it, so the users outside the walked scene are named, once per preview.
        private static void NameUsersOutside(string guid, string path)
        {
            if (!warned.Add(guid)) return;
            var users = new List<string>();
            Scene walked = HindsightTimelineReplay.SourceScene;
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (!scene.isLoaded || scene == walked) continue;
                foreach (GameObject root in scene.GetRootGameObjects())
                    if (Uses(new UnityEngine.Object[] { root }, path)) users.Add(root.name + " (scene " + scene.name + ")");
            }
            // shortcut: reads every prefab's dependencies (cached by Unity) once per asset per preview; index them if a big project feels it.
            foreach (string prefabGuid in AssetDatabase.FindAssets("t:Prefab", new[] { "Assets" }))
            {
                string prefab = AssetDatabase.GUIDToAssetPath(prefabGuid);
                if (prefab != path && Array.IndexOf(AssetDatabase.GetDependencies(prefab, true), path) >= 0) users.Add(prefab);
            }
            if (users.Count == 0) return;
            Tell("Hindsight is showing " + path + " as it was at this step. Outside this scene's history, " + Names(users)
                + " also use it and show this version until the preview closes; their own changes are kept.");
        }

        // Unity rebuilds every loaded instance of a prefab or model written back: an object the version walked to lacks is
        // destroyed in each instance, with what the instance added to it, its overrides and every reference to it (#184).
        // So a version that would remove objects is not written while a loaded scene has an instance; the instances are named.
        private static bool Held(string guid, string path, string from, string to)
        {
            if (AssetDatabase.GetMainAssetTypeAtPath(path) != typeof(GameObject) || !Removes(from, to)) return false;
            if (!instancesOf.TryGetValue(guid, out List<string> instances)) instancesOf[guid] = instances = LoadedInstances(path);
            if (instances.Count > 0 && warned.Add("held:" + guid))
                Tell("Hindsight leaves " + path + " as it is in this preview: the version walked to lacks objects that " + Names(instances)
                    + " use, and writing it back would destroy them there. The preview still shows the scene's instances as recorded.");
            return instances.Count > 0;
        }

        private static readonly Regex FileId = new Regex(@"^--- !u!\d+ &(-?\d+)", RegexOptions.Multiline);

        // True when the version walked to lacks an object (GameObject, component, nested prefab part) the version on disk
        // has, by file ID; a binary model can't be read, so it counts as one.
        private static bool Removes(string from, string to)
        {
            try
            {
                if (to == Absent) return true;
                string now = Encoding.UTF8.GetString(Store.Get(from)), then = Encoding.UTF8.GetString(Store.Get(to));
                if (!now.StartsWith("%YAML", StringComparison.Ordinal)) return true;
                var kept = new HashSet<string>(StringComparer.Ordinal);
                foreach (Match match in FileId.Matches(then)) kept.Add(match.Groups[1].Value);
                foreach (Match match in FileId.Matches(now))
                    if (!kept.Contains(match.Groups[1].Value)) return true;
                return false;
            }
            catch (Exception exception) when (exception is IOException || exception is InvalidDataException) { return true; }
        }

        // shortcut: reads every transform of the loaded scenes once per prefab per preview; index instances if a big scene feels it.
        private static List<string> LoadedInstances(string path)
        {
            var instances = new List<string>();
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (!scene.isLoaded) continue;
                foreach (GameObject root in scene.GetRootGameObjects())
                    foreach (Transform transform in root.GetComponentsInChildren<Transform>(true))
                    {
                        if (!PrefabUtility.IsOutermostPrefabInstanceRoot(transform.gameObject)) continue;
                        string source = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(transform.gameObject);
                        if (source == path || Array.IndexOf(AssetDatabase.GetDependencies(source, true), path) >= 0)
                            instances.Add(transform.name + " (scene " + scene.name + ")");
                    }
            }
            return instances;
        }

        internal static string Names(List<string> names)
            => string.Join(", ", names.Count > 8 ? names.GetRange(0, 8) : names) + (names.Count > 8 ? " and " + (names.Count - 8) + " more" : "");

        // Characters that can't be seen, or that turn the direction of a name, are written out, and so are spaces in a row. A line break stays.
        private static readonly Regex Unseen = new Regex(@"[\p{Cc}\p{Cf}\p{Z}\u034F\u115F\u1160\u17B4\u17B5\u180B-\u180F\u2800\u3164\uFE00-\uFE0F\uFFA0-[\n ]]|\uDB40[\uDC00-\uDDEF]|  +");
        internal static string Shown(string text) => Unseen.Replace(text, m => m.Value[0] == ' ' ? "<" + m.Length + " spaces>" : "<U+" + char.ConvertToUtf32(m.Value, 0).ToString("X4") + ">");

        /// <summary>One name, on one line, whose end (so its kind) is always in sight.</summary>
        internal static string ShownPath(string path)
        {
            string shown = Shown(path).Replace("\n", "<U+000A>");
            return shown.Length <= 100 ? shown : shown.Substring(0, 40) + " ... " + shown.Substring(shown.Length - 55);
        }

        private static void Tell(string message)
        {
            message = Shown(message);
            Debug.LogWarning(message);
            SceneView.lastActiveSceneView?.ShowNotification(new GUIContent("Hindsight: see the Console"), 3);
        }

        private static bool Uses(UnityEngine.Object[] roots, string path)
        {
            foreach (UnityEngine.Object used in EditorUtility.CollectDependencies(roots))
            {
                string usedPath = AssetDatabase.GetAssetPath(used);
                if (usedPath == path || (usedPath.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase) && Array.IndexOf(AssetDatabase.GetDependencies(usedPath, true), path) >= 0))
                    return true;
            }
            return false;
        }

        [Serializable]
        private sealed class LiveVersions
        {
            public AssetChange[] assets;
        }

        // Kept on disk while previewing, so a crash or domain reload mid-preview cannot leave old versions in the project.
        // About to be written: put back whatever lies there, also half a file. Otherwise only while the version shown still does (#540).
        private static void SaveLive(List<(string Guid, string Path, string File, string Meta, (string File, string Meta) Now)> writing = null)
        {
            if (LivePath == null) return;
            var versions = new List<AssetChange>();
            foreach (KeyValuePair<string, (string File, string Meta)> pair in live)
            {
                bool sure = made.Contains(pair.Key) || writing == null || !writing.Exists(w => w.Guid == pair.Key);
                (string File, string Meta) own = sure && known.TryGetValue(pair.Key, out var shown) ? shown : default;
                versions.Add(new AssetChange { guid = pair.Key, path = paths.TryGetValue(pair.Key, out string path) ? path : "", before = own.File, metaBefore = own.Meta, after = pair.Value.File, metaAfter = pair.Value.Meta });
            }
            foreach (AssetChange left in leftover.Values) if (!live.ContainsKey(left.guid)) versions.Add(left);
            Directory.CreateDirectory(HindsightRecordedAssets.Folder);
            File.WriteAllText(LivePath, JsonUtility.ToJson(new LiveVersions { assets = versions.ToArray() }));
        }

        internal static void RecoverLive()
        {
            if (HindsightTimelineReplay.IsPreviewing || !File.Exists(LivePath)) return;
            try
            {
                LiveVersions closed = HindsightJson.FromJson<LiveVersions>(File.ReadAllText(LivePath));
                foreach (AssetChange asset in closed.assets)
                {
                    if (!string.IsNullOrEmpty(asset.before))
                    {
                        // Could not be put back last time: only while the version left there still is.
                        string path = AssetDatabase.GUIDToAssetPath(asset.guid);
                        if (string.IsNullOrEmpty(path)) path = asset.path;
                        (string File, string Meta) now = (Absent, Absent);
                        if (!Recordable(path) || (File.Exists(path) && !TryRead(path, out now))) continue;
                        if (now != (asset.before, asset.metaBefore))
                        {
                            // Edited since: it stays, and becomes a step.
                            if (now.File != Absent && asset.after != Absent && now != (asset.after, asset.metaAfter)) NotInAStep(asset.guid, path, (asset.after, asset.metaAfter));
                            continue;
                        }
                    }
                    else if (asset.after == Absent) continue; // that preview didn't make it: whatever is there came since
                    live[asset.guid] = (asset.after, asset.metaAfter);
                    if (asset.after == Absent) made.Add(asset.guid);
                    // Checked above: not a later edit, whatever an import has noted of the asset since the project opened.
                    if (!string.IsNullOrEmpty(asset.before)) known[asset.guid] = (asset.before, asset.metaBefore);
                    if (!string.IsNullOrEmpty(asset.path)) paths[asset.guid] = asset.path;
                }
                ShowLive();
            }
            catch (Exception exception) { Debug.LogWarning("Hindsight could not put back the assets a closed preview showed: " + exception.Message); }
        }
    }
}
