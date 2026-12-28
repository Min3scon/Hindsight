using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Hindsight.Data;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>One user operation in one Scene: every object it created, deleted or changed, and for a
    /// changed object only the properties whose values differ from the last recorded ones.</summary>
    public sealed class SceneStep
    {
        public string SceneId;
        /// <summary>The Unity Undo group's name ("Move", "Add Component"), the step's name on the timeline (#178).</summary>
        public string Name;
        internal ICollection<string> Also; // objects whose earlier change no step holds: the scene's checkpoint here is the first to have it (#858)
        internal bool Written; // it is in the journal: an error after this didn't lose it
        public long UtcTicks;
        /// <summary>What happened to the whole scene (#183): a step of its own with no objects or assets.</summary>
        public SceneEvent Scene;
        public readonly List<ObjectChange> Objects = new List<ObjectChange>();
        /// <summary>The project assets the operation changed (#195).</summary>
        public readonly List<AssetChange> Assets = new List<AssetChange>();

        /// <summary>The baseline record kind: created or deleted when the step only adds or only removes
        /// objects, transform-changed when it only moves objects, asset-changed when it only changes assets,
        /// object-state-changed otherwise.</summary>
        public string Kind
        {
            get
            {
                if (Scene != null) return Scene.kind;
                if (Objects.Count == 0) return "asset-changed";
                bool created = false, deleted = false, transformOnly = Assets.Count == 0;
                foreach (ObjectChange change in Objects)
                {
                    if (change.Type == ObjectChangeType.Created) created = true;
                    else if (change.Type == ObjectChangeType.Deleted) deleted = true;
                    else if (!change.IsTransformOnly) transformOnly = false;
                }
                if (created && !deleted) return "object-created";
                if (deleted && !created) return "object-deleted";
                return transformOnly && !created ? "transform-changed" : "object-state-changed";
            }
        }
    }

    public enum ObjectChangeType { Created, Deleted, Changed }

    public sealed class ObjectChange
    {
        public string ObjectId;
        public ObjectChangeType Type;
        public SceneObjectState Before;
        public SceneObjectState After;
        public readonly List<PropertyChange> Properties = new List<PropertyChange>();
        public readonly List<string> ComponentsAdded = new List<string>();
        public readonly List<string> ComponentsRemoved = new List<string>();
        /// <summary>Asset GUIDs the object referenced before or after; null when they could not all be found.</summary>
        public string[] AssetGuids;

        internal bool IsTransformOnly
        {
            get
            {
                if (ComponentsAdded.Count > 0 || ComponentsRemoved.Count > 0) return false;
                if (Before != null && After != null && (Before.name != After.name || Before.active != After.active)) return false;
                foreach (PropertyChange property in Properties)
                    if (!property.Component.StartsWith("UnityEngine.Transform#", StringComparison.Ordinal)) return false;
                return true;
            }
        }
    }

    public sealed class PropertyChange
    {
        /// <summary>"UnityEngine.GameObject" for the object itself, otherwise the component's type and its
        /// index among components of that type ("UnityEngine.BoxCollider#0").</summary>
        public string Component;
        /// <summary>The serialized property path, down to one value ("m_LocalPosition.x").</summary>
        public string Path;
        public string Before;
        public string After;
    }

    /// <summary>The object state the baseline replay applies; field names are the history format's.</summary>
    [Serializable]
    public sealed class SceneObjectState
    {
        public string name;
        public string parentId;
        public int siblingIndex;
        public bool active;
        public Vector3 localPosition;
        public Quaternion localRotation;
        public Vector3 localScale;
        public string[] componentTypes;
    }

    /// <summary>Where recorded steps go: the engine writer by default (#189, #180); tests swap in their own through
    /// <see cref="HindsightSceneCapture.StepWriter"/>.</summary>
    public interface ISceneStepWriter
    {
        void Write(SceneStep step);
    }

    /// <summary>Writes a step as one baseline journal record: UTF-8 JSON schema 2. The first object also
    /// fills the schema 1 fields (objectId, before, after), so schema 1 readers still see it.</summary>
    public sealed class JournalStepWriter : ISceneStepWriter
    {
        public const string BranchId = "main";
        public const int SchemaVersion = 2;
        private readonly Action<HistoryRecord> append;

        public JournalStepWriter(Action<HistoryRecord> append)
        {
            this.append = append ?? throw new ArgumentNullException(nameof(append));
        }

        public void Write(SceneStep step) => append(ToRecord(step));

        public static HistoryRecord ToRecord(SceneStep step)
        {
            if (step == null || (step.Objects.Count + step.Assets.Count == 0) == (step.Scene == null))
                throw new ArgumentException("A step needs at least one object or asset, or else a scene event.", nameof(step));
            var payload = new StepPayload
            {
                schemaVersion = SchemaVersion, name = step.Name ?? string.Empty, objects = new ObjectEntry[step.Objects.Count],
                assets = step.Assets.ToArray()
            };
            var guids = new SortedSet<string>(StringComparer.Ordinal);
            foreach (AssetChange asset in step.Assets) guids.Add(asset.guid);
            bool manifestKnown = true;
            for (int i = 0; i < step.Objects.Count; i++)
            {
                ObjectChange change = step.Objects[i];
                var entry = new ObjectEntry
                {
                    objectId = change.ObjectId,
                    change = change.Type == ObjectChangeType.Created ? "created" : change.Type == ObjectChangeType.Deleted ? "deleted" : "changed",
                    before = change.Before,
                    after = change.After,
                    properties = new PropertyEntry[change.Properties.Count],
                    componentsAdded = change.ComponentsAdded.ToArray(),
                    componentsRemoved = change.ComponentsRemoved.ToArray()
                };
                for (int p = 0; p < change.Properties.Count; p++)
                {
                    PropertyChange property = change.Properties[p];
                    entry.properties[p] = new PropertyEntry { component = property.Component, path = property.Path, before = property.Before, after = property.After };
                }
                payload.objects[i] = entry;
                if (change.AssetGuids == null) manifestKnown = false;
                else foreach (string guid in change.AssetGuids) guids.Add(guid);
            }
            if (payload.objects.Length > 0)
            {
                payload.objectId = payload.objects[0].objectId;
                payload.before = payload.objects[0].before;
                payload.after = payload.objects[0].after;
            }
            string[] manifest = manifestKnown && guids.Count <= 1024 ? new List<string>(guids).ToArray() : null;
            byte[] bytes = Encoding.UTF8.GetBytes(step.Scene != null
                ? JsonUtility.ToJson(new SceneStepPayload { schemaVersion = SchemaVersion, scene = step.Scene })
                : JsonUtility.ToJson(payload));
            if (step.Also != null) // not a field: it would be written out on every step
            {
                byte[] also = Encoding.UTF8.GetBytes("," + JsonUtility.ToJson(new AlsoPayload { also = new List<string>(step.Also) }).Substring(1));
                int end = bytes.Length - 1;
                const int maxPayload = 4 << 20; // HistoryCodec.MaxPayloadBytes: internal to Hindsight.Data, HistoryRecord throws above it
                if (end + also.Length > maxPayload) step.Also = null; // a later step names them
                else { Array.Resize(ref bytes, end + also.Length); also.CopyTo(bytes, end); }
            }
            return new HistoryRecord(Guid.NewGuid(), step.UtcTicks != 0 ? step.UtcTicks : DateTime.UtcNow.Ticks,
                step.SceneId, BranchId, step.Kind, SchemaVersion, bytes, manifest);
        }

        [Serializable]
        private sealed class StepPayload
        {
            public int schemaVersion;
            public string name;
            public string objectId;
            public SceneObjectState before;
            public SceneObjectState after;
            public ObjectEntry[] objects;
            public AssetChange[] assets;
        }

        // Its own payload: JsonUtility writes a null field of a serializable class out in full, on every step.
        [Serializable] private sealed class AlsoPayload { public List<string> also; }

        [Serializable]
        private sealed class SceneStepPayload
        {
            public int schemaVersion;
            public SceneEvent scene;
        }

        [Serializable]
        private sealed class ObjectEntry
        {
            public string objectId;
            public string change;
            public SceneObjectState before;
            public SceneObjectState after;
            public PropertyEntry[] properties;
            public string[] componentsAdded;
            public string[] componentsRemoved;
        }

        [Serializable]
        private sealed class PropertyEntry
        {
            public string component;
            public string path;
            public string before;
            public string after;
        }
    }

    /// <summary>Writes steps into the shared engine (#189): each step is one STEP record in the engine journal, its
    /// metadata JSON the header and the baseline payload the payload, flushed at once. A format 5 step part holds
    /// the same steps, the metadata as one JSON array of metas. It is the one source of history (#180, see
    /// HindsightJournalStore.cs): <c>next</c> only hears of each step written; <c>oldJournal</c> is moved in once.</summary>
    public sealed partial class EngineStepWriter : ISceneStepWriter, IDisposable
    {
        private EngineJournal journal;
        private readonly Action<HistoryRecord> next;
        private readonly Func<string, string> fileOf;

        /// <summary><paramref name="fileOf"/> gives a scene's .hindsight file (#198), or null for a scene without one;
        /// by default the file next to a scene saved under Assets.</summary>
        public EngineStepWriter(string journalPath, Action<HistoryRecord> next = null, string oldJournal = null, Func<string, string> fileOf = null)
        {
            this.next = next;
            this.fileOf = fileOf ?? HindsightFile.PathOfScene;
            Open(journalPath, oldJournal);
        }

        public void Write(SceneStep step)
        {
            Settle(false);
            HistoryRecord record = JournalStepWriter.ToRecord(step);
            byte[] payload = record.CopyPayload();
            Meta meta = Meta.Of(record);
            meta.branch = Advance(record.SceneId);
            string json = meta.ToJson();
            journal.Append(EngineJournal.StepRecord, Encoding.UTF8.GetBytes(json), payload);
            journal.Flush(false);
            step.Written = true;
            step.Assets.ForEach(asset => HindsightAssetHistory.undone.Remove(asset.guid));
            SceneHistory h = History(record.SceneId);
            try { Track(record.SceneId, payload, step); }
            finally
            {
                // The step is kept even when its checkpoint fails; its meta stays beside it.
                if (h.Metas.Count < h.Steps.Count) h.Metas.Add(json);
            }
            next?.Invoke(record);
        }

        /// <summary>Every step in the journal, as written.</summary>
        public List<HistoryRecord> ReadBack()
        {
            var records = new List<HistoryRecord>();
            foreach (EngineRecord r in journal.Read())
                if (r.Type == EngineJournal.StepRecord) records.Add(Meta.ToRecord(Encoding.UTF8.GetString(r.Header), r.Payload));
            return records;
        }

        /// <summary>A format 5 step part of every step in the journal, numbered from <paramref name="first"/> on.</summary>
        public byte[] BuildPart(ulong first = 0)
        {
            var payloads = new List<byte[]>();
            var metas = new List<string>();
            foreach (EngineRecord r in journal.Read())
            {
                if (r.Type != EngineJournal.StepRecord) continue;
                payloads.Add(r.Payload);
                metas.Add(Encoding.UTF8.GetString(r.Header));
            }
            return Format5.BuildPart(first, payloads, Encoding.UTF8.GetBytes("[" + string.Join(",", metas) + "]")).Part;
        }

        /// <summary>The steps of a format 5 step part; <see cref="InvalidDataException"/> when it is damaged.</summary>
        public static List<HistoryRecord> ReadPart(byte[] part)
        {
            var (_, steps, metas) = Format5.ReadPart(part);
            Meta[] items = null;
            try { if (metas != null) items = HindsightJson.FromJson<Metas>("{\"items\":" + Encoding.UTF8.GetString(metas) + "}").items; }
            catch (ArgumentException) { }
            if (items == null || items.Length != steps.Count) throw new InvalidDataException("format 5: the step part's metas are damaged or do not match its steps");
            var records = new List<HistoryRecord>(steps.Count);
            for (int i = 0; i < steps.Count; i++) records.Add(items[i].ToRecord(steps[i]));
            return records;
        }

        public void Dispose()
        {
            try { Settle(); }
            finally { journal.Dispose(); }
        }

        internal static HistoryRecord RecordOf(string meta, byte[] payload) => Meta.ToRecord(meta, payload);

        /// <summary>A step part's metas JSON array, each meta as the writer wrote it; <see cref="InvalidDataException"/>
        /// when it is damaged or does not hold <paramref name="count"/> metas.</summary>
        internal static List<string> SplitMetas(byte[] metas, int count)
        {
            Meta[] items = null;
            try { items = HindsightJson.FromJson<Metas>("{\"items\":" + Encoding.UTF8.GetString(metas) + "}").items; }
            catch (ArgumentException) { }
            if (items == null || items.Length != count) throw new InvalidDataException("format 5: the step part's metas are damaged or do not match its steps");
            var list = new List<string>(count);
            foreach (Meta item in items) list.Add(item.ToJson());
            return list;
        }

        /// <summary>A step's record fields; field names are the format's.</summary>
        [Serializable]
        private sealed class Meta
        {
            public string id;
            public long ticks;
            public string scene;
            public string branch;
            public string kind;
            public int schema;
            public bool hasAssets;
            public string[] assets;
            public string origin;                // the step this one is a copy of, through every Save As (#522); empty: its own

            /// <summary>No empty origin is written: a step from before there were any reads back byte for byte, which writing the file checks.</summary>
            public string ToJson() => JsonUtility.ToJson(this).Replace(",\"origin\":\"\"", string.Empty);

            /// <summary>What a step and its copies have in common; for an opening or closing of the scene it starts with the kind.</summary>
            public static string OriginOf(string json)
            {
                Meta m = HindsightJson.FromJson<Meta>(json);
                string origin = string.IsNullOrEmpty(m.origin) ? m.id : m.origin;
                return IsVisit(m.kind) ? m.kind + " " + origin : origin;
            }

            public static bool IsVisit(string origin) => origin != null &&
                (origin.StartsWith(HindsightSceneEvents.Opened, StringComparison.Ordinal) || origin.StartsWith(HindsightSceneEvents.Closed, StringComparison.Ordinal));

            public static Meta Of(HistoryRecord r) => new Meta
            {
                id = r.Id.ToString("N"), ticks = r.UtcTicks, scene = r.SceneId, branch = r.BranchId, kind = r.Kind,
                schema = r.PayloadVersion, hasAssets = r.HasAssetManifest, assets = new List<string>(r.AssetGuids).ToArray()
            };

            public static HistoryRecord ToRecord(string json, byte[] payload)
            {
                Meta meta;
                try { meta = HindsightJson.FromJson<Meta>(json); }
                catch (ArgumentException e) { throw new InvalidDataException("a journal step's metadata is not JSON", e); }
                return meta.ToRecord(payload);
            }

            public HistoryRecord ToRecord(byte[] payload)
            {
                try { return new HistoryRecord(Guid.ParseExact(id ?? "", "N"), ticks, scene, branch, kind, schema, payload, hasAssets ? assets : null); }
                catch (Exception e) when (e is ArgumentException || e is FormatException)
                {
                    throw new InvalidDataException("a step's metadata is not a Unity step's: " + e.Message, e);
                }
            }
        }

        [Serializable]
        private sealed class Metas
        {
            public Meta[] items;
        }
    }
}
