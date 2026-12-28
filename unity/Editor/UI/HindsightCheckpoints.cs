using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Hindsight.Data;

namespace Hindsight.Editor
{
    /// <summary>One object of a <see cref="SceneState"/>: its state and every value, by component key
    /// ("UnityEngine.BoxCollider#0") and value path, in the recorded form. Never changed once in a state: applying a
    /// step replaces it (copy on write), so states share the objects a step didn't touch.</summary>
    public sealed class RecordedObject
    {
        public SceneObjectState State;
        // volatile: a checkpoint is packed on a worker (#199) while the main thread may unpack the same object.
        private volatile Dictionary<string, Dictionary<string, string>> values;
        // A decoded checkpoint keeps each object's values packed until something reads them (#179): a far jump then
        // decodes the objects it touches, not all 5,000.
        private volatile byte[] packed;
        private int offset, length;
        private Dictionary<string, string> names;

        public Dictionary<string, Dictionary<string, string>> Values
        {
            get
            {
                if (values == null && packed != null)
                {
                    using (var reader = new BinaryReader(new MemoryStream(packed, offset, length, false), Encoding.UTF8))
                        values = SceneState.ReadValues(reader, names);
                    packed = null;
                    names = null;
                }
                return values;
            }
            set { values = value; packed = null; names = null; }
        }

        /// <summary>The components' "asset:" values (not the GameObject's own), read off the packed bytes while still packed, so
        /// capture start can take every object's asset manifest from a kept state without unpacking it (#199, U033).</summary>
        internal List<string> ComponentAssetValues()
        {
            var found = new List<string>();
            Dictionary<string, Dictionary<string, string>> v = values;
            byte[] p = packed;
            if (v != null || p == null)
            {
                foreach (KeyValuePair<string, Dictionary<string, string>> component in v ?? Values ?? new Dictionary<string, Dictionary<string, string>>())
                    if (component.Key != HindsightPropertyValues.GameObjectKey)
                        foreach (string value in component.Value.Values)
                            if (value != null && value.StartsWith("asset:", StringComparison.Ordinal)) found.Add(value);
                return found;
            }
            int at = offset;
            int components = BitConverter.ToInt32(p, at);
            at += 4;
            for (int c = 0; c < components; c++)
            {
                int length = Length(p, ref at);
                bool own = Encoding.UTF8.GetString(p, at, length) == HindsightPropertyValues.GameObjectKey;
                at += length;
                int count = BitConverter.ToInt32(p, at);
                at += 4;
                for (int i = 0; i < count; i++)
                {
                    length = Length(p, ref at); // the path (read before at moves: not at += Length(...))
                    at += length;
                    length = Length(p, ref at);
                    if (!own && length > 6 && p[at] == 'a' && p[at + 1] == 's' && p[at + 2] == 's' && p[at + 3] == 'e' && p[at + 4] == 't' && p[at + 5] == ':')
                        found.Add(Encoding.UTF8.GetString(p, at, length));
                    at += length;
                }
            }
            return found;
        }

        // BinaryWriter's 7-bit encoded string length.
        private static int Length(byte[] bytes, ref int at)
        {
            int length = 0;
            for (int shift = 0; ; shift += 7)
            {
                byte b = bytes[at++];
                length |= (b & 0x7F) << shift;
                if (b < 0x80 || shift >= 28) return length;
            }
        }

        internal static RecordedObject Packed(SceneObjectState state, byte[] bytes, int offset, int length, Dictionary<string, string> names)
            => new RecordedObject { State = state, packed = bytes, offset = offset, length = length, names = names };

        /// <summary>Writes the values as <see cref="SceneState.ToBytes"/> does, copying them when still packed.</summary>
        internal void WriteValues(BinaryWriter writer)
        {
            // Read once each: the main thread sets values before it clears packed.
            Dictionary<string, Dictionary<string, string>> v = values;
            byte[] p = packed;
            if (v == null && p != null) { writer.Write(p, offset, length); return; }
            SceneState.WriteValues(writer, v ?? Values);
        }
    }

    /// <summary>A whole scene as recorded at one step (#196): every object, component and value. A checkpoint is one
    /// of these, compressed; the steps between checkpoints are applied to it as diffs.</summary>
    public sealed class SceneState
    {
        private const int Magic = 0x31435348; // "HSC1"
        public readonly Dictionary<string, RecordedObject> Objects = new Dictionary<string, RecordedObject>(StringComparer.Ordinal);
        /// <summary>Each parent's children in order ("" for the roots). A step records the sibling index of the objects it
        /// touched only, so the order lives here and the others shift as Unity shifts them.</summary>
        public readonly Dictionary<string, List<string>> Children = new Dictionary<string, List<string>>(StringComparer.Ordinal);

        public SceneState Clone()
        {
            var copy = new SceneState();
            foreach (KeyValuePair<string, RecordedObject> pair in Objects) copy.Objects.Add(pair.Key, pair.Value);
            foreach (KeyValuePair<string, List<string>> pair in Children) copy.Children.Add(pair.Key, new List<string>(pair.Value));
            return copy;
        }

        /// <summary>Takes these objects out, or none of them when another object is under one: that one needs its parent.</summary>
        internal void TakeOut(List<string> ids)
        {
            if (ids.Count == 0) return;
            foreach (KeyValuePair<string, RecordedObject> pair in Objects)
                if (pair.Value.State != null && ids.Contains(pair.Value.State.parentId) && !ids.Contains(pair.Key)) return;
            foreach (string id in ids)
            {
                if (Objects.TryGetValue(id, out RecordedObject old) && old.State != null) ChildrenOf(old.State.parentId).Remove(id);
                Objects.Remove(id);
                Children.Remove(id);
            }
        }

        private List<string> ChildrenOf(string parentId)
        {
            if (!Children.TryGetValue(parentId ?? string.Empty, out List<string> list)) Children[parentId ?? string.Empty] = list = new List<string>();
            return list;
        }

        internal static int JsonParses; // payloads parsed by Apply(byte[]), so a test sees a step applied without one (U035)

        /// <summary>Applies a step as it is written, without the JSON round trip of <see cref="Apply(byte[])"/> (U035): the same
        /// entries, built from the step's own changes.</summary>
        public void Apply(SceneStep step)
        {
            if (step == null || (step.Objects.Count + step.Assets.Count == 0) == (step.Scene == null))
                throw new ArgumentException("A step needs at least one object or asset, or else a scene event.", nameof(step));
            var entries = new List<EntryView>(step.Objects.Count);
            foreach (ObjectChange change in step.Objects)
            {
                var entry = new EntryView
                {
                    objectId = change.ObjectId,
                    change = change.Type == ObjectChangeType.Created ? "created" : change.Type == ObjectChangeType.Deleted ? "deleted" : "changed",
                    after = CopyOf(change.After),
                    properties = new PropertyView[change.Properties.Count],
                    componentsRemoved = change.ComponentsRemoved.ToArray()
                };
                for (int p = 0; p < entry.properties.Length; p++)
                    entry.properties[p] = new PropertyView { component = change.Properties[p].Component, path = change.Properties[p].Path, after = change.Properties[p].After };
                entries.Add(entry);
            }
            ApplyEntries(entries);
        }

        // As a JSON round trip gives it: a copy, and an object where the step had none.
        private static SceneObjectState CopyOf(SceneObjectState s) => s == null ? new SceneObjectState() : new SceneObjectState
        {
            name = s.name, parentId = s.parentId, siblingIndex = s.siblingIndex, active = s.active, localPosition = s.localPosition,
            localRotation = s.localRotation, localScale = s.localScale, componentTypes = s.componentTypes == null ? new string[0] : (string[])s.componentTypes.Clone()
        };

        /// <summary>Applies one recorded step (its payload, JSON schema 2) forward: created and changed objects take
        /// their after state and values, deleted ones go, removed components shift the later ones of their type down.
        /// An empty after value is kept as empty (the payload uses it for a value that went too).</summary>
        public void Apply(byte[] payload)
        {
            if (payload.Length == 0) return; // an asset-deleted step: its data is gone
            JsonParses++;
            StepView view;
            try { view = HindsightJson.FromJson<StepView>(Encoding.UTF8.GetString(payload)); }
            catch (ArgumentException e) { throw new InvalidDataException("a step's payload is not JSON", e); }
            if (view == null || view.objects == null) return;
            ApplyEntries(view.objects);
        }

        private void ApplyEntries(IEnumerable<EntryView> entries)
        {
            var placed = new List<RecordedObject>();
            var placedIds = new List<string>();
            foreach (EntryView entry in entries)
            {
                if (string.IsNullOrEmpty(entry.objectId)) continue;
                Objects.TryGetValue(entry.objectId, out RecordedObject old);
                // Not moved: its index also counts siblings that aren't recorded, the list here doesn't (#928).
                bool stays = old?.State != null && entry.change != "deleted" && entry.after != null && (old.State.parentId ?? "") == (entry.after.parentId ?? "") && old.State.siblingIndex == entry.after.siblingIndex;
                if (old != null && old.State != null && !stays) ChildrenOf(old.State.parentId).Remove(entry.objectId);
                if (entry.change == "deleted") { Objects.Remove(entry.objectId); continue; }
                var values = old == null || entry.change == "created"
                    ? new Dictionary<string, Dictionary<string, string>>(StringComparer.Ordinal)
                    : new Dictionary<string, Dictionary<string, string>>(old.Values, StringComparer.Ordinal);
                if (entry.componentsRemoved != null && entry.componentsRemoved.Length > 0) RemoveComponents(values, entry.componentsRemoved);
                var copied = new HashSet<string>(StringComparer.Ordinal);
                if (entry.properties != null)
                    foreach (PropertyView property in entry.properties)
                    {
                        if (property.component == null || property.path == null) continue;
                        if (!values.TryGetValue(property.component, out Dictionary<string, string> paths))
                        {
                            values[property.component] = paths = new Dictionary<string, string>(StringComparer.Ordinal);
                            copied.Add(property.component);
                        }
                        else if (copied.Add(property.component))
                            values[property.component] = paths = new Dictionary<string, string>(paths, StringComparer.Ordinal);
                        paths[property.path] = property.after ?? string.Empty;
                    }
                var record = new RecordedObject { State = entry.after ?? (old != null ? old.State : null), Values = values };
                Objects[entry.objectId] = record;
                if (entry.objectId == HindsightSceneCapture.SceneSettingsId || record.State == null || stays) continue;
                placed.Add(record);
                placedIds.Add(entry.objectId);
            }
            // As the preview's sibling order does: the touched objects go to their recorded indices in ascending order.
            var order = new List<int>(placed.Count);
            for (int i = 0; i < placed.Count; i++) order.Add(i);
            order.Sort((a, b) => placed[a].State.siblingIndex != placed[b].State.siblingIndex ? placed[a].State.siblingIndex.CompareTo(placed[b].State.siblingIndex) : a.CompareTo(b));
            foreach (int i in order)
            {
                List<string> siblings = ChildrenOf(placed[i].State.parentId);
                siblings.Insert(Math.Max(0, Math.Min(placed[i].State.siblingIndex, siblings.Count)), placedIds[i]);
            }
        }

        /// <summary>Removed keys go highest index first; each later component of the type moves down one.</summary>
        private static void RemoveComponents(Dictionary<string, Dictionary<string, string>> values, string[] removed)
        {
            var keys = new List<KeyValuePair<string, int>>();
            foreach (string key in removed)
            {
                int hash = key != null ? key.LastIndexOf('#') : -1;
                if (hash > 0 && int.TryParse(key.Substring(hash + 1), out int index)) keys.Add(new KeyValuePair<string, int>(key.Substring(0, hash), index));
            }
            keys.Sort((a, b) => b.Value.CompareTo(a.Value));
            foreach (KeyValuePair<string, int> key in keys)
            {
                values.Remove(key.Key + "#" + key.Value);
                for (int j = key.Value + 1; values.TryGetValue(key.Key + "#" + j, out Dictionary<string, string> later); j++)
                {
                    values[key.Key + "#" + (j - 1)] = later;
                    values.Remove(key.Key + "#" + j);
                }
            }
        }

        /// <summary>Reads every object, component and value of a loaded scene, references in the recorded form with
        /// scene objects named by <paramref name="idOf"/>. Used once when capture adopts a scene, and to compare.</summary>
        public static SceneState Read(Scene scene, Func<GameObject, string> idOf)
        {
            var state = new SceneState();
            foreach (GameObject root in scene.GetRootGameObjects()) state.ReadTree(root.transform, idOf);
            return state;
        }

        private void ReadTree(Transform transform, Func<GameObject, string> idOf, bool below = true)
        {
            GameObject gameObject = transform.gameObject;
            Component[] components = gameObject.GetComponents<Component>();
            var types = new string[components.Length];
            var values = new Dictionary<string, Dictionary<string, string>>(StringComparer.Ordinal)
            {
                [HindsightPropertyValues.GameObjectKey] = Recorded(HindsightPropertyValues.Read(gameObject), idOf)
            };
            var seen = new Dictionary<string, int>(StringComparer.Ordinal);
            for (int i = 0; i < components.Length; i++)
            {
                types[i] = components[i] == null ? "<missing>" : components[i].GetType().FullName;
                seen.TryGetValue(types[i], out int index);
                seen[types[i]] = index + 1;
                if (components[i] != null) values[types[i] + "#" + index] = Recorded(HindsightPropertyValues.Read(components[i]), idOf);
            }
            string id = idOf(gameObject), parentId = transform.parent != null ? idOf(transform.parent.gameObject) : string.Empty;
            ChildrenOf(parentId).Add(id);
            Objects[id] = new RecordedObject
            {
                State = new SceneObjectState
                {
                    name = gameObject.name,
                    parentId = parentId,
                    siblingIndex = transform.GetSiblingIndex(),
                    active = gameObject.activeSelf,
                    localPosition = transform.localPosition,
                    localRotation = transform.localRotation,
                    localScale = transform.localScale,
                    componentTypes = types
                },
                Values = values
            };
            if (below) foreach (Transform child in transform) ReadTree(child, idOf);
        }

        /// <summary>This state with <paramref name="ids"/> as they are in the scene now (#858).</summary>
        internal SceneState WithLive(IEnumerable<string> ids, Func<string, GameObject> find, Func<GameObject, string> idOf)
        {
            SceneState state = Clone(), live = new SceneState();
            foreach (string id in ids)
                if (find(id) is GameObject at && at != null) { live.ReadTree(at.transform, idOf, false); state.Objects[id] = live.Objects[idOf(at)]; }
                else state.Objects.Remove(id);
            state.Children.Clear(); // their order now isn't known here: SyncTo then looks at the scene's own
            return state;
        }

        private static Dictionary<string, string> Recorded(Dictionary<string, string> values, Func<GameObject, string> idOf)
        {
            List<string> marked = null;
            foreach (KeyValuePair<string, string> pair in values)
                if (HindsightPropertyValues.IsMarked(pair.Value)) (marked ??= new List<string>()).Add(pair.Key);
            if (marked != null) foreach (string key in marked) values[key] = HindsightPropertyValues.ForHistory(values[key], idOf);
            return values;
        }

        /// <summary>What differs from <paramref name="other"/>, property by property (at most <paramref name="max"/>
        /// lines); an absent value and an empty one are the same. The scene settings are never rebuilt, so not compared.
        /// Sibling order is compared as each parent's list of children, not as recorded indices.</summary>
        public List<string> Differences(SceneState other, int max)
        {
            var found = new List<string>();
            void Add(string line) { if (found.Count < max) found.Add(line); }
            var parents = new HashSet<string>(Children.Keys, StringComparer.Ordinal);
            parents.UnionWith(other.Children.Keys);
            foreach (string parent in parents)
            {
                string mine = Children.TryGetValue(parent, out List<string> a) ? string.Join(",", a) : string.Empty;
                string theirs = other.Children.TryGetValue(parent, out List<string> b) ? string.Join(",", b) : string.Empty;
                if (mine != theirs) Add("children of '" + parent + "': " + mine + " != " + theirs);
            }
            foreach (KeyValuePair<string, RecordedObject> pair in Objects)
            {
                if (pair.Key == HindsightSceneCapture.SceneSettingsId) continue;
                if (!other.Objects.TryGetValue(pair.Key, out RecordedObject theirs)) { Add(pair.Key + ": missing"); continue; }
                if (ReferenceEquals(theirs, pair.Value)) continue;
                if (!SameState(pair.Value.State, theirs.State))
                    Add(pair.Key + ": state " + JsonUtility.ToJson(pair.Value.State ?? new SceneObjectState()) + " != " + JsonUtility.ToJson(theirs.State ?? new SceneObjectState()));
                CompareValues(pair.Key, pair.Value.Values, theirs.Values, Add);
                CompareValues(pair.Key, theirs.Values, pair.Value.Values, Add, true);
            }
            foreach (string key in other.Objects.Keys)
                if (key != HindsightSceneCapture.SceneSettingsId && !Objects.ContainsKey(key)) Add(key + ": extra");
            return found;
        }

        /// <summary>True when <see cref="Differences"/> would find nothing, without its cost (#269, capture start): each
        /// object's values are compared as written, so a decoded checkpoint's stay packed, and value by value only when
        /// those bytes differ (the same values in another order).</summary>
        public bool Same(SceneState other)
        {
            var mine = new MemoryStream();
            var theirs = new MemoryStream();
            using (var a = new BinaryWriter(mine, Encoding.UTF8, true))
            using (var b = new BinaryWriter(theirs, Encoding.UTF8, true))
            {
                int count = 0;
                foreach (KeyValuePair<string, RecordedObject> pair in Objects)
                {
                    if (pair.Key == HindsightSceneCapture.SceneSettingsId) continue;
                    count++;
                    if (!other.Objects.TryGetValue(pair.Key, out RecordedObject o)) return false;
                    if (ReferenceEquals(o, pair.Value)) continue;
                    if (!SameState(pair.Value.State, o.State)) return false;
                    mine.SetLength(0);
                    theirs.SetLength(0);
                    pair.Value.WriteValues(a);
                    o.WriteValues(b);
                    a.Flush();
                    b.Flush();
                    if (new ReadOnlySpan<byte>(mine.GetBuffer(), 0, (int)mine.Length).SequenceEqual(new ReadOnlySpan<byte>(theirs.GetBuffer(), 0, (int)theirs.Length))) continue;
                    bool same = true;
                    CompareValues(pair.Key, pair.Value.Values, o.Values, _ => same = false);
                    CompareValues(pair.Key, o.Values, pair.Value.Values, _ => same = false, true);
                    if (!same) return false;
                }
                foreach (string key in other.Objects.Keys) if (key != HindsightSceneCapture.SceneSettingsId) count--;
                if (count != 0) return false;
            }
            foreach (KeyValuePair<string, List<string>> pair in Children)
                if (!SameChildren(pair.Value, other.Children.TryGetValue(pair.Key, out List<string> b) ? b : null)) return false;
            foreach (KeyValuePair<string, List<string>> pair in other.Children)
                if (!Children.ContainsKey(pair.Key) && pair.Value.Count > 0) return false;
            return true;
        }

        private static bool SameChildren(List<string> a, List<string> b)
        {
            if (b == null) return a.Count == 0;
            if (a.Count != b.Count) return false;
            for (int i = 0; i < a.Count; i++) if (!string.Equals(a[i], b[i], StringComparison.Ordinal)) return false;
            return true;
        }

        private static bool SameState(SceneObjectState a, SceneObjectState b)
        {
            a = a ?? new SceneObjectState();
            b = b ?? new SceneObjectState();
            return a.name == b.name && (a.parentId ?? "") == (b.parentId ?? "") && a.active == b.active
                && a.localPosition == b.localPosition && a.localRotation == b.localRotation && a.localScale == b.localScale
                && string.Join(",", a.componentTypes ?? new string[0]) == string.Join(",", b.componentTypes ?? new string[0]);
        }

        /// <summary>The step that takes this state to <paramref name="to"/> (#269), so that <see cref="Apply(byte[])"/> on this
        /// state gives one with no <see cref="Differences"/> from it: objects deleted and created, each changed object's values
        /// that differ (a value that went is set empty, a component that went is removed), and every child of a parent whose
        /// order differs, so they go back in at their indices. The scene settings are left out, as in Differences.
        /// shortcut: every differing value goes in, with no value budget like the recorder's; add one if catch-ups of whole
        /// scenes (tens of thousands of objects rewritten outside Unity) turn up.
        /// The <paramref name="leftOut"/> objects (#271) are not in it, and their places among their siblings move no one into it.</summary>
        public SceneStep StepTo(SceneState to, string sceneId, string name, ICollection<string> leftOut = null)
        {
            var step = new SceneStep { SceneId = sceneId, Name = name };
            var reordered = new HashSet<string>(StringComparer.Ordinal);
            string Order(List<string> ids) => string.Join(",", leftOut == null ? ids : ids.FindAll(id => !leftOut.Contains(id)));
            foreach (KeyValuePair<string, List<string>> pair in to.Children)
                if (!Children.TryGetValue(pair.Key, out List<string> mine) || Order(mine) != Order(pair.Value)) reordered.UnionWith(pair.Value);
            var none = new Dictionary<string, Dictionary<string, string>>(StringComparer.Ordinal);
            foreach (KeyValuePair<string, RecordedObject> pair in Objects)
                if (pair.Key != HindsightSceneCapture.SceneSettingsId && !to.Objects.ContainsKey(pair.Key))
                    step.Objects.Add(new ObjectChange { ObjectId = pair.Key, Type = ObjectChangeType.Deleted, Before = pair.Value.State });
            foreach (KeyValuePair<string, RecordedObject> pair in to.Objects)
            {
                if (pair.Key == HindsightSceneCapture.SceneSettingsId || (leftOut != null && leftOut.Contains(pair.Key))) continue;
                Objects.TryGetValue(pair.Key, out RecordedObject was);
                var change = new ObjectChange
                {
                    ObjectId = pair.Key, Type = was == null ? ObjectChangeType.Created : ObjectChangeType.Changed,
                    Before = was?.State, After = pair.Value.State
                };
                Dictionary<string, Dictionary<string, string>> before = was?.Values ?? none, after = pair.Value.Values;
                foreach (string key in before.Keys) if (!after.ContainsKey(key)) change.ComponentsRemoved.Add(key);
                foreach (KeyValuePair<string, Dictionary<string, string>> component in after)
                {
                    if (!before.TryGetValue(component.Key, out Dictionary<string, string> old) && was != null) change.ComponentsAdded.Add(component.Key);
                    foreach (KeyValuePair<string, string> value in component.Value)
                    {
                        string oldValue = old != null && old.TryGetValue(value.Key, out string v) ? v : string.Empty;
                        if (!string.Equals(oldValue, value.Value, StringComparison.Ordinal))
                            change.Properties.Add(new PropertyChange { Component = component.Key, Path = value.Key, Before = oldValue, After = value.Value });
                    }
                    if (old != null)
                        foreach (KeyValuePair<string, string> value in old)
                            if (value.Value.Length > 0 && !component.Value.ContainsKey(value.Key))
                                change.Properties.Add(new PropertyChange { Component = component.Key, Path = value.Key, Before = value.Value, After = string.Empty });
                }
                if (was == null || change.Properties.Count + change.ComponentsAdded.Count + change.ComponentsRemoved.Count > 0
                    || reordered.Contains(pair.Key) || !SameState(was.State, pair.Value.State))
                    step.Objects.Add(change);
            }
            return step;
        }

        private static void CompareValues(string id, Dictionary<string, Dictionary<string, string>> mine, Dictionary<string, Dictionary<string, string>> theirs,
            Action<string> add, bool onlyAbsent = false)
        {
            foreach (KeyValuePair<string, Dictionary<string, string>> component in mine)
            {
                theirs.TryGetValue(component.Key, out Dictionary<string, string> other);
                if (ReferenceEquals(other, component.Value)) continue;
                foreach (KeyValuePair<string, string> value in component.Value)
                {
                    bool present = other != null && other.TryGetValue(value.Key, out string otherValue);
                    if (onlyAbsent) { if (!present && value.Value.Length > 0) add(id + "/" + component.Key + "/" + value.Key + ": (absent) != " + value.Value); continue; }
                    string compared = present ? other[value.Key] : string.Empty;
                    if (!string.Equals(compared, value.Value, StringComparison.Ordinal)) add(id + "/" + component.Key + "/" + value.Key + ": " + value.Value + " != " + compared);
                }
            }
        }

        public byte[] ToBytes()
        {
            var stream = new MemoryStream();
            using (var writer = new BinaryWriter(stream, Encoding.UTF8, true))
            {
                writer.Write(Magic);
                writer.Write(Objects.Count);
                foreach (KeyValuePair<string, RecordedObject> pair in Objects)
                {
                    SceneObjectState s = pair.Value.State ?? new SceneObjectState();
                    writer.Write(pair.Key);
                    writer.Write(s.name ?? string.Empty);
                    writer.Write(s.parentId ?? string.Empty);
                    writer.Write(s.siblingIndex);
                    writer.Write(s.active);
                    for (int i = 0; i < 3; i++) writer.Write(s.localPosition[i]);
                    for (int i = 0; i < 4; i++) writer.Write(s.localRotation[i]);
                    for (int i = 0; i < 3; i++) writer.Write(s.localScale[i]);
                    string[] types = s.componentTypes ?? new string[0];
                    writer.Write(types.Length);
                    foreach (string type in types) writer.Write(type ?? string.Empty);
                    pair.Value.WriteValues(writer);
                }
                writer.Write(Children.Count);
                foreach (KeyValuePair<string, List<string>> pair in Children)
                {
                    writer.Write(pair.Key);
                    writer.Write(pair.Value.Count);
                    foreach (string id in pair.Value) writer.Write(id);
                }
            }
            return stream.ToArray();
        }

        /// <summary>The state <see cref="ToBytes"/> wrote; <see cref="InvalidDataException"/> when the bytes are not one.</summary>
        public static SceneState FromBytes(byte[] bytes)
        {
            var state = new SceneState();
            var names = new Dictionary<string, string>(StringComparer.Ordinal); // one string per repeated key and path
            string Name(string s) { if (names.TryGetValue(s, out string kept)) return kept; names[s] = s; return s; }
            try
            {
                using (var reader = new BinaryReader(new MemoryStream(bytes, false), Encoding.UTF8))
                {
                    if (reader.ReadInt32() != Magic) throw new InvalidDataException("not a scene checkpoint");
                    int objects = Count(reader);
                    for (int o = 0; o < objects; o++)
                    {
                        string id = Text(reader);
                        var s = new SceneObjectState { name = Text(reader), parentId = Text(reader), siblingIndex = reader.ReadInt32(), active = reader.ReadBoolean() };
                        s.localPosition = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                        s.localRotation = new Quaternion(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                        s.localScale = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                        s.componentTypes = new string[Count(reader)];
                        for (int i = 0; i < s.componentTypes.Length; i++) s.componentTypes[i] = Name(Text(reader));
                        int start = (int)reader.BaseStream.Position, end = SkipValues(bytes, start);
                        reader.BaseStream.Position = end;
                        state.Objects[id] = RecordedObject.Packed(s, bytes, start, end - start, names);
                    }
                    int parents = Count(reader);
                    for (int p = 0; p < parents; p++)
                    {
                        List<string> children = state.ChildrenOf(Text(reader));
                        int count = Count(reader);
                        for (int c = 0; c < count; c++) children.Add(Text(reader));
                    }
                    if (reader.BaseStream.Position != bytes.Length) throw new InvalidDataException("bytes left after the scene checkpoint");
                }
            }
            catch (EndOfStreamException e) { throw new InvalidDataException("the scene checkpoint is cut short", e); }
            return state;
        }

        /// <summary>A string as BinaryWriter wrote it, its length checked against the bytes left first: BinaryReader's
        /// own ReadString sizes a buffer by the length it reads.</summary>
        private static string Text(BinaryReader reader)
        {
            int length = 0;
            for (int shift = 0; ; shift += 7)
            {
                if (shift > 28) throw new InvalidDataException("a string length in the scene checkpoint is damaged");
                byte b = reader.ReadByte();
                length |= (b & 0x7F) << shift;
                if ((b & 0x80) == 0) break;
            }
            if (length < 0 || length > reader.BaseStream.Length - reader.BaseStream.Position) throw new EndOfStreamException();
            return Encoding.UTF8.GetString(reader.ReadBytes(length));
        }

        /// <summary>The end of the values <see cref="WriteValues"/> wrote at <paramref name="at"/>, found on the bytes
        /// themselves without reading a string (#179: a checkpoint's parse is mostly this).</summary>
        private static int SkipValues(byte[] bytes, int at)
        {
            int Int(ref int i)
            {
                if (i + 4 > bytes.Length) throw new EndOfStreamException();
                int value = BitConverter.ToInt32(bytes, i);
                i += 4;
                if (value < 0 || value > bytes.Length) throw new InvalidDataException("a count in the scene checkpoint is out of range");
                return value;
            }
            void Skip(ref int i)
            {
                int length = 0;
                for (int shift = 0; ; shift += 7)
                {
                    if (shift > 28) throw new InvalidDataException("a string length in the scene checkpoint is damaged");
                    if (i >= bytes.Length) throw new EndOfStreamException();
                    byte b = bytes[i++];
                    length |= (b & 0x7F) << shift;
                    if ((b & 0x80) == 0) break;
                }
                if (length < 0 || i + length > bytes.Length) throw new EndOfStreamException();
                i += length;
            }
            for (int c = Int(ref at); c > 0; c--)
            {
                Skip(ref at);
                for (int v = Int(ref at) * 2; v > 0; v--) Skip(ref at);
            }
            return at;
        }

        internal static void WriteValues(BinaryWriter writer, Dictionary<string, Dictionary<string, string>> values)
        {
            writer.Write(values.Count);
            foreach (KeyValuePair<string, Dictionary<string, string>> component in values)
            {
                writer.Write(component.Key);
                writer.Write(component.Value.Count);
                foreach (KeyValuePair<string, string> value in component.Value)
                {
                    writer.Write(value.Key);
                    writer.Write(value.Value ?? string.Empty);
                }
            }
        }

        internal static Dictionary<string, Dictionary<string, string>> ReadValues(BinaryReader reader, Dictionary<string, string> names)
        {
            string Name(string s) { if (names.TryGetValue(s, out string kept)) return kept; names[s] = s; return s; }
            int components = Count(reader);
            var values = new Dictionary<string, Dictionary<string, string>>(components, StringComparer.Ordinal);
            for (int c = 0; c < components; c++)
            {
                string key = Name(reader.ReadString());
                int count = Count(reader);
                var paths = new Dictionary<string, string>(count, StringComparer.Ordinal);
                for (int v = 0; v < count; v++) paths[Name(reader.ReadString())] = reader.ReadString();
                values[key] = paths;
            }
            return values;
        }

        // A payload never changes once written, so its object IDs are parsed once (#179: a far jump names 1,000 steps).
        private static readonly System.Runtime.CompilerServices.ConditionalWeakTable<byte[], List<string>> idsOf
            = new System.Runtime.CompilerServices.ConditionalWeakTable<byte[], List<string>>();

        /// <summary>The objects a step's payload names.</summary>
        public static List<string> ObjectIds(byte[] payload) => idsOf.GetValue(payload, ParseObjectIds);

        /// <summary>True for a step whose data ends in "also", as JournalStepWriter writes it: no other step ends in a list of texts.</summary>
        internal static bool NamesMore(byte[] payload)
            => payload.Length > 2 && payload[payload.Length - 3] == '"' && payload[payload.Length - 2] == ']';

        private static List<string> ParseObjectIds(byte[] payload)
        {
            StepView view;
            try { view = HindsightJson.FromJson<StepView>(Encoding.UTF8.GetString(payload)); }
            catch (ArgumentException e) { throw new InvalidDataException("a step's payload is not JSON", e); }
            var ids = new List<string>();
            if (view != null && view.objects != null)
                foreach (EntryView entry in view.objects)
                    if (!string.IsNullOrEmpty(entry.objectId)) ids.Add(entry.objectId);
            if (view != null && view.also != null) ids.AddRange(Array.FindAll(view.also, id => !string.IsNullOrEmpty(id)));
            return ids;
        }

        /// <summary>SHA-256 of the state in a canonical order (#179): objects, components and paths sorted, each parent's
        /// children in order, an empty value as absent, the scene settings left out (never restored). Equal digests mean
        /// no <see cref="Differences"/>.</summary>
        public string Digest()
        {
            var stream = new MemoryStream();
            using (var w = new BinaryWriter(stream, Encoding.UTF8, true))
            {
                var ids = new List<string>(Objects.Keys);
                ids.Remove(HindsightSceneCapture.SceneSettingsId);
                ids.Sort(StringComparer.Ordinal);
                foreach (string id in ids)
                {
                    RecordedObject o = Objects[id];
                    SceneObjectState s = o.State ?? new SceneObjectState();
                    w.Write(id); w.Write(s.name ?? ""); w.Write(s.parentId ?? ""); w.Write(s.active);
                    // To Unity's own equality (1e-5), and -0 as 0, as Differences compares them.
                    for (int i = 0; i < 3; i++) { w.Write(Math.Round(s.localPosition[i], 5) + 0.0); w.Write(Math.Round(s.localScale[i], 5) + 0.0); }
                    for (int i = 0; i < 4; i++) w.Write(Math.Round(s.localRotation[i], 5) + 0.0);
                    w.Write(string.Join(",", s.componentTypes ?? new string[0]));
                    var keys = new List<string>(o.Values.Keys);
                    keys.Sort(StringComparer.Ordinal);
                    foreach (string key in keys)
                    {
                        var paths = new List<KeyValuePair<string, string>>(o.Values[key]);
                        paths.RemoveAll(p => string.IsNullOrEmpty(p.Value));
                        paths.Sort((a, b) => string.CompareOrdinal(a.Key, b.Key));
                        foreach (KeyValuePair<string, string> p in paths) { w.Write(key); w.Write(p.Key); w.Write(p.Value); }
                    }
                }
                var parents = new List<string>(Children.Keys);
                parents.Sort(StringComparer.Ordinal);
                foreach (string parent in parents)
                    if (Children[parent].Count > 0) { w.Write(parent); w.Write(string.Join(",", Children[parent])); }
            }
            using (var sha = System.Security.Cryptography.SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(stream.ToArray())).Replace("-", "");
        }

        private static int Count(BinaryReader reader)
        {
            int count = reader.ReadInt32();
            if (count < 0 || count > reader.BaseStream.Length - reader.BaseStream.Position) throw new InvalidDataException("a count in the scene checkpoint is out of range");
            return count;
        }

        // A step payload's fields that a state needs; names are the history format's.
        [Serializable] private sealed class StepView { public EntryView[] objects; public string[] also; }
        [Serializable] private sealed class EntryView
        {
            public string objectId;
            public string change;
            public SceneObjectState after;
            public PropertyView[] properties;
            public string[] componentsRemoved;
        }
        [Serializable] private sealed class PropertyView { public string component; public string path; public string after; }

        /// <summary>One step's values per object (#187): <paramref name="before"/>, those it found, else those it left. An
        /// object the step made, deleted or added or removed components of goes in <paramref name="structural"/> instead:
        /// its component keys name other components on either side.</summary>
        internal static void ValuesOf(byte[] payload, bool before, Dictionary<string, Dictionary<string, Dictionary<string, string>>> into, HashSet<string> structural)
        {
            if (payload.Length == 0) return;
            ValuesView view;
            try { view = HindsightJson.FromJson<ValuesView>(Encoding.UTF8.GetString(payload)); }
            catch (ArgumentException) { return; } // a damaged step adds nothing
            if (view == null || view.objects == null) return;
            foreach (ValuesEntryView entry in view.objects)
            {
                if (string.IsNullOrEmpty(entry.objectId)) continue;
                if (entry.change != "changed" || entry.componentsAdded?.Length > 0 || entry.componentsRemoved?.Length > 0) { structural.Add(entry.objectId); continue; }
                if (entry.properties == null) continue;
                if (!into.TryGetValue(entry.objectId, out Dictionary<string, Dictionary<string, string>> components))
                    into[entry.objectId] = components = new Dictionary<string, Dictionary<string, string>>(StringComparer.Ordinal);
                foreach (ValuesPropertyView property in entry.properties)
                {
                    if (property.component == null || property.path == null) continue;
                    if (!components.TryGetValue(property.component, out Dictionary<string, string> paths))
                        components[property.component] = paths = new Dictionary<string, string>(StringComparer.Ordinal);
                    paths[property.path] = (before ? property.before : property.after) ?? string.Empty;
                }
            }
        }

        /// <summary>This state with <paramref name="values"/> in place of its own (object ID -> component -> path -> value),
        /// for the objects and components it has; this state is not changed.</summary>
        internal SceneState With(Dictionary<string, Dictionary<string, Dictionary<string, string>>> values)
        {
            SceneState copy = Clone();
            foreach (KeyValuePair<string, Dictionary<string, Dictionary<string, string>>> pair in values)
            {
                if (!Objects.TryGetValue(pair.Key, out RecordedObject old) || old.State == null) continue;
                var merged = new Dictionary<string, Dictionary<string, string>>(old.Values, StringComparer.Ordinal);
                foreach (KeyValuePair<string, Dictionary<string, string>> component in pair.Value)
                {
                    if (!merged.TryGetValue(component.Key, out Dictionary<string, string> paths)) continue;
                    paths = new Dictionary<string, string>(paths, StringComparer.Ordinal);
                    foreach (KeyValuePair<string, string> value in component.Value) paths[value.Key] = value.Value;
                    merged[component.Key] = paths;
                }
                copy.Objects[pair.Key] = new RecordedObject { State = old.State, Values = merged };
            }
            return copy;
        }

        [Serializable] private sealed class ValuesView { public ValuesEntryView[] objects; }
        [Serializable] private sealed class ValuesEntryView
        {
            public string objectId;
            public string change;
            public ValuesPropertyView[] properties;
            public string[] componentsAdded;
            public string[] componentsRemoved;
        }
        [Serializable] private sealed class ValuesPropertyView { public string component; public string path; public string before; public string after; }
    }

    /// <summary>Where a jump's state came from: the checkpoint (or the state cached from the last jump) at
    /// <see cref="CheckpointStep"/>, plus <see cref="DiffsApplied"/> steps.</summary>
    public readonly struct JumpInfo
    {
        public readonly int CheckpointStep;
        public readonly int DiffsApplied;
        public JumpInfo(int checkpointStep, int diffsApplied) { CheckpointStep = checkpointStep; DiffsApplied = diffsApplied; }
    }

    /// <summary>Compresses checkpoints: <see cref="EngineCheckpointCodec"/> (the engine's zstd) by default; the .hindsight
    /// file and old journals use <see cref="ZlibCheckpointCodec"/>, the engine's codec 1 blob written in C#.</summary>
    public interface ICheckpointCodec
    {
        byte[] Compress(byte[] raw);
        /// <summary><see cref="InvalidDataException"/> when the blob is damaged or doesn't hold <paramref name="rawLength"/> bytes.</summary>
        byte[] Decompress(byte[] blob, int rawLength);
    }

    /// <summary>The engine's blob for codec 1 (zlib, fast level): the id byte 1, then a zlib stream (RFC 1950), so
    /// the engine's decompress reads it once the ABI has one.</summary>
    public sealed class ZlibCheckpointCodec : ICheckpointCodec
    {
        public const byte Id = 1;
        private readonly System.IO.Compression.CompressionLevel level;

        /// <summary>Fastest for checkpoints on the main thread; the .hindsight file packs with Optimal (#198).</summary>
        public ZlibCheckpointCodec(System.IO.Compression.CompressionLevel level = System.IO.Compression.CompressionLevel.Fastest) => this.level = level;

        public byte[] Compress(byte[] raw)
        {
            var stream = new MemoryStream(raw.Length / 4 + 16);
            stream.WriteByte(Id);
            stream.WriteByte(0x78);
            stream.WriteByte(0x01);
            using (var deflate = new DeflateStream(stream, level, true)) deflate.Write(raw, 0, raw.Length);
            uint adler = Adler32(raw, raw.Length);
            stream.WriteByte((byte)(adler >> 24));
            stream.WriteByte((byte)(adler >> 16));
            stream.WriteByte((byte)(adler >> 8));
            stream.WriteByte((byte)adler);
            return stream.ToArray();
        }

        /// <summary>The most a blob unpacks to; deflate packs at most about 1032:1, checked too.</summary>
        public const int MostRaw = 256 << 20;

        public byte[] Decompress(byte[] blob, int rawLength)
        {
            if (blob == null || blob.Length < 7 || blob[0] != Id || (blob[1] & 0x0F) != 8 || ((blob[1] << 8) | blob[2]) % 31 != 0)
                throw new InvalidDataException("not a codec 1 (zlib) blob");
            if (rawLength < 0 || rawLength > MostRaw || rawLength > (long)blob.Length * 1032 + 64)
                throw new InvalidDataException("the blob claims an impossible size (" + rawLength + " bytes from " + blob.Length + ")");
            var raw = new byte[rawLength + 1]; // one more, to see a stream longer than told
            int read = 0;
            try
            {
                using (var deflate = new DeflateStream(new MemoryStream(blob, 3, blob.Length - 7, false), CompressionMode.Decompress))
                    for (int n; read < raw.Length && (n = deflate.Read(raw, read, raw.Length - read)) > 0;) read += n;
            }
            catch (Exception e) when (!(e is InvalidDataException)) { throw new InvalidDataException("the zlib stream is damaged: " + e.Message, e); }
            int t = blob.Length - 4;
            uint stored = (uint)(blob[t] << 24 | blob[t + 1] << 16 | blob[t + 2] << 8 | blob[t + 3]);
            if (read != rawLength || Adler32(raw, rawLength) != stored) throw new InvalidDataException("the zlib stream is damaged (length or Adler-32)");
            Array.Resize(ref raw, rawLength);
            return raw;
        }

        private static uint Adler32(byte[] data, int length)
        {
            uint a = 1, b = 0;
            for (int i = 0; i < length;)
            {
                for (int end = Math.Min(length, i + 5552); i < end; i++) { a += data[i]; b += a; }
                a %= 65521; b %= 65521;
            }
            return b << 16 | a;
        }
    }

    /// <summary>Checkpoints through the engine's own codecs (#199, U030), zstd by default. It reads every engine blob,
    /// so the codec 1 (zlib) checkpoints written before stay readable.</summary>
    public sealed class EngineCheckpointCodec : ICheckpointCodec
    {
        private readonly string name;

        public EngineCheckpointCodec(string name = "zstd") => this.name = name;

        public byte[] Compress(byte[] raw) => HindsightEngine.Compress(raw, name);

        public byte[] Decompress(byte[] blob, int rawLength)
        {
            if (rawLength < 0 || rawLength > ZlibCheckpointCodec.MostRaw)
                throw new InvalidDataException("the blob claims an impossible size (" + rawLength + " bytes)");
            try { return HindsightEngine.Decompress(blob, rawLength); }
            catch (ArgumentException e) { throw new InvalidDataException("the checkpoint blob is empty", e); }
        }
    }

    /// <summary>A step writer that also keeps checkpoints: told the whole scene when capture adopts it, and when it is saved.</summary>
    public interface ISceneCheckpointWriter
    {
        /// <summary>The scene as it is now. With <paramref name="catchUp"/> (capture adopting it) a difference from the
        /// recorded state at its position becomes one step of that name (#269); without, the state replaces it there. The
        /// <paramref name="leftOut"/> objects (#271) never enter that step: when only they changed, the state replaces it.</summary>
        void Baseline(string sceneId, SceneState state, string catchUp = null, ICollection<string> leftOut = null);
        /// <summary>The scene was saved, or (<paramref name="opened"/>) opened as its file holds it: only the position is noted then.</summary>
        /// <paramref name="file"/> is the scene file's fingerprint (#199, U032), kept with the saved step for <see cref="Reopened"/>.
        void Saved(string sceneId, bool opened = false, string file = null);
        /// <summary>The scene opened as its file was when last saved or opened (#199, U032): when <paramref name="file"/>, its
        /// fingerprint, is the one kept with the saved step, the scene is the state there (the position moves to it), returned
        /// (shared: don't change it), so capture adopts it without reading the whole scene. Null when the file changed, none was
        /// kept or the state can't be built.</summary>
        SceneState Reopened(string sceneId, string file);
    }

    /// <summary>Full checkpoints every <see cref="CheckpointEvery"/> steps and on save, kept in the engine journal as
    /// META records beside the STEP records (the diffs). <see cref="StateAt"/> is a jump: the nearest undamaged checkpoint
    /// at or before the step, then its diffs.</summary>
    public sealed partial class EngineStepWriter : ISceneCheckpointWriter
    {
        /// <summary>Tuned by CheckpointTests.BudgetsOnFiveThousandObjects (unity/README.md, "Checkpoints").</summary>
        public const int DefaultCheckpointEvery = 100;
        public static int CheckpointEvery = DefaultCheckpointEvery;
        public static ICheckpointCodec Codec = new EngineCheckpointCodec();
        private const byte MetaRecord = 6;
        private const string CheckpointKind = "checkpoint";
        private const string BranchKind = "branch";
        private const string CursorKind = "cursor";
        private const string AliasKind = "alias";
        private const string SavedKind = "saved";
        private const string WholeKind = "whole";
        private const string MainBranch = JournalStepWriter.BranchId;
        private readonly Dictionary<string, SceneHistory> scenes = new Dictionary<string, SceneHistory>(StringComparer.Ordinal);
        private readonly Dictionary<string, string> aliases = new Dictionary<string, string>(StringComparer.Ordinal);

        private sealed class Checkpoint
        {
            public int Step;
            public byte[] Blob;
            public long Crc;
            public int Raw;
            public bool Damaged;
            public bool InFile;                  // held by the scene's .hindsight file, not the journal (#198)
        }

        /// <summary>One line of history (#197): its steps from the first, sharing the payloads of the branch it left.</summary>
        private sealed class Branch
        {
            public string Id;
            public string From;                  // the branch it left, at step At (null for the main branch)
            public int At;
            public readonly List<byte[]> Steps = new List<byte[]>();
            public readonly List<string> Metas = new List<string>();      // each step's meta JSON, as the timeline reads it
            public readonly List<Checkpoint> Checkpoints = new List<Checkpoint>(); // by step
        }

        private sealed class SceneHistory
        {
            public readonly Dictionary<string, Branch> Branches = new Dictionary<string, Branch>(StringComparer.Ordinal);
            public Branch Active;
            public int Cursor = -1;              // the step the scene is at after a jump; -1: the active branch's last
            public List<byte[]> Steps => Active.Steps;
            public List<string> Metas => Active.Metas;
            public List<Checkpoint> Checkpoints => Active.Checkpoints;
            public int Position => Cursor < 0 ? Steps.Count : Cursor;
            public HashSet<Guid> FileIds;        // the steps the scene's .hindsight file held when it was read (#198)
            public int FileSteps;                // the main branch's first steps are the file's, not the journal's
            public bool FileDamaged;             // the file could not be read: never overwritten
            public bool Whole;                   // the journal holds every branch in full: the file is still the one of the scene saved over
            public Branch Replaced;              // that file's line, while the journal is being read
            public SceneState Current;           // the state after the last step, when checkpoints are kept
            public SceneState Cached;            // the last jump's state, at CachedAt
            public int CachedAt = -1;
            public Checkpoint DecodedFrom;       // the last checkpoint decoded, kept for jumps back inside its span
            public SceneState Decoded;
            public string SavedBranch;           // where the scene's file is: the step it was last saved or opened at
            public int SavedStep = -1;
            public string SavedFile;             // the fingerprint of the scene file that holds the state at the saved step
        }

        [Serializable]
        private sealed class CheckpointHeader
        {
            public string kind;
            public string scene;
            public string branch;
            public string from;
            public string id;
            public int step;
            public long crc;
            public int raw;
            public string file;
        }

        /// <summary>The state the scene is at now: at the branch's last step the recorder's own (no decode), else a jump's.</summary>
        public SceneState StateNow(string sceneId)
        {
            SceneHistory h = History(sceneId);
            if (h.Position == h.Steps.Count && h.Current != null) return h.Current.Clone();
            return StateAt(sceneId, h.Position, out _);
        }

        /// <summary>The step the scene is at: the active branch's last, or where the last jump went.</summary>
        public int Position(string sceneId) => History(sceneId).Position;

        public string BranchOf(string sceneId) => History(sceneId).Active.Id;

        /// <summary>The active branch when it holds the step before position <paramref name="step"/> of
        /// <paramref name="branch"/> too, else that branch (#522).</summary>
        public string LineOf(string sceneId, string branch, int step)
        {
            SceneHistory h = History(sceneId);
            if (branch == null || !h.Branches.TryGetValue(branch, out Branch b) || step > b.Steps.Count) return h.Active.Id;
            return step < 1 || step <= h.Steps.Count && ReferenceEquals(h.Steps[step - 1], b.Steps[step - 1]) ? h.Active.Id : branch;
        }

        /// <summary>Every branch of the scene, oldest first. A branch is never deleted.</summary>
        public List<string> BranchesOf(string sceneId)
            => new List<string>(History(sceneId).Branches.Keys);

        public int StepCount(string sceneId, string branch)
            => History(sceneId).Branches.TryGetValue(branch ?? MainBranch, out Branch b) ? b.Steps.Count : 0;

        /// <summary>A jump (#179): the scene is now at <paramref name="step"/> of <paramref name="branch"/>. Kept in the
        /// journal, so the position survives a domain reload and reopening the project.</summary>
        public void MoveCursor(string sceneId, string branch, int step, bool undo = false)
        {
            SceneHistory h = History(sceneId);
            // Unity's Undo and Redo leave what no step holds in the scene: the steps on the way name it. One too many costs a checkpoint, one too few a wrong place (#858).
            if (undo) HindsightSceneCapture.Refuse(sceneId, ObjectsBetween(sceneId, h.Active.Id, h.Position, branch, step, true));
            if (!h.Branches.TryGetValue(branch ?? MainBranch, out Branch b)) throw new ArgumentException("Hindsight has no branch " + branch + " of " + sceneId + ".");
            Switch(h, b);
            step = Math.Max(0, Math.Min(step, h.Steps.Count));
            h.Cursor = step == h.Steps.Count ? -1 : step;
            WriteMeta(new CheckpointHeader { kind = CursorKind, scene = sceneId, branch = b.Id, step = step }, new byte[0]);
        }

        /// <summary>An object a jump made again got its own ID when its scene was saved: from now on, and after reopening
        /// the journal in a new editor session, that ID names <paramref name="historyId"/> (#179).</summary>
        public void Alias(string sceneId, string objectId, string historyId)
        {
            if (string.IsNullOrEmpty(objectId) || (AliasOf(objectId) ?? objectId) == historyId) return;
            aliases[objectId] = historyId;
            WriteMeta(new CheckpointHeader { kind = AliasKind, scene = sceneId, from = objectId, id = historyId }, new byte[0]);
        }

        /// <summary>The history ID an object's own ID stands for, or null.</summary>
        public string AliasOf(string objectId) => objectId != null && aliases.TryGetValue(objectId, out string id) ? id : null;

        /// <summary><see cref="StateAt(string, int, out JumpInfo)"/> on any branch, leaving the active one as it is.</summary>
        public SceneState StateAt(string sceneId, string branch, int step, out JumpInfo info)
        {
            SceneHistory h = History(sceneId);
            if (branch == null || branch == h.Active.Id) return StateAt(sceneId, step, out info);
            if (!h.Branches.TryGetValue(branch, out Branch b)) throw new ArgumentException("Hindsight has no branch " + branch + " of " + sceneId + ".");
            Branch was = h.Active;
            SceneState current = h.Current, cached = h.Cached;
            int cachedAt = h.CachedAt;
            Switch(h, b);
            try { return StateAt(sceneId, step, out info); }
            finally { Switch(h, was); h.Current = current; h.Cached = cached; h.CachedAt = cachedAt; }
        }

        /// <summary>The objects whose state can differ between two positions: those named by the steps after the
        /// branches part. A jump touches only these (#179), so a one-step jump applies one diff.</summary>
        public HashSet<string> ObjectsBetween(string sceneId, string branchA, int a, string branchB, int b, bool also = false)
        {
            SceneHistory h = History(sceneId);
            List<byte[]> sa = h.Branches[branchA ?? MainBranch].Steps, sb = h.Branches[branchB ?? MainBranch].Steps;
            a = Math.Max(0, Math.Min(a, sa.Count));
            b = Math.Max(0, Math.Min(b, sb.Count));
            int common = 0;
            for (int max = Math.Min(a, b); common < max && ReferenceEquals(sa[common], sb[common]); common++) { }
            var ids = new HashSet<string>(StringComparer.Ordinal);
            for (int s = common; s < a; s++) if (!also || SceneState.NamesMore(sa[s])) ids.UnionWith(SceneState.ObjectIds(sa[s]));
            for (int s = common; s < b; s++) if (!also || SceneState.NamesMore(sb[s])) ids.UnionWith(SceneState.ObjectIds(sb[s]));
            return ids;
        }

        /// <summary>Each asset the steps between two positions name, at its version at <paramref name="b"/> of
        /// <paramref name="branchB"/> (#187): a jump writes these, as it writes the objects <see cref="ObjectsBetween"/>
        /// names. guid -> the change whose after is that version ("" when not known: the asset stays as it is).</summary>
        public Dictionary<string, AssetChange> AssetsBetween(string sceneId, string branchA, int a, string branchB, int b)
        {
            SceneHistory h = History(sceneId);
            List<byte[]> sa = h.Branches[branchA ?? MainBranch].Steps, sb = h.Branches[branchB ?? MainBranch].Steps;
            a = Math.Max(0, Math.Min(a, sa.Count));
            b = Math.Max(0, Math.Min(b, sb.Count));
            int common = 0;
            for (int max = Math.Min(a, b); common < max && ReferenceEquals(sa[common], sb[common]); common++) { }
            var versions = new Dictionary<string, AssetChange>(StringComparer.Ordinal);
            for (int s = a - 1; s >= common; s--)
            {
                AssetChange[] assets = AssetsOf(sa[s]);
                for (int i = assets.Length - 1; i >= 0; i--)
                    if (!string.IsNullOrEmpty(assets[i]?.guid))
                        versions[assets[i].guid] = new AssetChange { guid = assets[i].guid, path = assets[i].path, after = assets[i].before ?? "", metaAfter = assets[i].metaBefore ?? "" };
            }
            for (int s = common; s < b; s++)
                foreach (AssetChange asset in AssetsOf(sb[s]))
                    if (!string.IsNullOrEmpty(asset?.guid)) versions[asset.guid] = asset;
            return versions;
        }

        /// <summary>What the scene held where a jump back from <paramref name="a"/> ends (#187), as the preview and Unity's
        /// Undo have it: the values the steps walked back over found, the earliest step's winning. The state there can lack
        /// them or differ: a value a package set without Undo is never a step of its own (Splines fills a spline's tangent
        /// modes when it measures it), so only the next step that changed it knows it. Values the steps forward to
        /// <paramref name="b"/> set, values not known ("") and objects whose components changed on the way are left out.</summary>
        public Dictionary<string, Dictionary<string, Dictionary<string, string>>> ValuesWalkedBack(string sceneId, string branchA, int a, string branchB, int b)
        {
            SceneHistory h = History(sceneId);
            List<byte[]> sa = h.Branches[branchA ?? MainBranch].Steps, sb = h.Branches[branchB ?? MainBranch].Steps;
            a = Math.Max(0, Math.Min(a, sa.Count));
            b = Math.Max(0, Math.Min(b, sb.Count));
            int common = 0;
            for (int max = Math.Min(a, b); common < max && ReferenceEquals(sa[common], sb[common]); common++) { }
            var back = new Dictionary<string, Dictionary<string, Dictionary<string, string>>>(StringComparer.Ordinal);
            if (common == a) return back;
            var forward = new Dictionary<string, Dictionary<string, Dictionary<string, string>>>(StringComparer.Ordinal);
            var structural = new HashSet<string>(StringComparer.Ordinal);
            for (int s = a - 1; s >= common; s--) SceneState.ValuesOf(sa[s], true, back, structural);
            for (int s = common; s < b; s++) SceneState.ValuesOf(sb[s], false, forward, structural);
            foreach (string id in structural) back.Remove(id);
            foreach (KeyValuePair<string, Dictionary<string, Dictionary<string, string>>> pair in back)
                foreach (KeyValuePair<string, Dictionary<string, string>> component in pair.Value)
                {
                    forward.TryGetValue(pair.Key, out Dictionary<string, Dictionary<string, string>> set);
                    Dictionary<string, string> setPaths = null;
                    set?.TryGetValue(component.Key, out setPaths);
                    foreach (string path in new List<string>(component.Value.Keys))
                        if ((component.Value[path].Length == 0 && !WasThere(component.Value, path)) || (setPaths != null && setPaths.ContainsKey(path))) component.Value.Remove(path);
                }
            return back;
        }

        /// <summary>An element below every known size of the arrays it is in was there: its "" is an empty text, not a value nobody knows (#822).</summary>
        internal static bool WasThere(Dictionary<string, string> values, string path)
        {
            bool there = false;
            foreach (System.Text.RegularExpressions.Match m in System.Text.RegularExpressions.Regex.Matches(path, @"\.Array\.data\[(\d+)\]"))
                if (values.TryGetValue(path.Substring(0, m.Index) + ".Array.size", out string size) && !(there = int.TryParse(size, out int had) && int.TryParse(m.Groups[1].Value, out int at) && at < had)) return false;
            return there;
        }

        [Serializable] private sealed class AssetsView { public AssetChange[] assets; }

        /// <summary>Every asset change in the project's histories, also in the files of scenes not opened yet. Those are read
        /// off the main thread: fifty of them take half a second and more.</summary>
        internal Task<List<AssetChange>> AllAssets()
        {
            var payloads = new List<byte[]>(Payloads());
            string project = Path.GetDirectoryName(Application.dataPath);
            return Task.Run(() =>
            {
                var files = new List<string>();
                try { files = HindsightData.Files(project); }
                catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { } // a folder went or can't be read: asked about
                foreach (string file in files)
                {
                    if (!file.EndsWith("." + HindsightFile.Extension, StringComparison.OrdinalIgnoreCase)) continue;
                    try { payloads.AddRange(HindsightFile.Read(file).Steps); }
                    catch (Exception e) when (e is IOException || e is InvalidDataException || e is UnauthorizedAccessException) { } // said when its scene opens; its versions are asked about
                }
                var found = new List<AssetChange>();
                foreach (byte[] payload in payloads)
                    foreach (AssetChange asset in AssetsOf(payload))
                        if (!string.IsNullOrEmpty(asset?.guid)) found.Add(asset);
                return found;
            });
        }

        private static AssetChange[] AssetsOf(byte[] payload)
        {
            if (payload.Length == 0) return new AssetChange[0];
            try { return HindsightJson.FromJson<AssetsView>(Encoding.UTF8.GetString(payload))?.assets ?? new AssetChange[0]; }
            catch (ArgumentException) { return new AssetChange[0]; } // a damaged step names no asset
        }

        /// <summary>The branch the next step goes on. Editing after a jump back starts a new branch at the cursor; the
        /// later steps stay on the branch they were on and can be restored (#197).</summary>
        private string Advance(string sceneId)
        {
            SceneHistory h = History(sceneId);
            if (h.Cursor >= 0 && h.Cursor < h.Steps.Count)
            {
                Settle(); // the fork copies the checkpoints made so far
                int at = h.Cursor;
                SceneState state = h.Checkpoints.Count > 0 ? StateAt(sceneId, at, out _).Clone() : null;
                var b = new Branch { Id = Guid.NewGuid().ToString("N").Substring(0, 12) };
                Fork(h.Active, b, at);
                WriteMeta(new CheckpointHeader { kind = BranchKind, scene = sceneId, branch = b.Id, from = h.Active.Id, step = at }, new byte[0]);
                h.Branches[b.Id] = b;
                Switch(h, b);
                h.Current = state;
            }
            h.Cursor = -1;
            return h.Active.Id;
        }

        /// <summary><paramref name="b"/> becomes the first <paramref name="at"/> steps of <paramref name="from"/>, sharing its payloads.</summary>
        private static void Fork(Branch from, Branch b, int at)
        {
            b.From = from.Id;
            b.At = at;
            b.Steps.Clear();
            b.Steps.AddRange(from.Steps.GetRange(0, at));
            b.Metas.Clear();
            b.Metas.AddRange(from.Metas.GetRange(0, Math.Min(at, from.Metas.Count)));
            b.Checkpoints.Clear();
            b.Checkpoints.AddRange(from.Checkpoints.FindAll(c => c.Step <= at));
        }

        private static void Switch(SceneHistory h, Branch b)
        {
            if (ReferenceEquals(h.Active, b)) return;
            h.Active = b;
            h.Current = null;
            h.Cached = null;
            h.CachedAt = -1;
        }

        private static Branch BranchNamed(SceneHistory h, string id)
        {
            id = string.IsNullOrEmpty(id) ? MainBranch : id;
            if (!h.Branches.TryGetValue(id, out Branch b)) h.Branches[id] = b = new Branch { Id = id };
            return b;
        }

        private static void AddCheckpoint(List<Checkpoint> list, Checkpoint checkpoint)
            => list.Insert(list.FindLastIndex(c => c.Step <= checkpoint.Step) + 1, checkpoint);

        private void WriteMeta(CheckpointHeader header, byte[] payload)
        {
            journal.Append(MetaRecord, Encoding.UTF8.GetBytes(JsonUtility.ToJson(header)), payload);
            journal.Flush(false);
        }

        public int StepCount(string sceneId) => History(sceneId).Steps.Count;

        /// <summary>True when any branch of the scene has a step.</summary>
        internal bool HasSteps(string sceneId)
        {
            foreach (Branch b in History(sceneId).Branches.Values) if (b.Steps.Count > 0) return true;
            return false;
        }

        public int[] CheckpointSteps(string sceneId)
        {
            Settle();
            return History(sceneId).Checkpoints.ConvertAll(c => c.Step).ToArray();
        }

        public void Baseline(string sceneId, SceneState state, string catchUp = null, ICollection<string> leftOut = null)
        {
            SceneHistory h = History(sceneId);
            // Closed without saving, then opened again: the scene is at the step its file was saved at again, and the
            // steps after it stay ahead of it (#225).
            if (IsSavedState(sceneId, h, state)) { MoveCursor(sceneId, h.SavedBranch, h.SavedStep); return; }
            // Changed while nothing recorded (#269): one step from the recorded state to this one, so going back over it
            // gives the recorded values. Only the journal is written; the scene stays as it is.
            if (catchUp != null && h.Checkpoints.Count > 0)
            {
                SceneState recorded;
                try { recorded = StateAt(sceneId, h.Position, out _); }
                catch (Exception e) when (e is InvalidDataException || e is InvalidOperationException) { recorded = null; } // adopted at the position, as before
                // The scene is the state recorded there: a checkpoint of it would only be hidden by compaction.
                if (recorded != null && recorded.Same(state))
                {
                    if (h.Position == h.Steps.Count) h.Current = state.Clone();
                    return;
                }
                // The versions before #661 recorded a text like "ref:0" as "null" or "missing": a step with nothing else in it is named for that.
                if (catchUp == HindsightSceneCapture.ChangesOutside && recorded != null
                    && recorded.Differences(state, int.MaxValue).TrueForAll(l => l.Contains(": null != ref:") || l.Contains(": missing != ref:"))) catchUp = "Text Put Right";
                SceneStep step = recorded?.StepTo(state, sceneId, catchUp, leftOut);
                if (step != null && step.Objects.Count > 0)
                {
                    try
                    {
                        Write(step);
                        h.Current = state.Clone();
                        WriteCheckpoint(sceneId, h, h.Current, h.Steps.Count);
                        return;
                    }
                    catch (ArgumentException e) // too big: said, and nothing is written (#545)
                    {
                        // Read twice after Play Mode: said once.
                        if (step.Written || !HindsightSceneCapture.refused.TryGetValue(sceneId, out HashSet<string> told) || !step.Objects.TrueForAll(change => told.Contains(change.ObjectId)))
                            HindsightSceneCapture.ReportCaptureError(e, "\"" + catchUp + "\"", step.Written);
                        HindsightSceneCapture.Refuse(sceneId, step.Objects.ConvertAll(change => change.ObjectId));
                        return;
                    }
                }
                // Only left-out objects changed: adopted at the position, as below.
            }
            // The adopted state replaces the one at the position: a jump's cached state there is out of date.
            h.Cached = null;
            h.CachedAt = -1;
            // Behind the branch's last step after a jump (#179): the scene is the state at the cursor.
            if (h.Position < h.Steps.Count) { WriteCheckpoint(sceneId, h, state.Clone(), h.Position); return; }
            h.Current = state.Clone();
            WriteCheckpoint(sceneId, h, h.Current, h.Steps.Count);
        }

        /// <summary>True when <paramref name="state"/> is the state at the step the scene was last saved or opened at, not
        /// the one at its position.</summary>
        private bool IsSavedState(string sceneId, SceneHistory h, SceneState state)
        {
            if (h.SavedStep < 0 || (h.SavedBranch == h.Active.Id && h.SavedStep == h.Position) || !h.Branches.ContainsKey(h.SavedBranch)) return false;
            Settle();
            if (h.Checkpoints.Count == 0) return false;
            try
            {
                return StateAt(sceneId, h.Position, out _).Differences(state, 1).Count > 0
                    && StateAt(sceneId, h.SavedBranch, h.SavedStep, out _).Differences(state, 1).Count == 0;
            }
            catch (Exception e) when (e is InvalidDataException || e is InvalidOperationException) { return false; } // adopted at the position, as before
        }

        public void Saved(string sceneId, bool opened = false, string file = null)
        {
            Settle();
            SceneHistory h = History(sceneId);
            if (HindsightSceneCapture.refused.ContainsKey(sceneId)) file = null; // the file holds a change no step has: opened again, it is compared
            bool moved = h.SavedBranch != h.Active.Id || h.SavedStep != h.Position || h.SavedFile != file;
            h.SavedFile = file;
            h.SavedBranch = h.Active.Id;
            h.SavedStep = h.Position;
            if (opened) // the file already holds what was saved: opening writes nothing to it
            {
                if (moved) WriteSaved(sceneId, h);
                return;
            }
            // shortcut: behind the last step after a jump, a save writes no checkpoint (reopening adopts one at the cursor).
            // The file is written either way (the review on #173: an early return here kept the history out of it).
            if (h.Position == h.Steps.Count && CurrentOf(sceneId, h) != null && h.Checkpoints[h.Checkpoints.Count - 1].Step != h.Steps.Count)
                WriteCheckpoint(sceneId, h, h.Current, h.Steps.Count);
            // Saving the file rewrites the scene's journal records, the saved position among them (when it isn't the file's end).
            bool written = false;
            try { written = SaveFile(sceneId, h); }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                Debug.LogWarning("Hindsight could not write the history file " + fileOf(sceneId) + " (" + e.Message + "). Every step is kept in " + JournalPath + " and goes into the file at the next save that can write it.");
            }
            if (!written && moved) WriteSaved(sceneId, h);
        }

        public SceneState Reopened(string sceneId, string file)
        {
            SceneHistory h = History(sceneId);
            if (file == null || h.SavedFile != file || h.SavedStep < 0 || h.SavedBranch == null || !h.Branches.TryGetValue(h.SavedBranch, out Branch b)
                || h.SavedStep > b.Steps.Count) return null;
            SceneState saved;
            try
            {
                saved = StateAt(sceneId, h.SavedBranch, h.SavedStep, out _);
                // Steps since that change nothing in it (scene events) leave the scene at the position, as Baseline does.
                if ((h.SavedBranch != h.Active.Id || h.SavedStep != h.Position) && StateAt(sceneId, h.Position, out _).Differences(saved, 1).Count > 0)
                    MoveCursor(sceneId, h.SavedBranch, h.SavedStep);
            }
            catch (Exception e) when (e is InvalidDataException || e is InvalidOperationException) { return null; }
            return saved;
        }

        private void WriteSaved(string sceneId, SceneHistory h)
            => WriteMeta(new CheckpointHeader { kind = SavedKind, scene = sceneId, branch = h.SavedBranch, step = h.SavedStep, file = h.SavedFile }, new byte[0]);

        /// <summary>For tests: flips a byte of the checkpoint at <paramref name="step"/>, as damage on the disk would.</summary>
        /// <summary>The self-check's (#274): the steps of the scene's checkpoints that are damaged (marked so, or their
        /// CRC-32 doesn't match), and how many checkpoints it has.</summary>
        public List<int> DamagedCheckpoints(string sceneId, out int count)
        {
            List<Checkpoint> checkpoints = History(sceneId).Checkpoints;
            count = checkpoints.Count;
            return checkpoints.FindAll(c => c.Damaged || HindsightEngine.Crc32(c.Blob) != (uint)c.Crc).ConvertAll(c => c.Step);
        }

        public void DamageCheckpoint(string sceneId, int step)
        {
            Settle();
            Checkpoint checkpoint = History(sceneId).Checkpoints.FindLast(c => c.Step == step);
            checkpoint.Blob[checkpoint.Blob.Length / 2] ^= 0x5A;
        }

        /// <summary>The scene as recorded after <paramref name="step"/> steps (0: as adopted): the nearest undamaged
        /// checkpoint at or before it (or the last jump's state, when nearer), then the steps after it. A damaged
        /// checkpoint is reported once and the one before it used. The state is shared: don't change it.</summary>
        public SceneState StateAt(string sceneId, int step, out JumpInfo info)
        {
            Settle(false); // a jump never waits for a checkpoint still packing: it starts from that one's snapshot (U031)
            SceneHistory h = History(sceneId);
            step = Math.Max(0, Math.Min(step, h.Steps.Count));
            PendingCheckpoint packing = null;
            foreach (PendingCheckpoint p in pending)
                if (p.Branch == h.Active && p.Checkpoint.Step <= step && (packing == null || p.Checkpoint.Step >= packing.Checkpoint.Step)) packing = p;
            if (h.Checkpoints.Count == 0 && packing == null)
                throw new InvalidOperationException("Hindsight has no checkpoint of the scene " + sceneId + ": it was recorded before checkpoints (#196) or not at all.");
            SceneState state = null;
            int from = 0;
            // A short step forward from the last jump beats decoding the checkpoint between (#179). Not over a step that also
            // names objects: only the checkpoint at that step has their values (#858).
            if (h.Cached != null && h.CachedAt <= step && step - h.CachedAt < Math.Max(1, CheckpointEvery)
                && !h.Steps.GetRange(h.CachedAt, step - h.CachedAt).Exists(SceneState.NamesMore)) { state = h.Cached.Clone(); from = h.CachedAt; }
            // A checkpoint still packing is the state at its step (a baseline's can differ from the steps before it), newer
            // than a settled one at the same step.
            if (state == null && packing != null && !h.Checkpoints.Exists(c => c.Step > packing.Checkpoint.Step && c.Step <= step && !c.Damaged))
            {
                if (h.Cached != null && h.CachedAt <= step && h.CachedAt >= packing.Checkpoint.Step) { state = h.Cached.Clone(); from = h.CachedAt; }
                else { state = packing.State.Clone(); from = packing.Checkpoint.Step; }
            }
            for (int i = h.Checkpoints.Count - 1; i >= 0 && state == null; i--)
            {
                Checkpoint checkpoint = h.Checkpoints[i];
                if (checkpoint.Step > step || checkpoint.Damaged) continue;
                if (h.Cached != null && h.CachedAt <= step && h.CachedAt >= checkpoint.Step) { state = h.Cached.Clone(); from = h.CachedAt; break; }
                if (ReferenceEquals(h.DecodedFrom, checkpoint)) { state = h.Decoded.Clone(); from = checkpoint.Step; break; }
                try
                {
                    if (HindsightEngine.Crc32(checkpoint.Blob) != (uint)checkpoint.Crc) throw new InvalidDataException("its CRC-32 does not match");
                    h.Decoded = SceneState.FromBytes(Codec.Decompress(checkpoint.Blob, checkpoint.Raw));
                    h.DecodedFrom = checkpoint;
                    state = h.Decoded.Clone();
                    from = checkpoint.Step;
                }
                catch (InvalidDataException e)
                {
                    checkpoint.Damaged = true;
                    Checkpoint previous = h.Checkpoints.FindLast(c => c.Step <= checkpoint.Step && !c.Damaged && !ReferenceEquals(c, checkpoint));
                    Debug.LogWarning("Hindsight: the checkpoint at step " + checkpoint.Step + " of " + sceneId + " is damaged (" + e.Message + "); "
                        + (previous != null ? "rebuilding from the checkpoint at step " + previous.Step + " instead." : "no earlier checkpoint is left."));
                }
            }
            if (state == null) throw new InvalidDataException("Hindsight has no undamaged checkpoint of " + sceneId + " at or before step " + step + ".");
            for (int s = from; s < step; s++) state.Apply(h.Steps[s]);
            h.Cached = state;
            h.CachedAt = step;
            info = new JumpInfo(from, step - from);
            return state;
        }

        private SceneHistory History(string sceneId)
        {
            if (!scenes.TryGetValue(sceneId ?? string.Empty, out SceneHistory h))
            {
                scenes[sceneId ?? string.Empty] = h = new SceneHistory();
                h.Active = BranchNamed(h, MainBranch);
                LoadFile(sceneId ?? string.Empty, h);
            }
            return h;
        }

        private SceneState CurrentOf(string sceneId, SceneHistory h)
        {
            if (h.Current == null && h.Checkpoints.Count == 0) Settle(); // the only checkpoint may still be packing
            return h.Current ?? (h.Checkpoints.Count > 0 ? h.Current = StateAt(sceneId, h.Steps.Count, out _).Clone() : null);
        }

        /// <summary>A step written: kept for jumps, applied to the current state, and every N steps a checkpoint.</summary>
        private void Track(string sceneId, byte[] payload, SceneStep step = null)
        {
            SceneHistory h = History(sceneId);
            SceneState current = CurrentOf(sceneId, h);
            h.Steps.Add(payload);
            if (current == null) return;
            if (step != null && step.Scene == null) current.Apply(step); // U035: the step is in hand, so its JSON is not parsed again
            else current.Apply(payload);
            if (h.Steps.Count % Math.Max(1, CheckpointEvery) == 0) WriteCheckpoint(sceneId, h, current, h.Steps.Count);
        }

        /// <summary>A checkpoint of <paramref name="state"/>, packed and compressed on a worker (#199, U020): the main
        /// thread only takes a snapshot (states are copy-on-write). <see cref="Settle"/> puts it into the journal.</summary>
        private void WriteCheckpoint(string sceneId, SceneHistory h, SceneState state, int step)
        {
            SceneState snapshot = state.Clone();
            ICheckpointCodec codec = Codec;
            var checkpoint = new Checkpoint { Step = step };
            pending.Add(new PendingCheckpoint
            {
                Scene = sceneId, Branch = h.Active, Checkpoint = checkpoint, State = snapshot,
                Work = System.Threading.Tasks.Task.Run(() =>
                {
                    byte[] raw = snapshot.ToBytes();
                    checkpoint.Blob = codec.Compress(raw);
                    checkpoint.Raw = raw.Length;
                    checkpoint.Crc = HindsightEngine.Crc32(checkpoint.Blob);
                })
            });
        }

        private sealed class PendingCheckpoint
        {
            public string Scene;
            public Branch Branch;
            public Checkpoint Checkpoint;
            public SceneState State;             // the snapshot being packed: jumps start from it meanwhile
            public System.Threading.Tasks.Task Work;
        }

        private readonly List<PendingCheckpoint> pending = new List<PendingCheckpoint>();

        /// <summary>Writes the checkpoints packed so far to the journal and their branches, in the order they were made;
        /// waits for the rest unless <paramref name="wait"/> is false. Everything that reads checkpoints settles first.</summary>
        private void Settle(bool wait = true)
        {
            while (pending.Count > 0)
            {
                PendingCheckpoint p = pending[0];
                if (!wait && !p.Work.IsCompleted) return;
                pending.RemoveAt(0);
                try { p.Work.Wait(); }
                catch (AggregateException e)
                {
                    Debug.LogWarning("Hindsight could not write the checkpoint at step " + p.Checkpoint.Step + " of " + p.Scene + " (" + e.InnerException?.Message + "); jumps there start from the one before it.");
                    continue;
                }
                Checkpoint c = p.Checkpoint;
                WriteMeta(new CheckpointHeader { kind = CheckpointKind, scene = p.Scene, branch = p.Branch.Id, step = c.Step, crc = c.Crc, raw = c.Raw }, c.Blob);
                AddCheckpoint(p.Branch.Checkpoints, c);
            }
        }

        /// <summary>Rebuilds the step and checkpoint index from the journal's records (opening a journal written before).</summary>
        private void Index(List<EngineRecord> records)
        {
            foreach (EngineRecord record in records)
            {
                if (record.Type == EngineJournal.StepRecord)
                {
                    string json = Encoding.UTF8.GetString(record.Header);
                    HistoryRecord step;
                    // A step whose metadata is damaged names no scene: it is left out here, and ReadBack reports it.
                    try { step = Meta.ToRecord(json, record.Payload); }
                    catch (InvalidDataException) { continue; }
                    SceneHistory h = History(step.SceneId);
                    if (h.FileIds != null && h.FileIds.Contains(step.Id)) continue; // saved into the file before a crash trimmed the journal
                    Branch b = BranchNamed(h, step.BranchId);
                    b.Steps.Add(record.Payload);
                    b.Metas.Add(json);
                    Switch(h, b);
                    h.Cursor = -1;
                }
                else if (record.Type == MetaRecord)
                {
                    CheckpointHeader header = null;
                    try { header = HindsightJson.FromJson<CheckpointHeader>(Encoding.UTF8.GetString(record.Header)); }
                    catch (ArgumentException) { }
                    if (header == null || header.step < 0) continue;
                    if (header.kind == AliasKind) { if (!string.IsNullOrEmpty(header.from) && !string.IsNullOrEmpty(header.id)) aliases[header.from] = header.id; continue; }
                    SceneHistory h = History(header.scene);
                    if (header.kind == WholeKind)
                    {
                        if (h.FileSteps > 0) h.Replaced = h.Branches[MainBranch];
                        h.Branches.Clear();
                        h.Active = BranchNamed(h, MainBranch);
                        h.FileSteps = 0;
                        h.FileIds = null;
                        h.SavedStep = -1;
                        h.Whole = true;
                    }
                    else if (header.kind == CheckpointKind)
                    {
                        Branch b = BranchNamed(h, header.branch);
                        AddCheckpoint(b.Checkpoints, new Checkpoint { Step = Math.Min(header.step, b.Steps.Count), Blob = record.Payload, Crc = header.crc, Raw = header.raw });
                    }
                    else if (header.kind == BranchKind && !string.IsNullOrEmpty(header.branch))
                    {
                        Branch from = BranchNamed(h, header.from), b = BranchNamed(h, header.branch);
                        Fork(from, b, Math.Max(0, Math.Min(header.step, from.Steps.Count)));
                        Switch(h, b);
                        h.Cursor = -1;
                    }
                    else if (header.kind == SavedKind) { h.SavedBranch = header.branch ?? MainBranch; h.SavedStep = header.step; h.SavedFile = header.file; }
                    else if (header.kind == CursorKind && h.Branches.TryGetValue(header.branch ?? MainBranch, out Branch at))
                    {
                        Switch(h, at);
                        int step = Math.Max(0, Math.Min(header.step, at.Steps.Count));
                        h.Cursor = step == at.Steps.Count ? -1 : step;
                    }
                }
            }
            foreach (SceneHistory h in scenes.Values) KeepReplaced(h);
        }
    }

    /// <summary>A scene rebuilt from a <see cref="SceneState"/>: real objects, components and values. In a preview scene
    /// (#196) the first sync builds everything and later ones touch only the objects whose state differs. Restoring into
    /// a loaded scene (#179, #197) starts from the state it holds, touches only the objects it is told to, and puts every
    /// change on the current Undo group.</summary>
    public sealed class SceneRebuild : IDisposable
    {
        private readonly Dictionary<string, GameObject> objects = new Dictionary<string, GameObject>(StringComparer.Ordinal);
        private readonly Dictionary<SessionId, string> ids = new Dictionary<SessionId, string>();
        private SceneState built = new SceneState();
        private readonly bool live;
        private readonly Func<string, GameObject> findLive;
        private readonly Func<GameObject, string> idOfLive;
        private readonly Action<string, GameObject> made;

        public Scene Scene { get; }
        /// <summary>The name of the Undo steps a restore makes.</summary>
        public string UndoName = "Hindsight jump";

        public SceneRebuild() => Scene = EditorSceneManager.NewPreviewScene();

        /// <summary>Restores into <paramref name="scene"/>, which holds <paramref name="current"/>: objects are found and named
        /// by history ID through <paramref name="find"/> and <paramref name="idOf"/>, and each one made is told to <paramref name="made"/>.</summary>
        public SceneRebuild(Scene scene, SceneState current, Func<string, GameObject> find, Func<GameObject, string> idOf, Action<string, GameObject> made)
        {
            Scene = scene;
            built = current;
            live = true;
            findLive = find;
            idOfLive = idOf;
            this.made = made;
        }

        /// <summary>The history ID of a rebuilt object (empty for any other).</summary>
        public string IdOf(GameObject gameObject)
        {
            if (gameObject == null) return string.Empty;
            if (live) return idOfLive(gameObject);
            return ids.TryGetValue(SessionId.Of(gameObject), out string id) ? id : string.Empty;
        }

        public GameObject Find(string objectId)
        {
            if (objectId == null) return null;
            if (live) return findLive(objectId);
            return objects.TryGetValue(objectId, out GameObject gameObject) ? gameObject : null;
        }

        /// <summary>Makes the scene <paramref name="target"/>. With <paramref name="touched"/>, only those objects (and their
        /// parents' child order) are looked at: the others are the same in both states.</summary>
        public void SyncTo(SceneState target, ICollection<string> touched = null)
        {
            var changed = new List<KeyValuePair<string, RecordedObject>>();
            var fresh = new HashSet<string>(StringComparer.Ordinal);
            var moved = new HashSet<string>(StringComparer.Ordinal); // parents whose children may be in another order
            RecordedObject Old(string id) => !fresh.Contains(id) && built.Objects.TryGetValue(id, out RecordedObject o) ? o : null;
            foreach (string id in touched ?? (ICollection<string>)target.Objects.Keys)
            {
                if (id == HindsightSceneCapture.SceneSettingsId || !target.Objects.TryGetValue(id, out RecordedObject wanted) || wanted.State == null) continue;
                RecordedObject old = Old(id);
                // Same leaves an object's place out: a step that only changed the order still has it put back below (#522).
                moved.Add(wanted.State.parentId ?? string.Empty);
                // A decoded checkpoint has new objects throughout: compare their contents before touching the scene.
                if (old != null && Find(id) != null && (ReferenceEquals(old, wanted) || Same(old, wanted))) continue;
                if (Find(id) == null)
                {
                    var gameObject = new GameObject(wanted.State.name);
                    SceneManager.MoveGameObjectToScene(gameObject, Scene);
                    if (live)
                    {
                        Undo.RegisterCreatedObjectUndo(gameObject, UndoName);
                        made(id, gameObject);
                    }
                    else
                    {
                        objects[id] = gameObject;
                        ids[SessionId.Of(gameObject)] = id;
                    }
                    fresh.Add(id);
                }
                changed.Add(new KeyValuePair<string, RecordedObject>(id, wanted));
            }
            GameObject ParentOf(SceneObjectState state) => Find(state.parentId) ?? (live ? HindsightSceneCapture.FindUnrecorded(state.parentId, Scene) : null);
            void SetParent(Transform child, Transform to)
            {
                if (live) Undo.SetTransformParent(child, to, UndoName);
                else child.SetParent(to, false);
            }
            // object ID -> the keys of its components made again: only theirs are written whole (#187)
            var remade = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
            foreach (KeyValuePair<string, RecordedObject> pair in changed)
            {
                RecordedObject old = Old(pair.Key);
                GameObject gameObject = Find(pair.Key);
                HashSet<string> keys = SyncComponents(gameObject, old != null ? old.State.componentTypes : null, pair.Value.State.componentTypes);
                if (keys != null) remade[pair.Key] = keys;
                GameObject parent = ParentOf(pair.Value.State);
                Transform parentTransform = parent != null ? parent.transform : null;
                if (gameObject.transform.parent != parentTransform)
                {
                    // Unity refuses a parent that is still below the object: every link that changes is cut first (#366).
                    if (parentTransform != null && parentTransform.IsChildOf(gameObject.transform))
                        foreach (KeyValuePair<string, RecordedObject> other in changed)
                        {
                            GameObject child = Find(other.Key), its = ParentOf(other.Value.State);
                            if (child.transform.parent != null && child.transform.parent != (its != null ? its.transform : null)) SetParent(child.transform, null);
                        }
                    SetParent(gameObject.transform, parentTransform);
                }
                if (old != null) moved.Add(old.State.parentId ?? string.Empty);
            }
            var gone = new List<string>();
            foreach (string id in touched ?? (ICollection<string>)built.Objects.Keys)
                if (id != HindsightSceneCapture.SceneSettingsId && !target.Objects.ContainsKey(id)) gone.Add(id);
            foreach (string id in gone)
            {
                GameObject gameObject = Find(id);
                if (built.Objects.TryGetValue(id, out RecordedObject old) && old.State != null) moved.Add(old.State.parentId ?? string.Empty);
                if (gameObject != null)
                {
                    if (live) Undo.DestroyObjectImmediate(gameObject);
                    else { ids.Remove(SessionId.Of(gameObject)); UnityEngine.Object.DestroyImmediate(gameObject); }
                }
                objects.Remove(id);
            }
            // Only what differs is recorded for Undo, in one call, and written (#179): Unity's own bookkeeping is the cost.
            var renames = new bool[changed.Count];
            var activates = new bool[changed.Count];
            var moves = new bool[changed.Count];
            var record = new List<UnityEngine.Object>();
            for (int i = 0; i < changed.Count; i++)
            {
                GameObject gameObject = Find(changed[i].Key);
                SceneObjectState state = changed[i].Value.State;
                Transform transform = gameObject.transform;
                renames[i] = gameObject.name != state.name;
                activates[i] = gameObject.activeSelf != state.active;
                moves[i] = !transform.localPosition.Equals(state.localPosition) || !transform.localRotation.Equals(state.localRotation)
                    || !transform.localScale.Equals(state.localScale);
                if (renames[i] || activates[i]) record.Add(gameObject);
                if (moves[i]) record.Add(transform);
            }
            if (live && record.Count > 0) Undo.RecordObjects(record.ToArray(), UndoName);
            for (int i = 0; i < changed.Count; i++)
            {
                KeyValuePair<string, RecordedObject> pair = changed[i];
                RecordedObject old = Old(pair.Key);
                GameObject gameObject = Find(pair.Key);
                SceneObjectState state = pair.Value.State;
                Transform transform = gameObject.transform;
                if (renames[i]) gameObject.name = state.name;
                if (moves[i])
                {
                    transform.SetLocalPositionAndRotation(state.localPosition, state.localRotation);
                    transform.localScale = state.localScale;
                }
                remade.TryGetValue(pair.Key, out HashSet<string> wholes);
                foreach (KeyValuePair<string, Dictionary<string, string>> component in pair.Value.Values)
                {
                    Dictionary<string, string> before = null;
                    // A kept component is written where the record differs, never whole: a value its package set without
                    // Undo since the record was read (Cinemachine's m_StreamingVersion) stays as it is.
                    if ((wholes == null || !wholes.Contains(component.Key)) && old != null && old.Values.TryGetValue(component.Key, out before)
                        && (ReferenceEquals(before, component.Value) || SameValues(before, component.Value))) continue;
                    UnityEngine.Object target2 = FindTarget(gameObject, component.Key);
                    if (target2 != null) Write(target2, component.Value, before);
                }
                if (activates[i]) gameObject.SetActive(state.active);
            }
            foreach (string parentId in touched == null ? (ICollection<string>)target.Children.Keys : moved)
            {
                if (!target.Children.TryGetValue(parentId, out List<string> wanted)) continue;
                // Children already in the recorded order are not set again: each set rebuilds Unity's hierarchy.
                if (built.Children.TryGetValue(parentId, out List<string> had) && InOrder(had, wanted, fresh)) continue;
                // The ones out of order are moved, each once (Unity's undo mixes up two moves of one object), to their recorded place
                // between their neighbours. The others, and every sibling that isn't recorded, are never touched (#928).
                Transform above = wanted.ConvertAll(Find).Find(g => g != null)?.transform.parent;
                List<string> kids = wanted.FindAll(id => Find(id) != null && Find(id).transform.parent == above);
                List<int> at = kids.ConvertAll(id => Find(id).transform.GetSiblingIndex()), ends = new List<int>();
                HashSet<int> stay = new HashSet<int>(), moving = new HashSet<int>(at);
                // Of two rows as long, the one with as many unrecorded siblings before it as recorded stays: moving the other brings both back.
                List<int> sorted = at.OrderBy(x => x).ToList();
                var fits = new HashSet<int>(at.Where((x, n) => x - sorted.BinarySearch(x) == target.Objects[kids[n]].State.siblingIndex - n));
                var below = new Dictionary<int, int>(); // the longest rising row of those that were here stays
                foreach (int i in at.Where((x, n) => Old(kids[n])?.State is SceneObjectState was && (was.parentId ?? string.Empty) == parentId))
                { int n = ~ends.BinarySearch(i); below[i] = n > 0 ? ends[n - 1] : -1; if (n == ends.Count) ends.Add(i); else if (fits.Contains(i) || !fits.Contains(ends[n])) ends[n] = i; }
                for (int i = ends.Count > 0 ? ends[ends.Count - 1] : -1; i >= 0; i = below[i]) { stay.Add(i); moving.Remove(i); }
                if (moving.Count == 0) continue;
                List<int> now = Enumerable.Range(0, Math.Max(above != null ? above.childCount : Scene.rootCount, at.Max() + 1)).ToList(), row = now.FindAll(x => !moving.Contains(x));
                for (int k = 0; k < kids.Count; k++)
                {
                    if (stay.Contains(at[k])) continue;
                    Transform child = Find(kids[k]).transform;
                    int next = at.FindIndex(k, stay.Contains), was = now.IndexOf(at[k]), low = k == 0 ? 0 : row.IndexOf(at[k - 1]) + 1;
                    int index = Math.Min(next < 0 ? row.Count : row.IndexOf(at[next]), Math.Max(low, target.Objects[kids[k]].State.siblingIndex));
                    row.Insert(index, at[k]); now.RemoveAt(was);
                    now.Insert(index = index == 0 ? 0 : now.IndexOf(row[index - 1]) + 1, at[k]);
                    if (index == was) continue;
                    if (live) Undo.SetSiblingIndex(child, index, UndoName);
                    else child.SetSiblingIndex(index);
                }
            }
            built = target.Clone();
        }

        /// <summary>Writes the values that differ, array sizes and shorter paths first: differ from <paramref name="before"/>,
        /// the recorded values the component holds, when known (no read), else from the component's own.</summary>
        private void Write(UnityEngine.Object target, Dictionary<string, string> values, Dictionary<string, string> before)
        {
            Dictionary<string, string> current = before == null ? HindsightPropertyValues.Read(target) : null;
            var paths = new List<string>();
            foreach (KeyValuePair<string, string> pair in values)
            {
                if (pair.Key == "m_Script") continue;
                // A Transform's position, rotation and scale were set from the object's state.
                if (target is Transform && (pair.Key.StartsWith("m_LocalPosition.", StringComparison.Ordinal)
                    || pair.Key.StartsWith("m_LocalRotation.", StringComparison.Ordinal) || pair.Key.StartsWith("m_LocalScale.", StringComparison.Ordinal))) continue;
                string now = before != null ? (before.TryGetValue(pair.Key, out string had) && (had.Length > 0 || !EngineStepWriter.WasThere(values, pair.Key) || EngineStepWriter.WasThere(before, pair.Key)) ? had : null)
                    : current.TryGetValue(pair.Key, out string value) ? HindsightPropertyValues.ForHistory(value, IdOf) : null; // a place not there yet is not empty: it comes as a copy
                if (!string.Equals(now, pair.Value, StringComparison.Ordinal)) paths.Add(pair.Key);
            }
            if (paths.Count == 0) return;
            // A managed reference that changes type (#743) gets a new object with its type's own values: made before any size in
            // it is set, and written whole.
            bool IsType(string path) => values[path]?.StartsWith("type:", StringComparison.Ordinal) == true;
            var made = new HashSet<string>(paths.FindAll(IsType), StringComparer.Ordinal);
            bool InMade(string path)
            {
                for (int dot = path.IndexOf('.'); dot >= 0; dot = path.IndexOf('.', dot + 1)) if (made.Contains(path.Substring(0, dot))) return true;
                return false;
            }
            if (made.Count > 0)
            {
                var changed = new HashSet<string>(paths, StringComparer.Ordinal);
                paths = new List<string>(values.Keys).FindAll(path => changed.Contains(path) || InMade(path));
            }
            paths.Sort((a, b) =>
            {
                bool sa = IsType(a) || a.EndsWith(".Array.size", StringComparison.Ordinal), sb = IsType(b) || b.EndsWith(".Array.size", StringComparison.Ordinal);
                return sa != sb ? (sa ? -1 : 1) : a.Length.CompareTo(b.Length);
            });
            using (var serialized = new SerializedObject(target))
            {
                // FindProperty counts an array's elements from the first on, each time: many values go in one walk, after types and sizes.
                int alone = paths.Count <= 32 ? paths.Count : paths.FindIndex(path => !IsType(path) && !path.EndsWith(".Array.size", StringComparison.Ordinal));
                if (alone < 0) alone = paths.Count;
                foreach (string path in paths.GetRange(0, alone))
                    if (HindsightPropertyValues.TryWrite(serialized, path, values[path], Find, out bool structural) && structural
                        && !path.EndsWith(".Array.size", StringComparison.Ordinal)) // a size shows in this SerializedObject at once
                    {
                        Apply(serialized);
                        serialized.Update();
                    }
                var rest = new HashSet<string>(paths.GetRange(alone, paths.Count - alone), StringComparer.Ordinal);
                SerializedProperty at = serialized.GetIterator();
                for (bool enter = true; rest.Count > 0 && at.Next(enter);)
                {
                    HindsightPropertyValues.ValueOf(at, out enter);
                    if (rest.Remove(at.propertyPath)) HindsightPropertyValues.TryWrite(at, values[at.propertyPath], Find, out _);
                }
                Apply(serialized);
            }
        }

        private void Apply(SerializedObject serialized)
        {
            if (live) serialized.ApplyModifiedProperties();
            else serialized.ApplyModifiedPropertiesWithoutUndo();
        }

        /// <summary>Keeps the components up to the first one that differs from the recorded types, in order, and makes the
        /// rest again. The keys of those made again (their values must all be written), or null when none were.</summary>
        private HashSet<string> SyncComponents(GameObject gameObject, string[] had, string[] wanted)
        {
            wanted = wanted ?? new string[0];
            if (had != null && string.Join(",", had) == string.Join(",", wanted)) return null;
            Component[] components = gameObject.GetComponents<Component>();
            int keep = 0;
            while (keep < components.Length && keep < wanted.Length && components[keep] != null && components[keep].GetType().FullName == wanted[keep]) keep++;
            if (keep == components.Length && keep == wanted.Length) return null;
            for (int i = components.Length - 1; i >= keep; i--)
                if (components[i] != null && !(components[i] is Transform))
                {
                    if (live) Undo.DestroyObjectImmediate(components[i]);
                    else UnityEngine.Object.DestroyImmediate(components[i]);
                }
            for (int i = keep; i < wanted.Length; i++)
            {
                Type type = ComponentType(wanted[i]);
                if (type == null || type.IsAbstract || type == typeof(Transform)) continue;
                try
                {
                    if (live) Undo.AddComponent(gameObject, type);
                    else gameObject.AddComponent(type);
                }
                catch (Exception e) { Debug.LogWarning("Hindsight could not rebuild a " + wanted[i] + " on " + gameObject.name + ": " + e.Message); }
            }
            var rebuilt = new HashSet<string>(StringComparer.Ordinal);
            for (int i = keep; i < wanted.Length; i++)
            {
                int index = 0;
                for (int j = 0; j < i; j++) if (wanted[j] == wanted[i]) index++;
                rebuilt.Add(wanted[i] + "#" + index);
            }
            return rebuilt;
        }

        private static readonly Dictionary<string, Type> types = new Dictionary<string, Type>(StringComparer.Ordinal);

        private static Type ComponentType(string typeName)
        {
            if (string.IsNullOrEmpty(typeName)) return null;
            if (types.TryGetValue(typeName, out Type found)) return found;
            foreach (System.Reflection.Assembly assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type type = assembly.GetType(typeName, false);
                if (type != null && typeof(Component).IsAssignableFrom(type)) { found = type; break; }
            }
            return types[typeName] = found;
        }

        private static bool Same(RecordedObject a, RecordedObject b)
        {
            SceneObjectState s = a.State, t = b.State;
            if (s.name != t.name || (s.parentId ?? "") != (t.parentId ?? "") || s.active != t.active || !s.localPosition.Equals(t.localPosition)
                || !s.localRotation.Equals(t.localRotation) || !s.localScale.Equals(t.localScale)
                || string.Join(",", s.componentTypes ?? new string[0]) != string.Join(",", t.componentTypes ?? new string[0])
                || a.Values.Count != b.Values.Count) return false;
            foreach (KeyValuePair<string, Dictionary<string, string>> component in a.Values)
                if (!b.Values.TryGetValue(component.Key, out Dictionary<string, string> other) || !ReferenceEquals(other, component.Value) && !SameValues(other, component.Value)) return false;
            return true;
        }

        /// <summary>True when <paramref name="had"/> is <paramref name="wanted"/> and none of them was just made (it went last).</summary>
        private static bool InOrder(List<string> had, List<string> wanted, HashSet<string> fresh)
        {
            if (had.Count != wanted.Count) return false;
            for (int i = 0; i < had.Count; i++)
                if (!string.Equals(had[i], wanted[i], StringComparison.Ordinal) || fresh.Contains(wanted[i])) return false;
            return true;
        }

        private static bool SameValues(Dictionary<string, string> a, Dictionary<string, string> b)
        {
            if (a.Count != b.Count) return false;
            foreach (KeyValuePair<string, string> value in a)
                if (!b.TryGetValue(value.Key, out string v) || !string.Equals(v, value.Value, StringComparison.Ordinal)) return false;
            return true;
        }

        private static UnityEngine.Object FindTarget(GameObject gameObject, string key)
        {
            if (key == HindsightPropertyValues.GameObjectKey) return gameObject;
            int hash = key.LastIndexOf('#');
            if (hash < 0 || !int.TryParse(key.Substring(hash + 1), out int index)) return null;
            string typeName = key.Substring(0, hash);
            foreach (Component component in gameObject.GetComponents<Component>())
                if (component != null && component.GetType().FullName == typeName && index-- == 0) return component;
            return null;
        }

        public void Dispose()
        {
            if (!live) EditorSceneManager.ClosePreviewScene(Scene);
        }
    }
}
