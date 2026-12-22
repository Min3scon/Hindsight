using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

/// <summary>Runs after tools/unity_smoke.py took the package out: the scene must open whole without it.</summary>
public static class HindsightSmokeRemoved
{
    public static void Check()
    {
        EditorSceneManager.OpenScene("Assets/Smoke.unity");
        GameObject go = GameObject.Find("Smoke");
        bool ok = go != null && go.transform.position == new Vector3(3, 4, 5)
            && GameObjectUtility.GetMonoBehavioursWithMissingScriptCount(go) == 0
            && System.Type.GetType("Hindsight.Editor.HindsightSettings, Hindsight.Editor") == null;
        Debug.Log(ok ? "SMOKE ok remove" : "SMOKE FAIL the scene is not whole without the package");
        EditorApplication.Exit(ok ? 0 : 1);
    }
}
