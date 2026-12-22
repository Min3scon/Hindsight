using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using Hindsight.Editor.Timeline;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor
{
    /// <summary>Help (Blender's Help panel, #274): Copy diagnostics and Run self-check, at any time, from Tools > Hindsight,
    /// the timeline window's menu and Edit > Preferences > Hindsight. Tools > Hindsight also holds the History Menu.</summary>
    public static class HindsightHelp
    {
        public const string ToolsMenu = "Tools/Hindsight/";

        /// <summary>One self-check result: Ok is true (passed), false (a fault) or null (not checked, or nothing to check).</summary>
        public readonly struct Check
        {
            public readonly bool? Ok;
            public readonly string Name;
            public readonly string Detail;

            public Check(bool? ok, string name, string detail)
            {
                Ok = ok;
                Name = name;
                Detail = detail;
            }

            public override string ToString() => (Ok == true ? "ok  " : Ok == false ? "FAIL" : "info") + " " + Name + ": " + Detail;
        }

        private static readonly List<Check> last = new List<Check>();
        private static DateTime lastRun;

        /// <summary>The last self-check: "All 5 checks passed (14:02)" or "1 of 5 checks failed (14:02)"; null before one.</summary>
        public static string Summary
        {
            get
            {
                if (last.Count == 0) return null;
                int bad = last.FindAll(c => c.Ok == false).Count;
                string stamp = " (" + lastRun.ToString("HH:mm", CultureInfo.InvariantCulture) + ")";
                return bad > 0 ? bad + " of " + last.Count + " checks failed" + stamp : "All " + last.Count + " checks passed" + stamp;
            }
        }

        // ---------------------------------------------------------------------------------------------
        // Self-check

        /// <summary>Checks the engine plugin, recording, the journal and the active scene's checkpoints (read back) and
        /// every scene's history file. <paramref name="probePlugin"/> stands in for loading the engine (tests).</summary>
        public static List<Check> SelfCheck(Action probePlugin = null)
        {
            var results = new List<Check>();
            bool engine = false;
            try
            {
                (probePlugin ?? (() => HindsightEngine.CheckPlugin()))();
                engine = true;
                results.Add(new Check(true, "Engine", HindsightEngine.PluginFile + " loads and matches this version of Hindsight"));
            }
            catch (EntryPointNotFoundException e)
            {
                results.Add(new Check(false, "Engine", "the engine doesn't match this version of Hindsight (" + e.Message + "). Reinstall the package."));
            }
            catch (Exception e) when (e is DllNotFoundException || e is BadImageFormatException)
            {
                results.Add(new Check(false, "Engine", HindsightEngine.PluginFile + " is missing or doesn't load on this computer. Reinstall the package."));
            }
            results.Add(Recording());
            if (!engine)
            {
                foreach (string name in new[] { "Scene history", "Full scene copies", "History files" })
                    results.Add(new Check(null, name, "not checked without the engine"));
            }
            else
            {
                HindsightSceneHistory history = null;
                results.Add(Guarded("Scene history", () =>
                {
                    if (!File.Exists(HindsightSceneCapture.EngineJournalPath) && !File.Exists(HindsightSceneCapture.OldJournalPath))
                        return (null, "nothing recorded in this project yet");
                    history = HindsightSceneCapture.GetSceneHistory(HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene()));
                    int n = history.Count;
                    if (n > 0)
                    {
                        history.ReadAt(0);
                        history.ReadAt(n - 1);
                    }
                    return (true, Steps(n) + (n > 0 ? " in this scene; the first and last can be read" : " in this scene"));
                }));
                results.Add(Guarded("Full scene copies", () =>
                {
                    if (history == null) return (null, "nothing recorded yet");
                    List<int> damaged = history.DamagedCheckpoints(out int count);
                    if (damaged.Count > 0)
                        return (false, (damaged.Count == 1 ? "the full scene copy at step " : "the full scene copies at steps ") + string.Join(", ", damaged)
                            + (damaged.Count == 1 ? " is" : " are") + " damaged, so jumps near there start from an earlier one. Copy diagnostics and report a bug.");
                    if (count == 0) return (null, history.Count == 0 ? "none yet" : "none: this history is from an older version of Hindsight");
                    return (true, TimelineTexts.Number(count) + (count == 1 ? " full scene copy" : " full scene copies") + " in this scene, none damaged");
                }));
                results.Add(Guarded("History files", () =>
                {
                    List<string> files = HindsightData.Files(ProjectRoot).FindAll(f => f.EndsWith("." + HindsightFile.Extension, StringComparison.OrdinalIgnoreCase));
                    foreach (string file in files)
                    {
                        try { HindsightFile.Read(file); }
                        catch (Exception e) { return (false, Path.GetFileName(file) + " can't be read (" + e.Message + "). Copy diagnostics and report a bug."); }
                    }
                    return files.Count == 0 ? ((bool?)null, "no saved scene has one yet") : (true, TimelineTexts.Number(files.Count) + " read without errors");
                }));
            }
            last.Clear();
            last.AddRange(results);
            lastRun = DateTime.Now;
            return results;
        }

        /// <summary>Runs the self-check and shows the result; on a fault it offers to copy the diagnostics.</summary>
        public static void RunSelfCheckAndShow()
        {
            List<Check> results = SelfCheck();
            string text = Summary + "\n\n" + string.Join("\n", results);
            if (results.Exists(r => r.Ok == false))
            {
                Debug.LogWarning(TimelineTexts.SelfCheckTitle + ": " + text);
                if (EditorUtility.DisplayDialog(TimelineTexts.SelfCheckTitle, text + "\n\nCopy diagnostics and report a bug.", TimelineTexts.CopyDiagnostics, "Close"))
                    CopyDiagnostics();
                return;
            }
            Debug.Log(TimelineTexts.SelfCheckTitle + ": " + text);
            EditorUtility.DisplayDialog(TimelineTexts.SelfCheckTitle, text, "OK");
        }

        private static Check Recording()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (prefs == null) return new Check(false, "Recording", "Hindsight's default settings are missing. Reinstall the package.");
            if (HindsightSceneCapture.LastError != null)
                return new Check(false, "Recording", "stopped after an error: " + HindsightSceneCapture.LastError.Message);
            if (!prefs.recordingEnabled) return new Check(null, "Recording", "paused in the preferences");
            return HindsightSceneCapture.IsRecording ? new Check(true, "Recording", "on")
                : new Check(null, "Recording", "starts when a scene is open in Edit Mode");
        }

        private static Check Guarded(string name, Func<(bool?, string)> check)
        {
            try
            {
                (bool? ok, string detail) = check();
                return new Check(ok, name, detail);
            }
            catch (Exception e)
            {
                return new Check(false, name, "can't be read (" + e.Message + "). Copy diagnostics and report a bug.");
            }
        }

        // ---------------------------------------------------------------------------------------------
        // Diagnostics

        /// <summary>What Copy diagnostics puts on the clipboard: versions, settings, history sizes, the last errors and
        /// self-check, then <paramref name="timeline"/> (the timeline window's state), with no paths or user name.</summary>
        public static string Diagnostics(string timeline)
        {
            var sb = new StringBuilder();
            sb.AppendLine("Hindsight diagnostics");
            var package = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(HindsightHelp).Assembly);
            sb.AppendLine("Hindsight " + (package != null ? package.version : "(version unknown)"));
            sb.AppendLine("Unity " + Application.unityVersion + " on " + SystemInfo.operatingSystem);
            try
            {
                HindsightEngine.CheckPlugin();
                sb.AppendLine("Engine: loaded (" + HindsightEngine.PluginFile + ")");
            }
            catch (Exception e) { sb.AppendLine("Engine: not loaded (" + e.Message + ")"); }
            HindsightPreferences prefs = HindsightSettings.Preferences;
            sb.AppendLine("Settings: " + (prefs != null ? JsonUtility.ToJson(prefs) : "Hindsight's default settings are missing"));
            sb.AppendLine("History:");
            try
            {
                List<string> files = HindsightData.Files(ProjectRoot);
                long bytes = 0;
                foreach (string file in files) bytes += new FileInfo(file).Length;
                sb.AppendLine("  Hindsight's files: " + files.Count + " (" + EditorUtility.FormatBytes(bytes) + ")");
                string journal = HindsightSceneCapture.EngineJournalPath;
                sb.AppendLine("  recorded steps file: " + (File.Exists(journal) ? EditorUtility.FormatBytes(new FileInfo(journal).Length) : "none"));
                sb.AppendLine("  steps, all scenes: " + HindsightSceneCapture.RecordCount);
                sb.AppendLine("  this scene: " + Steps(HindsightSceneCapture.GetSceneHistory(
                    HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene())).Count));
            }
            catch (Exception e) { sb.AppendLine("  unreadable: " + e.Message); }
            sb.AppendLine("Last errors:");
            sb.AppendLine("  recording: " + (HindsightSceneCapture.LastError != null ? HindsightSceneCapture.LastError.Message : "none"));
            foreach (string line in RecentLogLines(15)) sb.AppendLine("  log: " + line);
            sb.AppendLine("Last self-check: " + (Summary ?? "not run"));
            foreach (Check check in last) sb.AppendLine("  " + check);
            if (timeline != null) sb.Append(timeline);
            return Scrub(sb.ToString());
        }

        public static void CopyDiagnostics()
        {
            EditorGUIUtility.systemCopyBuffer = Diagnostics(null);
            if (EditorWindow.focusedWindow != null) EditorWindow.focusedWindow.ShowNotification(new GUIContent(TimelineTexts.DiagnosticsCopied));
        }

        private static readonly Regex AbsolutePath = new Regex(
            @"(?<![\w<])(?:[A-Za-z]:[\\/]|\\\\|/(?:Users|home|Volumes|mnt|media|private|tmp|var)/)[^\s""'<>|()]*");

        /// <summary>The text with the project's folder, the home folder, any other absolute path and the user's name
        /// replaced by &lt;project&gt;, &lt;home&gt;, &lt;path&gt; and &lt;user&gt;.</summary>
        public static string Scrub(string text)
        {
            text = ReplaceFolder(text, ProjectRoot, "<project>");
            text = ReplaceFolder(text, Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "<home>");
            text = AbsolutePath.Replace(text, "<path>");
            string user = Environment.UserName;
            // shortcut: a name under 3 letters is left, as replacing it would garble ordinary words.
            if (user != null && user.Length >= 3)
                text = Regex.Replace(text, @"(?<![A-Za-z0-9])" + Regex.Escape(user) + "(?![A-Za-z0-9])", "<user>", RegexOptions.IgnoreCase);
            return text;
        }

        private static string ReplaceFolder(string text, string folder, string name)
        {
            if (string.IsNullOrEmpty(folder)) return text;
            foreach (string form in new[] { folder.Replace('\\', '/'), folder.Replace('/', '\\') })
                text = Regex.Replace(text, Regex.Escape(form), name, RegexOptions.IgnoreCase);
            return text;
        }

        /// <summary>The newest lines of the Editor log that name Hindsight.</summary>
        private static List<string> RecentLogLines(int max)
        {
            var lines = new List<string>();
            try
            {
                string path = Application.consoleLogPath;
                if (string.IsNullOrEmpty(path) || !File.Exists(path)) return lines;
                using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    stream.Seek(Math.Max(0, stream.Length - 256 * 1024), SeekOrigin.Begin);
                    foreach (string line in new StreamReader(stream).ReadToEnd().Split('\n'))
                        if (line.IndexOf("Hindsight", StringComparison.OrdinalIgnoreCase) >= 0 && line.IndexOf("Hindsight diagnostics", StringComparison.Ordinal) < 0)
                            lines.Add(line.Trim());
                }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { lines.Add("unreadable (" + e.Message + ")"); }
            return lines.GetRange(Math.Max(0, lines.Count - max), Math.Min(max, lines.Count));
        }

        // ---------------------------------------------------------------------------------------------
        // The menu items that need no timeline window

        /// <summary>A message button or History Menu item that isn't the timeline view model's.</summary>
        public static void Run(TimelineMessageAction action)
        {
            switch (action)
            {
                case TimelineMessageAction.TurnOnRecording: SetRecording(true); break;
                case TimelineMessageAction.PauseRecording: SetRecording(false); break;
                case TimelineMessageAction.RemoveData: HindsightData.Remove(); break;
                case TimelineMessageAction.CopyDiagnostics: CopyDiagnostics(); break;
                case TimelineMessageAction.RunSelfCheck: RunSelfCheckAndShow(); break;
            }
        }

        internal static void SetRecording(bool on)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (prefs == null || prefs.recordingEnabled == on) return;
            Undo.RecordObject(prefs, on ? "Turn on Hindsight recording" : "Pause Hindsight recording");
            prefs.recordingEnabled = on;
            EditorUtility.SetDirty(prefs);
            HindsightSettings.Save();
        }

        [MenuItem(ToolsMenu + TimelineTexts.PauseRecording, false, 22)]
        private static void ToolsPause() => SetRecording(HindsightSettings.Preferences != null && !HindsightSettings.Preferences.recordingEnabled);

        [MenuItem(ToolsMenu + TimelineTexts.PauseRecording, true)]
        private static bool ToolsPauseTicked()
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            Menu.SetChecked(ToolsMenu + TimelineTexts.PauseRecording, prefs != null && !prefs.recordingEnabled);
            return prefs != null;
        }

        [MenuItem(ToolsMenu + HindsightData.ButtonText, false, 40)]
        private static void ToolsRemoveData() => HindsightData.Remove();

        [MenuItem(ToolsMenu + TimelineTexts.CopyDiagnostics, false, 60)]
        private static void ToolsCopyDiagnostics() => CopyDiagnostics();

        [MenuItem(ToolsMenu + TimelineTexts.RunSelfCheck, false, 61)]
        private static void ToolsSelfCheck() => RunSelfCheckAndShow();

        private static string ProjectRoot => Path.GetDirectoryName(Application.dataPath);

        private static string Steps(int n) => TimelineTexts.Number(n) + (n == 1 ? " step" : " steps");
    }
}
