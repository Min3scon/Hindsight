using System;
using System.Collections.Generic;
using UnityEngine;
public class BrkMover : MonoBehaviour
{
    [Serializable] public class Shape { public string name = "s"; }
    [Serializable] public class Round : Shape { public float radius = 1; }
    public float speed = 1; public string note = ""; public GameObject target; public BrkData data; public Material material;
    public List<Transform> path = new List<Transform>(); public AnimationCurve curve = AnimationCurve.Linear(0, 0, 1, 1); public Color colour = Color.red;
    [SerializeReference] public Shape shape;
}
