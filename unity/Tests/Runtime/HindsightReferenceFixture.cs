using System;
using System.Collections.Generic;
using UnityEngine;

namespace Hindsight.Tests.Fixtures
{
    /// <summary>Managed references in every arrangement a change inside one can be reported from. Test-only.</summary>
    public class HindsightReferenceFixture : MonoBehaviour
    {
        [SerializeReference] public Node a;
        [SerializeReference] public Node b;
        [SerializeReference] public List<Node> list = new List<Node>();
        public int[] numbers = { };
        public List<string> texts = new List<string>();
        public List<Item> items = new List<Item>();
        public List<GameObject> objects = new List<GameObject>();

        [Serializable] public class Node { public string s = ""; public float f; public int[] numbers = { 1 }; public List<Item> items = new List<Item>(); public GameObject to; [SerializeReference] public Node inner; }
        [Serializable] public class Item { public string s = ""; public int[] numbers = { 1 }; }
        [Serializable] public class Leaf : Node { public int extra; }
    }
}
