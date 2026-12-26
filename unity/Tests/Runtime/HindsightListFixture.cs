using System;
using System.Collections.Generic;
using UnityEngine;

namespace Hindsight.Tests.Fixtures
{
    /// <summary>Lists that are not empty in a new component, and lists inside list elements. Test-only.</summary>
    public class HindsightListFixture : MonoBehaviour
    {
        public string text = "";
        public List<string> texts = new List<string>();
        public List<string> lines = new List<string> { "first" };
        public List<Group> groups = new List<Group>();
        [SerializeReference] public List<HindsightReferenceFixture.Node> nodes = new List<HindsightReferenceFixture.Node>();
        public Odd odd = new Odd();

        [Serializable] public class Group { public string name = ""; public List<string> words = new List<string>(); }
        [Serializable] public class Odd { public Sized Array = new Sized(); }
        [Serializable] public class Sized { public float size; }
    }
}
