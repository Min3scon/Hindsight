using System;
using System.Collections.Generic;
using UnityEngine;

namespace Hindsight.Tests.Fixtures
{
    /// <summary>A component with the kinds of serialized fields the recorder must cover (#194): arrays, nested
    /// structs in arrays and managed references. Test-only: it compiles only where the package is testable.</summary>
    public class HindsightFieldFixture : MonoBehaviour
    {
        public List<int> numbers = new List<int>();
        public Waypoint[] waypoints = new Waypoint[0];
        [SerializeReference] public Shape shape;

        [Serializable]
        public struct Waypoint
        {
            public Vector3 position;
            public string label;
        }

        [Serializable] public abstract class Shape { }
        [Serializable] public class Circle : Shape { public float radius; }
        [Serializable] public class Square : Shape { public float side; }
    }
}
