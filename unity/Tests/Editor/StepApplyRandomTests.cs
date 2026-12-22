using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using Debug = UnityEngine.Debug;
using Object = UnityEngine.Object;

namespace Hindsight.Editor.Tests
{
    /// <summary>The state built step by step without JSON is the state a full reload of the payloads gives, on random edits (#185).</summary>
    public class StepApplyRandomTests
    {
        private string folder; private int every;
        [SetUp] public void SetUp() { folder = Path.Combine(Path.GetTempPath(), "hs185-" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(folder); every = EngineStepWriter.CheckpointEvery; }
        [TearDown] public void TearDown() { EngineStepWriter.CheckpointEvery = every; if (Directory.Exists(folder)) Directory.Delete(folder, true); }

        // ---- exact dump: float bits, every string escaped, null told from ""
        private static string S(string s) => s == null ? "<null>" : "\"" + string.Concat(s.Select(c => c < 32 || c > 126 ? "\\u" + ((int)c).ToString("x4") : c.ToString())) + "\"";
        private static string F(float f) => f == 0 ? "0" : BitConverter.SingleToInt32Bits(f).ToString("x8");
        private static SortedDictionary<string, string> Dump(SceneState st)
        {
            var d = new SortedDictionary<string, string>(StringComparer.Ordinal);
            foreach (var p in st.Objects)
            {
                SceneObjectState s = p.Value.State;
                string k = S(p.Key);
                if (s == null) d[k + ".state"] = "<null>";
                else
                {
                    d[k + ".name"] = S(s.name); d[k + ".parent"] = S(s.parentId ?? ""); d[k + ".sib"] = s.siblingIndex.ToString(); d[k + ".active"] = s.active.ToString();
                    for (int i = 0; i < 3; i++) { d[k + ".pos" + i] = F(s.localPosition[i]); d[k + ".scl" + i] = F(s.localScale[i]); }
                    for (int i = 0; i < 4; i++) d[k + ".rot" + i] = F(s.localRotation[i]);
                    d[k + ".types"] = s.componentTypes == null ? "<null>" : string.Join("|", s.componentTypes.Select(S));
                }
                foreach (var c in p.Value.Values) foreach (var v in c.Value) d[k + "/" + S(c.Key) + "/" + S(v.Key)] = S(v.Value);
            }
            foreach (var p in st.Children) if (p.Value.Count > 0) d["children " + S(p.Key)] = string.Join(",", p.Value.Select(S));
            return d;
        }
        private static List<string> Diff(SceneState direct, SceneState json)
        {
            var a = Dump(direct); var b = Dump(json); var o = new List<string>();
            foreach (var p in a) if (!b.TryGetValue(p.Key, out string v)) o.Add(p.Key + ": direct " + p.Value + ", json nothing"); else if (v != p.Value) o.Add(p.Key + ": direct " + p.Value + ", json " + v);
            foreach (var p in b) if (!a.ContainsKey(p.Key)) o.Add(p.Key + ": direct nothing, json " + p.Value);
            return o;
        }

        private static readonly string[] Plain = { "", "a", "Cube (1)", "line\nbreak\ttab", "quote\" back\\slash", "{\"x\":[1]}", "\u00e9\u4e2d\U0001F600", "\u2028\u007f\u0001\u001f", " trail ", new string('x', 5000), "</script>&'", "1e-7", "null" };
        private static readonly string[] Types = { "UnityEngine.Transform", "UnityEngine.BoxCollider", "UnityEngine.MeshFilter", "My.Script+Nested" };

        private static float Rf(System.Random r)
        {
            switch (r.Next(6))
            {
                case 0: return r.Next(-5, 5);
                case 1: return (float)(r.NextDouble() * 2000 - 1000);
                case 2: return -0f;
                case 3: return (float)(r.NextDouble() * 1e-38);          // small and denormal
                case 4: return (float)(r.NextDouble() * 6e38 - 3e38);
                default: { float f; do f = BitConverter.Int32BitsToSingle(r.Next(int.MinValue, int.MaxValue)); while (float.IsNaN(f) || float.IsInfinity(f)); return f; }
            }
        }
        private static SceneObjectState Rs(System.Random r, string[] text) => new SceneObjectState
        {
            name = text[r.Next(text.Length)], parentId = r.Next(4) == 0 ? null : r.Next(3) == 0 ? "" : "o" + r.Next(12), siblingIndex = r.Next(-1, 12), active = r.Next(2) == 0,
            localPosition = new Vector3(Rf(r), Rf(r), Rf(r)), localRotation = new Quaternion(Rf(r), Rf(r), Rf(r), Rf(r)), localScale = new Vector3(Rf(r), Rf(r), Rf(r)),
            componentTypes = r.Next(10) == 0 ? null : Enumerable.Range(0, r.Next(4)).Select(_ => Types[r.Next(Types.Length)]).ToArray()
        };
        private static SceneStep RandomStep(System.Random r, string sceneId, string[] text)
        {
            var step = new SceneStep { SceneId = sceneId, Name = "n" };
            int n = r.Next(1, 5);
            for (int i = 0; i < n; i++)
            {
                int kind = r.Next(10);
                var c = new ObjectChange { ObjectId = "o" + r.Next(12), AssetGuids = new string[0], Type = kind < 3 ? ObjectChangeType.Created : kind < 5 ? ObjectChangeType.Deleted : ObjectChangeType.Changed, Before = Rs(r, text) };
                if (c.Type != ObjectChangeType.Deleted) c.After = Rs(r, text);
                for (int p = r.Next(6); p > 0; p--) c.Properties.Add(new PropertyChange { Component = Types[r.Next(Types.Length)] + "#" + r.Next(3), Path = "m_" + text[r.Next(text.Length)], Before = null, After = r.Next(8) == 0 ? null : text[r.Next(text.Length)] });
                for (int p = r.Next(3); p > 0; p--) c.ComponentsRemoved.Add(Types[r.Next(Types.Length)] + "#" + r.Next(3));
                for (int p = r.Next(2); p > 0; p--) c.ComponentsAdded.Add(Types[r.Next(Types.Length)] + "#" + r.Next(3));
                step.Objects.Add(c);
            }
            return step;
        }

        // the faster path against the JSON path, 20,000 random steps, compared to the bit
        [Test] public void TheFastApplyEqualsTheJsonApplyOnRandomSteps()
        {
            var r = new System.Random(285); int compared = 0;
            for (int run = 0; run < 200; run++)
            {
                var a = new SceneState(); var b = new SceneState();
                for (int i = 0; i < 100; i++, compared++)
                {
                    SceneStep s = RandomStep(r, "s", Plain);
                    a.Apply(s); b.Apply(JournalStepWriter.ToRecord(s).CopyPayload());
                    List<string> d = Diff(a, b);
                    if (d.Count > 0) Assert.Fail("run " + run + " step " + i + ": " + d.Count + " differences\n" + string.Join("\n", d.Take(6).Select(x => x.Substring(0, Math.Min(300, x.Length)))));
                }
            }
            Debug.Log("StepApplyRandom: " + compared + " random steps, no difference");
        }


        [Test] public void TheWritersStateEqualsAFullReload([Values(1, 2, 3, 4)] int seed)
        {
            EngineStepWriter.CheckpointEvery = 13;
            var r = new System.Random(seed);
            string path = Path.Combine(folder, "e.journal");
            var w = new EngineStepWriter(path, null, null, _ => null);
            int compared = 0;
            try
            {
                w.Baseline("s", new SceneState());
                for (int op = 0; op < 600; op++)
                {
                    int k = r.Next(100);
                    if (k < 75) w.Write(RandomStep(r, "s", Plain));
                    else if (k < 92) { List<string> bs = w.BranchesOf("s"); string b = k < 88 ? w.BranchOf("s") : bs[r.Next(bs.Count)]; w.MoveCursor("s", b, k < 88 ? Math.Max(0, w.Position("s") + r.Next(-6, 7)) : r.Next(w.StepCount("s", b) + 1)); }
                    else if (k < 95) w.Saved("s");
                    else if (k < 97) { w.Dispose(); w = new EngineStepWriter(path, null, null, _ => null); }
                    if (op % 5 != 0) continue;
                    var replay = new SceneState();
                    for (int i = 0; i < w.Position("s"); i++) replay.Apply(w.RecordAt("s", i).CopyPayload());
                    List<string> d = Diff(w.StateNow("s"), replay);
                    if (d.Count > 0) Assert.Fail("op " + op + ": " + string.Join("\n", d.Take(6)));
                    compared++;
                }
                Debug.Log("StepApplyRandom: seed " + seed + ": " + w.BranchesOf("s").Count + " branches, " + compared + " full reloads equal");
            }
            finally { w.Dispose(); }
        }

        // the real recorder: children made below known and new roots without Undo, hidden ones, hostile text; against the live scene and a full reload
        [UnityTest, Timeout(600000)] public IEnumerator ChildCreationIsRecordedAsTheSceneIs()
        {
            EngineStepWriter.CheckpointEvery = 7;
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            yield return CheckpointTests.WaitUntil(() => HindsightSceneCapture.IsRecording, "recording to start");
            var w = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
            string id = HindsightSceneCapture.GetSceneIdForHistory(scene);
            var r = new System.Random(36); var objects = new List<GameObject>(); int compared = 0;
            for (int op = 0; op < 45; op++)
            {
                objects.RemoveAll(o => o == null);
                int before = w.StepCount(id);
                Undo.IncrementCurrentGroup();
                int k = objects.Count < 3 ? 0 : r.Next(8);
                GameObject t = objects.Count > 0 ? objects[r.Next(objects.Count)] : null;
                if (k <= 3)
                {
                    // a tree of 1 to 6 objects, under the root or under a known object, with Undo or only a dirty mark
                    GameObject top = null; var tree = new List<GameObject>();
                    for (int i = r.Next(1, 7); i > 0; i--)
                    {
                        var g = new GameObject(Plain[1 + r.Next(Plain.Length - 1)]);
                        if (r.Next(3) == 0) g.AddComponent<TextMesh>().text = r.Next(3) == 0 ? "x\ud800\0y" : Plain[r.Next(Plain.Length)];
                        if (r.Next(12) == 0 && top != null) g.hideFlags = HideFlags.HideInHierarchy;
                        g.transform.SetParent(top == null ? (t != null && r.Next(3) > 0 ? t.transform : null) : tree[r.Next(tree.Count)].transform, false);
                        g.transform.localPosition = new Vector3(Mathf.Clamp(Rf(r), -1e6f, 1e6f), 0.1f, 1f / 3);
                        top ??= g; tree.Add(g);
                    }
                    if (r.Next(2) == 0) Undo.RegisterCreatedObjectUndo(top, "Create"); else EditorSceneManager.MarkSceneDirty(scene);
                    objects.AddRange(tree.Where(g => g.hideFlags == 0));
                }
                else if (k == 4) { GameObject p = objects[r.Next(objects.Count)]; if (p.transform.IsChildOf(t.transform)) Undo.SetTransformParent(t.transform, null, "Unparent"); else Undo.SetTransformParent(t.transform, p.transform, "Parent"); Undo.RecordObject(t, "n"); t.name = "re" + op; }
                else if (k == 5) { GameObject p = objects[r.Next(objects.Count)]; if (!p.transform.IsChildOf(t.transform)) t.transform.SetParent(p.transform, false); new GameObject("under" + op).transform.SetParent(t.transform, false); }
                else if (k == 6) Undo.DestroyObjectImmediate(t);
                else if (op % 2 == 0) Undo.PerformUndo(); else { Undo.RecordObject(t.transform, "Move"); t.transform.localPosition += Vector3.one; }
                double end = EditorApplication.timeSinceStartup + 20;
                while (w.StepCount(id) == before && EditorApplication.timeSinceStartup < end) yield return null;
                yield return CheckpointTests.Quiet(w, id);
                List<string> live = CheckpointTests.Live(scene).Differences(w.StateNow(id), 4);
                if (live.Count > 0) Assert.Fail("op " + op + " kind " + k + ", live scene against the recorded state:\n" + string.Join("\n", live.Select(x => x.Substring(0, Math.Min(400, x.Length)))));
                // full reload: every payload from the first checkpoint
                SceneState replay = w.StateAt(id, 0, out _).Clone();
                for (int i = 0; i < w.Position(id); i++) replay.Apply(w.RecordAt(id, i).CopyPayload());
                List<string> d = Diff(w.StateNow(id), replay);
                if (d.Count > 0) Assert.Fail("op " + op + " kind " + k + ", fast state against the full reload:\n" + string.Join("\n", d.Take(6).Select(x => x.Substring(0, Math.Min(400, x.Length)))));
                compared++;
            }
            Debug.Log("StepApplyRandom: " + compared + " operations, " + w.StepCount(id) + " steps, " + objects.Count + " objects: live scene, fast state and full reload equal");
        }
    }
}
