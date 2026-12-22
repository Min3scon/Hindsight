using System;
using System.Collections.Generic;
using System.Text;
using Hindsight.Data;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor.Timeline
{
    /// <summary>The timeline's real history: the active Scene's steps as the replay reads them (the journal every
    /// <see cref="ISceneStepWriter"/> passes its records on to, #177 and #189), moved with the Scene View preview.
    /// An object's history is the steps that name it; dragging it moves the whole preview to that step, and releasing
    /// restores only that object (#270).</summary>
    public sealed class SceneHistorySource : ITimelineSource, IDisposable
    {
        public const string CaptureLock = "a time lapse is being made";

        private readonly Func<Scene> scene;
        private readonly string engineProblem;
        private string readProblem;
        // Per object: its steps (1-based global step numbers), built once per record as the history grows.
        private readonly Dictionary<string, List<int>> objectSteps = new Dictionary<string, List<int>>();
        private readonly Dictionary<int, string> labels = new Dictionary<int, string>();
        // Per object: its restores (#270), as (the restore's step, the step it went back to).
        private readonly Dictionary<string, List<KeyValuePair<int, int>>> restores = new Dictionary<string, List<KeyValuePair<int, int>>>();
        private string indexedHistory;  // the scene and its branch: another branch has other steps at the same numbers
        private int indexed;
        private (bool, int, int) last;
        private double retry;

        public event Action Changed;

        private readonly IHistoryJumps jumps;

        /// <summary><paramref name="jumps"/> restores the scene on a final jump (#179, #197): HindsightRestore by default.</summary>
        public SceneHistorySource(Func<Scene> scene = null, IHistoryJumps jumps = null)
        {
            this.scene = scene ?? SceneManager.GetActiveScene;
            this.jumps = jumps ?? HindsightRestore.Instance;
            this.jumps.Changed += RaiseChanged;
#if !HINDSIGHT_BASELINE_WRITER
            try { HindsightEngine.EnsureLoaded(); }
            catch (DllNotFoundException e) { engineProblem = e.Message; }
#endif
            HindsightSceneCapture.HistoryChanged += RaiseChanged;
            HindsightTimelapseExport.StatusChanged += RaiseChanged;
            EditorApplication.update += Poll;
        }

        public TimelineSourceState State =>
            engineProblem != null ? TimelineSourceState.EngineMissing : readProblem != null ? TimelineSourceState.Failed : TimelineSourceState.Ready;

        public string Problem => engineProblem ?? readProblem;

        public TimelineSnapshot Read(TimelineScope scope)
        {
            HindsightSceneHistory history = History(out int length, out int position);
            string lockReason = HindsightTimelapseExport.IsRunning ? CaptureLock : null;
            if (history == null || scope.IsGlobal) return new TimelineSnapshot(position, length, lockReason, indexedHistory);
            List<int> steps = StepsOf(history, scope.ObjectId);
            int at = steps.BinarySearch(Shown(scope.ObjectId, steps, position));
            return new TimelineSnapshot(at >= 0 ? at + 1 : ~at, steps.Count, lockReason, indexedHistory);
        }

        public string StepLabel(TimelineScope scope, int step)
        {
            HindsightSceneHistory history = History(out int length, out _);
            if (history == null) return string.Empty;
            if (!scope.IsGlobal)
            {
                List<int> steps = StepsOf(history, scope.ObjectId);
                if (step < 1 || step > steps.Count) return string.Empty;
                step = steps[step - 1];
            }
            if (step < 1 || step > length) return string.Empty;
            // Records never change, so a step keeps its label; a drag asks again for the rows around the handle.
            if (labels.TryGetValue(step, out string label)) return label;
            HistoryRecord record = ReadAt(history, step - 1);
            if (record == null) return string.Empty;
            if (labels.Count >= 4096) labels.Clear();     // shortcut: drops every label at once; fine for rows near one handle
            return labels[step] = Label(record);
        }

        // shortcut: no deleted-item names yet (the baseline replay recreates deleted objects); upgrade with #186's inspector panels.
        public IReadOnlyList<string> MissingItems(TimelineScope scope) => Array.Empty<string>();

        public void Jump(TimelineScope scope, int position, bool final)
        {
            HindsightSceneHistory history = History(out int length, out _);
            if (history == null) return;
            int step = position;
            if (!scope.IsGlobal)
            {
                List<int> steps = StepsOf(history, scope.ObjectId);
                if (steps.Count == 0) return;
                position = Math.Max(0, Math.Min(steps.Count, position));
                step = position == 0 ? steps[0] - 1 : steps[position - 1];
            }
            step = Math.Max(0, Math.Min(length, step));
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene());
            if (!final)
            {
                // A drag's live updates move the cheap preview; the release restores the scene.
                if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.SetSelectedStep(step);
                else if (step != jumps.Position(sceneId)) HindsightTimelineReplay.BeginPreview(scene(), step);
            }
            else
            {
                if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
                // In an object's view only that object goes back (#270): the rest of the scene keeps its later work.
                if (scope.IsGlobal) Restore(() => jumps.JumpTo(sceneId, step));
                else Restore(() => jumps.RestoreObject(sceneId, scope.ObjectId, step));
            }
            RaiseChanged();
        }

        public IReadOnlyList<string> Branches(out string current)
        {
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene());
            current = jumps.Branch(sceneId);
            return jumps.Branches(sceneId);
        }

        public void JumpToBranch(string branch)
        {
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene());
            Restore(() => jumps.JumpTo(sceneId, int.MaxValue, branch));
            RaiseChanged();
        }

        public int DeleteEarlierSteps()
        {
            History(out int length, out _);
            // Where the scene is, not a preview's step: that state becomes the start.
            int position = Math.Min(length, jumps.Position(HindsightSceneCapture.GetSceneIdForHistory(scene())));
            return position <= 0 ? 0 : Clear(length - position);
        }

        public int ClearHistory() => Clear(-1);

        /// <summary>Keeps the newest <paramref name="keepLast"/> steps of the branch the scene is on, and the other branches; -1: nothing.</summary>
        private int Clear(int keepLast)
        {
            try { return HindsightSceneCapture.ClearSceneHistory(HindsightSceneCapture.GetSceneIdForHistory(scene()), keepLast); }
            catch (InvalidOperationException e)   // a capture error, or a history file that is not the one shown: nothing was cleared
            {
                Debug.LogWarning(e.Message);
                return 0;
            }
            finally
            {
                indexedHistory = null;    // the steps are numbered from the new start: index them again
                RaiseChanged();
            }
        }

        /// <summary>A jump that can't be made (no recording, Play Mode, a scene not loaded) leaves the scene as it was.</summary>
        private static void Restore(Action jump)
        {
            try { jump(); }
            catch (InvalidOperationException e) { Debug.LogWarning(e.Message); }
        }

        public void Dispose()
        {
            HindsightSceneCapture.HistoryChanged -= RaiseChanged;
            HindsightTimelapseExport.StatusChanged -= RaiseChanged;
            jumps.Changed -= RaiseChanged;
            EditorApplication.update -= Poll;
            Changed = null;
        }

        /// <summary>A step's short label from its record: "Moved Cube", "Added Cube and 2 more".</summary>
        public static string Label(HistoryRecord record)
        {
            Payload payload = Parse(record);
            // A restore (#270) is named for what it did: "Restore A to step N".
            if (payload?.name != null && payload.name.StartsWith(HindsightRestore.RestorePrefix, StringComparison.Ordinal)) return payload.name;
            string verb;
            switch (record.Kind)
            {
                case "object-created": verb = "Added"; break;
                case "object-deleted": verb = "Deleted"; break;
                case "transform-changed": verb = "Moved"; break;
                case "object-state-changed": verb = "Changed"; break;
                case "scene-created": return "Created the scene";
                case "scene-opened": return "Opened the scene";
                case "scene-closed": return "Closed the scene";
                case "scene-saved": return "Saved the scene";
                case "scene-renamed": return "Renamed the scene";
                case "asset-changed": return "Changed assets";
                case "asset-deleted": return "Removed with its asset";
                default: return "Changed the scene"; // a kind from a newer version
            }
            int count = payload?.objects != null && payload.objects.Length > 0 ? payload.objects.Length : 1;
            string name = payload == null ? null : NameOf(payload.after) ?? NameOf(payload.before);
            if (name == null) return verb + " " + (count == 1 ? "an object" : TimelineTexts.Number(count) + " objects");
            return count == 1 ? verb + " " + name : verb + " " + name + " and " + TimelineTexts.Number(count - 1) + " more";
        }

        private HindsightSceneHistory History(out int length, out int position)
        {
            length = position = 0;
            try
            {
                HindsightSceneHistory history = HindsightTimelineReplay.GetHistory(scene(), out string sceneId);
                length = history.Count;
                position = HindsightTimelineReplay.IsPreviewing ? Math.Min(length, HindsightTimelineReplay.SelectedStep)
                    : HindsightTimelineReplay.Position(sceneId, length);
                string id = sceneId + "/" + jumps.Branch(sceneId);
                if (indexedHistory != id || indexed > length)
                {
                    indexedHistory = id;
                    indexed = 0;
                    objectSteps.Clear();
                    restores.Clear();
                    labels.Clear();
                }
                readProblem = null;
                return history;
            }
            catch (Exception e)
            {
                readProblem = e.Message;
                return null;
            }
        }

        private List<int> StepsOf(HindsightSceneHistory history, string objectId)
        {
            int length = history.Count;
            for (; indexed < length; indexed++)
            {
                HistoryRecord record = ReadAt(history, indexed);
                if (record == null) break;  // read it again next time: skipped, it would be missing from the object's steps for good
                Payload payload = Parse(record);
                if (payload == null) continue;
                // A restore (#270) is not one of the object's own steps: its view goes to the step the restore went back to.
                if (HindsightRestore.RestoredStep(payload.name, out int to) && payload.objects != null)
                {
                    foreach (Entry entry in payload.objects)
                    {
                        if (string.IsNullOrEmpty(entry.objectId)) continue;
                        if (!restores.TryGetValue(entry.objectId, out List<KeyValuePair<int, int>> list)) restores[entry.objectId] = list = new List<KeyValuePair<int, int>>();
                        list.Add(new KeyValuePair<int, int>(indexed + 1, to));
                    }
                    continue;
                }
                Add(payload.objectId, indexed + 1);
                if (payload.objects != null)
                    foreach (Entry entry in payload.objects) Add(entry.objectId, indexed + 1);
            }
            return objectSteps.TryGetValue(objectId ?? string.Empty, out List<int> steps) ? steps : new List<int>();
        }

        /// <summary>The step the object shows at <paramref name="position"/>: the one its latest restore went back to, when
        /// no step of its own came after it.</summary>
        private int Shown(string objectId, List<int> steps, int position)
        {
            if (!restores.TryGetValue(objectId ?? string.Empty, out List<KeyValuePair<int, int>> list)) return position;
            int last = list.FindLastIndex(r => r.Key <= position);
            // shortcut: N in "to step N" is not renumbered when old steps are dropped; store it in the payload if that shows.
            if (last < 0 || list[last].Value >= list[last].Key) return position;
            int own = steps.BinarySearch(position);
            int latest = own >= 0 ? steps[own] : ~own > 0 ? steps[~own - 1] : 0;
            return list[last].Key > latest ? list[last].Value : position;
        }

        private void Add(string objectId, int step)
        {
            if (string.IsNullOrEmpty(objectId)) return;
            if (!objectSteps.TryGetValue(objectId, out List<int> steps)) objectSteps[objectId] = steps = new List<int>();
            if (steps.Count == 0 || steps[steps.Count - 1] != step) steps.Add(step);
        }

        private HistoryRecord ReadAt(HindsightSceneHistory history, int index)
        {
            try { return history.ReadAt(index); }
            catch (Exception e)
            {
                readProblem = e.Message;
                return null;
            }
        }

        private void Poll()
        {
            if (Changed == null) return;
            // New steps raise HistoryChanged; the preview opening, closing or catching up raises nothing, nor does another scene opening (#432), so watch them.
            var now = (HindsightTimelineReplay.IsPreviewing, HindsightTimelineReplay.SelectedStep, scene().GetHashCode());
            // Nothing tells when a locked file is free again, so after a failed read try once a second.
            if (now.Equals(last) && (readProblem == null || EditorApplication.timeSinceStartup < retry)) return;
            last = now;
            retry = EditorApplication.timeSinceStartup + 1;
            RaiseChanged();
        }

        private void RaiseChanged() => Changed?.Invoke();

        private static Payload Parse(HistoryRecord record)
        {
            if (record == null) return null;
            try { return JsonUtility.FromJson<Payload>(Encoding.UTF8.GetString(record.CopyPayload())); }
            catch (ArgumentException) { return null; }
        }

        private static string NameOf(Named state) => state == null || string.IsNullOrEmpty(state.name) ? null : state.name;

        [Serializable] private sealed class Payload { public string name; public string objectId; public Named before; public Named after; public Entry[] objects; }
        [Serializable] private sealed class Entry { public string objectId; }
        [Serializable] private sealed class Named { public string name; }
    }
}
