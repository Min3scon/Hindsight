using System.IO;
using UnityEditor.AssetImporters;
using UnityEngine;

namespace Hindsight.Editor.Tests
{
    // Stands for a project's own importer: .hsown always, .txt when a .meta names it.
    [ScriptedImporter(1, new[] { "hsown" }, new[] { "txt" })]
    public class OwnKindImporter : ScriptedImporter
    {
        public override void OnImportAsset(AssetImportContext ctx)
        {
            var text = new TextAsset(File.ReadAllText(ctx.assetPath));
            ctx.AddObjectToAsset("a", text);
            ctx.SetMainObject(text);
        }
    }
}
