using System;
using System.Globalization;
using Unity.Collections;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace Hindsight.Editor
{
    /// <summary>An object's or scene's id in this editor session. It wraps Unity's int instance id, or from 6000.4 the
    /// 8-byte EntityId or SceneHandle (the int calls stop compiling in 6000.5), so only this file knows the version.
    /// Never written to a history: ids there are GlobalObjectIds or GUIDs.</summary>
    internal readonly struct SessionId : IEquatable<SessionId>
    {
#if UNITY_6000_4_OR_NEWER
        private readonly ulong raw;
        private SessionId(ulong raw) { this.raw = raw; }
        public static implicit operator SessionId(EntityId id) => new SessionId(EntityId.ToULong(id));
        private EntityId Native => EntityId.FromULong(raw);

        public static SessionId Of(Object target) => target.GetEntityId();
        public static SessionId Of(Scene scene) => new SessionId(scene.handle.GetRawData());
        public static SessionId OfReference(SerializedProperty property) => property.objectReferenceEntityIdValue;
        public static Object Find(SessionId id) => EditorUtility.EntityIdToObject(id.Native);
        public static int DirtyCount(SessionId id) => EditorUtility.GetDirtyCount(id.Native);
        public static EntityId[] Selected => Selection.entityIds;

        public static SessionId Of(in ChangeGameObjectOrComponentPropertiesEventArgs change) => change.entityId;
        public static SessionId Of(in CreateGameObjectHierarchyEventArgs change) => change.entityId;
        public static SessionId Of(in DestroyGameObjectHierarchyEventArgs change) => change.entityId;
        public static SessionId Of(in ChangeGameObjectStructureEventArgs change) => change.entityId;
        public static SessionId Of(in ChangeGameObjectStructureHierarchyEventArgs change) => change.entityId;
        public static SessionId Of(in ChangeGameObjectParentEventArgs change) => change.entityId;
        public static SessionId Of(in ChangeChildrenOrderEventArgs change) => change.entityId;
        public static NativeArray<EntityId>.ReadOnly InstancesOf(in UpdatePrefabInstancesEventArgs change) => change.entityIds;

        public static bool TryParse(string text, out SessionId id)
        {
            bool ok = ulong.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out ulong raw);
            id = new SessionId(raw);
            return ok;
        }
#else
        private readonly int raw;
        private SessionId(int raw) { this.raw = raw; }
        public static implicit operator SessionId(int id) => new SessionId(id);

        public static SessionId Of(Object target) => target.GetInstanceID();
        public static SessionId Of(Scene scene) => (int)scene.handle; // a SceneHandle in 6000.3, an int before
        public static SessionId OfReference(SerializedProperty property) => property.objectReferenceInstanceIDValue;
        public static Object Find(SessionId id) => EditorUtility.InstanceIDToObject(id.raw);
        public static int DirtyCount(SessionId id) => EditorUtility.GetDirtyCount(id.raw);
        public static int[] Selected => Selection.instanceIDs;

        public static SessionId Of(in ChangeGameObjectOrComponentPropertiesEventArgs change) => change.instanceId;
        public static SessionId Of(in CreateGameObjectHierarchyEventArgs change) => change.instanceId;
        public static SessionId Of(in DestroyGameObjectHierarchyEventArgs change) => change.instanceId;
        public static SessionId Of(in ChangeGameObjectStructureEventArgs change) => change.instanceId;
        public static SessionId Of(in ChangeGameObjectStructureHierarchyEventArgs change) => change.instanceId;
        public static SessionId Of(in ChangeGameObjectParentEventArgs change) => change.instanceId;
        public static SessionId Of(in ChangeChildrenOrderEventArgs change) => change.instanceId;
        public static NativeArray<int>.ReadOnly InstancesOf(in UpdatePrefabInstancesEventArgs change) => change.instanceIds;

        public static bool TryParse(string text, out SessionId id)
        {
            bool ok = int.TryParse(text, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out int raw);
            id = new SessionId(raw);
            return ok;
        }
#endif

        public bool IsNone => raw == 0;
        public bool Equals(SessionId other) => raw == other.raw;
        public static bool operator ==(SessionId a, SessionId b) => a.raw == b.raw;
        public static bool operator !=(SessionId a, SessionId b) => a.raw != b.raw;
        public override bool Equals(object other) => other is SessionId id && Equals(id);
        public override int GetHashCode() => raw.GetHashCode();
        public override string ToString() => raw.ToString(CultureInfo.InvariantCulture);
    }
}
