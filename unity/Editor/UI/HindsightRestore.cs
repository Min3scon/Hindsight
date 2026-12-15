using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor
{
    /// <summary>What a timeline binds to for real jumps (#179, #197): where the scene is in its history, and a jump that
    /// restores it to any step of any branch as one Undo step.</summary>
    public interface IHistoryJumps
    {
        /// <summary>The step the scene is at (0: as adopted).</summary>
        int Position(string sceneId);

        /// <summary>Steps on the scene's current branch.</summary>
        int Length(string sceneId);

        string Branch(string sceneId);

        /// <summary>Every branch, oldest first. Editing after a jump back starts a new one; the old one is kept.</summary>
        IReadOnlyList<string> Branches(string sceneId);

        /// <summary>Restores the loaded scene to <paramref name="step"/> of <paramref name="branch"/> (the current one when
        /// null): objects, components, values and hierarchy, as one Undo group. Throws, with the scene unchanged, when it
        /// cannot.</summary>
        void JumpTo(string sceneId, int step, string branch = null);

        /// <summary>Raised after a jump, and after Undo or Redo of one.</summary>
        event Action Changed;
    }

    /// <summary>Jumps that restore the scene (#179, #197): the state at the step comes from the nearest checkpoint and
    /// its diffs (#196), and only the objects the steps between name are written, so a one-step jump applies one diff.
    /// The recorder takes the result in without a step; Undo of the jump moves the position back.</summary>
    public sealed class HindsightRestore : IHistoryJumps
    {
        public static readonly HindsightRestore Instance = new HindsightRestore();
        private const string JumpsKey = "Hindsight.Jumps";
        private const int JumpsKept = 64;

        public event Action Changed;
        /// <summary>Owner point (the review on #173, problem 10): before a jump, changes made without Undo on objects the
        /// recorder doesn't watch are recorded as a step, so the jump restores the recorded past and they stay
        /// restorable. False: such a change is left in place, as before (a mix of past and present).</summary>
        internal static bool RecordUnwatchedEdits = true;

        private static EngineStepWriter Writer => (HindsightSceneCapture.StepWriter ?? HindsightSceneCapture.DefaultWriter) as EngineStepWriter;

        public int Position(string sceneId) => Writer != null ? Writer.Position(sceneId) : 0;
        public int Length(string sceneId) => Writer != null ? Writer.StepCount(sceneId) : 0;
        public string Branch(string sceneId) => Writer != null ? Writer.BranchOf(sceneId) : JournalStepWriter.BranchId;
        public IReadOnlyList<string> Branches(string sceneId) => Writer != null ? Writer.BranchesOf(sceneId) : new List<string> { JournalStepWriter.BranchId };

        public void JumpTo(string sceneId, int step, string branch = null)
        {
            EngineStepWriter writer = Writer ?? throw new InvalidOperationException("Hindsight is not recording, so it has no history to restore.");
            // Play Mode's scene is thrown away when it ends, and the position would stay moved (#225).
            if (EditorApplication.isPlayingOrWillChangePlaymode) throw new InvalidOperationException("Hindsight restores the scene in Edit Mode only.");
            Scene scene = LoadedScene(sceneId);
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            if (RecordUnwatchedEdits) HindsightSceneCapture.CheckEveryObject();
            HindsightSceneCapture.CommitNow();
            string fromBranch = writer.BranchOf(sceneId);
            int from = writer.Position(sceneId);
            branch = branch ?? fromBranch;
            step = Math.Max(0, Math.Min(step, writer.StepCount(sceneId, branch)));
            if (branch == fromBranch && step == from) return;

            SceneState current = writer.StateNow(sceneId);
            SceneState target = writer.StateAt(sceneId, branch, step, out _);
            var walkedBack = writer.ValuesWalkedBack(sceneId, fromBranch, from, branch, step);
            if (walkedBack.Count > 0) target = target.With(walkedBack);
            HashSet<string> touched = writer.ObjectsBetween(sceneId, fromBranch, from, branch, step);
            var jump = new Jump { scene = sceneId, fromBranch = fromBranch, from = from, toBranch = branch, to = step };
            var made = new Dictionary<string, GameObject>(StringComparer.Ordinal);
            GameObject Find(string id) => made.TryGetValue(id, out GameObject g) ? g : HindsightSceneCapture.FindLive(id);
            // Objects on one side only: Undo and Redo bring them back with these instance IDs.
            foreach (string id in touched)
                if (!target.Objects.ContainsKey(id) && Find(id) != null) jump.Note(id, Find(id));

            // The assets first: a scene reference to a sub-asset a step between added (a Timeline track) resolves only then.
            HindsightAssetHistory.Restore(writer.AssetsBetween(sceneId, fromBranch, from, branch, step));
            Undo.IncrementCurrentGroup();
            int group = Undo.GetCurrentGroup();
            string name = "Hindsight: go to step " + step;
            Undo.SetCurrentGroupName(name);
            HindsightSceneCapture.Suspended = true;
            try
            {
                using (var rebuild = new SceneRebuild(scene, current, Find, HindsightSceneCapture.GetObjectIdForHistory,
                           (id, g) => { made[id] = g; HindsightSceneCapture.Bind(g, id); }) { UndoName = name })
                    rebuild.SyncTo(target, touched);
                Undo.CollapseUndoOperations(group);
            }
            catch (Exception e)
            {
                Undo.RevertAllDownToGroup(group);
                HindsightAssetHistory.Restore(writer.AssetsBetween(sceneId, branch, step, fromBranch, from));
                throw new InvalidOperationException("Hindsight could not restore step " + step + ", so the scene is unchanged: " + e.Message, e);
            }
            finally { HindsightSceneCapture.Suspended = false; }
            foreach (KeyValuePair<string, GameObject> pair in made) jump.Note(pair.Key, pair.Value);
            HindsightSceneCapture.Adopt(scene, touched, Find);
            writer.MoveCursor(sceneId, branch, step);
            jump.group = group;
            Save(jump);
            Undo.IncrementCurrentGroup();
            Changed?.Invoke();
        }

        /// <summary>Undo of a jump puts the scene back where it was, Redo where it went: the position follows, and the
        /// recorder takes the objects in without a step. Called by the recorder's own Undo handler, before it commits.
        /// False when the group is not a jump's.</summary>
        internal static bool OnUndoRedo(in UndoRedoInfo info)
        {
            int group = info.undoGroup;
            Jump jump = Load().items.Find(j => j.group == group);
            EngineStepWriter writer = Writer;
            if (jump == null || writer == null) return false;
            Scene scene;
            try { scene = LoadedScene(jump.scene); }
            catch (InvalidOperationException) { return false; }
            string branch = info.isRedo ? jump.toBranch : jump.fromBranch;
            int step = info.isRedo ? jump.to : jump.from;
            HashSet<string> touched = writer.ObjectsBetween(jump.scene, writer.BranchOf(jump.scene), writer.Position(jump.scene), branch, step);
            touched.UnionWith(jump.ids);
            var instances = new Dictionary<string, int>(StringComparer.Ordinal);
            for (int i = 0; i < jump.ids.Count; i++) instances[jump.ids[i]] = jump.instances[i];
            HindsightSceneCapture.Adopt(scene, touched, id =>
            {
                GameObject g = instances.TryGetValue(id, out int instance) ? EditorUtility.InstanceIDToObject(instance) as GameObject : null;
                return g != null ? g : HindsightSceneCapture.FindLive(id);
            });
            HindsightAssetHistory.Restore(writer.AssetsBetween(jump.scene, writer.BranchOf(jump.scene), writer.Position(jump.scene), branch, step));
            writer.MoveCursor(jump.scene, branch, step);
            Instance.Changed?.Invoke();
            return true;
        }

        private static Scene LoadedScene(string sceneId)
        {
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (scene.IsValid() && scene.isLoaded && !EditorSceneManager.IsPreviewScene(scene)
                    && HindsightSceneCapture.GetSceneIdForHistory(scene) == sceneId) return scene;
            }
            throw new InvalidOperationException("Hindsight can restore only a loaded scene; " + sceneId + " is not open.");
        }

        // Jumps are kept in SessionState, so Undo of one still works after a domain reload.
        private static Jumps Load()
        {
            Jumps jumps = null;
            try { jumps = JsonUtility.FromJson<Jumps>(SessionState.GetString(JumpsKey, "{}")); }
            catch (ArgumentException) { }
            return jumps ?? new Jumps();
        }

        private static void Save(Jump jump)
        {
            Jumps jumps = Load();
            jumps.items.Add(jump);
            if (jumps.items.Count > JumpsKept) jumps.items.RemoveRange(0, jumps.items.Count - JumpsKept);
            SessionState.SetString(JumpsKey, JsonUtility.ToJson(jumps));
        }

        [Serializable]
        private sealed class Jumps
        {
            public List<Jump> items = new List<Jump>();
        }

        [Serializable]
        private sealed class Jump
        {
            public int group;
            public string scene, fromBranch, toBranch;
            public int from, to;
            public List<string> ids = new List<string>();
            public List<int> instances = new List<int>();

            public void Note(string id, GameObject gameObject)
            {
                ids.Add(id);
                instances.Add(gameObject.GetInstanceID());
            }
        }
    }
}
