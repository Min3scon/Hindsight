using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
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
                if (value != null) SessionState.SetString("Hindsight.RecordedAssets.Folder", value);
                else SessionState.EraseString("Hindsight.RecordedAssets.Folder");
                lines.Clear();
            }
        }
        private static string ListPath => Path.Combine(Folder, "recorded-assets.txt");
        // One line per version: SHA-256 of where it is, a space, SHA-256 of its file and .meta.
        private static readonly HashSet<string> lines = new HashSet<string>(StringComparer.Ordinal);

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
            if (Guards(path, meta)) Write(new List<string> { Hash(Place(path)) + " " + Version(file, meta) });
        }

        internal static bool Has(string path, byte[] file, byte[] meta)
        {
            string line = Hash(Place(path)) + " " + Version(file, meta);
            return lines.Contains(line) || (Read() && lines.Contains(line)); // another editor may have added it
        }

        /// <summary>An asset renamed or moved here keeps its recorded versions.</summary>
        internal static void Moved(string from, string to)
        {
            Read();
            string old = Hash(Place(from)) + " ", now = Hash(Place(to)) + " ";
            var moved = new List<string>();
            foreach (string line in lines) if (line.StartsWith(old, StringComparison.Ordinal)) moved.Add(now + line.Substring(old.Length));
            if (moved.Count > 0) Write(moved);
        }

        internal static void Forget() => lines.Clear(); // tests: as in a new session

        private static bool IsKind(string path) => Array.Exists(Kinds, k => path.EndsWith(k, StringComparison.OrdinalIgnoreCase));

        private static string Version(byte[] file, byte[] meta) => Hash(Hash(file) + "\n" + Hash(meta));

        internal static string Hash(string text) => Hash(Encoding.UTF8.GetBytes(text));

        private static string Hash(byte[] bytes)
        {
            if (bytes == null) return "none";
            using (var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "");
        }

        private static bool Read()
        {
            try { foreach (string line in File.ReadAllLines(ListPath)) lines.Add(line); }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { } // not on the list: asked about
            return true;
        }

        private static void Write(List<string> added)
        {
            added.RemoveAll(line => !lines.Add(line));
            if (added.Count == 0) return;
            try
            {
                Directory.CreateDirectory(Folder);
                File.AppendAllLines(ListPath, added);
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
