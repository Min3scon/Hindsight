// Unity side of bench/graph.py, copied into Assets/Editor of a project with one Hindsight installed.
// Unity -batchmode -executeMethod HsGraph.Main -hsMode build|run -hsSize N -hsSeconds S -hsOut FILE; writes JSON lines.
// Uses only calls that both the first package and today's have.
using System;
using System.Collections;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using Hindsight.Editor;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

public static class HsGraph
{
    const string ScenePath = "Assets/HsGraph.unity";
    const int Objects = 500;
    static readonly Stopwatch held = new Stopwatch();   // time the editor spends inside Hindsight's own callbacks
    static readonly EditorApplication.CallbackFunction on = () => held.Start(), off = () => held.Stop();
    static readonly ObjectChangeEvents.ObjectChangeEventsHandler changeOn = Start, changeOff = Stop;
    static int captured, moves;
    static IEnumerator job;

    static void Start(ref ObjectChangeEventStream s) => held.Start();
    static void Stop(ref ObjectChangeEventStream s) => held.Stop();

    static string Arg(string name)
    {
        string[] a = Environment.GetCommandLineArgs();
        return a[Array.IndexOf(a, name) + 1];
    }

    static void Out(string op, long size, double value, string unit = "ms", string note = "") =>
        File.AppendAllText(Arg("-hsOut"), string.Format(System.Globalization.CultureInfo.InvariantCulture,
            "{{\"op\":\"{0}\",\"size\":{1},\"value\":{2:R},\"unit\":\"{3}\",\"note\":\"{4}\"}}\n", op, size, value, unit, note));

    public static void Main()
    {
        job = Arg("-hsMode") == "build" ? Build() : Run();
        HindsightSceneCapture.RecordCaptured += _ => captured++;
        EditorApplication.update += Tick;
    }

    static void Tick()
    {
        try
        {
            if (!job.MoveNext()) EditorApplication.Exit(0);
            else Bracket();
        }
        catch (Exception e)
        {
            UnityEngine.Debug.LogException(e);
            EditorApplication.Exit(3);
        }
    }

    // Puts a clock around Hindsight's own callbacks and leaves every other package's outside it.
    static void Bracket()
    {
        EditorApplication.update = Around(EditorApplication.update, on, off);
        EditorApplication.delayCall = Around(EditorApplication.delayCall, on, off);
        FieldInfo f = typeof(ObjectChangeEvents).GetFields(BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public)
            .FirstOrDefault(x => x.FieldType == typeof(ObjectChangeEvents.ObjectChangeEventsHandler));
        if (f == null) throw new Exception("ObjectChangeEvents has no plain handler field in this Unity");
        f.SetValue(null, Around((ObjectChangeEvents.ObjectChangeEventsHandler)f.GetValue(null), changeOn, changeOff));
    }

    static T Around<T>(T all, T first, T last) where T : Delegate
    {
        if (all == null) return null;
        Delegate[] list = all.GetInvocationList().Where(d => !d.Equals(first) && !d.Equals(last)).ToArray();
        Func<Delegate, bool> ours = d => d.Method.DeclaringType.Assembly.GetName().Name.StartsWith("Hindsight");
        if (!list.Any(ours)) return (T)Delegate.Combine(list);
        return (T)Delegate.Combine(list.Where(d => !ours(d)).Append(first).Concat(list.Where(ours)).Append(last).ToArray());
    }

    static int Steps() => HindsightTimelineReplay.GetHistory(SceneManager.GetActiveScene(), out _)?.Count ?? 0;

    static IEnumerator Until(Func<bool> done, string what, double seconds = 120)
    {
        double stop = EditorApplication.timeSinceStartup + seconds;
        while (!done())
        {
            if (EditorApplication.timeSinceStartup > stop) throw new Exception("waited too long for " + what);
            yield return null;
        }
    }

    static void Move(GameObject go)
    {
        Undo.IncrementCurrentGroup();
        Undo.RecordObject(go.transform, "Move");
        go.transform.localPosition = new Vector3(++moves * 0.001f, moves % 97, 1);
        Undo.FlushUndoRecordObjects();
    }

    static IEnumerator Build()
    {
        long size = long.Parse(Arg("-hsSize"));
        double stop = EditorApplication.timeSinceStartup + double.Parse(Arg("-hsSeconds"));
        IEnumerator w = Until(() => HindsightSceneCapture.IsRecording, "recording to start");
        while (w.MoveNext()) yield return null;
        if (!File.Exists(ScenePath))
        {
            Scene s = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            for (int i = 0; i < Objects; i++) new GameObject("Bench" + i);
            EditorSceneManager.SaveScene(s, ScenePath);
        }
        else EditorSceneManager.OpenScene(ScenePath);
        for (int i = 0; i < 100; i++) yield return null;
        GameObject[] all = SceneManager.GetActiveScene().GetRootGameObjects();
        moves = (int)(EditorApplication.timeSinceStartup * 1000) % 100000;
        int have = Steps();
        while (have < size)
        {
            for (int i = 0, n = (int)Math.Min(all.Length, size - have); i < n; i++) Move(all[i]);
            int before = have;
            w = Until(() => (have = Steps()) > before, "steps to be recorded");
            while (w.MoveNext()) yield return null;
            if (EditorApplication.timeSinceStartup > stop)
            {
                Out("stop", size, have, "steps", "not built in the time limit (" + have.ToString("N0") + " steps)");
                break;
            }
        }
        EditorSceneManager.SaveScene(SceneManager.GetActiveScene());
        for (int i = 0; i < 100; i++) yield return null;
    }

    static IEnumerator Run()
    {
        long size = long.Parse(Arg("-hsSize"));
        IEnumerator w = Until(() => HindsightSceneCapture.IsRecording, "recording to start");
        while (w.MoveNext()) yield return null;
        var t = new Stopwatch();
        for (int i = 0; i < 3; i++)
        {
            EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            for (int k = 0; k < 20; k++) yield return null;
            t.Restart();
            EditorSceneManager.OpenScene(ScenePath);
            int n = Steps();
            Out("open", size, t.Elapsed.TotalMilliseconds);
            if (n < size) throw new Exception("only " + n + " of " + size + " steps came back");
            for (int k = 0; k < 20; k++) yield return null;
        }
        Scene scene = SceneManager.GetActiveScene();
        GameObject go = scene.GetRootGameObjects()[0];
        for (int i = 0; i < 12; i++)
        {
            int before = captured;
            held.Reset();
            t.Restart();
            Move(go);
            double sync = t.Elapsed.TotalMilliseconds;
            w = Until(() => captured > before, "the move to be recorded");
            while (w.MoveNext()) yield return null;
            for (int k = 0; k < 10; k++) yield return null;     // the write that follows the capture
            if (i >= 2) Out("record", size, sync + held.Elapsed.TotalMilliseconds);
        }
        for (int i = 0; i < 3; i++)
        {
            int last = Steps() - 1;
            if (!HindsightTimelineReplay.BeginPreview(scene, last)) throw new Exception("the preview did not open");
            w = Until(() => HindsightTimelineReplay.IsSettled, "the preview");
            while (w.MoveNext()) yield return null;
            t.Restart();
            HindsightTimelineReplay.SetSelectedStep(0);
            w = Until(() => HindsightTimelineReplay.IsSettled && HindsightTimelineReplay.SelectedStep == 0, "the jump");
            while (w.MoveNext()) yield return null;
            Out("jump", size, t.Elapsed.TotalMilliseconds);
            HindsightTimelineReplay.EndPreview();
            w = Until(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
            while (w.MoveNext()) yield return null;
        }
        for (int i = 0; i < 3; i++)
        {
            int before = captured;
            Move(go);
            w = Until(() => captured > before, "the move to be recorded");
            while (w.MoveNext()) yield return null;
            t.Restart();
            EditorSceneManager.SaveScene(scene);
            Out("save", size, t.Elapsed.TotalMilliseconds);
        }
    }
}
