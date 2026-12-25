using System;
using Hindsight.Data;

namespace Hindsight.Editor
{
    /// <summary>A scene's timeline, read from the engine journal's steps (#180): the live writer while recording, so a
    /// step is on it as soon as it is written, or the journal as read while not. None when there is no journal.</summary>
    public sealed class HindsightSceneHistory : IDisposable
    {
        private readonly string sceneId;
        private readonly EngineStepWriter store;
        public string JournalPath => store?.JournalPath ?? string.Empty;

        public int Count => store != null ? store.StepCount(sceneId) : 0;

        public HindsightSceneHistory(EngineStepWriter store, string sceneId)
        {
            this.store = store;
            this.sceneId = sceneId ?? string.Empty;
        }

        internal byte[] FirstStep => store?.FirstStep(sceneId);

        public HistoryRecord ReadAt(int index)
        {
            if (store == null) throw new ArgumentOutOfRangeException(nameof(index));
            return store.RecordAt(sceneId, index);
        }

        /// <summary>The steps of the scene's damaged checkpoints and how many it has (the self-check's, #274).</summary>
        public System.Collections.Generic.List<int> DamagedCheckpoints(out int count)
        {
            count = 0;
            return store != null ? store.DamagedCheckpoints(sceneId, out count) : new System.Collections.Generic.List<int>();
        }

        public void Dispose() { }
    }
}
