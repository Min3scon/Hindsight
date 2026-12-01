using System;
using System.Collections.Generic;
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
        /// <summary>The Unity Undo group's name ("Move", "Add Component"), the step's name on the timeline.</summary>
        public string Name;
        public long UtcTicks;
        public readonly List<ObjectChange> Objects = new List<ObjectChange>();

        /// <summary>The baseline record kind: created or deleted when the step only adds or only removes
        /// objects, transform-changed when it only moves objects, object-state-changed otherwise.</summary>
        public string Kind
        {
            get
            {
                bool created = false, deleted = false, transformOnly = true;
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

    /// <summary>Where recorded steps go. The default writes the baseline history format; the engine
    /// bridge (#189) swaps in its own through <see cref="HindsightSceneCapture.StepWriter"/>.</summary>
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
            if (step == null || step.Objects.Count == 0) throw new ArgumentException("A step needs at least one object.", nameof(step));
            var payload = new StepPayload { schemaVersion = SchemaVersion, name = step.Name ?? string.Empty, objects = new ObjectEntry[step.Objects.Count] };
            var guids = new SortedSet<string>(StringComparer.Ordinal);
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
            payload.objectId = payload.objects[0].objectId;
            payload.before = payload.objects[0].before;
            payload.after = payload.objects[0].after;
            string[] manifest = manifestKnown && guids.Count <= 1024 ? new List<string>(guids).ToArray() : null;
            byte[] bytes = Encoding.UTF8.GetBytes(JsonUtility.ToJson(payload));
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
}
