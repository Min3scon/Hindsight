using UnityEngine;

namespace Hindsight.Editor
{
    public sealed class HindsightColours : ScriptableObject
    {
        public Color elapsed = new Color(1f, 0.53f, 0f, 1f);
        public Color remaining = new Color(0.36f, 0.30f, 0.28f, 1f);
        public Color playhead = new Color(1f, 0.85f, 0.65f, 1f);
    }
}
