using System;
using System.IO;

namespace Hindsight.Editor
{
    /// <summary>Where time lapses are saved: the folder the user chose last, else Timelapses beside Assets. Never inside
    /// Hindsight's own folder: removing or replacing the package deletes that one, and the videos with it.</summary>
    internal static class HindsightTimelapseFolder
    {
        public const string Default = "Timelapses";
        /// <summary>The default of earlier versions, still in the settings of projects where nobody chose a folder.</summary>
        public const string OldDefault = "Assets/Plugins/Hindsight/Exports";
        private const string OldPackage = "Assets/Plugins/Hindsight";

        /// <summary>A folder in Assets or in Timelapses, as a path from the project; false for any other, and for one in
        /// Hindsight's own folder (<paramref name="packageFolder"/>, or where the .unitypackage puts it).</summary>
        public static bool TryNormalize(string projectRoot, string packageFolder, string configured, out string relative, out string absolute)
        {
            relative = null;
            absolute = null;
            if (string.IsNullOrWhiteSpace(configured)) return false;

            string normalized = configured.Replace('\\', '/').TrimEnd('/');
            if ((!IsIn(normalized, "Assets") && !IsIn(normalized, Default))
                || normalized.IndexOf("..", StringComparison.Ordinal) >= 0) return false;
            foreach (char c in normalized) if (c < 32 || ":*?\"<>|".IndexOf(c) >= 0) return false; // no name Unity or Windows takes
            string root = Path.GetFullPath(projectRoot).TrimEnd(Path.DirectorySeparatorChar), full;
            try { full = Path.GetFullPath(Path.Combine(root, normalized.Replace('/', Path.DirectorySeparatorChar))); }
            catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is IOException) { return false; }
            if (full.Length > 259) return false; // past Windows' MAX_PATH, where Unity's file calls fail
            // Compared after GetFullPath, which also takes out "/./" and "//".
            string found = full.Substring(root.Length + 1).Replace('\\', '/');
            if (!IsIn(found, "Assets") && !IsIn(found, Default)) return false;
            if (IsIn(found, OldPackage)) return false;
            // Only a folder below Assets: with Prefs moved to Assets itself, all of Assets would count as the package.
            if (packageFolder != null && packageFolder.StartsWith("Assets/", StringComparison.OrdinalIgnoreCase) && IsIn(found, packageFolder)) return false;

            relative = found;
            absolute = full;
            return true;
        }

        /// <summary>The user picks a folder. In the project, one that isn't there yet is made now, so that a missing one later
        /// means it was removed; Timelapses itself waits for the first export. Outside it, any folder that exists:
        /// <paramref name="relative"/> is then absolute, and belongs in the user's own preferences, never in a project file.</summary>
        public static bool TryChoose(string projectRoot, string packageFolder, string chosen, out string relative)
        {
            relative = null;
            if (string.IsNullOrWhiteSpace(chosen)) return false;
            try
            {
                string root = Path.GetFullPath(projectRoot).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                string full = Path.GetFullPath(Path.Combine(root, chosen));
                string ended = full.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                if (!ended.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                {
                    if (!Path.IsPathRooted(chosen) || !Directory.Exists(full)) return false;
                    relative = full.Replace(Path.DirectorySeparatorChar, '/'); // a drive keeps its slash: "E:" alone is another folder
                    return true;
                }
                if (!TryNormalize(projectRoot, packageFolder, ended.Substring(root.Length), out string found, out string folder)) return false;
                if (!IsDefault(found)) Directory.CreateDirectory(folder);
                relative = found;
                return true;
            }
            catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is IOException || e is UnauthorizedAccessException) { return false; }
        }

        /// <summary>Makes one export's own folder, always a new one, so no older video is overwritten: in the chosen folder,
        /// or, when that is gone or can't be written, in Timelapses with the reason in <paramref name="notice"/>.
        /// <paramref name="configured"/> comes from a project file, so it stays in the project; <paramref name="outside"/>
        /// (null for none) is the user's own choice and goes first.</summary>
        public static string Create(string projectRoot, string packageFolder, string configured, string outside, string name, out string relative, out string notice)
        {
            notice = null;
            string reason = "is not a folder Hindsight can export to";
            string folder = outside == null ? null : Path.GetFullPath(outside);
            relative = outside;
            if (outside != null) configured = outside;
            if (outside != null || TryNormalize(projectRoot, packageFolder, configured, out relative, out folder))
            {
                if (IsDefault(relative)) return CreateNew(folder, name);
                reason = "was not found";
                if (Directory.Exists(folder))
                    try { return CreateNew(folder, name); }
                    catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { reason = "can't be written (" + e.Message + ")"; }
            }
            if (configured != OldDefault && !string.IsNullOrWhiteSpace(configured))
                notice = "The output folder " + configured + " " + reason + ", so this export is in " + Default + ", beside Assets.";
            relative = Default;
            return CreateNew(Path.Combine(Path.GetFullPath(projectRoot), Default), name);
        }

        private static string CreateNew(string folder, string name)
        {
            string path;
            do path = Path.Combine(folder, name + "-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            while (Directory.Exists(path) || File.Exists(path));
            Directory.CreateDirectory(path);
            // Rights can allow a new folder and refuse the files in it, so try one before the export starts.
            string probe = Path.Combine(path, "timelapse.json");
            try
            {
                File.WriteAllText(probe, string.Empty);
                File.Delete(probe);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                try { Directory.Delete(path, true); } catch (Exception d) when (d is IOException || d is UnauthorizedAccessException) { }
                throw;
            }
            return path;
        }

        private static bool IsDefault(string relative) => relative.Equals(Default, StringComparison.OrdinalIgnoreCase);
        private static bool IsIn(string path, string folder)
            => path.Equals(folder, StringComparison.OrdinalIgnoreCase) || path.StartsWith(folder + "/", StringComparison.OrdinalIgnoreCase);
    }
}
