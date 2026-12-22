using System;
using System.Diagnostics;
using System.IO;
using NUnit.Framework;

namespace Hindsight.Editor.Tests
{
    /// <summary>Time lapses are never saved in Hindsight's own folder, which goes with the package: by default they are in
    /// Timelapses beside Assets, else where the user chose, and no export replaces an older one.</summary>
    public class TimelapseFolderTests
    {
        private const string Package = "Assets/Tools/Hindsight";
        private string root;

        [SetUp] public void SetUp() => Directory.CreateDirectory(Path.Combine(root = Path.Combine(Path.GetTempPath(), "hs-folder-" + Guid.NewGuid().ToString("N")), "Assets"));
        [TearDown] public void TearDown() => Directory.Delete(root, true);

        private string Create(string configured, out string relative, out string notice, string outside = null)
            => HindsightTimelapseFolder.Create(root, Package, configured, outside, "Level-20261222-120000", out relative, out notice);
        private string At(string relative) => Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));

        [TestCase("Timelapses")]
        [TestCase("Assets/Plugins/Hindsight/Exports")]   // the old default, in the settings of every project so far
        public void ByDefaultAnExportIsBesideAssetsAndNothingIsMadeBefore(string configured)
        {
            Assert.IsFalse(Directory.Exists(At("Timelapses")));
            string made = Create(configured, out string relative, out string notice);
            Assert.AreEqual(At("Timelapses"), Path.GetDirectoryName(made));
            Assert.AreEqual("Timelapses", relative);
            Assert.IsNull(notice, "nobody chose the old default, so there is nothing to say");
            Assert.IsTrue(Directory.Exists(made));
        }

        [TestCase("Assets/Plugins/Hindsight")]
        [TestCase("Assets/Plugins/Hindsight/Mine")]
        [TestCase("assets/plugins/./hindsight/Mine")]
        [TestCase("Assets/Tools/Hindsight/Mine")]
        public void AFolderInThePackageIsNeverUsed(string configured)
        {
            Directory.CreateDirectory(At(configured));
            Assert.IsFalse(HindsightTimelapseFolder.TryChoose(root, Package, At(configured), out _));
            string made = Create(configured, out _, out string notice);
            Assert.AreEqual(At("Timelapses"), Path.GetDirectoryName(made));
            StringAssert.Contains(configured, notice);
        }

        [Test]
        public void TheChosenFolderIsUsedWithoutANotice()
        {
            foreach (string chosen in new[] { "Assets/Films", "Assets/Plugins/HindsightFilms", "Timelapses/Boss" })
            {
                Assert.IsTrue(HindsightTimelapseFolder.TryChoose(root, Package, chosen, out string relative), chosen);
                Assert.AreEqual(chosen, relative);
                Assert.AreEqual(At(chosen), Path.GetDirectoryName(Create(relative, out _, out string notice)));
                Assert.IsNull(notice);
            }
            Assert.IsFalse(HindsightTimelapseFolder.TryChoose(root, Package, "Library/Films", out _), "Unity's own folder");
            Assert.IsFalse(HindsightTimelapseFolder.TryChoose(root, Package, root, out _), "the project itself");
            Assert.IsTrue(HindsightTimelapseFolder.TryChoose(root, "Assets", "Assets/Films", out _), "Prefs moved to Assets");
        }

        [Test]
        public void AChosenFolderThatIsGoneIsNotMadeAgain()
        {
            string made = Create("Assets/Films", out string relative, out string notice);
            Assert.AreEqual(At("Timelapses"), Path.GetDirectoryName(made));
            Assert.AreEqual("Timelapses", relative);
            StringAssert.Contains("Assets/Films was not found", notice);
            Assert.IsFalse(Directory.Exists(At("Assets/Films")));
        }

        [Test]
        public void AFolderOutsideTheProjectIsOnlyEverTheUsersOwnChoice()
        {
            string videos = Directory.CreateDirectory(root + "-videos").FullName;
            try
            {
                Assert.IsTrue(HindsightTimelapseFolder.TryChoose(root, Package, videos, out string chosen));
                Assert.IsTrue(Path.IsPathRooted(chosen));
                string made = Create("Assets/Films", out string shown, out string notice, chosen);
                Assert.AreEqual(videos, Path.GetDirectoryName(made));
                Assert.AreEqual(chosen, shown);
                Assert.IsNull(notice);

                made = Create(chosen, out _, out notice);   // the same path, from a project file
                Assert.AreEqual(At("Timelapses"), Path.GetDirectoryName(made));
                StringAssert.Contains("is not a folder Hindsight can export to", notice);

                Assert.IsFalse(HindsightTimelapseFolder.TryChoose(root, Package, "../" + Path.GetFileName(videos), out _), "not from a relative path");
                Assert.IsFalse(HindsightTimelapseFolder.TryChoose(root, Package, videos + "x", out _), "nothing is made outside the project");
                string drive = Path.GetPathRoot(root);
                Assert.IsTrue(HindsightTimelapseFolder.TryChoose(root, Package, drive, out chosen));
                Assert.AreEqual(drive.Replace('\\', '/'), chosen, "a drive keeps its slash");
            }
            finally { Directory.Delete(videos, true); }
            Assert.AreEqual(At("Timelapses"), Path.GetDirectoryName(Create("Assets/Films", out _, out string gone, videos)), "the drive is not there now");
            StringAssert.Contains(videos + " was not found", gone);
        }

        [Test]
        public void AReadOnlyChosenFolderFallsBackAndSaysSo()
        {
            string folder = Directory.CreateDirectory(At("Assets/Films")).FullName;
            bool windows = Path.DirectorySeparatorChar == '\\';
            if (windows) Run("icacls", "\"" + folder + "\" /deny *S-1-1-0:(OI)(CI)(AD,WD)"); else Run("chmod", "555 \"" + folder + "\"");
            try
            {
                Assert.AreEqual(At("Timelapses"), Path.GetDirectoryName(Create("Assets/Films", out _, out string notice)));
                StringAssert.Contains("Assets/Films can't be written", notice);
                Assert.IsEmpty(Directory.GetFileSystemEntries(folder), "no empty export folder is left behind");
            }
            finally { if (windows) Run("icacls", "\"" + folder + "\" /remove:d *S-1-1-0"); else Run("chmod", "755 \"" + folder + "\""); }
        }

        private static void Run(string program, string arguments)
        {
            using (Process process = Process.Start(new ProcessStartInfo(program, arguments) { UseShellExecute = false, CreateNoWindow = true }))
            {
                process.WaitForExit();
                Assert.AreEqual(0, process.ExitCode, program);
            }
        }

        [Test]
        public void AnotherExportInTheSameSecondLeavesTheFirstVideoAlone()
        {
            string first = Create("Timelapses", out _, out _);
            File.WriteAllText(Path.Combine(first, "timelapse.mp4"), "first");
            string second = Create("Timelapses", out _, out _);
            Assert.AreNotEqual(first, second);
            Assert.IsEmpty(Directory.GetFileSystemEntries(second));
            Assert.AreEqual("first", File.ReadAllText(Path.Combine(first, "timelapse.mp4")));
        }
    }
}
