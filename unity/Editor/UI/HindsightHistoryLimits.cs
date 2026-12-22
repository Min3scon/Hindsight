using System;
using System.Collections.Generic;
using System.IO;
using Hindsight.Data;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UIElements;

namespace Hindsight.Editor
{
    /// <summary>What a scene's history holds, and taking away its oldest steps when the user asks for that (#468: nothing else does).</summary>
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

        /// <summary>Drops a scene's oldest <paramref name="count"/> steps, never one at or past where the scene is. Only for the
        /// user's own clearing (#468). Every branch loses the same steps, so what it shares with the branch it left stays shared; one
        /// that left in the dropped part keeps the steps it has after them (none when it has fewer) and becomes a line of
        /// its own. Each line starts from a checkpoint of its state there: an undamaged one at that step re-based as it
        /// is, else one made. The payloads that went are added to <paramref name="dropped"/>; <paramref name="trimmed"/>
        /// hears the scene and how many went from the branch it is on, which this returns. Nothing goes when a state to
        /// start from can't be read or the scene's file is damaged.</summary>
        public int TrimOldest(string sceneId, int count, List<byte[]> dropped = null, Action<string, int> trimmed = null)
        {
            Settle(); // a checkpoint still packing would land later under its old step number
            SceneHistory h = History(sceneId);
            int d = Math.Min(count, h.Position);
            if (d <= 0 || h.FileDamaged) return 0;   // a damaged file's steps would come back in front of a re-based start
            var drops = new Dictionary<Branch, int>();
            var starts = new Dictionary<Branch, Checkpoint>();
            try { foreach (Branch b in h.Branches.Values) Plan(sceneId, h, b, d, drops, starts); }
            catch (InvalidDataException e)
            {
                Debug.LogWarning("Hindsight kept the oldest steps of " + sceneId + ": " + e.Message);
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
                if (shares) b.At -= d;
                else { b.From = null; b.At = 0; }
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
            if (main.Steps.Count == 0 && file != null && File.Exists(file)) DeleteFile(file);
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
        private void Plan(string sceneId, SceneHistory h, Branch b, int d, Dictionary<Branch, int> drops, Dictionary<Branch, Checkpoint> starts)
        {
            if (drops.ContainsKey(b)) return;
            if (Shares(h, b, d, out Branch parent))
            {
                Plan(sceneId, h, parent, d, drops, starts);
                drops[b] = d;
                starts[b] = starts[parent];
                return;
            }
            int drop = Math.Min(d, b.Steps.Count);
            drops[b] = drop;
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

    /// <summary>#273: how much disk and memory the history takes, and the warning near the size set in the preferences.
    /// No step is ever dropped, whatever the size (#468).</summary>
    public static class HindsightHistoryLimits
    {
        public const int DefaultDiskBudgetMB = 4096;
        /// <summary>The readout warns from this share of the size on.</summary>
        public const double WarnShare = 0.9;
        private static (int, long) measured;
        private static bool warned;

        public struct HistorySize
        {
            public long Journal, Files, Assets;
            public int AssetVersions;
            public long Total => Journal + Files + Assets;
        }

        private static string ProjectRoot => Path.GetDirectoryName(Application.dataPath);

        public static long Budget(HindsightPreferences prefs) => Math.Max(16, prefs.diskBudgetMB) * (1L << 20);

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
            => "History on disk: " + Bytes(s.Total) + " of " + Bytes(budget) + " (journal " + Bytes(s.Journal) + ", scene files "
               + Bytes(s.Files) + ", " + s.AssetVersions.ToString("N0") + " asset versions " + Bytes(s.Assets) + ")";

        /// <summary>The warning near the size set in the preferences, or null under <see cref="WarnShare"/> of it.</summary>
        public static string Warning(HistorySize s, long budget)
            => s.Total < WarnShare * budget ? null
                : "Hindsight's history is at " + (int)(100.0 * s.Total / budget) + "% of its size warning (" + Bytes(budget)
                  + "): every step is kept. Set a higher size in Preferences > Hindsight > History, or clear history yourself to free space.";

        public static string SceneReadout(EngineStepWriter writer, string sceneId)
        {
            string file = writer.FileOf(sceneId);
            return "This scene: " + writer.StepCount(sceneId).ToString("N0") + " steps, " + Bytes(writer.BytesHeld(sceneId)) + " in memory"
                   + (file != null && File.Exists(file) ? ", " + Bytes(new FileInfo(file).Length) + " in its ." + HindsightFile.Extension + " file" : "");
        }

        /// <summary>The recorder's pass once changes settle: warns the first time the history nears the size set in the preferences.</summary>
        internal static void WarnNearSize(EngineStepWriter writer)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (warned || writer == null || prefs == null) return;
            long budget = Budget(prefs);
            if (measured == (writer.TotalSteps, budget)) return;
            measured = (writer.TotalSteps, budget);
            try
            {
                if (!(Warning(Measure(ProjectRoot), budget) is string warning)) return;
                warned = true;
                Debug.LogWarning(warning);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight could not measure its history (" + e.Message + "); it tries again after the next change.");
            }
        }

        /// <summary>Fills <paramref name="label"/> with the active scene's and the project's readout, and the warning near the size.</summary>
        internal static void Show(Label label)
        {
            HindsightPreferences prefs = HindsightSettings.Preferences;
            if (prefs == null) return;
            long budget = Budget(prefs);
            HistorySize size = Measure(ProjectRoot);
            string warning = Warning(size, budget);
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
