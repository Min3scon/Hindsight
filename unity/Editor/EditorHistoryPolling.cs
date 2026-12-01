using System;
using UnityEditor;

namespace Hindsight.Data
{
    /// <summary>Explicit opt-in scheduling. Creating the assembly never starts recording.</summary>
    public sealed class EditorHistoryPolling : IDisposable
    {
        private readonly HistoryDataLayer data;
        private readonly double intervalSeconds;
        private double nextPoll;
        private bool disposed;

        public EditorHistoryPolling(HistoryDataLayer data, double intervalSeconds = 0.1)
        {
            this.data = data ?? throw new ArgumentNullException(nameof(data));
            if (double.IsNaN(intervalSeconds) || double.IsInfinity(intervalSeconds) || intervalSeconds < 0.01)
                throw new ArgumentOutOfRangeException(nameof(intervalSeconds));
            this.intervalSeconds = intervalSeconds;
            EditorApplication.update += Update;
            EditorApplication.quitting += Dispose;
            AssemblyReloadEvents.beforeAssemblyReload += Dispose;
        }

        private void Update()
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling || EditorApplication.isUpdating) return;
            double now = EditorApplication.timeSinceStartup;
            if (now < nextPoll) return;
            nextPoll = now + intervalSeconds;
            data.Poll();
        }

        public void Dispose()
        {
            if (disposed) return;
            disposed = true;
            EditorApplication.update -= Update;
            EditorApplication.quitting -= Dispose;
            AssemblyReloadEvents.beforeAssemblyReload -= Dispose;
        }
    }
}
