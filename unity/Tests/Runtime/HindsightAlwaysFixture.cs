using UnityEngine;

namespace Hindsight.Tests.Fixtures
{
    /// <summary>A script that runs in Edit Mode too: it moves its object each time the scene is loaded, so also after Stop (#553). Test-only.</summary>
    [ExecuteAlways]
    public class HindsightAlwaysFixture : MonoBehaviour
    {
        private void OnEnable() => transform.localPosition += Vector3.up;
    }
}
