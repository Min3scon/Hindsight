using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Threading.Tasks;
using UnityEditor;
using UnityEngine;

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
        public readonly string Root;
        private readonly Dictionary<string, byte[]> writing = new Dictionary<string, byte[]>(StringComparer.Ordinal);
        private readonly List<Task> tasks = new List<Task>();

        public AssetBlobStore(string root)
        {
            Root = root;
            Directory.CreateDirectory(root);
        }

        public static string Hash(byte[] bytes) => Hash128.Compute(bytes).ToString();

        /// <summary>Stores the bytes unless the same content is already stored; returns their hash.</summary>
        public string Put(byte[] bytes)
        {
            string hash = Hash(bytes);
            lock (writing)
            {
                if (writing.ContainsKey(hash) || File.Exists(PathOf(hash))) return hash;
                writing[hash] = bytes;
                tasks.RemoveAll(t => t.IsCompleted);
                tasks.Add(Task.Run(() => Write(hash, bytes)));
            }
            return hash;
        }

        /// <summary>The bytes stored under <paramref name="hash"/>; <see cref="InvalidDataException"/> when they are
        /// damaged and <see cref="FileNotFoundException"/> when they are missing.</summary>
        public byte[] Get(string hash)
        {
            lock (writing)
                if (writing.TryGetValue(hash, out byte[] pending)) return pending;
            byte[] bytes = Decode(File.ReadAllBytes(PathOf(hash)));
            if (Hash(bytes) != hash) throw new InvalidDataException("Hindsight's stored asset version " + hash + " is damaged.");
            return bytes;
        }

        /// <summary>Waits for every write started so far.</summary>
        public void Flush()
        {
            Task[] pending;
            lock (writing) pending = tasks.ToArray();
            Task.WaitAll(pending);
        }

        private string PathOf(string hash) => Path.Combine(Root, hash.Substring(0, 2), hash);

        private void Write(string hash, byte[] bytes)
        {
            try
            {
                string path = PathOf(hash), temp = path + ".tmp";
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                File.WriteAllBytes(temp, Encode(bytes));
                if (File.Exists(path)) File.Delete(temp);
                else File.Move(temp, path);
            }
            catch (Exception exception) { Debug.LogWarning("Hindsight could not store an asset version: " + exception.Message); }
            finally { lock (writing) writing.Remove(hash); }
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
            if (output.Length <= raw.Length) return output.ToArray();
            var stored = new byte[raw.Length + 1];
            Buffer.BlockCopy(raw, 0, stored, 1, raw.Length);
            return stored;
        }

        internal static byte[] Decode(byte[] blob)
        {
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
                    deflate.CopyTo(output);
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
        private static readonly string[] Unrecorded = { ".unity", ".cs", ".asmdef", ".asmref", ".dll", ".rsp" };
        private static AssetBlobStore store;
        // guid -> the hashes of the asset's file and .meta on disk, as last recorded or shown
        private static readonly Dictionary<string, (string File, string Meta)> known = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        private static readonly HashSet<string> changed = new HashSet<string>(StringComparer.Ordinal);
        // Walking: the version each asset should show, and the versions that were live before the preview.
        private static readonly Dictionary<string, (string File, string Meta)> wanted = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        private static readonly Dictionary<string, (string File, string Meta)> live = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        // Set while Hindsight saves, writes or imports: those are not the user's changes.
        private static bool busy;

        static HindsightAssetHistory()
        {
            ObjectChangeEvents.changesPublished += OnChangesPublished;
            Undo.postprocessModifications += OnPostprocessModifications;
            EditorApplication.delayCall += RecoverLive;
            // A version a step names must reach the disk before a domain reload or quit ends its write.
            AssemblyReloadEvents.beforeAssemblyReload += () => store?.Flush();
            EditorApplication.quitting += () => store?.Flush();
        }

        public static AssetBlobStore Store => store ?? (store = new AssetBlobStore(Path.Combine(Path.GetDirectoryName(Application.dataPath), ".hindsight", "assets")));

        private static string LivePath => Path.Combine(Store.Root, "live.json");

        internal static bool Recordable(string path)
        {
            if (string.IsNullOrEmpty(path) || !path.StartsWith("Assets/", StringComparison.Ordinal) || AssetDatabase.IsValidFolder(path)) return false;
            foreach (string extension in Unrecorded)
                if (path.EndsWith(extension, StringComparison.OrdinalIgnoreCase)) return false;
            return true;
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

        /// <summary>The assets changed since the last step, as they are now; called by the scene capture as it commits.</summary>
        internal static List<AssetChange> Collect()
        {
            var result = new List<AssetChange>();
            if (changed.Count == 0) return result;
            busy = true;
            try
            {
                foreach (string path in changed)
                {
                    string guid = AssetDatabase.AssetPathToGUID(path);
                    if (string.IsNullOrEmpty(guid) || !File.Exists(path)) continue; // deleted since: not a new version
                    AssetDatabase.SaveAssetIfDirty(new GUID(guid));
                    if (!TryRead(path, out (string File, string Meta) after)) continue;
                    known.TryGetValue(guid, out (string File, string Meta) before);
                    if (before == after) continue;
                    known[guid] = after;
                    result.Add(new AssetChange
                    {
                        guid = guid, path = path, before = before.File ?? "", after = after.File, metaBefore = before.Meta ?? "", metaAfter = after.Meta
                    });
                }
            }
            finally
            {
                busy = false;
                changed.Clear();
            }
            return result;
        }

        private static bool TryRead(string path, out (string File, string Meta) version)
        {
            version = default;
            try
            {
                string meta = path + ".meta";
                version = (Store.Put(File.ReadAllBytes(path)), File.Exists(meta) ? Store.Put(File.ReadAllBytes(meta)) : "");
                return true;
            }
            catch (Exception exception) when (exception is IOException || exception is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight could not read " + path + ", so this change to it is not in the history: " + exception.Message);
                return false;
            }
        }

        private sealed class Imports : AssetPostprocessor
        {
            private static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
            {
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
                    string path = saved.EndsWith(".meta", StringComparison.OrdinalIgnoreCase) ? saved.Substring(0, saved.Length - 5) : saved;
                    if (Recordable(path)) Baseline(path);
                }
                return paths;
            }
        }

        // ---- Walking

        /// <summary>Notes the versions a step's assets show once walked forward or back; <see cref="ShowWalked"/> writes
        /// them once per batch of steps, so scrubbing past many versions imports each asset once.</summary>
        internal static void Walk(AssetChange[] assets, bool forward)
        {
            if (assets == null) return;
            for (int i = 0; i < assets.Length; i++)
            {
                AssetChange asset = assets[forward ? i : assets.Length - 1 - i];
                string file = forward ? asset.after : asset.before;
                // Not known before its first recorded version: the asset stays as it is.
                if (!string.IsNullOrEmpty(file)) wanted[asset.guid] = (file, forward ? asset.metaAfter : asset.metaBefore);
            }
        }

        internal static void ShowWalked() => Show(false);

        /// <summary>When the preview closes: the versions that were live before it, or the user's own where they changed
        /// an asset while previewing.</summary>
        internal static void ShowLive()
        {
            foreach (KeyValuePair<string, (string, string)> pair in live) wanted[pair.Key] = pair.Value;
            Show(true);
            live.Clear();
            try { File.Delete(LivePath); }
            catch (IOException) { }
        }

        private static void Show(bool closing)
        {
            if (wanted.Count == 0) return;
            var writes = new List<(string Path, string File, string Meta)>();
            busy = true;
            try
            {
                foreach (KeyValuePair<string, (string File, string Meta)> pair in wanted)
                {
                    string guid = pair.Key, path = AssetDatabase.GUIDToAssetPath(guid);
                    // Prefabs are recorded but not walked: their instances are the live scene's (#184).
                    if (!Recordable(path) || path.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase)) continue;
                    AssetDatabase.SaveAssetIfDirty(new GUID(guid));
                    if (!TryRead(path, out (string File, string Meta) now)) continue;
                    // Shown for the first time in this preview, or changed by the user since: that is the live version.
                    if (!live.ContainsKey(guid) || (known.TryGetValue(guid, out (string, string) shown) && shown != now))
                    {
                        live[guid] = now;
                        SaveLive();
                    }
                    (string File, string Meta) version = closing ? live[guid] : pair.Value;
                    known[guid] = version;
                    if (version != now) writes.Add((path, version.File, version.Meta));
                }
                if (writes.Count == 0) return;
                AssetDatabase.StartAssetEditing();
                try
                {
                    foreach ((string path, string file, string meta) in writes)
                    {
                        File.WriteAllBytes(path, Store.Get(file));
                        if (meta != "") File.WriteAllBytes(path + ".meta", Store.Get(meta));
                        AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                    }
                }
                finally { AssetDatabase.StopAssetEditing(); }
            }
            finally
            {
                wanted.Clear();
                busy = false;
            }
        }

        [Serializable]
        private sealed class LiveVersions
        {
            public AssetChange[] assets;
        }

        // Kept on disk while previewing, so a crash or domain reload mid-preview cannot leave old versions in the project.
        private static void SaveLive()
        {
            var versions = new List<AssetChange>();
            foreach (KeyValuePair<string, (string File, string Meta)> pair in live)
                versions.Add(new AssetChange { guid = pair.Key, after = pair.Value.File, metaAfter = pair.Value.Meta });
            File.WriteAllText(LivePath, JsonUtility.ToJson(new LiveVersions { assets = versions.ToArray() }));
        }

        private static void RecoverLive()
        {
            if (HindsightTimelineReplay.IsPreviewing || !File.Exists(LivePath)) return;
            try
            {
                foreach (AssetChange asset in JsonUtility.FromJson<LiveVersions>(File.ReadAllText(LivePath)).assets)
                    live[asset.guid] = (asset.after, asset.metaAfter);
                ShowLive();
            }
            catch (Exception exception) { Debug.LogWarning("Hindsight could not put back the assets a closed preview showed: " + exception.Message); }
        }
    }
}
