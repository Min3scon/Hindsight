using System;
using System.Collections;
using System.IO;
using System.Text.RegularExpressions;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

/// <summary>Edits scenes knowing nothing of Hindsight, so it compiles beside any package version and beside none.
/// Edit k renames the one marker object to brk_s000k: the scene file's own YAML then says which edit was saved.</summary>
public static class Blind
{
    public const double StepSeconds = 1.9; // over the recorder's 1.5 s "same edit goes on" window
    public static string Env(string name) => Environment.GetEnvironmentVariable(name) ?? "";

    public static Scene OpenOrMake(string path, int bulk = 0)
    {
        if (File.Exists(path)) return EditorSceneManager.OpenScene(path, OpenSceneMode.Single);
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        AssetDatabase.Refresh();
        Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        new GameObject("brk_s0000");
        for (int i = 0; i < bulk; i++) GameObject.CreatePrimitive(PrimitiveType.Cube).name = "bulk" + i;
        Assert.IsTrue(EditorSceneManager.SaveScene(scene, path), "Unity could not save " + path);
        return scene;
    }

    public static void Edit(int k)
    {
        foreach (GameObject go in SceneManager.GetActiveScene().GetRootGameObjects())
        {
            if (!go.name.StartsWith("brk_s")) continue;
            Undo.IncrementCurrentGroup();
            Undo.RecordObject(go, "Brk " + k);
            go.name = "brk_s" + k.ToString("0000");
            EditorUtility.SetDirty(go);
            Undo.FlushUndoRecordObjects();
            return;
        }
        Assert.Fail("the marker object is not in the open scene");
    }

    /// <summary>The edit the scene file on disk holds, read from its YAML; -1 for none.</summary>
    public static int OnDisk(string path)
    {
        if (!File.Exists(path)) return -1;
        Match m = Regex.Match(File.ReadAllText(path), @"m_Name: brk_s(\d{4})");
        return m.Success ? int.Parse(m.Groups[1].Value) : -1;
    }

    public static IEnumerator Wait(double seconds)
    {
        double end = EditorApplication.timeSinceStartup + seconds;
        while (EditorApplication.timeSinceStartup < end) yield return null;
    }

    public static IEnumerator Edits(int from, int to, Action<string> log = null)
    {
        for (int k = from; k <= to; k++)
        {
            log?.Invoke("edit " + k);
            Edit(k);
            yield return Wait(StepSeconds);
            log?.Invoke("step " + k);
        }
    }
}

public class BlindPhases
{
    /// <summary>BRK_PHASE=edit: edits BRK_FROM..BRK_TO of BRK_SCENE, then saves. hang: edits and saves until killed.</summary>
    [UnityTest, Timeout(900000)]
    public IEnumerator Phase()
    {
        string phase = Blind.Env("BRK_PHASE");
        if (phase != "edit" && phase != "hang") Assert.Ignore("not a blind phase");
        LogAssert.ignoreFailingMessages = true;
        string path = Blind.Env("BRK_SCENE");
        Action<string> log = line => File.AppendAllText(Blind.Env("BRK_PROGRESS"), line + "\n");
        yield return Blind.Wait(3);
        Scene scene = Blind.OpenOrMake(path, phase == "hang" ? 1500 : 0);
        yield return Blind.Wait(3);
        int from = int.Parse(Blind.Env("BRK_FROM")), to = phase == "hang" ? from : int.Parse(Blind.Env("BRK_TO"));
        do
        {
            yield return Blind.Edits(from, to, log);
            log("saving " + to);
            bool saved = EditorSceneManager.SaveScene(SceneManager.GetActiveScene(), path);
            log((saved ? "saved " : "UNSAVED ") + to);
            yield return Blind.Wait(phase == "hang" ? 0.2 : 2);
            if (phase == "hang") from = ++to;
        } while (phase == "hang");
    }
}
