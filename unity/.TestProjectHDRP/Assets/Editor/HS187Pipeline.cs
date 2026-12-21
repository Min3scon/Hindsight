using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.HighDefinition;

// #187: this project tests Hindsight under HDRP, so HDRP is the active pipeline. ProjectSettings are not in git, so the
// pipeline asset is made on load when it is missing (HDRP makes its global settings itself).
[InitializeOnLoad]
internal static class HS187Pipeline
{
    private const string Folder = "Assets/Settings";

    static HS187Pipeline()
    {
        if (PlayerSettings.colorSpace != ColorSpace.Linear) PlayerSettings.colorSpace = ColorSpace.Linear; // HDRP renders nothing in Gamma
        if (GraphicsSettings.defaultRenderPipeline is HDRenderPipelineAsset) return;
        var asset = AssetDatabase.LoadAssetAtPath<HDRenderPipelineAsset>(Folder + "/HS187_HDRP.asset");
        if (asset == null)
        {
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "Settings");
            asset = ScriptableObject.CreateInstance<HDRenderPipelineAsset>();
            AssetDatabase.CreateAsset(asset, Folder + "/HS187_HDRP.asset");
            AssetDatabase.SaveAssets();
        }
        GraphicsSettings.defaultRenderPipeline = asset;
    }
}
