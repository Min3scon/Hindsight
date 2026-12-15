using UnityEditor;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

// #187: this project tests Hindsight under URP, so URP is the active pipeline. ProjectSettings are not in git, so the
// pipeline asset is made on load when it is missing.
[InitializeOnLoad]
internal static class HS187Pipeline
{
    private const string Folder = "Assets/Settings";

    static HS187Pipeline()
    {
        if (GraphicsSettings.defaultRenderPipeline is UniversalRenderPipelineAsset) return;
        var asset = AssetDatabase.LoadAssetAtPath<UniversalRenderPipelineAsset>(Folder + "/HS187_URP.asset");
        if (asset == null)
        {
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "Settings");
            var renderer = UnityEngine.ScriptableObject.CreateInstance<UniversalRendererData>();
            AssetDatabase.CreateAsset(renderer, Folder + "/HS187_URP_Renderer.asset");
            asset = UniversalRenderPipelineAsset.Create(renderer);
            AssetDatabase.CreateAsset(asset, Folder + "/HS187_URP.asset");
            AssetDatabase.SaveAssets();
        }
        GraphicsSettings.defaultRenderPipeline = asset;
    }
}
