using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using NUnit.Framework;

namespace Hindsight.Editor.Tests
{
    /// <summary>Copy diagnostics: no folder or file name, user name or PC name, whatever the log holds, and still what
    /// helps to find a bug. The planted lines are those of the Blender add-on (tests/test_core_scrub.py).</summary>
    public class HindsightHelpScrubTests
    {
        private static readonly string User = Environment.UserName, Pc = Environment.MachineName;

        // Every word of a planted name; none may be left.
        private static readonly string[] Secrets = { "Secret", "Klant", "Müller", "Zoë", "Jack's", "nas07", "geheim", User, Pc };

        // A line, then what must still be readable.
        private static readonly string[][] Planted =
        {
            new[] { @"cannot open D:\Klant\Secret.blend: No such file", "cannot open", "No such file" },  // precheck: allow (a made-up path)
            new[] { @"cannot open D:\Klant Müller\Secret car (1).blend: No such file", "cannot open", "No such file" },  // precheck: allow (a made-up path)
            new[] { "D:/Klant/Secret Car.blend is locked, 12 steps left", "is locked, 12 steps left" },  // precheck: allow (a made-up path)
            new[] { "cannot write D:/Klant Müller/Secret map", "cannot write" },  // precheck: allow (a made-up path)
            new[] { @"[WinError 32] in use: 'D:\\Klant Müller\\Jack's Secret.blend' -> 'D:\\Klant\\Secret.blend1'", "[WinError 32] in use" },  // precheck: allow (a made-up path)
            new[] { @"moved D:\Klant\Secret map to E:\Secret two\geheim", "moved" },  // precheck: allow (a made-up path)
            new[] { @"\\nas07\Klant Müller\Secret.blend: access denied", "access denied" },
            new[] { @"\\?\UNC\nas07\Klant\Secret map: access denied", "access denied" },
            new[] { "//nas07/Klant/Secret.png missing", "missing" },
            new[] { "smb://nas07/Klant/Secret map", "smb" },
            new[] { "[Errno 13] Permission denied: '/Users/zoë/Klant Müller/Secret.blend'", "[Errno 13] Permission denied" },  // precheck: allow (a made-up path)
            new[] { "read /Volumes/Klant Disk/Secret: car/geheim.blend: bad header 0x1f", "read", "bad header 0x1f" },
            new[] { "read /srv/Klant Müller/Secret map", "read" },
            new[] { "read ~/Klant/Secret.exr: 3 of 7 channels", "3 of 7 channels" },
            new[] { "image //textures/Klant Müller/Secret.png: 4096 x 4096", "4096 x 4096" },
            new[] { "image ../Klant/Secret.png: 4096 x 4096", "4096 x 4096" },
            new[] { "KeyError: 'Secret car.blend'", "KeyError" },
            new[] { "OSError: could not read Klant Müller Secret.blend, 40 bytes", "OSError", "40 bytes" },
            new[] { "OSError: Klant Müller/Secret map", "OSError" },
            new[] { "  File \"D:\\Klant\\Secret\\tool.py\", line 88, in execute", "line 88, in execute" },  // precheck: allow (a made-up path)
            new[] { "logged in as " + User.ToLowerInvariant() + " on " + Pc + " (" + Pc.ToLowerInvariant() + ".local)", "logged in as" },
            new[] { "KeyError: '" + "Zoë.unity".Normalize(NormalizationForm.FormD) + "', 5 steps", "KeyError", "5 steps" },
            // Unity's own forms: a path inside the project, and two paths in one sentence.
            new[] { "cannot save Assets/Klant Müller/Secret.unity, 3 steps", "3 steps" },
            new[] { "IOException: /srv/Klant/Secret.journal is locked (/srv/Klant Müller/Secret.log)", "IOException", "is locked" },
            new[] { "IOException: " + Path.GetDirectoryName(UnityEngine.Application.dataPath) + "/Assets/Klant/Secret.unity: sharing violation", "sharing violation" },
        };

        private static readonly string[] Kept =
        {
            "Hindsight 0.9.0-beta.1", "Unity 6000.0.56f1 on Windows 10  (10.0.19045) 64bit",
            "Engine: loaded (Plugins/x86_64/hindsight.dll (Windows x64))", "Engine: loaded (Plugins/Linux/x86_64/libhindsight.so (Linux x64))",
            "Engine: loaded (Plugins/macOS/arm64/libhindsight.dylib (macOS, Apple Silicon))",
            "Settings: {\"recordingEnabled\":true,\"limit\":0.5,\"name\":\"\"}", "  Hindsight's files: 3 (3.5 MB)", "Position: 3 / 7",
            "  FAIL Engine plugin: DllNotFoundException: hindsight assembly:<unknown assembly> type:<unknown type> member:(null)",
            "TypeError: error with argument 1, 2/5 and/or 40 MB/s", "panicked at native/src/codec/lz.rs:12:5", "ValueError: step 3 of 7 is damaged",
            "Hindsight.Editor.HindsightHelp:Scrub (string) (at Packages/com.hindsight/Editor/UI/HindsightHelp.cs:219)",
        };

        [Test]
        public void NothingPrivateIsLeft()
        {
            var bad = new List<string>();
            foreach (string[] planted in Planted)
                foreach (string text in new[] { planted[0], "12:00:01 ERROR " + planted[0], "Hindsight: " + planted[0] + "\r\nnext line" })
                {
                    string shown = HindsightHelp.Scrub(text);
                    foreach (string secret in Secrets)
                        if (secret.Length > 1 && shown.Normalize().IndexOf(secret, StringComparison.OrdinalIgnoreCase) >= 0)
                            bad.Add("'" + secret + "' in: " + shown + "   from: " + text);
                }
            Assert.IsEmpty(bad, string.Join("\n", bad));
        }

        [Test]
        public void TheErrorStaysReadable()
        {
            var lost = new List<string>();
            foreach (string[] planted in Planted)
            {
                string shown = HindsightHelp.Scrub(planted[0] + "\r\nnext line");
                for (int i = 1; i < planted.Length; i++)
                    if (!shown.Contains(planted[i])) lost.Add("'" + planted[i] + "' not in: " + shown);
                if (!shown.EndsWith("\r\nnext line")) lost.Add("the next line is gone: " + shown);
            }
            Assert.IsEmpty(lost, string.Join("\n", lost));
        }

        [Test]
        public void VersionsCountsAndErrorTextAreKept()
        {
            foreach (string line in Kept) Assert.AreEqual(line, HindsightHelp.Scrub(line));
        }

        [TestCase(@"D:\Klant Müller\Secret\Library\PackageCache\com.hindsight@0.9.0\Editor\UI\HindsightHelp.cs:12")]  // precheck: allow (a made-up path)
        [TestCase("/srv/Klant/com.hindsight/Editor/UI/HindsightHelp.cs:12")]
        [TestCase("./Library/PackageCache/com.hindsight@4f2a/Editor/UI/HindsightHelp.cs:12")]
        public void ThePackagesOwnFilesKeepTheirName(string file)
        {
            string shown = HindsightHelp.Scrub("  at Hindsight.Editor.HindsightHelp.Scrub () in " + file);
            StringAssert.EndsWith("Scrub () in Packages/com.hindsight/Editor/UI/HindsightHelp.cs:12", shown);
            Assert.AreEqual(shown, HindsightHelp.Scrub(shown), "a second time changes nothing");
        }
    }
}
