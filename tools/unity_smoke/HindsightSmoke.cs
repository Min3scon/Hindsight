using System;
using System.Collections;
using System.IO;
using System.Linq;
using System.Reflection;
using Hindsight.Editor;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

/// <summary>What tools/unity_smoke.py runs inside the editor, from a user's project: only public API, but for the export
/// (its window button calls an internal method). Each check logs "SMOKE ok name" or "SMOKE FAIL name: why".</summary>
public static class HindsightSmoke
{
    private const string ScenePath = "Assets/Smoke.unity", CountFile = "smoke-steps.txt";
    private static readonly Vector3 Moved = new Vector3(3, 4, 5);

    public static void Record() => Run(RecordSteps());
    public static void Reopen() => Run(ReopenSteps());

    private static string SceneId => HindsightSceneCapture.GetSceneIdForHistory(SceneManager.GetActiveScene());
    private static string Kinds()
    {
        var kinds = new System.Collections.Generic.List<string>();
        using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(SceneId))
            for (int i = 0; i < history.Count; i++) kinds.Add(history.ReadAt(i).Kind);
        return string.Join(", ", kinds);
    }
    private static int Steps => HindsightRestore.Instance.Length(SceneId);

    /// <summary>What each step after <paramref name="saved"/> changed, for the failure's text.</summary>
    private static string Added(int saved)
    {
        var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        string text = "";
        for (int i = saved + 1; i <= Steps; i++)
            text += "; step " + i + ": " + string.Join(" / ", writer.StateAt(SceneId, i - 1, out _).Clone().Differences(writer.StateAt(SceneId, i, out _), 20));
        return text;
    }

    private static bool Changed(int saved)
    {
        var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        return Enumerable.Range(saved + 1, Steps - saved).Any(i => writer.StateAt(SceneId, i - 1, out _).Clone()
            .Differences(writer.StateAt(SceneId, i, out _), 1000).Any(line => !line.EndsWith(" != ") && !line.Contains(": (absent) != ")));
    }

    private static IEnumerator RecordSteps()
    {
        Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        EditorSceneManager.SaveScene(scene, ScenePath);
        yield return Until(() => HindsightSceneCapture.IsRecording, "recording to start");
        yield return Wait(2);

        var go = new GameObject("Smoke", typeof(MeshFilter), typeof(MeshRenderer));
        go.GetComponent<MeshFilter>().sharedMesh = Resources.GetBuiltinResource<Mesh>("Cube.fbx");
        yield return Step(() => Undo.RegisterCreatedObjectUndo(go, "Create"));
        yield return Step(() => { Undo.RecordObject(go.transform, "Move"); go.transform.position = Moved; });
        yield return Step(() => Undo.AddComponent<Light>(go));
        yield return Step(() => { var light = go.GetComponent<Light>(); Undo.RecordObject(light, "Brighten"); light.intensity = 7; });
        Pass("record");

        foreach (object wait in Walk()) yield return wait;
        Pass("walk");

        EditorSceneManager.SaveScene(SceneManager.GetActiveScene());
        yield return Until(() => File.Exists("Assets/Smoke.hindsight"), "the history file");
        File.WriteAllText(CountFile, Steps.ToString());
        Pass("save");

        HindsightPreferences prefs = HindsightSettings.Preferences;
        prefs.timelapseOutputFolder = "Assets/SmokeVideo";
        prefs.timelapseFrameCount = 24;
        Type export = typeof(HindsightSettings).Assembly.GetType("Hindsight.Editor.HindsightTimelapseExport", true);
        T Get<T>(string name) => (T)export.GetProperty(name, BindingFlags.Public | BindingFlags.Static).GetValue(null);
        export.GetMethod("Start", BindingFlags.Public | BindingFlags.Static).Invoke(null, null);
        Check(Get<bool>("IsRunning"), "the export did not start: " + Get<string>("Status"));
        yield return Until(() => !Get<bool>("IsRunning"), "the export", 180);
        string video = Get<string>("LastOutputPath");
        Check(!string.IsNullOrEmpty(video) && File.Exists(video), "no video: " + Get<string>("Status"));
        Check(new FileInfo(video).Length > 1000, "the video is empty: " + video);
        Pass("video");
    }

    private static IEnumerator ReopenSteps()
    {
        EditorSceneManager.OpenScene(ScenePath);
        yield return Until(() => HindsightSceneCapture.IsRecording, "recording to start");
        int saved = int.Parse(File.ReadAllText(CountFile));
        yield return Until(() => Steps > 0, "the saved history");
        yield return Wait(2);
        // Another project notes the opening as a step of its own; that step may change nothing both versions know.
        bool passedOn = Application.dataPath.Contains("-from-");
        Check(Steps == saved || passedOn && Steps > saved && !Changed(saved), "the scene had " + saved + " steps and has " + Steps + " after reopening: " + Kinds() + Added(saved));
        foreach (object wait in Walk()) yield return wait;

        // The history still knows the object: it alone goes back to its first step, and a new change is a step of it.
        GameObject go = GameObject.Find("Smoke");
        string id = HindsightSceneCapture.GetObjectIdForHistory(go);
        var writer = (EngineStepWriter)HindsightSceneCapture.DefaultWriter;
        int first = 1;
        while (first <= saved && !writer.StateAt(SceneId, first, out _).Objects.ContainsKey(id)) first++;
        Check(first < saved, "the history does not know the object " + id);
        HindsightRestore.Instance.RestoreObject(SceneId, id, first);
        yield return Wait(1);
        go = GameObject.Find("Smoke");
        Check(go != null && go.transform.position == Vector3.zero, "the object alone did not go back to its first step");
        yield return Step(() => { Undo.RecordObject(go.transform, "Move"); go.transform.position = Vector3.one; });
        Check(HindsightSceneCapture.GetObjectIdForHistory(go) == id, "the object has another ID after a change");
        Check(writer.StateAt(SceneId, Steps, out _).Objects.ContainsKey(id), "the new step is not the object's");
        Pass("reopen");
    }

    /// <summary>Back to the start, one step at a time forward, and the live state again.</summary>
    private static IEnumerable Walk()
    {
        int last = Steps;
        Check(last >= 4, "expected at least 4 steps, got " + last);
        Check(IsLive(), "the scene is not as it was left");
        HindsightRestore.Instance.JumpTo(SceneId, 0);
        yield return Wait(0.5);
        Check(GameObject.Find("Smoke") == null, "the object is still there at step 0");
        bool atOrigin = false;
        for (int step = 1; step <= last; step++)
        {
            HindsightRestore.Instance.JumpTo(SceneId, step);
            yield return Wait(0.2);
            GameObject go = GameObject.Find("Smoke");
            atOrigin |= go != null && go.transform.position == Vector3.zero && go.GetComponent<Light>() == null;
        }
        Check(atOrigin, "no step shows the object before it was moved");
        Check(Steps == last, "walking changed the step count from " + last + " to " + Steps);
        Check(IsLive(), "the last step does not give the scene back");
    }

    private static bool IsLive()
    {
        GameObject go = GameObject.Find("Smoke");
        return go != null && go.transform.position == Moved && go.GetComponent<MeshFilter>().sharedMesh != null
            && go.GetComponent<Light>() is Light light && light != null && light.intensity == 7;
    }

    // ----- running -----

    private static double Now => EditorApplication.timeSinceStartup;
    private static void Pass(string name) => Debug.Log("SMOKE ok " + name);
    private static void Check(bool ok, string why) { if (!ok) throw new InvalidOperationException(why); }

    private static IEnumerator Step(Action change)
    {
        int before = Steps;
        Undo.IncrementCurrentGroup();
        change();
        yield return Until(() => Steps > before, "a step");
        yield return Wait(0.5);
    }

    private static IEnumerator Wait(double seconds)
    {
        for (double end = Now + seconds; Now < end;) yield return null;
    }

    private static IEnumerator Until(Func<bool> done, string what, double seconds = 30)
    {
        for (double end = Now + seconds; !done();)
        {
            Check(Now < end, "timed out waiting for " + what + " (last error: " + (HindsightSceneCapture.LastError?.Message ?? "none") + ")");
            yield return null;
        }
    }

    private static void Run(IEnumerator steps)
    {
        var stack = new System.Collections.Generic.Stack<IEnumerator>();
        stack.Push(steps);
        EditorApplication.update += Next;
        void Next()
        {
            try
            {
                while (stack.Count > 0)
                {
                    if (!stack.Peek().MoveNext()) { stack.Pop(); continue; }
                    if (!(stack.Peek().Current is IEnumerator inner)) return;
                    stack.Push(inner);
                }
            }
            catch (Exception e) { Finish(1, "SMOKE FAIL " + e.Message.Replace('\n', ' ') + "\n" + e.StackTrace); return; }
            Finish(0, "SMOKE done");
        }
        void Finish(int code, string text)
        {
            EditorApplication.update -= Next;
            Debug.Log(text);
            EditorApplication.Exit(code);
        }
    }
}
