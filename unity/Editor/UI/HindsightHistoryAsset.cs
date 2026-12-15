using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>What the Project shows for a .hindsight file (#198): never the history itself, only its summary.</summary>
    public sealed class HindsightHistoryAsset : ScriptableObject
    {
        public string sceneId = string.Empty;
        public long bytes;
        public int steps;
        public int checkpoints;
        /// <summary>Why the file could not be read or what of it is damaged, or empty.</summary>
        public string error = string.Empty;
        /// <summary>The newest steps, newest first.</summary>
        public string[] preview = new string[0];
    }
}
