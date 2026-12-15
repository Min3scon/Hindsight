using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Hindsight.Data;
using NUnit.Framework;
using UnityEditor;

namespace Hindsight.Editor.Tests
{
    /// <summary>The native plugins (#201): one per editor platform and CPU, each exporting exactly the C ABI header's functions.</summary>
    public class NativePluginTests
    {
        private const string Plugins = "Packages/com.hindsight/Plugins/";

        [TestCase("Windows", "x86_64", "x86_64/hindsight.dll")]
        [TestCase("OSX", "x86_64", "macOS/x86_64/libhindsight.dylib")]
        [TestCase("OSX", "ARM64", "macOS/arm64/libhindsight.dylib")]
        [TestCase("Linux", "x86_64", "Linux/x86_64/libhindsight.so")]
        public void EachEditorPlatformImportsItsOwnPlugin(string os, string cpu, string file)
        {
            PluginImporter[] plugins = PluginImporter.GetAllImporters().Where(p => p.assetPath.StartsWith(Plugins, StringComparison.Ordinal)).ToArray();
            string[] chosen = plugins
                .Where(p => p.GetCompatibleWithEditor() && p.GetEditorData("OS") == os && (p.GetEditorData("CPU") == cpu || p.GetEditorData("CPU") == "AnyCPU"))
                .Select(p => p.assetPath.Substring(Plugins.Length)).ToArray();
            CollectionAssert.AreEqual(new[] { file }, chosen, "the " + os + " " + cpu + " editor's plugin");

            foreach (PluginImporter plugin in plugins)
            {
                Assert.IsFalse(plugin.GetCompatibleWithAnyPlatform(), plugin.assetPath + ": not for every platform");
                foreach (BuildTarget player in new[] { BuildTarget.StandaloneWindows64, BuildTarget.StandaloneOSX, BuildTarget.StandaloneLinux64 })
                    Assert.IsFalse(plugin.GetCompatibleWithPlatform(player), plugin.assetPath + ": an editor-only package, not in " + player);
            }
        }

        [TestCase("x86_64/hindsight.dll", "x86_64")]
        [TestCase("macOS/x86_64/libhindsight.dylib", "x86_64")]
        [TestCase("macOS/arm64/libhindsight.dylib", "arm64")]
        [TestCase("Linux/x86_64/libhindsight.so", "x86_64")]
        public void EachPluginExportsExactlyTheHeadersFunctions(string file, string cpu)
        {
            string root = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(HindsightEngine).Assembly).resolvedPath;
            string header = Path.GetFullPath(Path.Combine(root, "..", "native", "cabi", "include", "hindsight.h"));
            if (!File.Exists(header)) Assert.Ignore("the engine's header is not in this install: " + header);
            string text = Regex.Replace(File.ReadAllText(header), @"/\*.*?\*/|//[^\n]*", "", RegexOptions.Singleline);
            string[] want = Regex.Matches(text, @"\b(hs_\w+)\s*\(").Cast<Match>().Select(m => m.Groups[1].Value).Distinct().OrderBy(n => n, StringComparer.Ordinal).ToArray();
            Assert.GreaterOrEqual(want.Length, 38);

            byte[] bytes = File.ReadAllBytes(Path.Combine(root, "Plugins", file));
            Assert.AreEqual(cpu, Exports.Cpu(bytes), file + "'s CPU");
            string[] got = Exports.Read(bytes).Where(n => n.StartsWith("hs_", StringComparison.Ordinal)).OrderBy(n => n, StringComparer.Ordinal).ToArray();
            CollectionAssert.AreEqual(want, got, file + ": the header's functions, no more and no fewer");
        }

        /// <summary>The names a 64-bit PE (DLL), ELF (.so) or Mach-O (.dylib) file exports, and its CPU.</summary>
        private static class Exports
        {
            private const uint MachO64 = 0xFEEDFACF, MachOArm64 = 0x0100000C, LcSymtab = 0x2, LcCodeSignature = 0x1D;

            public static List<string> Read(byte[] b)
            {
                if (b[0] == 'M' && b[1] == 'Z') return Pe(b);
                if (b[0] == 0x7F && b[1] == 'E' && b[2] == 'L' && b[3] == 'F') return Elf(b);
                Assert.AreEqual(MachO64, U32(b, 0), "not a PE, ELF or 64-bit Mach-O file");
                return MachO(b);
            }

            public static string Cpu(byte[] b)
            {
                uint machine = b[0] == 'M' ? (uint)U16(b, (int)U32(b, 0x3C) + 4) : b[0] == 0x7F ? (uint)U16(b, 0x12) : U32(b, 4);
                switch (machine)
                {
                    case 0x8664: case 62: case 0x01000007: return "x86_64";   // PE, ELF, Mach-O
                    case 0xAA64: case 183: case MachOArm64: return "arm64";
                    default: return "unknown " + machine;
                }
            }

            private static List<string> Pe(byte[] b)
            {
                int pe = (int)U32(b, 0x3C), opt = pe + 24, sections = opt + U16(b, pe + 20), count = U16(b, pe + 6);
                Assert.AreEqual(0x20B, U16(b, opt), "a 64-bit DLL");
                Func<uint, int> at = rva =>
                {
                    for (int s = sections; s < sections + 40 * count; s += 40)
                    {
                        uint va = U32(b, s + 12), size = Math.Max(U32(b, s + 8), U32(b, s + 16));
                        if (rva >= va && rva < va + size) return (int)(rva - va + U32(b, s + 20));
                    }
                    throw new InvalidDataException("RVA " + rva + " is in no section");
                };
                int exports = at(U32(b, opt + 112)), names = at(U32(b, exports + 32));
                return Enumerable.Range(0, (int)U32(b, exports + 24)).Select(i => Str(b, at(U32(b, names + 4 * i)))).ToList();
            }

            private static List<string> Elf(byte[] b)
            {
                int shoff = (int)U64(b, 0x28), entsize = U16(b, 0x3A), count = U16(b, 0x3C);
                var names = new List<string>();
                for (int s = shoff; s < shoff + entsize * count; s += entsize)
                {
                    if (U32(b, s + 4) != 11) continue;   // SHT_DYNSYM
                    int strtab = (int)U64(b, shoff + entsize * (int)U32(b, s + 40) + 24);
                    for (long y = (long)U64(b, s + 24), end = y + (long)U64(b, s + 32); y < end; y += 24)
                    {
                        int bind = b[y + 4] >> 4, visibility = b[y + 5] & 3;
                        if (U16(b, (int)y + 6) != 0 && (bind == 1 || bind == 2) && (visibility == 0 || visibility == 3))
                            names.Add(Str(b, strtab + (int)U32(b, (int)y)));
                    }
                }
                return names;
            }

            private static List<string> MachO(byte[] b)
            {
                var names = new List<string>();
                bool signed = false;
                for (int c = 32, i = 0, n = (int)U32(b, 16); i < n; i++, c += (int)U32(b, c + 4))
                {
                    signed |= U32(b, c) == LcCodeSignature;
                    if (U32(b, c) != LcSymtab) continue;
                    int sym = (int)U32(b, c + 8), strings = (int)U32(b, c + 16);
                    for (int k = 0, nsyms = (int)U32(b, c + 12); k < nsyms; k++, sym += 16)
                    {
                        byte type = b[sym + 4];   // N_EXT, N_SECT, not N_PEXT nor a debug entry
                        if ((type & 0xF1) == 0x01 && (type & 0x0E) == 0x0E)
                            names.Add(Str(b, strings + (int)U32(b, sym)).TrimStart('_'));
                    }
                }
                if (U32(b, 4) == MachOArm64) Assert.IsTrue(signed, "arm64 code must be signed (ad hoc at least) or Apple Silicon won't load it");
                return names;
            }

            private static int U16(byte[] b, int at) => BitConverter.ToUInt16(b, at);
            private static uint U32(byte[] b, int at) => BitConverter.ToUInt32(b, at);
            private static ulong U64(byte[] b, int at) => BitConverter.ToUInt64(b, at);

            private static string Str(byte[] b, int at)
            {
                int end = Array.IndexOf(b, (byte)0, at);
                return Encoding.ASCII.GetString(b, at, end - at);
            }
        }
    }
}
