using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text;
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
        public Dictionary<string, Dictionary<string, string>> Values;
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

        private List<string> ChildrenOf(string parentId)
        {
            if (!Children.TryGetValue(parentId ?? string.Empty, out List<string> list)) Children[parentId ?? string.Empty] = list = new List<string>();
            return list;
        }

        public void Apply(SceneStep step) => Apply(JournalStepWriter.ToRecord(step).CopyPayload());

        /// <summary>Applies one recorded step (its payload, JSON schema 2) forward: created and changed objects take
        /// their after state and values, deleted ones go, removed components shift the later ones of their type down.
        /// An empty after value is kept as empty (the payload uses it for a value that went too).</summary>
        public void Apply(byte[] payload)
        {
            if (payload.Length == 0) return; // an asset-deleted step: its data is gone
            StepView view;
            try { view = HindsightJson.FromJson<StepView>(Encoding.UTF8.GetString(payload)); }
            catch (ArgumentException e) { throw new InvalidDataException("a step's payload is not JSON", e); }
            if (view == null || view.objects == null) return;
            var placed = new List<RecordedObject>();
            var placedIds = new List<string>();
            foreach (EntryView entry in view.objects)
            {
                if (string.IsNullOrEmpty(entry.objectId)) continue;
                Objects.TryGetValue(entry.objectId, out RecordedObject old);
                if (old != null && old.State != null) ChildrenOf(old.State.parentId).Remove(entry.objectId);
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
                if (entry.objectId == HindsightSceneCapture.SceneSettingsId || record.State == null) continue;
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

        private void ReadTree(Transform transform, Func<GameObject, string> idOf)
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
            foreach (Transform child in transform) ReadTree(child, idOf);
        }

        private static Dictionary<string, string> Recorded(Dictionary<string, string> values, Func<GameObject, string> idOf)
        {
            List<string> references = null;
            foreach (KeyValuePair<string, string> pair in values)
                if (HindsightPropertyValues.IsReference(pair.Value)) (references ??= new List<string>()).Add(pair.Key);
            if (references != null) foreach (string key in references) values[key] = HindsightPropertyValues.ForHistory(values[key], idOf);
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
                SceneObjectState a = pair.Value.State ?? new SceneObjectState(), b = theirs.State ?? new SceneObjectState();
                if (a.name != b.name || (a.parentId ?? "") != (b.parentId ?? "") || a.active != b.active
                    || a.localPosition != b.localPosition || a.localRotation != b.localRotation || a.localScale != b.localScale
                    || string.Join(",", a.componentTypes ?? new string[0]) != string.Join(",", b.componentTypes ?? new string[0]))
                    Add(pair.Key + ": state " + JsonUtility.ToJson(a) + " != " + JsonUtility.ToJson(b));
                CompareValues(pair.Key, pair.Value.Values, theirs.Values, Add);
                CompareValues(pair.Key, theirs.Values, pair.Value.Values, Add, true);
            }
            foreach (string key in other.Objects.Keys)
                if (key != HindsightSceneCapture.SceneSettingsId && !Objects.ContainsKey(key)) Add(key + ": extra");
            return found;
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
                    writer.Write(pair.Value.Values.Count);
                    foreach (KeyValuePair<string, Dictionary<string, string>> component in pair.Value.Values)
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
                        int components = Count(reader);
                        var values = new Dictionary<string, Dictionary<string, string>>(components, StringComparer.Ordinal);
                        for (int c = 0; c < components; c++)
                        {
                            string key = Name(Text(reader));
                            int count = Count(reader);
                            var paths = new Dictionary<string, string>(count, StringComparer.Ordinal);
                            for (int v = 0; v < count; v++) paths[Name(Text(reader))] = Text(reader);
                            values[key] = paths;
                        }
                        state.Objects[id] = new RecordedObject { State = s, Values = values };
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

        private static int Count(BinaryReader reader)
        {
            int count = reader.ReadInt32();
            if (count < 0 || count > reader.BaseStream.Length - reader.BaseStream.Position) throw new InvalidDataException("a count in the scene checkpoint is out of range");
            return count;
        }

        // A step payload's fields that a state needs; names are the history format's.
        [Serializable] private sealed class StepView { public EntryView[] objects; }
        [Serializable] private sealed class EntryView
        {
            public string objectId;
            public string change;
            public SceneObjectState after;
            public PropertyView[] properties;
            public string[] componentsRemoved;
        }
        [Serializable] private sealed class PropertyView { public string component; public string path; public string after; }
    }

    /// <summary>Where a jump's state came from: the checkpoint (or the state cached from the last jump) at
    /// <see cref="CheckpointStep"/>, plus <see cref="DiffsApplied"/> steps.</summary>
    public readonly struct JumpInfo
    {
        public readonly int CheckpointStep;
        public readonly int DiffsApplied;
        public JumpInfo(int checkpointStep, int diffsApplied) { CheckpointStep = checkpointStep; DiffsApplied = diffsApplied; }
    }

    /// <summary>Compresses checkpoints. The engine has the codecs (native/src/codec.rs) but the C ABI doesn't expose
    /// them yet (#203), so <see cref="ZlibCheckpointCodec"/> writes the engine's codec 1 blob in C# meanwhile.</summary>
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

    /// <summary>A step writer that also keeps checkpoints: told the whole scene when capture adopts it, and when it is saved.</summary>
    public interface ISceneCheckpointWriter
    {
        void Baseline(string sceneId, SceneState state);
        void Saved(string sceneId);
    }

    /// <summary>Full checkpoints every <see cref="CheckpointEvery"/> steps and on save, kept in the engine journal as
    /// META records beside the STEP records (the diffs). <see cref="StateAt"/> is a jump: the nearest undamaged checkpoint
    /// at or before the step, then its diffs.</summary>
    public sealed partial class EngineStepWriter : ISceneCheckpointWriter
    {
        /// <summary>Tuned by CheckpointTests.BudgetsOnFiveThousandObjects (unity/README.md, "Checkpoints").</summary>
        public const int DefaultCheckpointEvery = 100;
        public static int CheckpointEvery = DefaultCheckpointEvery;
        public static ICheckpointCodec Codec = new ZlibCheckpointCodec();
        private const byte MetaRecord = 6;
        private const string CheckpointKind = "checkpoint";
        private readonly Dictionary<string, SceneHistory> scenes = new Dictionary<string, SceneHistory>(StringComparer.Ordinal);

        private sealed class Checkpoint
        {
            public int Step;
            public byte[] Blob;
            public long Crc;
            public int Raw;
            public bool Damaged;
        }

        private sealed class SceneHistory
        {
            public readonly List<byte[]> Steps = new List<byte[]>();
            public readonly List<string> Metas = new List<string>();      // each step's meta JSON, as the timeline reads it
            public readonly List<Checkpoint> Checkpoints = new List<Checkpoint>();
            public HashSet<Guid> FileIds;        // the steps the scene's .hindsight file held when it was read (#198)
            public int FileCheckpoints;          // the first checkpoints are the file's, not the journal's
            public bool FileDamaged;             // the file could not be read: never overwritten
            public SceneState Current;           // the state after the last step, when checkpoints are kept
            public SceneState Cached;            // the last jump's state, at CachedAt
            public int CachedAt = -1;
            public Checkpoint DecodedFrom;       // the last checkpoint decoded, kept for jumps back inside its span
            public SceneState Decoded;
        }

        [Serializable]
        private sealed class CheckpointHeader
        {
            public string kind;
            public string scene;
            public int step;
            public long crc;
            public int raw;
        }

        public int StepCount(string sceneId) => History(sceneId).Steps.Count;

        public int[] CheckpointSteps(string sceneId) => History(sceneId).Checkpoints.ConvertAll(c => c.Step).ToArray();

        public void Baseline(string sceneId, SceneState state)
        {
            SceneHistory h = History(sceneId);
            h.Current = state.Clone();
            WriteCheckpoint(sceneId, h);
        }

        public void Saved(string sceneId)
        {
            SceneHistory h = History(sceneId);
            if (CurrentOf(sceneId, h) != null && h.Checkpoints[h.Checkpoints.Count - 1].Step != h.Steps.Count) WriteCheckpoint(sceneId, h);
            SaveFile(sceneId, h);
        }

        /// <summary>For tests: flips a byte of the checkpoint at <paramref name="step"/>, as damage on the disk would.</summary>
        public void DamageCheckpoint(string sceneId, int step)
        {
            Checkpoint checkpoint = History(sceneId).Checkpoints.FindLast(c => c.Step == step);
            checkpoint.Blob[checkpoint.Blob.Length / 2] ^= 0x5A;
        }

        /// <summary>The scene as recorded after <paramref name="step"/> steps (0: as adopted): the nearest undamaged
        /// checkpoint at or before it (or the last jump's state, when nearer), then the steps after it. A damaged
        /// checkpoint is reported once and the one before it used. The state is shared: don't change it.</summary>
        public SceneState StateAt(string sceneId, int step, out JumpInfo info)
        {
            SceneHistory h = History(sceneId);
            if (h.Checkpoints.Count == 0)
                throw new InvalidOperationException("Hindsight has no checkpoint of the scene " + sceneId + ": it was recorded before checkpoints (#196) or not at all.");
            step = Math.Max(0, Math.Min(step, h.Steps.Count));
            SceneState state = null;
            int from = 0;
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
                LoadFile(sceneId ?? string.Empty, h);
            }
            return h;
        }

        private SceneState CurrentOf(string sceneId, SceneHistory h)
            => h.Current ?? (h.Checkpoints.Count > 0 ? h.Current = StateAt(sceneId, h.Steps.Count, out _).Clone() : null);

        /// <summary>A step written: kept for jumps, applied to the current state, and every N steps a checkpoint.</summary>
        private void Track(string sceneId, byte[] payload)
        {
            SceneHistory h = History(sceneId);
            SceneState current = CurrentOf(sceneId, h);
            h.Steps.Add(payload);
            if (current == null) return;
            current.Apply(payload);
            if (h.Steps.Count % Math.Max(1, CheckpointEvery) == 0) WriteCheckpoint(sceneId, h);
        }

        private void WriteCheckpoint(string sceneId, SceneHistory h)
        {
            byte[] raw = h.Current.ToBytes();
            byte[] blob = Codec.Compress(raw);
            var checkpoint = new Checkpoint { Step = h.Steps.Count, Blob = blob, Crc = HindsightEngine.Crc32(blob), Raw = raw.Length };
            var header = new CheckpointHeader { kind = CheckpointKind, scene = sceneId, step = checkpoint.Step, crc = checkpoint.Crc, raw = checkpoint.Raw };
            journal.Append(MetaRecord, Encoding.UTF8.GetBytes(JsonUtility.ToJson(header)), blob);
            journal.Flush(false);
            h.Checkpoints.Add(checkpoint);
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
                    h.Steps.Add(record.Payload);
                    h.Metas.Add(json);
                }
                else if (record.Type == MetaRecord)
                {
                    CheckpointHeader header = null;
                    try { header = HindsightJson.FromJson<CheckpointHeader>(Encoding.UTF8.GetString(record.Header)); }
                    catch (ArgumentException) { }
                    if (header == null || header.kind != CheckpointKind || header.step < 0) continue;
                    SceneHistory h = History(header.scene);
                    h.Checkpoints.Add(new Checkpoint { Step = Math.Min(header.step, h.Steps.Count), Blob = record.Payload, Crc = header.crc, Raw = header.raw });
                }
            }
        }
    }

    /// <summary>A scene rebuilt from a <see cref="SceneState"/> in a preview scene: real objects, components and values.
    /// The first sync builds everything; later ones touch only the objects whose state differs. It never touches the
    /// user's scenes or Undo (restoring into them is #197, Undo groups for jumps #179).</summary>
    public sealed class SceneRebuild : IDisposable
    {
        private readonly Dictionary<string, GameObject> objects = new Dictionary<string, GameObject>(StringComparer.Ordinal);
        private readonly Dictionary<int, string> ids = new Dictionary<int, string>();
        private SceneState built = new SceneState();

        public Scene Scene { get; }

        public SceneRebuild() => Scene = EditorSceneManager.NewPreviewScene();

        /// <summary>The history ID of a rebuilt object (empty for any other).</summary>
        public string IdOf(GameObject gameObject) => gameObject != null && ids.TryGetValue(gameObject.GetInstanceID(), out string id) ? id : string.Empty;

        public GameObject Find(string objectId) => objectId != null && objects.TryGetValue(objectId, out GameObject gameObject) ? gameObject : null;

        public void SyncTo(SceneState target)
        {
            var changed = new List<KeyValuePair<string, RecordedObject>>();
            foreach (KeyValuePair<string, RecordedObject> pair in target.Objects)
            {
                if (pair.Key == HindsightSceneCapture.SceneSettingsId || pair.Value.State == null) continue;
                built.Objects.TryGetValue(pair.Key, out RecordedObject old);
                // A decoded checkpoint has new objects throughout: compare their contents before touching the scene.
                if (old != null && Find(pair.Key) != null && (ReferenceEquals(old, pair.Value) || Same(old, pair.Value))) continue;
                if (Find(pair.Key) == null)
                {
                    var gameObject = new GameObject(pair.Value.State.name);
                    SceneManager.MoveGameObjectToScene(gameObject, Scene);
                    objects[pair.Key] = gameObject;
                    ids[gameObject.GetInstanceID()] = pair.Key;
                    built.Objects.Remove(pair.Key);
                }
                changed.Add(pair);
            }
            var moved = new HashSet<string>(StringComparer.Ordinal); // parents whose children were parented again
            foreach (KeyValuePair<string, RecordedObject> pair in changed)
            {
                built.Objects.TryGetValue(pair.Key, out RecordedObject old);
                SyncComponents(objects[pair.Key], old != null ? old.State.componentTypes : null, pair.Value.State.componentTypes);
                GameObject parent = Find(pair.Value.State.parentId);
                objects[pair.Key].transform.SetParent(parent != null ? parent.transform : null, false);
                moved.Add(pair.Value.State.parentId ?? string.Empty);
            }
            var gone = new List<string>();
            foreach (string id in built.Objects.Keys) if (!target.Objects.ContainsKey(id)) gone.Add(id);
            foreach (string id in gone)
            {
                GameObject gameObject = Find(id);
                if (gameObject != null) { ids.Remove(gameObject.GetInstanceID()); UnityEngine.Object.DestroyImmediate(gameObject); }
                objects.Remove(id);
            }
            foreach (KeyValuePair<string, RecordedObject> pair in changed)
            {
                built.Objects.TryGetValue(pair.Key, out RecordedObject old);
                GameObject gameObject = objects[pair.Key];
                SceneObjectState state = pair.Value.State;
                gameObject.name = state.name;
                gameObject.transform.localPosition = state.localPosition;
                gameObject.transform.localRotation = state.localRotation;
                gameObject.transform.localScale = state.localScale;
                foreach (KeyValuePair<string, Dictionary<string, string>> component in pair.Value.Values)
                {
                    Dictionary<string, string> before = null;
                    if (old != null && old.Values.TryGetValue(component.Key, out before) && ReferenceEquals(before, component.Value)) continue;
                    UnityEngine.Object target2 = FindTarget(gameObject, component.Key);
                    if (target2 != null) Write(target2, component.Value);
                }
                gameObject.SetActive(state.active);
            }
            foreach (KeyValuePair<string, List<string>> pair in target.Children)
            {
                if (!moved.Contains(pair.Key) && built.Children.TryGetValue(pair.Key, out List<string> had) && had.Count == pair.Value.Count
                    && string.Join(",", had) == string.Join(",", pair.Value)) continue;
                int index = 0;
                foreach (string id in pair.Value)
                {
                    GameObject child = Find(id);
                    if (child != null) child.transform.SetSiblingIndex(index++);
                }
            }
            built = target.Clone();
        }

        /// <summary>Writes the values that differ from the component's own, array sizes and shorter paths first.</summary>
        private void Write(UnityEngine.Object target, Dictionary<string, string> values)
        {
            Dictionary<string, string> current = HindsightPropertyValues.Read(target);
            var paths = new List<string>();
            foreach (KeyValuePair<string, string> pair in values)
            {
                if (pair.Key == "m_Script") continue;
                string now = current.TryGetValue(pair.Key, out string value) ? HindsightPropertyValues.ForHistory(value, IdOf) : string.Empty;
                if (!string.Equals(now, pair.Value, StringComparison.Ordinal)) paths.Add(pair.Key);
            }
            if (paths.Count == 0) return;
            paths.Sort((a, b) =>
            {
                bool sa = a.EndsWith(".Array.size", StringComparison.Ordinal), sb = b.EndsWith(".Array.size", StringComparison.Ordinal);
                return sa != sb ? (sa ? -1 : 1) : a.Length.CompareTo(b.Length);
            });
            using (var serialized = new SerializedObject(target))
            {
                foreach (string path in paths)
                    if (HindsightPropertyValues.TryWrite(serialized, path, values[path], Find, out bool structural) && structural)
                    {
                        serialized.ApplyModifiedPropertiesWithoutUndo();
                        serialized.Update();
                    }
                serialized.ApplyModifiedPropertiesWithoutUndo();
            }
        }

        /// <summary>Keeps the components when the types are the same, in order; otherwise makes them again in the recorded order.</summary>
        private static void SyncComponents(GameObject gameObject, string[] had, string[] wanted)
        {
            wanted = wanted ?? new string[0];
            if (had != null && string.Join(",", had) == string.Join(",", wanted)) return;
            Component[] components = gameObject.GetComponents<Component>();
            for (int i = components.Length - 1; i >= 0; i--)
                if (components[i] != null && !(components[i] is Transform)) UnityEngine.Object.DestroyImmediate(components[i]);
            foreach (string typeName in wanted)
            {
                Type type = ComponentType(typeName);
                if (type == null || type.IsAbstract || type == typeof(Transform)) continue;
                try { gameObject.AddComponent(type); }
                catch (Exception e) { Debug.LogWarning("Hindsight could not rebuild a " + typeName + " on " + gameObject.name + ": " + e.Message); }
            }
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
            {
                if (!b.Values.TryGetValue(component.Key, out Dictionary<string, string> other)) return false;
                if (ReferenceEquals(other, component.Value)) continue;
                if (other.Count != component.Value.Count) return false;
                foreach (KeyValuePair<string, string> value in component.Value)
                    if (!other.TryGetValue(value.Key, out string v) || !string.Equals(v, value.Value, StringComparison.Ordinal)) return false;
            }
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

        public void Dispose() => EditorSceneManager.ClosePreviewScene(Scene);
    }
}
