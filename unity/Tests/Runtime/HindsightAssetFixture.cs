using UnityEngine;

namespace Hindsight.Tests.Fixtures
{
    /// <summary>A ScriptableObject asset whose fields the asset history must record and restore (#195). Test-only.</summary>
    public class HindsightAssetFixture : ScriptableObject
    {
        public int count;
        public string label = "";
    }
}
