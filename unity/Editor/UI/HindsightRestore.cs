using System;
using System.Collections.Generic;
using System.Globalization;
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
        /// cannot. Changes nothing when the user cancels the question about files this computer didn't record.</summary>
        void JumpTo(string sceneId, int step, string branch = null);

        /// <summary>Restores one object of the loaded scene to how it was at <paramref name="step"/> of the current branch
        /// (#270): its values, components, children and their order, made again where deleted since, or only its
        /// <paramref name="component"/> ("Type#index"). The rest of the scene stays as it is. One Undo group and one step
        /// ("Restore A to step N"), so it can be gone back over. Throws, with the scene unchanged, when it cannot.</summary>
        void RestoreObject(string sceneId, string objectId, int step, string component = null);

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
            EngineStepWriter writer = Writer ?? throw new InvalidOperationException("Hindsight is not recording. Turn recording on to go to a step or restore an object.");
            // Play Mode's scene is thrown away when it ends, and the position would stay moved (#225).
            if (EditorApplication.isPlayingOrWillChangePlaymode) throw new InvalidOperationException("Hindsight can only go to a step or restore an object in Edit Mode.");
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
            HashSet<string> touched = LeaveOut(scene, writer.ObjectsBetween(sceneId, fromBranch, from, branch, step));
            var jump = new Jump { scene = sceneId, handle = SessionId.Of(scene).ToString(), fromBranch = fromBranch, from = from, toBranch = branch, to = step };
            var made = new Dictionary<string, GameObject>(StringComparer.Ordinal);
            GameObject Find(string id) => made.TryGetValue(id, out GameObject g) ? g : HindsightSceneCapture.FindLive(scene, id);
            // Objects on one side only: Undo and Redo bring them back with these instance IDs.
            foreach (string id in touched)
                if (!target.Objects.ContainsKey(id) && Find(id) != null) jump.Note(id, Find(id));

            // The assets first: a scene reference to a sub-asset a step between added (a Timeline track) resolves only then.
            if (!HindsightAssetHistory.Restore(writer.AssetsBetween(sceneId, fromBranch, from, branch, step), true, writer.AllAssets)) return; // canceled
            Undo.IncrementCurrentGroup();
            int group = Undo.GetCurrentGroup();
            string name = "Hindsight: go to step " + step;
            Undo.SetCurrentGroupName(name);
            HindsightSceneCapture.Suspended = true;
            var left = new List<(SessionId scene, string id)>();
            var arrived = new List<GameObject>();
            var carried = new List<GameObject>();
            try
            {
                // Steps that changed only assets leave Unity's Undo nothing to undo: Undo would take back the user's last edit instead.
                Undo.RegisterCreatedObjectUndo(new TextAsset { name = name, hideFlags = HideFlags.DontSave }, name);
                Carry(scene, target, touched, Find, made, left, arrived, carried, name);
                using (var rebuild = new SceneRebuild(scene, current, Find, HindsightSceneCapture.GetObjectIdForHistory,
                           (id, g) => { made[id] = g; HindsightSceneCapture.Bind(g, id); }) { UndoName = name })
                    foreach (string id in rebuild.SyncTo(target, touched))
                    {
                        // Written without a step naming it: taken in like the rest, here and on Undo or Redo of the jump (#419).
                        touched.Add(id);
                        if (!made.ContainsKey(id)) jump.Note(id, Find(id));
                    }
                Undo.CollapseUndoOperations(group);
            }
            catch (Exception e)
            {
                Undo.RevertAllDownToGroup(group);
                foreach (GameObject g in carried) if (g != null) HindsightSceneCapture.ForgetId(g);
                HindsightAssetHistory.Restore(writer.AssetsBetween(sceneId, branch, step, fromBranch, from), false);
                throw new InvalidOperationException("Hindsight could not go to step " + step + ", so the scene is unchanged: " + e.Message, e);
            }
            finally { HindsightSceneCapture.Suspended = false; }
            foreach (KeyValuePair<string, GameObject> pair in made) jump.Note(pair.Key, pair.Value);
            HindsightSceneCapture.Adopt(scene, touched, Find);
            writer.MoveCursor(sceneId, branch, step);
            jump.group = group;
            Save(jump);
            HindsightSceneCapture.RecordCarried(left, arrived, group, name);
            Undo.IncrementCurrentGroup();
            Changed?.Invoke();
        }

        /// <summary>An object that is in another open scene now is moved here, not made a second time; one that came from
        /// another open scene goes back there, not away. Objects below it that belong to the scene it leaves stay there.</summary>
        private static void Carry(Scene scene, SceneState target, HashSet<string> touched, Func<string, GameObject> find, Dictionary<string, GameObject> made,
            List<(SessionId scene, string id)> left, List<GameObject> arrived, List<GameObject> carried, string undo)
        {
            var going = new Dictionary<GameObject, (Scene to, string id)>();
            foreach (string id in touched)
            {
                if (id == HindsightSceneCapture.SceneSettingsId) continue;
                GameObject g = find(id);
                if (!target.Objects.ContainsKey(id))
                {
                    if (g != null && HindsightSceneCapture.FindHome(g, out Scene home, out string there)) going[g] = (home, there);
                }
                else if (g == null && HindsightSceneCapture.FindMoved(scene, id) is GameObject moved && !HindsightRecordFilter.Excludes(moved)) going[moved] = (scene, id);
            }
            foreach (GameObject g in going.Keys)
                foreach (Transform t in g.GetComponentsInChildren<Transform>(true))
                    if (!going.ContainsKey(t.gameObject) && (g.scene != scene || target.Objects.ContainsKey(HindsightSceneCapture.IdOf(t.gameObject)))
                        && going.ContainsKey(t.parent.gameObject)) Undo.SetTransformParent(t, null, undo);
            var tops = new List<GameObject>();
            foreach (GameObject g in going.Keys)
            {
                Transform above = g.transform.parent;
                while (above != null && !going.ContainsKey(above.gameObject)) above = above.parent;
                if (above == null) tops.Add(g);
            }
            foreach (GameObject g in tops)
            {
                Scene to = going[g].to;
                foreach (Transform t in g.GetComponentsInChildren<Transform>(true))
                {
                    string id = HindsightSceneCapture.IdOf(t.gameObject);
                    HindsightSceneCapture.KeepId(t.gameObject, HindsightSceneCapture.GetSceneIdForHistory(g.scene), id);
                    carried.Add(t.gameObject);
                    if (to == scene) left.Add((SessionId.Of(g.scene), id));
                }
                if (to != scene) arrived.Add(g);
                if (g.transform.parent != null) Undo.SetTransformParent(g.transform, null, undo);
                Undo.MoveGameObjectToScene(g, to, undo);
            }
            foreach (GameObject g in carried) HindsightSceneCapture.ForgetId(g);
            foreach (KeyValuePair<GameObject, (Scene to, string id)> pair in going)
            {
                if (pair.Key.scene != pair.Value.to) continue;
                HindsightSceneCapture.Bind(pair.Key, pair.Value.id);
                if (pair.Value.to == scene) made[pair.Value.id] = pair.Key;
            }
        }

        /// <summary>The start of a restore's step name (#270).</summary>
        internal const string RestorePrefix = "Restore ";
        private const string RestoredTo = " to step ";

        public void RestoreObject(string sceneId, string objectId, int step, string component = null)
        {
            EngineStepWriter writer = Writer ?? throw new InvalidOperationException("Hindsight is not recording. Turn recording on to go to a step or restore an object.");
            if (EditorApplication.isPlayingOrWillChangePlaymode) throw new InvalidOperationException("Hindsight can only go to a step or restore an object in Edit Mode.");
            Scene scene = LoadedScene(sceneId);
            if (HindsightTimelineReplay.IsPreviewing) HindsightTimelineReplay.EndPreview();
            if (RecordUnwatchedEdits) HindsightSceneCapture.CheckEveryObject();
            HindsightSceneCapture.CommitNow();
            step = Math.Max(0, Math.Min(step, writer.StepCount(sceneId)));
            SceneState current = writer.StateNow(sceneId);
            SceneState past = writer.StateAt(sceneId, writer.BranchOf(sceneId), step, out _);
            current.Objects.TryGetValue(objectId ?? string.Empty, out RecordedObject now);
            past.Objects.TryGetValue(objectId ?? string.Empty, out RecordedObject then);
            string objectName = (then ?? now)?.State?.name ?? throw new InvalidOperationException("Hindsight has no object " + objectId + " in this scene's history.");
            SceneState target = current.Clone();
            HashSet<string> ids;
            string name;
            if (component == null)
            {
                ids = Restore(target, current, past, objectId);
                name = RestorePrefix + objectName + RestoredTo + step;
            }
            else
            {
                if (now == null || then == null || !now.Values.ContainsKey(component) || !then.Values.ContainsKey(component))
                    throw new InvalidOperationException("Hindsight can restore " + component + " only if " + objectName + " has it now and had it at step " + step + ".");
                ids = new HashSet<string>(StringComparer.Ordinal) { objectId };
                target.Objects[objectId] = WithComponent(now, then, component);
                int hash = component.IndexOf('#') < 0 ? component.Length : component.IndexOf('#'), dot = component.LastIndexOf('.', hash - 1);
                name = RestorePrefix + objectName + "'s " + component.Substring(dot + 1, hash - dot - 1) + " from step " + step;
            }
            foreach (string id in ids)
                if (target.Objects.TryGetValue(id, out RecordedObject wanted)) target.Objects[id] = WithoutDangling(wanted, target);

            var made = new Dictionary<string, GameObject>(StringComparer.Ordinal);
            GameObject Find(string id) => made.TryGetValue(id, out GameObject g) ? g : HindsightSceneCapture.FindLive(scene, id);
            HindsightSceneCapture.ReadValues(ids, Find);
            List<string> pointed;
            Undo.IncrementCurrentGroup();
            int group = Undo.GetCurrentGroup();
            Undo.SetCurrentGroupName(name);
            HindsightSceneCapture.Suspended = true;
            try
            {
                using (var rebuild = new SceneRebuild(scene, current, Find, HindsightSceneCapture.GetObjectIdForHistory,
                           (id, g) => { made[id] = g; HindsightSceneCapture.Bind(g, id); }) { UndoName = name })
                    pointed = rebuild.SyncTo(target, ids);
                Undo.CollapseUndoOperations(group);
            }
            catch (Exception e)
            {
                Undo.RevertAllDownToGroup(group);
                throw new InvalidOperationException("Hindsight could not restore " + objectName + " to step " + step + ", so the scene is unchanged: " + e.Message, e);
            }
            finally { HindsightSceneCapture.Suspended = false; }
            // Unlike a jump, a restore is a step of its own: Undo of its group moves the position back over it.
            pointed.RemoveAll(ids.Contains);
            HindsightSceneCapture.Adopt(scene, pointed, Find); // their record named the object all along: no change to record (#419)
            HindsightSceneCapture.RecordRestore(scene, ids, Find, group, name);
            Undo.IncrementCurrentGroup();
            Changed?.Invoke();
        }

        /// <summary>The step a whole-object restore went back to, from its step's name ("Restore A to step N").</summary>
        internal static bool RestoredStep(string stepName, out int step)
        {
            step = 0;
            int at = stepName != null && stepName.StartsWith(RestorePrefix, StringComparison.Ordinal) ? stepName.LastIndexOf(RestoredTo, StringComparison.Ordinal) : -1;
            return at > 0 && int.TryParse(stepName.Substring(at + RestoredTo.Length), NumberStyles.None, CultureInfo.InvariantCulture, out step);
        }

        /// <summary>Puts the object and every object under it, then or now, into <paramref name="target"/> as they were in
        /// <paramref name="past"/>: made again where deleted since, gone where made since, children in their recorded order.
        /// Returns them.</summary>
        private static HashSet<string> Restore(SceneState target, SceneState current, SceneState past, string objectId)
        {
            HashSet<string> ids = Tree(current, objectId);
            ids.UnionWith(Tree(past, objectId));
            foreach (string id in ids)
                if (current.Objects.TryGetValue(id, out RecordedObject now) && now.State != null
                    && target.Children.TryGetValue(now.State.parentId ?? string.Empty, out List<string> siblings)) siblings.Remove(id);
            var placed = new List<KeyValuePair<string, SceneObjectState>>();
            var copied = new HashSet<string>(StringComparer.Ordinal);
            foreach (string id in ids)
            {
                if (!past.Objects.TryGetValue(id, out RecordedObject then)) { target.Objects.Remove(id); continue; }
                target.Objects[id] = then;
                if (then.State == null) continue;
                string parent = then.State.parentId ?? string.Empty;
                if (!ids.Contains(parent)) placed.Add(new KeyValuePair<string, SceneObjectState>(id, then.State));
                else if (copied.Add(parent))
                    target.Children[parent] = past.Children.TryGetValue(parent, out List<string> order) ? new List<string>(order) : new List<string>();
            }
            // Under a parent that stays, as a step places them: at their recorded indices, in ascending order.
            placed.Sort((x, y) => x.Value.siblingIndex.CompareTo(y.Value.siblingIndex));
            foreach (KeyValuePair<string, SceneObjectState> pair in placed)
            {
                string parent = pair.Value.parentId ?? string.Empty;
                if (!target.Children.TryGetValue(parent, out List<string> siblings)) target.Children[parent] = siblings = new List<string>();
                siblings.Insert(Math.Max(0, Math.Min(pair.Value.siblingIndex, siblings.Count)), pair.Key);
            }
            return ids;
        }

        private static HashSet<string> Tree(SceneState state, string id, HashSet<string> ids = null)
        {
            ids = ids ?? new HashSet<string>(StringComparer.Ordinal);
            if (state.Objects.ContainsKey(id) && ids.Add(id) && state.Children.TryGetValue(id, out List<string> children))
                foreach (string child in children) Tree(state, child, ids);
            return ids;
        }

        /// <summary>The object as it is now, with one component as it was then (a Transform's position, rotation and scale,
        /// and the GameObject's name and active state, are the object's state).</summary>
        private static RecordedObject WithComponent(RecordedObject now, RecordedObject then, string component)
        {
            var values = new Dictionary<string, Dictionary<string, string>>(now.Values, StringComparer.Ordinal) { [component] = then.Values[component] };
            SceneObjectState state = now.State;
            bool transform = component.StartsWith("UnityEngine.Transform#", StringComparison.Ordinal) || component.StartsWith("UnityEngine.RectTransform#", StringComparison.Ordinal);
            if (transform || component == HindsightPropertyValues.GameObjectKey)
            {
                state = JsonUtility.FromJson<SceneObjectState>(JsonUtility.ToJson(now.State));
                if (transform)
                {
                    state.localPosition = then.State.localPosition;
                    state.localRotation = then.State.localRotation;
                    state.localScale = then.State.localScale;
                }
                else
                {
                    state.name = then.State.name;
                    state.active = then.State.active;
                }
            }
            return new RecordedObject { State = state, Values = values };
        }

        /// <summary>A reference to an object that is not in <paramref name="target"/> is left empty: only the restored
        /// objects go back, so one deleted since is not made again for it.</summary>
        private static RecordedObject WithoutDangling(RecordedObject recorded, SceneState target)
        {
            var dangling = new List<KeyValuePair<string, string>>();
            foreach (KeyValuePair<string, Dictionary<string, string>> component in recorded.Values)
                foreach (KeyValuePair<string, string> value in component.Value)
                {
                    if (HindsightPropertyValues.IsSceneReference(value.Value, out string named, out _) && !target.Objects.ContainsKey(named))
                        dangling.Add(new KeyValuePair<string, string>(component.Key, value.Key));
                }
            if (dangling.Count == 0) return recorded;
            var values = new Dictionary<string, Dictionary<string, string>>(recorded.Values, StringComparer.Ordinal);
            foreach (KeyValuePair<string, string> pair in dangling)
            {
                if (ReferenceEquals(values[pair.Key], recorded.Values[pair.Key])) values[pair.Key] = new Dictionary<string, string>(values[pair.Key], StringComparer.Ordinal);
                values[pair.Key][pair.Value] = "null";
            }
            return new RecordedObject { State = recorded.State, Values = values };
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
            if (SessionId.Of(scene).ToString() != jump.handle) return false; // the scene jumped in was saved under a new name since; this is another copy (#367)
            string branch = info.isRedo ? jump.toBranch : jump.fromBranch;
            int step = info.isRedo ? jump.to : jump.from;
            HashSet<string> touched = LeaveOut(scene, writer.ObjectsBetween(jump.scene, writer.BranchOf(jump.scene), writer.Position(jump.scene), branch, step));
            touched.UnionWith(jump.ids);
            var instances = new Dictionary<string, SessionId>(StringComparer.Ordinal);
            for (int i = 0; i < jump.ids.Count; i++)
                if (SessionId.TryParse(jump.instances[i], out SessionId noted)) instances[jump.ids[i]] = noted;
            HindsightSceneCapture.Adopt(scene, touched, id =>
            {
                GameObject g = instances.TryGetValue(id, out SessionId instance) ? SessionId.Find(instance) as GameObject : null;
                return g != null && g.scene == scene ? g : HindsightSceneCapture.FindLive(scene, id);
            });
            HindsightAssetHistory.Restore(writer.AssetsBetween(jump.scene, writer.BranchOf(jump.scene), writer.Position(jump.scene), branch, step), false);
            writer.MoveCursor(jump.scene, branch, step);
            Instance.Changed?.Invoke();
            return true;
        }

        /// <summary>Without the loaded objects the filter leaves out (#271): a jump leaves them as they are, and they keep
        /// their last recorded state for the step that includes them again.</summary>
        private static HashSet<string> LeaveOut(Scene scene, HashSet<string> ids)
        {
            ids.RemoveWhere(id => HindsightSceneCapture.FindLive(scene, id) is GameObject g && HindsightRecordFilter.Excludes(g));
            return ids;
        }

        private static Scene LoadedScene(string sceneId)
        {
            for (int i = 0; i < SceneManager.sceneCount; i++)
            {
                Scene scene = SceneManager.GetSceneAt(i);
                if (scene.IsValid() && scene.isLoaded && !EditorSceneManager.IsPreviewScene(scene)
                    && HindsightSceneCapture.GetSceneIdForHistory(scene) == sceneId) return scene;
            }
            throw new InvalidOperationException("Hindsight can only restore an open scene; " + sceneId + " is not open.");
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
            public string handle; // the scene's SessionId as text
            public string scene, fromBranch, toBranch;
            public int from, to;
            public List<string> ids = new List<string>();
            public List<string> instances = new List<string>(); // SessionIds as text: JsonUtility leaves the struct out

            public void Note(string id, GameObject gameObject)
            {
                ids.Add(id);
                instances.Add(SessionId.Of(gameObject).ToString());
            }
        }
    }
}
