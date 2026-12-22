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
            catch (EngineOutdatedException e) { results.Add(new Check(false, "Engine", e.Message)); }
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
                        catch (Exception e) { return (false, "\"" + Path.GetFileName(file) + "\" can't be read (" + e.Message + "). Copy diagnostics and report a bug."); }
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
        /// self-check, then <paramref name="timeline"/> (the timeline window's state), with no folder, file, user or PC names.</summary>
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

        // The rules of the Blender add-on (hindsight/bl/log.py): change both. What a bug report may not hold is found by its
        // form, never by a list of known folders. A name with spaces has no visible end or start, so when in doubt more is
        // hidden: a path runs to its last file type or to the end of the phrase (": ", a double quote or the line's end), and
        // a phrase that holds a bare file name goes from its start.
        // shortcut: a bare name without quotes, folder or known file type looks like any word and stays; write it in quotes
        // with its type.
        private const string PathStart = @"(?:[A-Za-z]:[\\/]|~\w*[\\/]|%\w+%[\\/]|\$\{?\w+\}?[\\/]|\.{1,2}[\\/]|[\\/](?=\S))";
        private static readonly Regex FileType = Rule(
            @"\.(?:blend\w*|py[cd]?|cs|json|txt|log|journal|hindsight|png|jpe?g|exr|hdr|tiff?|tga|bmp|webp|psd|svg|fbx|obj"
            + @"|mtl|glb|gltf|abc|usd[acz]?|stl|ply|dae|bvh|vdb|mp4|mov|mkv|avi|webm|gif|wav|mp3|ogg|flac|ttf|otf|csv|zip"
            + @"|unity|unitypackage|prefab|asset|mat|meta|controller|anim|shader|dll|so|dylib|exe|ini|cfg|toml|xml|ya?ml"
            + @"|html?|pdf|docx?|xlsx?|tmp|bak)(?!\w)", RegexOptions.IgnoreCase);
        private static readonly Regex QuotedPath = Rule(@"(?<!\w)(['""`])(?=" + PathStart + @")(.*)\1");
        // Unlike Blender's, a path also ends where a bracket opens on the next one: "a.journal is locked (/b.log)".
        private static readonly Regex AbsolutePath = Rule(@"(?<![\w<])" + PathStart
            + @"(?:(?!(?<=\()(?:[A-Za-z]:)?[\\/]\S)(?:[^"":\r\n]|:(?!\s|$)))*", RegexOptions.Multiline);
        private static readonly Regex Quoted = Rule(@"(?<!\w)(['""`])((?:(?!\1).)+)\1");
        private static readonly Regex Phrase = Rule(@"\d\d:\d\d:\d\d(?: [A-Z]+ +)?|(?:[^"":<>\r\n]|:(?!\s|$))+", RegexOptions.Multiline);  // precheck: allow (no path, a regex)
        // The package's own files, wherever it is installed, and slashes that are no path.
        private static readonly Regex OwnFile = Rule(@"(?<![\w\\/<])(?:" + PathStart + @"(?:[^"":\r\n]*?[\\/])?)?(?:(?:Library[\\/]PackageCache|Packages)[\\/])?"
            + @"com\.hindsight(?:@[\w.\-]+)?[\\/]((?:\w+[\\/])+\w+\.cs)(?!\w)");
        private static readonly Regex Harmless = Rule(@"(?<![\w\\/])(?:and/or|n/a|I/O|[KMG]i?B/s|\d+/\d+|native/[\w./-]+\.rs"
            + @"|Plugins/(?:\w+/)+(?:lib)?hindsight\.(?:dll|dylib|so))(?![\w\\/])");

        private static Regex Rule(string pattern, RegexOptions options = RegexOptions.None) => new Regex(pattern, options | RegexOptions.CultureInvariant);

        /// <summary>The text for a bug report: without folder and file names, the user's name and the PC's name
        /// (&lt;path&gt;, &lt;file&gt;, &lt;user&gt; and &lt;pc&gt;).</summary>
        public static string Scrub(string text)
        {
            text = text.Normalize().Replace("\x02", "").Replace("\x03", "");
            text = OwnFile.Replace(text, m => Keep("Packages/com.hindsight/" + m.Groups[1].Value.Replace('\\', '/')));
            text = QuotedPath.Replace(text, "$1<path>$1");
            text = AbsolutePath.Replace(text, m => Cut(m.Value, "<path>"));
            text = Harmless.Replace(text, m => Keep(m.Value));
            text = Quoted.Replace(text, m => HasName(m.Groups[2].Value) ? m.Groups[1].Value + "<file>" + m.Groups[1].Value : m.Value);
            text = Phrase.Replace(text, m =>
            {
                string body = m.Value.TrimStart();
                return HasName(body) ? m.Value.Substring(0, m.Length - body.Length) + Cut(body, "<file>") : m.Value;
            });
            text = text.Replace('\x02', '/').Replace('\x03', '.');
            text = HideName(text, Environment.UserName, "<user>");
            text = HideName(text, Path.GetFileName(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)), "<user>");
            foreach (string pc in new[] { SystemInfo.deviceName, Environment.MachineName })
            {
                text = HideName(text, pc, "<pc>");
                text = HideName(text, pc?.Split('.')[0], "<pc>");
            }
            return text;
        }

        /// <summary>The text with its slashes and dots as marks, so no rule sees a path in it; Scrub puts them back.</summary>
        private static string Keep(string s) => s.Replace('/', '\x02').Replace('.', '\x03');

        /// <summary>The label for the name at the start of the text: up to its last file type, or all of it.</summary>
        private static string Cut(string s, string label)
        {
            MatchCollection types = FileType.Matches(s);
            if (types.Count == 0) return label;
            Match type = types[types.Count - 1];
            string rest = s.Substring(type.Index + type.Length);
            return rest.IndexOfAny(new[] { '/', '\\' }) >= 0 ? label : label + rest;
        }

        private static bool HasName(string s) => Regex.IsMatch(s, @"(?<=\S)[\\/]") || FileType.IsMatch(s);

        private static string HideName(string text, string name, string label)
        {
            // shortcut: a one letter name stays, as replacing it would garble the text.
            return name == null || name.Length < 2 ? text : Regex.Replace(text, @"(?<![^\W_])" + Regex.Escape(name.Normalize()) + @"(?![^\W_])",
                label, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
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
