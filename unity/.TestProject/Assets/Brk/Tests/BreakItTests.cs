using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using Hindsight.Editor;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.Animations;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.Tilemaps;
using UnityEngine.UI;
using Object = UnityEngine.Object;
using SnapMap = System.Collections.Generic.SortedDictionary<string, string>;

namespace Brk
{
    /// <summary>Attacks Hindsight through its public API only. HS_BRK_SEEDS ("1,2,3") picks the seeds, HS_BRK_OUT the log folder.
    /// A case notes every problem and goes on; it fails at the end with all of them.</summary>
    public class BreakItTests
    {
        private const string Dir = "Assets/BrkTmp", Keep = "Assets/BrkKeep", StateKey = "Brk.State";
        private const double Limit = 1000, Quiet = 0.7;
        public static int[] Seeds => (Environment.GetEnvironmentVariable("HS_BRK_SEEDS") ?? "1").Split(',').Select(int.Parse).ToArray();

        [Serializable] private class Mark { public string scene, branch, file; public int step; }
        [Serializable] private class State { public string name, path; public int seed, files; public double jump, recorder, frame; public List<string> bad = new List<string>(); public List<Mark> marks = new List<Mark>(); }

        private State s;
        private System.Random r;
        private bool allowErrors;
        private double lastFrame, lastRecorder;
        private readonly Dictionary<string, SnapMap> cache = new Dictionary<string, SnapMap>();
        private static IHistoryJumps Jumps => HindsightRestore.Instance;
        private static EngineStepWriter Writer => HindsightSceneCapture.DefaultWriter as EngineStepWriter;
        private static string Id(Scene scene) => HindsightSceneCapture.GetSceneIdForHistory(scene);

        // ---- Bench

        private void Begin(string name, int seed)
        {
            Directory.CreateDirectory(Plain.Out + "/state"); Directory.CreateDirectory(Plain.Out + "/cases"); Directory.CreateDirectory(Plain.Out + "/keep");
            s = new State { name = name, seed = seed, path = Dir + "/" + name + seed + ".unity" };
            File.AppendAllText(Plain.Out + "/results.tsv", name + "\t" + seed + "\tSTART\n");
            File.Delete(LogFile);
            if (!AssetDatabase.IsValidFolder(Dir)) AssetDatabase.CreateFolder("Assets", "BrkTmp");
            Listen();
        }
        private void Listen()
        {
            LogAssert.ignoreFailingMessages = true; // collected below, so one message doesn't hide the rest
            r = new System.Random(s.seed * 7919 + s.name.Length + s.files);
            Application.logMessageReceived -= OnLog; Application.logMessageReceived += OnLog;
        }
        private void Park() { SessionState.SetString(StateKey, JsonUtility.ToJson(s)); }
        private void Resume() { if (s == null) { s = JsonUtility.FromJson<State>(SessionState.GetString(StateKey, "")); Listen(); } SessionState.EraseString(StateKey); }
        private static bool Parked => SessionState.GetString(StateKey, "").Length > 0;
        private string LogFile => Plain.Out + "/cases/" + s.name + "-" + s.seed + ".log";
        private void Say(string line) => File.AppendAllText(LogFile, line + "\n");
        private void Bad(string line) { s.bad.Add(line); Say("PROBLEM " + line); }
        private void OnLog(string text, string stack, LogType type)
        {
            if (type == LogType.Log) return;
            string line = type + ": " + text.Replace('\n', ' ') + (type == LogType.Warning ? "" : " @ " + stack.Replace('\n', ' '));
            if (line.Length > 700) line = line.Substring(0, 700);
            if (type == LogType.Exception || type != LogType.Warning && !allowErrors) Bad("CONSOLE " + line); else Say("console " + line);
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            if (EditorApplication.isPlaying) yield return new ExitPlayMode();
            if (s == null && Parked) Resume(); // it stopped inside a reload
            if (s == null) yield break;
            string outcome = TestContext.CurrentContext.Result.Message ?? "";
            if (outcome.Length > 0 && s.bad.Count == 0) Say("STOPPED " + outcome);
            Application.logMessageReceived -= OnLog;
            bool failed = s.bad.Count > 0 || outcome.Length > 0;
            File.AppendAllText(Plain.Out + "/results.tsv", string.Join("\t", s.name, s.seed, failed ? "FAIL" : "PASS", s.bad.Count + " problems", "jump " + s.jump.ToString("0") + " ms", "recorder " + s.recorder.ToString("0") + " ms", "frame " + s.frame.ToString("0") + " ms", (s.bad.FirstOrDefault() ?? outcome).Replace('\n', ' ').Replace('\t', ' ')) + "\n");
            LogAssert.ignoreFailingMessages = true;
            EditorSettings.enterPlayModeOptionsEnabled = false;
            if (StageUtility.GetCurrentStage() != StageUtility.GetMainStage()) StageUtility.GoToMainStage();
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            AssetDatabase.DeleteAsset(Dir);
            foreach (Mark m in s.marks) if (File.Exists(m.file)) File.Delete(m.file);
            s = null;
        }
        private void End() { Say("END " + s.bad.Count + " problems"); Assert.IsEmpty(s.bad, s.bad.Count + " problems, see " + LogFile + "\n" + string.Join("\n", s.bad.Take(8))); }

        // ---- Checks

        private void Same(SnapMap want, Scene scene, string what)
        {
            List<string> d = Snap.Diff(want, Snap.Take(scene));
            if (d.Count > 0) Bad("SCENE " + what + ": " + d.Count + " values differ: " + string.Join(" || ", d.Take(5)));
        }
        private void Timed(string what, Action action)
        {
            var clock = Stopwatch.StartNew();
            try { action(); } catch (Exception e) { Bad("THROWN in " + what + ": " + e.GetType().Name + " " + e.Message + " @ " + (e.StackTrace ?? "").Split('\n')[0]); }
            double ms = clock.Elapsed.TotalMilliseconds;
            s.jump = Math.Max(s.jump, ms);
            if (ms > Limit) Bad("SLOW " + what + " took " + ms.ToString("0") + " ms");
        }
        /// <summary>Waits until no step has come for a while; watches every frame's length and the recorder's own share of it.</summary>
        private IEnumerator Settle(Scene scene)
        {
            double end = EditorApplication.timeSinceStartup + 60;
            while (!HindsightSceneCapture.IsRecording && EditorApplication.timeSinceStartup < end) yield return null;
            if (!HindsightSceneCapture.IsRecording) { Bad("RECORDER is not recording: " + HindsightSceneCapture.LastError); yield break; }
            int count = Writer.TotalSteps;
            double until = EditorApplication.timeSinceStartup + Quiet;
            lastFrame = EditorApplication.timeSinceStartup; lastRecorder = HindsightSceneCapture.RecorderTime.TotalMilliseconds;
            while (EditorApplication.timeSinceStartup < until)
            {
                yield return null;
                double now = EditorApplication.timeSinceStartup, recorder = HindsightSceneCapture.RecorderTime.TotalMilliseconds;
                double frame = (now - lastFrame) * 1000, own = recorder - lastRecorder;
                s.frame = Math.Max(s.frame, frame); s.recorder = Math.Max(s.recorder, own);
                if (own > Limit) Bad("SLOW the recorder took " + own.ToString("0") + " ms in one frame"); else if (frame > Limit) Say("a frame took " + frame.ToString("0") + " ms, the recorder " + own.ToString("0") + " ms of it");
                lastFrame = now; lastRecorder = recorder;
                if (Writer != null && Writer.TotalSteps != count) { count = Writer.TotalSteps; until = now + Quiet; }
            }
        }
        private void Remember(Scene scene, SnapMap snap)
        {
            string id = Id(scene), branch = Jumps.Branch(id), file = Plain.Out + "/state/" + s.name + s.seed + "-" + s.files++ + ".snap";
            int step = Jumps.Position(id);
            s.marks.RemoveAll(m => m.scene == id && m.branch == branch && m.step == step);
            s.marks.Add(new Mark { scene = id, branch = branch, step = step, file = file });
            Snap.Write(file, snap);
        }
        private IEnumerator Start(Scene scene) { yield return Settle(scene); Remember(scene, Snap.Take(scene)); }

        /// <summary>One user operation: recording it must not touch the scene, and a changed scene must be a step.</summary>
        private IEnumerator Do(Scene scene, string what, Action action)
        {
            SnapMap before = Snap.Take(scene);
            string id = Id(scene), at = Jumps.Branch(id) + "/" + Jumps.Position(id);
            Undo.IncrementCurrentGroup();
            try { action(); } catch (Exception e) { Say("the operation itself failed: " + what + ": " + e.Message); }
            Undo.FlushUndoRecordObjects();
            SnapMap after = Snap.Take(scene);
            yield return Settle(scene);
            Same(after, scene, "changed by recording '" + what + "'");
            string now = Jumps.Branch(id) + "/" + Jumps.Position(id);
            Say(what + ": " + at + " -> " + now);
            if (now == at && Snap.Diff(before, after).Count > 0) Bad("LOST no step for '" + what + "': " + string.Join(" || ", Snap.Diff(before, after).Take(3)));
            Remember(scene, after);
        }
        private IEnumerator Walk(Scene scene, int most = 8)
        {
            string id = Id(scene), branch = Jumps.Branch(id); int head = Jumps.Position(id), total = Writer.TotalSteps;
            List<Mark> marks = s.marks.Where(m => m.scene == id).OrderBy(_ => r.Next()).Take(most).ToList();
            marks.AddRange(s.marks.Where(m => m.scene == id && m.branch == branch && m.step == head));
            foreach (Mark m in marks)
            {
                Timed("jump to " + m.step, () => Jumps.JumpTo(id, m.step, m.branch));
                Same(Snap.Load(m.file), scene, "after a jump to step " + m.step + " of " + head);
                yield return null;
            }
            yield return Settle(scene);
            if (Writer.TotalSteps != total) Bad("STEPS jumps made " + (Writer.TotalSteps - total) + " steps");
        }
        private IEnumerator UndoWorks(Scene scene)
        {
            SnapMap before = Snap.Take(scene);
            var made = new GameObject("HS_undo"); Undo.IncrementCurrentGroup(); Undo.RegisterCreatedObjectUndo(made, "Create"); Undo.FlushUndoRecordObjects();
            SnapMap after = Snap.Take(scene);
            yield return Settle(scene);
            Timed("undo", Undo.PerformUndo); Same(before, scene, "after the user's undo"); yield return Settle(scene);
            Timed("redo", Undo.PerformRedo); Same(after, scene, "after the user's redo"); yield return Settle(scene);
            Timed("undo", Undo.PerformUndo); Same(before, scene, "after a second undo"); yield return Settle(scene);
        }
        private IEnumerator SaveAndReopen(Scene scene, Action<Scene> then)
        {
            SnapMap was = Snap.Take(scene); string path = scene.path;
            Timed("save", () => EditorSceneManager.SaveScene(scene)); yield return Settle(scene);
            Same(was, scene, "changed by saving"); if (scene.isDirty) Bad("DIRTY the scene is unsaved again after a save");
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single); yield return null;
            Scene again = EditorSceneManager.OpenScene(path); yield return Settle(again);
            Same(was, again, "after reopening"); then(again);
        }
        private Scene New(string path = null, NewSceneMode mode = NewSceneMode.Single)
        {
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, mode);
            EditorSceneManager.SaveScene(scene, path ?? s.path);
            SceneManager.SetActiveScene(scene);
            return scene;
        }
        private static GameObject Put(string name, params Type[] parts) { var go = new GameObject(name, parts); Undo.RegisterCreatedObjectUndo(go, "Create " + name); return go; }
        private static List<GameObject> All(Scene scene) => scene.GetRootGameObjects().SelectMany(g => g.GetComponentsInChildren<Transform>(true)).Select(t => t.gameObject).ToList();

        /// <summary>One random edit that Undo can take back.</summary>
        private IEnumerator Edit(Scene scene)
        {
            List<GameObject> all = All(scene);
            int kind = all.Count < 3 ? 0 : r.Next(9), n = r.Next(1000);
            GameObject a = all.Count > 0 ? all[r.Next(all.Count)] : null, b = all.Count > 0 ? all[r.Next(all.Count)] : null;
            yield return Do(scene, "edit " + kind + " on " + (a == null ? "-" : a.name), () =>
            {
                switch (kind)
                {
                    case 0: GameObject cube = GameObject.CreatePrimitive((PrimitiveType)r.Next(4)); cube.name = "HS_" + n; SceneManager.MoveGameObjectToScene(cube, scene); Undo.RegisterCreatedObjectUndo(cube, "Create"); break;
                    case 1: Undo.RecordObject(a.transform, "Move"); a.transform.localPosition += new Vector3(n, 1.5f, -n / 3f); a.transform.localRotation = Quaternion.Euler(n, 2 * n, 0); break;
                    case 2: Undo.RecordObject(a, "Rename"); a.name = "HS \u00e9\"/" + n; a.layer = n % 8; break;
                    case 3: Undo.RecordObject(a, "Active"); a.SetActive(!a.activeSelf); break;
                    case 4: BrkMover m = a.GetComponent<BrkMover>(); if (m == null) m = Undo.AddComponent<BrkMover>(a); Undo.RecordObject(m, "Fields"); m.speed = n / 7f; m.target = b; m.note = "n" + n; m.path.Add(b.transform); m.shape = new BrkMover.Round { radius = n }; m.curve.AddKey(n, n); break;
                    case 5: if (a != b && !b.transform.IsChildOf(a.transform)) Undo.SetTransformParent(a.transform, b.transform, "Parent"); else Undo.SetTransformParent(a.transform, null, "Unparent"); break;
                    case 6: Undo.DestroyObjectImmediate(a); break;
                    case 7: Undo.RegisterCompleteObjectUndo(a.transform, "Order"); Undo.SetSiblingIndex(a.transform, 0, "Order"); break;
                    default: Rigidbody body = a.GetComponent<Rigidbody>(); if (body != null) Undo.DestroyObjectImmediate(body); else Undo.AddComponent<Rigidbody>(a).mass = n + 1; break;
                }
            });
        }
        private IEnumerator Edits(Scene scene, int n) { for (int i = 0; i < n; i++) yield return Edit(scene); }

        private static string Kinds(Scene scene)
        {
            var kinds = new List<string>();
            using (var history = new HindsightSceneHistory(Writer, Id(scene))) for (int i = 0; i < history.Count; i++) kinds.Add(history.ReadAt(i).Kind);
            return string.Join(", ", kinds);
        }
        private static string Roots(Scene scene) => string.Join(" ", scene.GetRootGameObjects().Select(g => g.name + "@" + g.transform.GetSiblingIndex()));

        // ---- Verdicts: the smallest sequence of each problem of the first round

        [UnityTest] public IEnumerator Verdict_PlayModeSteps([Values(0, 1, 2, 3)] int how)
        {
            Begin("Verdict_PlayModeSteps", how); Scene scene = New(); yield return Start(scene);
            yield return Do(scene, "a cube", () => Put("HS_a"));
            EditorSettings.enterPlayModeOptionsEnabled = true; EditorSettings.enterPlayModeOptions = EnterPlayModeOptions.DisableDomainReload;
            yield return new EnterPlayMode(false);
            GameObject a = GameObject.Find("HS_a");
            if (how == 1) a.transform.position = Vector3.one * 77;
            if (how == 2) { Undo.RecordObject(a.transform, "Play"); a.transform.position = Vector3.one * 77; }
            if (how == 3) Put("HS_made_in_play");
            for (double t = EditorApplication.timeSinceStartup + 1; EditorApplication.timeSinceStartup < t;) yield return null;
            yield return new ExitPlayMode(); scene = SceneManager.GetActiveScene(); yield return Settle(scene);
            Say("steps: " + Kinds(scene));
            if (Jumps.Position(Id(scene)) != s.marks.Last().step) Bad("STEPS Play Mode moved the position to " + Jumps.Position(Id(scene)));
            End();
        }
        [UnityTest] public IEnumerator Verdict_ReferenceToADeletedObject()
        {
            Begin("Verdict_Reference", 0); Scene scene = New(); yield return Start(scene);
            yield return Do(scene, "a target and a script that names it", () => { GameObject t = Put("HS_target"); Undo.AddComponent<BrkMover>(Put("HS_m")).target = t; });
            yield return Do(scene, "delete the target", () => Undo.DestroyObjectImmediate(GameObject.Find("HS_target")));
            yield return Walk(scene); End();
        }
        [UnityTest] public IEnumerator Verdict_RootOrder()
        {
            Begin("Verdict_RootOrder", 0); Scene scene = New(); yield return Start(scene);
            for (int i = 0; i < 3; i++) { int n = i; yield return Do(scene, "object " + n, () => Put("HS_" + n)); }
            yield return Do(scene, "the last one first", () => Undo.SetSiblingIndex(GameObject.Find("HS_2").transform, 0, "Order"));
            Say("before the jump: " + Roots(scene)); Jumps.JumpTo(Id(scene), Jumps.Position(Id(scene)) - 1, Jumps.Branch(Id(scene))); Say("after the jump: " + Roots(scene));
            yield return Walk(scene); End();
        }
        [UnityTest] public IEnumerator Verdict_ManagedReference()
        {
            Begin("Verdict_ManagedReference", 0); Scene scene = New(); yield return Start(scene);
            yield return Do(scene, "a script", () => Undo.AddComponent<BrkMover>(Put("HS_m")));
            foreach (int n in new[] { 501, 505 }) yield return Do(scene, "a new shape " + n, () => { BrkMover m = GameObject.Find("HS_m").GetComponent<BrkMover>(); Undo.RecordObject(m, "Shape"); m.shape = new BrkMover.Round { radius = n }; });
            yield return Walk(scene); End();
        }

        // ---- Cases

        [UnityTest, Timeout(1800000)] public IEnumerator RandomDriver([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("RandomDriver", seed); Scene scene = New();
            yield return Start(scene); yield return Edits(scene, 12); yield return Walk(scene);
            yield return SaveAndReopen(scene, x => scene = x);
            yield return Edits(scene, 4); yield return Walk(scene); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator SeveralScenes([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("SeveralScenes", seed);
            var open = new List<Scene> { New() };
            for (int i = 1; i < 3; i++) open.Add(New(Dir + "/More" + i + "_" + seed + ".unity", NewSceneMode.Additive));
            foreach (Scene x in open) yield return Start(x);
            for (int i = 0; i < 9; i++) { SceneManager.SetActiveScene(open[r.Next(3)]); yield return Edit(open[r.Next(3)]); }
            string path = open[1].path; EditorSceneManager.SaveScene(open[1]); SnapMap was = Snap.Take(open[1]);
            SceneManager.SetActiveScene(open[0]);
            yield return Do(open[0], "an edit pending while another scene is unloaded", () => { Put("HS_pending"); EditorSceneManager.CloseScene(open[1], false); });
            yield return Edits(open[2], 2);
            open[1] = EditorSceneManager.OpenScene(path, OpenSceneMode.Additive); yield return Settle(open[1]);
            Same(was, open[1], "unloaded and loaded again");
            foreach (Scene x in open) { SceneManager.SetActiveScene(x); Remember(x, Snap.Take(x)); yield return Walk(x, 5); }
            yield return UndoWorks(open[2]); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator Prefabs([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("Prefabs", seed); Scene scene = New(); yield return Start(scene);
            string inner = Dir + "/Inner.prefab", outer = Dir + "/Outer.prefab"; GameObject one = null, two = null;
            yield return Do(scene, "make nested prefabs", () =>
            {
                GameObject i = GameObject.CreatePrimitive(PrimitiveType.Cube); i.name = "Inner"; PrefabUtility.SaveAsPrefabAsset(i, inner); Object.DestroyImmediate(i);
                var o = new GameObject("Outer"); ((GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(inner))).transform.SetParent(o.transform); PrefabUtility.SaveAsPrefabAsset(o, outer); Object.DestroyImmediate(o);
                one = (GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(outer), scene); Undo.RegisterCreatedObjectUndo(one, "One");
                two = (GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(outer), scene); Undo.RegisterCreatedObjectUndo(two, "Two");
            });
            for (int i = 0; i < 7; i++)
            {
                int n = r.Next(100), kind = i < 5 ? i : r.Next(5); GameObject g = r.Next(2) == 0 ? one : two;
                yield return Do(scene, "prefab operation " + kind, () =>
                {
                    Transform child = g.transform.GetChild(0);
                    if (kind == 0) { Undo.RecordObject(child, "Override"); child.localPosition = new Vector3(n, 1, 2); }
                    else if (kind == 1) { Undo.AddComponent<Light>(g).intensity = n; Put("HS_added" + n).transform.SetParent(g.transform); }
                    else if (kind == 2) PrefabUtility.ApplyPrefabInstance(g, InteractionMode.UserAction);
                    else if (kind == 3) { Undo.RecordObject(child, "Override"); child.localScale = Vector3.one * (n + 2); PrefabUtility.RecordPrefabInstancePropertyModifications(child); PrefabUtility.RevertPrefabInstance(g, InteractionMode.UserAction); }
                    else
                    {
                        PrefabStage stage = PrefabStageUtility.OpenPrefab(inner); GameObject root = stage.prefabContentsRoot;
                        Undo.RecordObject(root.transform, "Stage"); root.transform.localScale = new Vector3(1, n + 1, 1); Undo.AddComponent<AudioSource>(root);
                        PrefabUtility.SaveAsPrefabAsset(root, inner); stage.ClearDirtiness(); StageUtility.GoToMainStage();
                    }
                });
            }
            yield return Walk(scene); yield return SaveAndReopen(scene, x => scene = x); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator PlayModeReloadOn([ValueSource(nameof(Seeds))] int seed)
        {
            if (!Parked) { Begin("PlayModeReloadOn", seed); New(); yield return Start(SceneManager.GetActiveScene()); yield return Edits(SceneManager.GetActiveScene(), 4); yield return SaveAndReopen(SceneManager.GetActiveScene(), x => Remember(x, Snap.Take(x))); EditorSettings.enterPlayModeOptionsEnabled = false; Park(); yield return new EnterPlayMode(true); }
            Resume(); PlayEdits(); Park(); yield return new ExitPlayMode();
            Resume(); yield return AfterPlay(); End();
        }
        [UnityTest, Timeout(1800000)] public IEnumerator PlayModeReloadOff([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("PlayModeReloadOff", seed); New(); yield return Start(SceneManager.GetActiveScene()); yield return Edits(SceneManager.GetActiveScene(), 4);
            EditorSettings.enterPlayModeOptionsEnabled = true; EditorSettings.enterPlayModeOptions = seed % 2 == 0 ? EnterPlayModeOptions.DisableDomainReload : EnterPlayModeOptions.DisableDomainReload | EnterPlayModeOptions.DisableSceneReload;
            yield return new EnterPlayMode(false); PlayEdits(); for (double t = EditorApplication.timeSinceStartup + 1; EditorApplication.timeSinceStartup < t;) yield return null;
            yield return new ExitPlayMode(); yield return AfterPlay(); End();
        }
        private void PlayEdits()
        {
            foreach (GameObject g in All(SceneManager.GetActiveScene()).Take(3)) { Undo.RecordObject(g.transform, "Play"); g.transform.position = Vector3.one * 77; g.name = "HS_play"; }
            Put("HS_made_in_play");
        }
        private IEnumerator AfterPlay()
        {
            Scene scene = SceneManager.GetActiveScene(); yield return Settle(scene);
            Mark last = s.marks.Last(); Same(Snap.Load(last.file), scene, "after Play Mode");
            if (Jumps.Position(Id(scene)) != last.step) Bad("STEPS Play Mode moved the position from " + last.step + " to " + Jumps.Position(Id(scene)) + "; steps: " + Kinds(scene));
            yield return Edits(scene, 2); yield return Walk(scene); yield return UndoWorks(scene);
        }

        [UnityTest, Timeout(1800000)] public IEnumerator RecompileMidRecording([ValueSource(nameof(Seeds))] int seed)
        {
            if (!Parked)
            {
                Begin("RecompileMidRecording", seed); New(); Scene first = SceneManager.GetActiveScene(); yield return Start(first); yield return Edits(first, 5);
                Undo.IncrementCurrentGroup(); GameObject made = Put("HS_pending"); Undo.AddComponent<BoxCollider>(made).size = Vector3.one * 3; Undo.FlushUndoRecordObjects();
                for (int i = r.Next(4); i > 0; i--) yield return null; // the edit is still pending, or half reported
                Snap.Write(Plain.Out + "/state/pending.snap", Snap.Take(first)); Park();
                EditorUtility.RequestScriptReload(); yield return new WaitForDomainReload();
            }
            Resume(); Scene scene = SceneManager.GetActiveScene(); yield return Settle(scene);
            SnapMap want = Snap.Load(Plain.Out + "/state/pending.snap"); Same(want, scene, "after the reload");
            if (Jumps.Position(Id(scene)) == s.marks.Last().step) Bad("LOST the edit pending at the reload is no step"); Remember(scene, want);
            yield return Edits(scene, 2); yield return Walk(scene); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator MissingScripts([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("MissingScripts", seed); Scene scene = New(); yield return Start(scene);
            yield return Do(scene, "a script and references", () => { GameObject t = Put("HS_target"); for (int i = 0; i < 3; i++) { BrkMover m = Undo.AddComponent<BrkMover>(Put("HS_m" + i)); m.target = t; m.note = "keep me"; m.path.Add(t.transform); } });
            EditorSceneManager.SaveScene(scene); string path = scene.path; EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            string guid = AssetDatabase.AssetPathToGUID("Assets/Brk/Run/BrkMover.cs"); var one = new Regex(guid);
            File.WriteAllText(path, one.Replace(File.ReadAllText(path), Guid.NewGuid().ToString("N"), 1 + seed % 2)); AssetDatabase.Refresh();
            scene = EditorSceneManager.OpenScene(path); yield return Start(scene);
            yield return Do(scene, "break a reference", () => Undo.DestroyObjectImmediate(GameObject.Find("HS_target")));
            yield return Edits(scene, 5); yield return Walk(scene);
            EditorSceneManager.SaveScene(scene); int kept = Regex.Matches(File.ReadAllText(path), "keep me").Count, live = All(scene).Count(g => g.name.StartsWith("HS_m"));
            Say("'keep me' in the file " + kept + " times, HS_m objects left " + live); if (kept < live) Bad("SCENE a missing script's data is gone from the saved file: " + kept + " of " + live);
            yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator FileMoves([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("FileMoves", seed); allowErrors = false; Scene scene = New(); yield return Start(scene); yield return Edits(scene, 4); EditorSceneManager.SaveScene(scene); yield return Settle(scene);
            string id = Id(scene), history = Path.ChangeExtension(scene.path, ".hindsight"); int steps = Writer.StepCount(id);
            byte[] oldScene = File.ReadAllBytes(scene.path), oldHistory = File.Exists(history) ? File.ReadAllBytes(history) : null; SnapMap old = Snap.Take(scene);
            Say("rename: " + AssetDatabase.RenameAsset(scene.path, "Renamed" + seed)); yield return Settle(scene);
            AssetDatabase.CreateFolder(Dir, "Sub"); Say("move: " + AssetDatabase.MoveAsset(scene.path, Dir + "/Sub/Renamed" + seed + ".unity")); yield return Settle(scene);
            Same(old, scene, "after rename and move"); if (Id(scene) != id || Writer.StepCount(id) < steps) Bad("LOST history after rename and move: " + Writer.StepCount(id) + " of " + steps);
            yield return Edits(scene, 2); yield return Walk(scene, 5); EditorSceneManager.SaveScene(scene); yield return Settle(scene);
            string path = scene.path, copy = Dir + "/Sub/Copy" + seed + ".unity"; SnapMap latest = Snap.Take(scene); AssetDatabase.CopyAsset(path, copy);
            Scene twin = EditorSceneManager.OpenScene(copy); yield return Start(twin); Same(latest, twin, "the duplicate"); yield return Edits(twin, 2); yield return Walk(twin, 4); EditorSceneManager.SaveScene(twin);
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single); yield return null;
            File.WriteAllBytes(path, oldScene); if (seed % 2 == 0 && oldHistory != null) File.WriteAllBytes(Path.ChangeExtension(path, ".hindsight"), oldHistory); AssetDatabase.Refresh(); // git checkout, with and without the history file
            scene = EditorSceneManager.OpenScene(path); yield return Settle(scene); Same(old, scene, "after the revert from git"); Say("steps after the revert " + Writer.StepCount(Id(scene)));
            Remember(scene, old); yield return Edits(scene, 2); yield return Walk(scene, 5); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator MergeConflict([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("MergeConflict", seed); allowErrors = true; Scene scene = New(); yield return Start(scene); yield return Edits(scene, 3); EditorSceneManager.SaveScene(scene); yield return Settle(scene);
            string path = scene.path, history = Path.ChangeExtension(path, ".hindsight"); if (!File.Exists(history)) { Bad("LOST no history file beside the saved scene"); End(); }
            byte[] ours = File.ReadAllBytes(history); SnapMap was = Snap.Take(scene);
            byte[] T(string x) => System.Text.Encoding.ASCII.GetBytes(x);
            byte[] conflict = T("<<<<<<< HEAD\n").Concat(ours).Concat(T("\n=======\n")).Concat(ours.Reverse()).Concat(T("\n>>>>>>> theirs\n")).ToArray();
            if (seed % 2 == 0) EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            File.WriteAllBytes(history, conflict); AssetDatabase.Refresh(); if (seed % 2 == 0) scene = EditorSceneManager.OpenScene(path); yield return Settle(scene);
            Same(was, scene, "with a conflict in the history file"); yield return Edits(scene, 2); SnapMap edited = Snap.Take(scene);
            EditorSceneManager.SaveScene(scene); yield return Settle(scene); Same(edited, scene, "saved with a conflict");
            if (!Directory.GetFiles(Dir).Any(f => new FileInfo(f).Length == conflict.Length && File.ReadAllBytes(f).SequenceEqual(conflict))) Bad("LOST the conflicted history file was overwritten and no copy is beside it");
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single); File.WriteAllBytes(history, ours); AssetDatabase.Refresh();
            scene = EditorSceneManager.OpenScene(path); yield return Settle(scene); Same(edited, scene, "after the conflict was solved"); Say("steps after solving " + Writer.StepCount(Id(scene)));
            Remember(scene, edited); yield return Edits(scene, 1); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator UndoBursts([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("UndoBursts", seed); Scene scene = New(); yield return Start(scene); yield return Edits(scene, 5);
            var states = new List<SnapMap> { Snap.Take(scene) }; int at = 0; Undo.ClearAll(); // the model: one entry per undo group
            for (int turn = 0; turn < 8; turn++)
            {
                int kind = r.Next(4), n = r.Next(1, 7);
                if (kind == 0) { yield return Edit(scene); SnapMap now = Snap.Take(scene); if (Snap.Diff(states[at], now).Count > 0) { states.RemoveRange(at + 1, states.Count - at - 1); states.Add(now); at++; } }
                else if (kind == 1)
                {
                    Mark m = s.marks[r.Next(s.marks.Count)]; string id = Id(scene); if (m.scene != id) continue;
                    Timed("jump", () => Jumps.JumpTo(id, m.step, m.branch)); SnapMap want = Snap.Load(m.file); Same(want, scene, "after a jump in a burst");
                    if (Snap.Diff(states[at], want).Count > 0) { states.RemoveRange(at + 1, states.Count - at - 1); states.Add(want); at++; }
                }
                else for (int i = 0; i < n; i++)
                {
                    bool undo = kind == 2; if (undo ? at == 0 : at == states.Count - 1) break;
                    Timed(undo ? "undo" : "redo", undo ? Undo.PerformUndo : (Action)Undo.PerformRedo); at += undo ? -1 : 1;
                    Same(states[at], scene, (undo ? "undo" : "redo") + " " + i + " of a burst, turn " + turn); if (r.Next(3) == 0) yield return null;
                }
                Say("turn " + turn + " kind " + kind + " at " + at + " of " + (states.Count - 1));
                if (r.Next(2) == 0) { yield return Settle(scene); Same(states[at], scene, "after the burst settled, turn " + turn); }
            }
            yield return Settle(scene); yield return Walk(scene); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator TenThousandObjects([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("TenThousandObjects", seed); Scene scene = New(); yield return Start(scene);
            yield return Do(scene, "make 10,000 objects", () => { for (int i = 0; i < 100; i++) { GameObject p = Put("HS_p" + i); for (int j = 0; j < 99; j++) { GameObject c = GameObject.CreatePrimitive(PrimitiveType.Cube); c.name = "c" + j; c.transform.SetParent(p.transform); c.transform.localPosition = new Vector3(i, j, 0); } } });
            yield return Edits(scene, 2);
            yield return Do(scene, "move everything", () => { Transform[] all = All(scene).Select(g => g.transform).ToArray(); Undo.RecordObjects(all, "Move all"); foreach (Transform t in all) t.localPosition += Vector3.up; });
            yield return Walk(scene, 3); yield return SaveAndReopen(scene, x => scene = x); yield return Edit(scene); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator DeleteAnAssetInUse([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("DeleteAnAssetInUse", seed); Scene scene = New(); yield return Start(scene);
            string mat = Dir + "/Used.mat", data = Dir + "/Used.asset", prefab = Dir + "/Used.prefab";
            yield return Do(scene, "assets and their users", () =>
            {
                var m = new Material(Shader.Find("Standard")); AssetDatabase.CreateAsset(m, mat); var d = ScriptableObject.CreateInstance<BrkData>(); d.material = m; AssetDatabase.CreateAsset(d, data);
                GameObject c = GameObject.CreatePrimitive(PrimitiveType.Cube); c.name = "Used"; PrefabUtility.SaveAsPrefabAsset(c, prefab); Object.DestroyImmediate(c);
                for (int i = 0; i < 3; i++) { GameObject g = (GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(prefab), scene); Undo.RegisterCreatedObjectUndo(g, "Use"); g.GetComponent<Renderer>().sharedMaterial = m; BrkMover b = Undo.AddComponent<BrkMover>(g); b.data = d; b.material = m; }
            });
            foreach (string asset in new[] { mat, data, prefab }.OrderBy(_ => r.Next())) { yield return Do(scene, "delete " + asset, () => AssetDatabase.DeleteAsset(asset)); yield return Edit(scene); }
            yield return Walk(scene); yield return UndoWorks(scene); End();
        }

        [UnityTest, Timeout(1800000)] public IEnumerator EveryKindOfThing([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("EveryKindOfThing", seed); Scene scene = New(); yield return Start(scene); int n = r.Next(1, 90); BrkData d = null; Terrain terrain = null; Tilemap map = null; Tile tile = null; Text text = null; ParticleSystem ps = null; AnimationClip clip = null;
            var ops = new List<(string, Action)>
            {
                ("a ScriptableObject", () => { d = ScriptableObject.CreateInstance<BrkData>(); AssetDatabase.CreateAsset(d, Dir + "/D.asset"); Undo.AddComponent<BrkMover>(Put("HS_data")).data = d; }),
                ("edit the ScriptableObject", () => { Undo.RecordObject(d, "Data"); d.number = n; d.points.Add(Vector3.one * n); EditorUtility.SetDirty(d); AssetDatabase.SaveAssets(); }),
                ("a terrain", () => { var t = new TerrainData { heightmapResolution = 33, size = new Vector3(50, 20, 50) }; AssetDatabase.CreateAsset(t, Dir + "/T.asset"); GameObject g = Terrain.CreateTerrainGameObject(t); Undo.RegisterCreatedObjectUndo(g, "Terrain"); terrain = g.GetComponent<Terrain>(); }),
                ("sculpt the terrain", () => { Undo.RegisterCompleteObjectUndo(terrain.terrainData, "Sculpt"); terrain.terrainData.SetHeights(3, 3, new float[,] { { n / 100f, .2f }, { .3f, .4f } }); Undo.RecordObject(terrain, "Terrain"); terrain.heightmapPixelError = n; }),
                ("a tilemap", () => { GameObject g = Put("HS_grid", typeof(Grid)), t = Put("HS_map", typeof(Tilemap), typeof(TilemapRenderer)); t.transform.SetParent(g.transform); map = t.GetComponent<Tilemap>(); tile = ScriptableObject.CreateInstance<Tile>(); AssetDatabase.CreateAsset(tile, Dir + "/Tile.asset"); }),
                ("paint tiles", () => { Undo.RegisterCompleteObjectUndo(map, "Paint"); for (int i = 0; i < 40; i++) map.SetTile(new Vector3Int(r.Next(9), r.Next(9), 0), tile); }),
                ("erase tiles", () => { Undo.RegisterCompleteObjectUndo(map, "Erase"); for (int i = 0; i < 15; i++) map.SetTile(new Vector3Int(r.Next(9), r.Next(9), 0), null); }),
                ("a canvas", () => { GameObject c = Put("HS_canvas", typeof(Canvas), typeof(CanvasScaler), typeof(GraphicRaycaster)), t = Put("HS_text", typeof(RectTransform), typeof(Text)); Undo.SetTransformParent(t.transform, c.transform, "UI"); text = t.GetComponent<Text>(); }),
                ("edit UI", () => { Undo.RecordObjects(new Object[] { text, text.rectTransform }, "UI"); text.text = "a\nb " + n; text.rectTransform.anchorMin = Vector2.zero; text.rectTransform.sizeDelta = new Vector2(n, 9); }),
                ("animation", () => { clip = new AnimationClip(); AssetDatabase.CreateAsset(clip, Dir + "/C.anim"); AnimatorController k = AnimatorController.CreateAnimatorControllerAtPathWithClip(Dir + "/K.controller", clip); Undo.AddComponent<Animator>(Put("HS_anim")).runtimeAnimatorController = k; }),
                ("edit the clip", () => { AnimationUtility.SetEditorCurve(clip, EditorCurveBinding.FloatCurve("", typeof(Transform), "m_LocalPosition.x"), AnimationCurve.EaseInOut(0, 0, 1, n)); AssetDatabase.SaveAssets(); }),
                ("particles", () => { ps = Put("HS_ps", typeof(ParticleSystem)).GetComponent<ParticleSystem>(); }),
                ("edit particles", () => { Undo.RecordObject(ps, "Particles"); ParticleSystem.MainModule m = ps.main; m.startSpeed = new ParticleSystem.MinMaxCurve(n, AnimationCurve.Linear(0, 0, 1, n)); m.startColor = Color.blue; ParticleSystem.EmissionModule e = ps.emission; e.rateOverTime = n; ParticleSystem.NoiseModule z = ps.noise; z.enabled = true; }),
            };
            foreach (var (what, action) in ops) yield return Do(scene, what, action);
            yield return Walk(scene, 13); yield return SaveAndReopen(scene, x => scene = x); yield return UndoWorks(scene); End();
        }

        // The job removes the package between these two and runs Brk.Plain.EditAll.
        [UnityTest, Timeout(1800000)] public IEnumerator PackageRemoved_1_Before([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("PackageRemoved_1_Before", seed); if (!AssetDatabase.IsValidFolder(Keep)) AssetDatabase.CreateFolder("Assets", "BrkKeep");
            Scene scene = New(Keep + "/S" + seed + ".unity"); yield return Start(scene); yield return Edits(scene, 6); EditorSceneManager.SaveScene(scene); yield return Settle(scene);
            Snap.Write(Plain.Out + "/keep/S" + seed + ".snap", Snap.Take(scene)); Snap.Write(Plain.Out + "/keep/S" + seed + ".old", Snap.Take(scene)); File.WriteAllText(Plain.Out + "/keep/S" + seed + ".pos", Jumps.Position(Id(scene)).ToString()); End();
        }
        [UnityTest, Timeout(1800000)] public IEnumerator PackageRemoved_3_After([ValueSource(nameof(Seeds))] int seed)
        {
            Begin("PackageRemoved_3_After", seed); string k = Plain.Out + "/keep/S" + seed;
            Scene scene = EditorSceneManager.OpenScene(Keep + "/S" + seed + ".unity"); yield return Settle(scene); Same(Snap.Load(k + ".snap"), scene, "opened with the package back"); Remember(scene, Snap.Take(scene));
            int was = int.Parse(File.ReadAllText(k + ".pos")); string id = Id(scene); if (Writer.StepCount(id) < was) Bad("LOST history: " + Writer.StepCount(id) + " steps of " + was);
            else { Timed("jump", () => Jumps.JumpTo(id, was)); Same(Snap.Load(k + ".old"), scene, "the last step before the package was removed"); }
            yield return Edits(scene, 2); yield return Walk(scene); yield return UndoWorks(scene); End();
        }
    }
}
