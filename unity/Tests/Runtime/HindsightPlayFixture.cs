using UnityEngine;

namespace Hindsight.Tests.Fixtures
{
    /// <summary>A game's script: it moves its object and makes one as soon as Play begins (#553). Test-only.</summary>
    public class HindsightPlayFixture : MonoBehaviour
    {
        private void Awake()
        {
            transform.localPosition = new Vector3(7, 7, 7);
            new GameObject("HS_awake");
        }
    }
}
