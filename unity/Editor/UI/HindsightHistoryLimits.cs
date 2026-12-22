using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UIElements;

namespace Hindsight.Editor
{
    /// <summary>#273: trimming a scene's oldest steps (Blender's enforce_caps) and what its history holds.</summary>
    public sealed partial class EngineStepWriter
    {
        public List<string> SceneIds => new List<string>(scenes.Keys);

        /// <summary>The scene's .hindsight file, or null for a scene without one.</summary>
        public string FileOf(string sceneId) => fileOf(sceneId);

        /// <summary>What a scene's history holds in memory: every step's payload and meta and every checkpoint, once each.</summary>
        public long BytesHeld(string sceneId)
        {
            SceneHistory h = History(sceneId);
            var seen = new HashSet<object>();
            long n = 0;
            foreach (Branch b in h.Branches.Values)
            {
                for (int i = 0; i < b.Steps.Count; i++)
                    if (seen.Add(b.Steps[i])) n += b.Steps[i].Length + (i < b.Metas.Count ? 2L * b.Metas[i].Length : 0);
                foreach (Checkpoint c in b.Checkpoints) if (seen.Add(c.Blob)) n += c.Blob.Length;
            }
            return n;
        }

        /// <summary>Every step payload held, on every branch of every scene (a shared one more than once).</summary>
        internal IEnumerable<byte[]> Payloads()
        {
            foreach (SceneHistory h in scenes.Values)
                foreach (Branch b in h.Branches.Values)
                    foreach (byte[] payload in b.Steps) yield return payload;
        }

        /// <summary>Blender's Steps per object, for scenes: each scene with more than <paramref name="maxSteps"/> steps on
        /// the branch it is on loses its oldest (<see cref="TrimOldest"/>). How many went from those branches.</summary>
        public int EnforceCap(int maxSteps, List<byte[]> dropped = null, Action<string, int> trimmed = null)
        {
            int n = 0;
            foreach (string scene in SceneIds)
            {
                int over = History(scene).Steps.Count - Math.Max(1, maxSteps);
                if (over > 0) n += TrimOldest(scene, over, dropped, trimmed);
            }
            return n;
        }

        /// <summary>The disk budget: drops the oldest steps, oldest first across the scenes, until what they hold (payload,
        /// meta and <paramref name="versionBytes"/> of the payload) reaches <paramref name="excess"/>. How many went.</summary>
        public int DropOldest(long excess, Func<byte[], long> versionBytes, List<byte[]> dropped = null, Action<string, int> trimmed = null)
        {
            var steps = new List<(long Ticks, string Scene, int Index, long Bytes)>();
            foreach (KeyValuePair<string, SceneHistory> pair in scenes)
            {
                SceneHistory h = pair.Value;
                for (int i = 0; i < h.Position && i < h.Metas.Count; i++)
                {
                    long ticks;
                    try { ticks = RecordOf(h.Metas[i], new byte[0]).UtcTicks; }
                    catch (InvalidDataException) { ticks = 0; }
                    steps.Add((ticks, pair.Key, i, h.Steps[i].Length + h.Metas[i].Length + versionBytes(h.Steps[i])));
                }
            }
            steps.Sort((x, y) => x.Ticks.CompareTo(y.Ticks));
            var count = new Dictionary<string, int>();
            foreach (var step in steps)
            {
                if (excess <= 0) break;
                excess -= step.Bytes;
                count[step.Scene] = Math.Max(count.TryGetValue(step.Scene, out int c) ? c : 0, step.Index + 1);
            }
            int n = 0;
            foreach (KeyValuePair<string, int> pair in count) n += TrimOldest(pair.Key, pair.Value, dropped, trimmed);
            return n;
        }

        /// <summary>Drops a scene's oldest <paramref name="count"/> steps, never one at or past where the scene is (Blender's
        /// enforce_caps). Every branch loses the same steps, so what it shares with the branch it left stays shared; one
        /// that left in the dropped part keeps the steps it has after them (none when it has fewer) and becomes a line of
        /// its own. Each line starts from a checkpoint of its state there: an undamaged one at that step re-based as it
        /// is, else one made. The payloads that went are added to <paramref name="dropped"/>; <paramref name="trimmed"/>
        /// hears the scene and how many went from the branch it is on, which this returns. With <paramref name="lineOnly"/>
        /// (the user's own clearing, #311) a branch that left in the dropped part keeps all its steps. Nothing goes when a state to
        /// start from can't be read or the scene's file is damaged.</summary>
        public int TrimOldest(string sceneId, int count, List<byte[]> dropped = null, Action<string, int> trimmed = null, bool lineOnly = false)
        {
            Settle(); // a checkpoint still packing would land later under its old step number
            SceneHistory h = History(sceneId);
            int d = Math.Min(count, h.Position);
            if (d <= 0 || h.FileDamaged || h.Away) return 0;   // a damaged file's steps would come back in front of a re-based start
            var drops = new Dictionary<Branch, int>();
            var starts = new Dictionary<Branch, Checkpoint>();
            Branch line = null; // the one branch that drops steps of its own; null: every one
            if (lineOnly) for (Branch up = h.Active; up != null;) { line = up; Shares(h, line, d, out up); }
            try { foreach (Branch b in h.Branches.Values) Plan(sceneId, h, b, d, drops, starts, line); }
            catch (InvalidDataException e)
            {
                Debug.LogWarning("Hindsight couldn't delete the oldest steps of scene " + sceneId + ", so its history stays over the limit: " + e.Message);
                return 0;
            }

            var moved = new Dictionary<(Checkpoint, int), Checkpoint>();
            var gone = new HashSet<byte[]>();
            foreach (Branch b in h.Branches.Values)
            {
                int drop = drops[b];
                Checkpoint start = starts[b];
                bool shares = Shares(h, b, d, out _);
                var kept = new List<Checkpoint>();
                if (start != null) kept.Add(Moved(moved, start, drop));
                foreach (Checkpoint c in b.Checkpoints)
                    if (c.Step > drop || (c.Step == drop && start == null)) kept.Add(Moved(moved, c, drop));
                for (int i = 0; i < drop; i++) gone.Add(b.Steps[i]);
                b.Steps.RemoveRange(0, drop);
                b.Metas.RemoveRange(0, Math.Min(drop, b.Metas.Count));
                b.Checkpoints.Clear();
                b.Checkpoints.AddRange(kept);
                if (shares) b.At -= drop;
                else if (line == null || drop > 0 || b.From == null || !h.Branches.TryGetValue(b.From, out Branch parent) || drops[parent] > 0)
                {
                    for (int i = 0; i < b.At - drop; i++) b.Metas[i] = Relabel(b.Metas[i], b.Id); // the steps it shared are its own now
                    b.From = null;
                    b.At = 0;
                }
            }
            int active = drops[h.Active];
            h.Cursor = h.Cursor < 0 ? -1 : h.Cursor - active;
            if (h.SavedStep >= 0 && h.SavedBranch != null && h.Branches.TryGetValue(h.SavedBranch, out Branch saved))
                h.SavedStep = h.SavedStep >= drops[saved] ? h.SavedStep - drops[saved] : -1;
            h.FileSteps = 0;
            h.FileIds = null;
            h.Cached = h.Decoded = null;   // the state after the last step (Current) is the same
            h.CachedAt = -1;
            h.DecodedFrom = null;
            Branch main = BranchNamed(h, MainBranch);
            string file = fileOf(sceneId);
            if (main.Steps.Count == 0 && file != null && File.Exists(file) && IsOurs(h, file)) DeleteFile(file); // another one there is not this history's
            if (main.Steps.Count == 0 || !SaveFile(sceneId, h)) Rewrite(new[] { sceneId ?? string.Empty });
            checkpointsSeen = -1;
            dropped?.AddRange(gone);
            trimmed?.Invoke(sceneId, active);
            return active;
        }

        /// <summary>Whether a branch keeps sharing the steps it left its parent with: it left after the dropped part.</summary>
        private static bool Shares(SceneHistory h, Branch b, int d, out Branch parent)
        {
            parent = null;
            return b.From != null && b.At >= d && h.Branches.TryGetValue(b.From, out parent);
        }

        /// <summary>How many steps a branch drops and the checkpoint (at that step, before the move) it starts from.</summary>
        private void Plan(string sceneId, SceneHistory h, Branch b, int d, Dictionary<Branch, int> drops, Dictionary<Branch, Checkpoint> starts, Branch line)
        {
            if (drops.ContainsKey(b)) return;
            if (Shares(h, b, d, out Branch parent))
            {
                Plan(sceneId, h, parent, d, drops, starts, line);
                drops[b] = drops[parent];
                starts[b] = starts[parent];
                return;
            }
            int drop = line == null || ReferenceEquals(line, b) ? Math.Min(d, b.Steps.Count) : 0;
            drops[b] = drop;
            if (drop == 0 && line != null) { starts[b] = null; return; } // kept whole
            starts[b] = (drop == 0 && b.From == null) || b.Checkpoints.Count == 0 ? null : StartAt(sceneId, b, drop);
        }

        private Checkpoint StartAt(string sceneId, Branch b, int step)
        {
            Checkpoint at = b.Checkpoints.FindLast(c => c.Step == step && !c.Damaged && HindsightEngine.Crc32(c.Blob) == (uint)c.Crc);
            if (at != null) return at;
            byte[] raw = StateAt(sceneId, b.Id, step, out _).ToBytes();
            byte[] blob = Codec.Compress(raw);
            return new Checkpoint { Step = step, Blob = blob, Crc = HindsightEngine.Crc32(blob), Raw = raw.Length };
        }

        /// <summary>A checkpoint moved <paramref name="by"/> steps earlier; branches that shared it share the moved one.</summary>
        private static Checkpoint Moved(Dictionary<(Checkpoint, int), Checkpoint> moved, Checkpoint c, int by)
        {
            if (!moved.TryGetValue((c, by), out Checkpoint m))
                moved[(c, by)] = m = new Checkpoint { Step = c.Step - by, Blob = c.Blob, Crc = c.Crc, Raw = c.Raw, Damaged = c.Damaged };
            return m;
        }
    }

    /// <summary>#273: how much disk and memory the history takes, and the preferences' limits on it (Blender's Steps per
    /// object and Memory limit): past them the oldest steps go, and the stored asset versions only they named.</summary>
    public static class HindsightHistoryLimits
    {
        public const int DefaultMaxSteps = 10000, MostSteps = 100000, DefaultDiskBudgetMB = 4096;
        /// <summary>The readout warns from this share of the budget on.</summary>
        public const double WarnShare = 0.9;
        /// <summary>Past the budget, steps go until the history is down to this share of it (Blender's EVICT_TO).</summary>
        public const double EvictTo = 0.95;
        private static readonly Regex Version = new Regex("\"(?:before|after|metaBefore|metaAfter)\":\"([0-9a-f]{32})\"");
        private static (bool, int, int, long) applied;
        private static bool toldCap, toldBudget, warned;

        public struct HistorySize
        {
            public long Journal, Files, Assets;
            public int AssetVersions;
            public long Total => Journal + Files + Assets;
        }

        private static string ProjectRoot => Path.GetDirectoryName(Application.dataPath);

        public static long Budget(HindsightPreferences prefs) => Math.Max(16, prefs.diskBudgetMB) * (1L << 20);

        private static int Cap(HindsightPreferences prefs) => Math.Max(1, Math.Min(MostSteps, prefs.maxStepsPerScene));

        /// <summary>Hindsight's files under <paramref name="projectRoot"/> (<see cref="HindsightData.Files"/>) by kind:
        /// the stored asset versions, the scenes' .hindsight files, and the journal with the rest of its folder.</summary>
        // shortcut: walks the folders on each call (Assets for the scene files), so the UI asks every few seconds; keep sizes as files change if that shows up.
        public static HistorySize Measure(string projectRoot)
        {
            var size = new HistorySize();
            string assets = Path.Combine(projectRoot, HindsightData.Folder, "assets") + Path.DirectorySeparatorChar;
            string scenes = Path.Combine(projectRoot, "Assets") + Path.DirectorySeparatorChar;
            foreach (string file in HindsightData.Files(projectRoot))
            {
                long n;
                try { n = new FileInfo(file).Length; }
                catch (IOException) { continue; }   // gone since it was listed
                if (file.StartsWith(assets, StringComparison.OrdinalIgnoreCase))
                {
                    size.Assets += n;
                    if (Path.GetFileName(file).Length == 32) size.AssetVersions++;
                }
                else if (file.StartsWith(scenes, StringComparison.OrdinalIgnoreCase)) size.Files += n;
                else size.Journal += n;
            }
            return size;
        }

        private static string Bytes(long n) => EditorUtility.FormatBytes(n);

        public static string Readout(HistorySize s, long budget)
            => "History on disk: " + Bytes(s.Total) + " of " + Bytes(budget) + " (steps " + Bytes(s.Journal) + ", scene history files "
               + Bytes(s.Files) + ", " + s.AssetVersions.ToString("N0") + " stored asset copies " + Bytes(s.Assets) + ")";

        /// <summary>The warning before the budget is reached, or null under <see cref="WarnShare"/> of it.</summary>
        public static string Warning(HistorySize s, long budget, bool limited)
            => s.Total < WarnShare * budget ? null
                : "Hindsight's history is at " + (int)(100.0 * s.Total / budget) + "% of its " + (limited ? "disk budget (" : "warning size (") + Bytes(budget) + "). "
                  + (limited ? "When it is full, the oldest steps are deleted." : "Nothing is deleted by itself. To free space, clear history or turn on Limit History (Preferences > Hindsight > History).");

        public static string SceneReadout(EngineStepWriter writer, string sceneId)
        {
            string file = writer.FileOf(sceneId);
            return "This scene: " + writer.StepCount(sceneId).ToString("N0") + " steps, " + Bytes(writer.BytesHeld(sceneId)) + " in memory"
                   + (file != null && File.Exists(file) ? ", " + Bytes(new FileInfo(file).Length) + " in its ." + HindsightFile.Extension + " file" : "");
        }

        /// <summary>The cap, then the budget; then the stored versions only the dropped steps named go. How many steps went.</summary>
        public static int Enforce(EngineStepWriter writer, AssetBlobStore store, string projectRoot, int maxSteps, long budget,
            IEnumerable<string> held = null, Action<string, int> trimmed = null)
        {
            var dropped = new List<byte[]>();
            int n = writer.EnforceCap(Math.Max(1, Math.Min(MostSteps, maxSteps)), dropped, trimmed);
            if (dropped.Count > 0) Collect(writer, store, projectRoot, dropped, held);
            return n + FitBudget(writer, store, projectRoot, budget, out _, held, trimmed);
        }

        /// <summary>Past <paramref name="budget"/>, drops the oldest steps and the versions only they named until the
        /// history is down to <see cref="EvictTo"/> of it, or nothing more may go. How many steps went.</summary>
        public static int FitBudget(EngineStepWriter writer, AssetBlobStore store, string projectRoot, long budget, out HistorySize size,
            IEnumerable<string> held = null, Action<string, int> trimmed = null)
        {
            var heldList = held != null ? new List<string>(held) : null;
            size = Measure(projectRoot);
            int n = 0;
            // The estimate counts a version once, even one a kept step still names, so a pass can fall short: a few more.
            for (int pass = 0; pass < 4 && size.Total > budget; pass++)
            {
                var counted = new HashSet<string>();
                var dropped = new List<byte[]>();
                int went = writer.DropOldest(size.Total - (long)(budget * EvictTo), payload =>
                {
                    long bytes = 0;
                    foreach (string v in Versions(payload)) if (counted.Add(v)) bytes += store.Length(v);
                    return bytes;
                }, dropped, trimmed);
                if (went == 0) break;
                n += went;
                Collect(writer, store, projectRoot, dropped, heldList);
                size = Measure(projectRoot);
            }
            return n;
        }

        /// <summary>Deletes the stored versions <paramref name="dropped"/> names that nothing kept names: no step of the
        /// writer's scenes (every branch), of any scene file in the project, nor <paramref name="held"/>. Nothing goes
        /// when a scene file can't be read whole. How many went.</summary>
        public static int Collect(EngineStepWriter writer, AssetBlobStore store, string projectRoot, IEnumerable<byte[]> dropped, IEnumerable<string> held = null)
        {
            var candidates = new HashSet<string>(StringComparer.Ordinal);
            foreach (byte[] payload in dropped) candidates.UnionWith(Versions(payload));
            if (candidates.Count == 0) return 0;
            if (held != null) candidates.ExceptWith(held);
            foreach (byte[] payload in writer.Payloads()) candidates.ExceptWith(Versions(payload));
            foreach (string file in HindsightData.Files(projectRoot))
            {
                if (!file.EndsWith("." + HindsightFile.Extension, StringComparison.OrdinalIgnoreCase)) continue;
                try
                {
                    HindsightFileContents contents = HindsightFile.Read(file);
                    if (contents.Damage != null) throw new InvalidDataException(contents.Damage);
                    foreach (byte[] payload in contents.Steps) candidates.ExceptWith(Versions(payload));
                }
                catch (Exception e) when (e is IOException || e is InvalidDataException || e is UnauthorizedAccessException)
                {
                    Debug.LogWarning("Hindsight kept every stored asset copy, because it couldn't read " + file + " (" + e.Message + ").");
                    return 0;
                }
            }
            store.Flush();
            int n = 0;
            foreach (string hash in candidates) if (store.Remove(hash)) n++;
            return n;
        }

        /// <summary>The stored versions a step payload names (its asset changes' hashes; an extra match only keeps a version).</summary>
        private static IEnumerable<string> Versions(byte[] payload)
        {
            string json = Encoding.UTF8.GetString(payload);
            if (json.IndexOf("\"assets\":[{", StringComparison.Ordinal) < 0) yield break;
            foreach (Match m in Version.Matches(json)) yield return m.Groups[1].Value;
        }

        /// <summary>The recorder's pass once changes settle: the preferences' cap and budget on the recording writer, with
        /// a message the first time each drops steps and a warning the first time the history nears the budget. Not
        /// while a preview or a time-lapse capture reads the steps; nothing to do when nothing changed. Steps dropped.</summary>
        internal static int Apply(EngineStepWriter writer)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (writer == null || prefs == null || HindsightTimelineReplay.IsPreviewing || HindsightTimelapseExport.IsRunning) return 0;
            bool limited = prefs.limitHistory;
            int cap = Cap(prefs);
            long budget = Budget(prefs);
            if (applied == (limited, writer.TotalSteps, cap, budget)) return 0;
            int n = 0;
            try
            {
                if (!limited)   // #283 decision 40: never drop; only warn near the size
                {
                    if (!warned && Warning(Measure(ProjectRoot), budget, false) is string note) { warned = true; Debug.LogWarning(note); }
                    applied = (limited, writer.TotalSteps, cap, budget);
                    return 0;
                }
                string root = ProjectRoot;
                AssetBlobStore store = HindsightAssetHistory.Store;
                var held = new List<string>(HindsightAssetHistory.HeldVersions());
                Action<string, int> shift = (scene, d) => HindsightUndoSteps.instance.Shift(scene, d);
                var dropped = new List<byte[]>();
                int capped = writer.EnforceCap(cap, dropped, shift);
                if (capped > 0)
                {
                    Collect(writer, store, root, dropped, held);
                    Tell(ref toldCap, "Hindsight keeps the newest " + cap.ToString("N0") + " steps of each scene (Preferences > Hindsight > History): the oldest "
                        + capped.ToString("N0") + " were deleted. You can still jump to every step that is left.");
                }
                int fitted = FitBudget(writer, store, root, budget, out HistorySize size, held, shift);
                if (fitted > 0)
                    Tell(ref toldBudget, "Hindsight's history reached its disk budget of " + Bytes(budget) + " (Preferences > Hindsight > History): its oldest "
                        + fitted.ToString("N0") + " steps were deleted, with the stored asset copies only they used.");
                else if (!warned && Warning(size, budget, true) is string warning) { warned = true; Debug.LogWarning(warning); }
                n = capped + fitted;
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight couldn't bring its history under its limits (" + e.Message + "). It tries again after the next change.");
            }
            applied = (limited, writer.TotalSteps, cap, budget);
            return n;
        }

        private static void Tell(ref bool told, string message)
        {
            if (told) return;
            told = true;
            Debug.Log(message);
        }

        /// <summary>Fills <paramref name="label"/> with the active scene's and the project's readout, and the warning near the budget.</summary>
        internal static void Show(Label label)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (prefs == null) return;
            long budget = Budget(prefs);
            HistorySize size = Measure(ProjectRoot);
            string warning = Warning(size, budget, prefs.limitHistory);
            string scene = "";
            if (HindsightSceneCapture.DefaultWriter is EngineStepWriter writer)
            {
                scene = SceneReadout(writer, HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene())) + "\n";
                long memory = 0;
                foreach (string id in writer.SceneIds) memory += writer.BytesHeld(id);
                scene += "All scenes: " + Bytes(memory) + " in memory\n";
            }
            label.text = scene + Readout(size, budget) + (warning != null ? "\n" + warning : "");
            label.style.color = warning != null ? new StyleColor(new Color(1f, 0.7f, 0.2f)) : new StyleColor(StyleKeyword.Null);
        }

        /// <summary>A readout label that keeps itself up to date (every 5 s) while it is shown.</summary>
        internal static Label ReadoutLabel()
        {
            var label = new Label { name = "history-size" };
            label.style.whiteSpace = WhiteSpace.Normal;
            label.style.marginTop = 4;
            label.schedule.Execute(() => Show(label)).Every(5000);
            Show(label);
            return label;
        }
    }
}
