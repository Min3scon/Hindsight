using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Events;

namespace Hindsight.Tests.Fixtures
{
    /// <summary>A component that points at other objects in every way a script can (#419). Test-only.</summary>
    public class HindsightReferenceFixture : MonoBehaviour
    {
        public GameObject target;
        public Component part;
        public GameObject[] array = new GameObject[0];
        public List<Transform> list = new List<Transform>();
        public Outer nested = new Outer();
        [SerializeReference] public Holder managed;
        public UnityEvent done = new UnityEvent();

        [Serializable] public class Outer { public Inner inner = new Inner(); }
        [Serializable] public class Inner { public Rigidbody body; }
        [Serializable] public class Holder { public Transform at; }
    }
}
