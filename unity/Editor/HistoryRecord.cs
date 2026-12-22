using System;
using System.Collections.Generic;

namespace Hindsight.Data
{
    /// <summary>Immutable envelope. Payload interpretation belongs to the scene collector.</summary>
    public sealed class HistoryRecord
    {
        private readonly byte[] payload;
        public Guid Id { get; }
        public long UtcTicks { get; }
        public string SceneId { get; }
        public string BranchId { get; }
        public string Kind { get; }
        public int PayloadVersion { get; }
        public int PayloadLength => payload.Length;
        public IReadOnlyList<string> AssetGuids { get; }
        public bool HasAssetManifest { get; }
        public bool IsAssetDeleted => Kind == "asset-deleted";

        public HistoryRecord(Guid id, long utcTicks, string sceneId, string branchId,
            string kind, int payloadVersion, byte[] payload, IEnumerable<string> assetGuids = null)
            : this(id, utcTicks, sceneId, branchId, kind, payloadVersion, payload, assetGuids, false)
        {
        }

        internal HistoryRecord(Guid id, long utcTicks, string sceneId, string branchId,
            string kind, int payloadVersion, byte[] payload, IEnumerable<string> assetGuids, bool takePayloadOwnership)
        {
            if (id == Guid.Empty) throw new ArgumentException("A stable record ID is required.", nameof(id));
            if (utcTicks < DateTime.MinValue.Ticks || utcTicks > DateTime.MaxValue.Ticks)
                throw new ArgumentOutOfRangeException(nameof(utcTicks));
            RequireText(sceneId, nameof(sceneId));
            RequireText(branchId, nameof(branchId));
            RequireText(kind, nameof(kind));
            if (payloadVersion < 1) throw new ArgumentOutOfRangeException(nameof(payloadVersion));
            if (payload == null) throw new ArgumentNullException(nameof(payload));
            if (payload.Length > HistoryCodec.MaxPayloadBytes) throw new ArgumentException("This step is larger than 4 MiB, the most one step can hold.", nameof(payload));
            Id = id;
            UtcTicks = utcTicks;
            SceneId = sceneId;
            BranchId = branchId;
            Kind = kind;
            PayloadVersion = payloadVersion;
            this.payload = takePayloadOwnership ? payload : (byte[])payload.Clone();
            HasAssetManifest = assetGuids != null;
            var dependencies = new SortedSet<string>(StringComparer.Ordinal);
            if (assetGuids != null)
                foreach (string guid in assetGuids)
                {
                    dependencies.Add(NormalizeAssetGuid(guid));
                    if (dependencies.Count > 1024) throw new ArgumentException("This step uses more than 1024 assets, the most one step can hold.", nameof(assetGuids));
                }
            AssetGuids = new List<string>(dependencies).AsReadOnly();
        }

        public byte[] CopyPayload() => (byte[])payload.Clone();
        internal byte[] Payload => payload;

        internal static string NormalizeAssetGuid(string value)
        {
            if (!Guid.TryParseExact(value, "N", out var guid) || guid == Guid.Empty)
                throw new ArgumentException("Expected a nonempty Unity asset GUID (32 hex characters).");
            return guid.ToString("N");
        }

        internal HistoryRecord WithoutAssetData()
            => new HistoryRecord(Id, UtcTicks, SceneId, BranchId, "asset-deleted", 1,
                Array.Empty<byte>(), HasAssetManifest ? AssetGuids : null);

        private static void RequireText(string value, string name)
        {
            if (string.IsNullOrWhiteSpace(value) || value.Length > 1024)
                throw new ArgumentException("Expected nonempty text of at most 1024 characters.", name);
        }
    }

    public sealed class HistoryEntry
    {
        public long Sequence { get; }
        public HistoryRecord Record { get; }
        internal HistoryEntry(long sequence, HistoryRecord record) { Sequence = sequence; Record = record; }
    }

    public sealed class HistoryPage
    {
        public IReadOnlyList<HistoryEntry> Entries { get; }
        public long NextOffset { get; }
        public bool HasMore { get; }
        public long Revision { get; }
        internal HistoryPage(List<HistoryEntry> entries, long nextOffset, bool hasMore, long revision = 0)
        {
            Entries = entries.AsReadOnly();
            NextOffset = nextOffset;
            HasMore = hasMore;
            Revision = revision;
        }
    }
}
