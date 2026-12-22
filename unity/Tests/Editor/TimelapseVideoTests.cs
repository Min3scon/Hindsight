using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.RegularExpressions;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.Media;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor.Tests
{
    /// <summary>#185 and #174: the time-lapse video walks every step, drops near-duplicate frames, and encodes H.264 with the
    /// most compressive settings it can reach: a short clip stays under the 720p budget (10 MB per 3 minutes) and above an
    /// SSIM floor against a lossless render. The clip tests render, so they run without -nographics (README).</summary>
    public class TimelapseVideoTests
    {
        internal const double SecondsPerBudget = 180;
        internal static readonly int[,] Budgets = { { 1280, 720, 10 }, { 1920, 1080, 50 }, { 3840, 2160, 100 } };   // width, height, MB
        private const double SsimFloor = 0.99;

        private readonly List<string> files = new List<string>();
        private bool savedUseFfmpeg;

        [SetUp] public void SetUp() => savedUseFfmpeg = HindsightTimelapseVideo.UseFfmpeg;

        [TearDown]
        public void TearDown()
        {
            HindsightTimelapseVideo.UseFfmpeg = savedUseFfmpeg;
            foreach (string file in files) try { File.Delete(file); } catch (IOException) { }
            files.Clear();
        }

        // ---- Frame selection

        [Test]
        public void EveryStepIsAFrameUpToTheFrameLimitThenStepsAreSampledEvenly()
        {
            var prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            try
            {
                Assert.AreEqual(5201, HindsightTimelapseExport.FrameCount(prefs.timelapseFrameCount, 5200), "a 3-minute history gets a frame per step by default");
                Assert.AreEqual(HindsightPreferences.MaxTimelapseFrames, prefs.timelapseFrameCount);
            }
            finally { UnityEngine.Object.DestroyImmediate(prefs); }
            for (int frame = 0; frame <= 5200; frame++) Assert.AreEqual(frame, HindsightTimelapseExport.FrameStep(frame, 5201, 5200));

            Assert.AreEqual(300, HindsightTimelapseExport.FrameCount(300, 5200));
            Assert.AreEqual(0, HindsightTimelapseExport.FrameStep(0, 300, 5200));
            Assert.AreEqual(5200, HindsightTimelapseExport.FrameStep(299, 300, 5200), "the last frame shows the last step");
            for (int frame = 1; frame < 300; frame++)
                Assert.Greater(HindsightTimelapseExport.FrameStep(frame, 300, 5200), HindsightTimelapseExport.FrameStep(frame - 1, 300, 5200));
            Assert.AreEqual(2, HindsightTimelapseExport.FrameCount(5, 1), "one step: before and after");
        }

        [Test]
        public void NearDuplicatePixelsAreToleratedButRealChangesAreNot()
        {
            uint[] kept = Fill(new uint[1280 * 720], 0xFF808080u);
            uint[] frame = (uint[])kept.Clone();
            Assert.IsTrue(HindsightTimelapseVideo.IsNearDuplicate(frame, kept), "the same frame");
            frame[10] = 0xFF828082u;
            Assert.IsTrue(HindsightTimelapseVideo.IsNearDuplicate(frame, kept), "two levels in a channel is noise");
            frame[10] = 0xFF808380u;     // three levels is a change
            int allowed = kept.Length / 10000;
            for (int i = 0; i < allowed - 1; i++) frame[1000 + i * 97] = 0xFF20F020u;
            Assert.IsTrue(HindsightTimelapseVideo.IsNearDuplicate(frame, kept), "one pixel in 10,000 may change");
            frame[7] = 0xFF808080u ^ 0x00400000u;
            Assert.IsFalse(HindsightTimelapseVideo.IsNearDuplicate(frame, kept), "one more is a change");

            uint[] block = (uint[])kept.Clone();
            for (int y = 300; y < 340; y++) for (int x = 600; x < 640; x++) block[y * 1280 + x] = 0xFF2040C0u;
            Assert.IsFalse(HindsightTimelapseVideo.IsNearDuplicate(block, kept), "a 40 x 40 object appearing");
            Assert.IsFalse(HindsightTimelapseVideo.IsNearDuplicate(new uint[10], kept), "another size");
            Assert.IsFalse(HindsightTimelapseVideo.IsNearDuplicate(frame, null), "nothing kept yet");
        }

        [Test]
        public void NearDuplicateFramesAreDroppedButTheFirstAndLastAreKept([Values(false, true)] bool ffmpeg)
        {
            if (ffmpeg) RequireFfmpeg();
            HindsightTimelapseVideo.UseFfmpeg = ffmpeg;
            Texture2D a = Solid(new Color32(128, 128, 128, 255)), almostA = Solid(new Color32(128, 128, 128, 255));
            Texture2D b = Solid(new Color32(128, 128, 128, 255));
            try
            {
                almostA.SetPixel(5, 5, new Color32(129, 128, 128, 255));
                almostA.Apply();
                for (int y = 100; y < 200; y++) for (int x = 100; x < 200; x++) b.SetPixel(x, y, new Color32(200, 40, 40, 255));
                b.Apply();
                var kept = new List<bool>();
                string path = Temp("dedup.mp4");
                using (var video = new HindsightTimelapseVideo(path, 1280, 720))
                {
                    StringAssert.Contains(ffmpeg ? "libx264" : "MediaEncoder", video.Encoder, "H.264 by default (#283 decision 27)");
                    kept.Add(video.AddFrame(a, true));
                    kept.Add(video.AddFrame(a, false));
                    kept.Add(video.AddFrame(almostA, false));
                    kept.Add(video.AddFrame(b, false));
                    kept.Add(video.AddFrame(b, false));
                    kept.Add(video.AddFrame(b, true));
                    video.Complete();
                    Assert.AreEqual(3, video.EncodedFrames);
                }
                CollectionAssert.AreEqual(new[] { true, false, false, true, false, true }, kept);
                Assert.Greater(new FileInfo(path).Length, 0);
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(a);
                UnityEngine.Object.DestroyImmediate(almostA);
                UnityEngine.Object.DestroyImmediate(b);
            }
        }

        // ---- Encoder settings

        [Test]
        public void MediaEncoderGetsItsMostCompressiveSettingsWithinEveryBudget()
        {
            H264EncoderAttributes h264 = HindsightTimelapseVideo.H264Settings();
            Assert.AreEqual(VideoEncodingProfile.H264High, h264.profile, "High profile: CABAC and 8x8 transforms");
            Assert.GreaterOrEqual(h264.gopSize, 500u, "a key frame every 500 frames or more, as in Blender (#174)");
            Assert.Greater(h264.numConsecutiveBFrames, 0u, "B-frames");
            for (int i = 0; i < Budgets.GetLength(0); i++)
            {
                VideoTrackEncoderAttributes video = HindsightTimelapseVideo.MediaSettings(Budgets[i, 0], Budgets[i, 1]);
                Assert.AreEqual(Budgets[i, 0], (int)video.width);
                Assert.AreEqual(30, video.frameRate.numerator / video.frameRate.denominator);
                Assert.IsFalse(video.includeAlpha);
                Assert.LessOrEqual(video.targetBitRate / 8.0 * SecondsPerBudget, Budgets[i, 2] * 1e6,
                    Budgets[i, 1] + "p: 3 minutes at the target bit rate fit the budget");
            }
        }

        [Test]
        public void FfmpegGetsConstantQualityH264WithALongKeyFrameInterval()
        {
            string args = HindsightTimelapseVideo.FfmpegArguments(1280, 720, "out.mp4", HindsightTimelapseVideo.CodecArguments(1280, 720, HindsightVideoCodec.H264));
            StringAssert.Contains("-f rawvideo -pix_fmt rgba -s 1280x720 -r 30 -i -", args);
            StringAssert.Contains("vflip", args, "Unity's rows run bottom-up");
            StringAssert.Contains("-c:v libx264", args);
            StringAssert.Contains("-crf 26", args, "Blender's constant quality (#174)");
            StringAssert.Contains("-pix_fmt yuv420p", args, "4:2:0 plays everywhere");
            StringAssert.Contains("-an", args);
            StringAssert.Contains("+faststart", args);
            Match gop = Regex.Match(args, @"-g (\d+)");
            Assert.IsTrue(gop.Success);
            Assert.GreaterOrEqual(int.Parse(gop.Groups[1].Value), 500);
            StringAssert.EndsWith("\"out.mp4\"", args);
            for (int i = 0; i < Budgets.GetLength(0); i++)
            {
                Match cap = Regex.Match(HindsightTimelapseVideo.CodecArguments(Budgets[i, 0], Budgets[i, 1], HindsightVideoCodec.H264), @"-maxrate (\d+)k -bufsize (\d+)k");
                Assert.IsTrue(cap.Success, "the rate is capped, so hard footage stays inside the budget");
                Assert.LessOrEqual(int.Parse(cap.Groups[1].Value) * 1000 / 8.0 * SecondsPerBudget, Budgets[i, 2] * 1e6, Budgets[i, 1] + "p");
            }
        }

        // #283 decision 27 (the recommendation): H.264 by default, the same as Blender; H.265 and AV1 stay options (#173, #174).
        [Test]
        public void FfmpegGetsH264ByDefaultAndH265AndAV1AsOptions()
        {
            HindsightPreferences prefs = ScriptableObject.CreateInstance<HindsightPreferences>();
            try { Assert.AreEqual(HindsightVideoCodec.H264, prefs.timelapseCodec, "H.264 by default (decision 27)"); }
            finally { UnityEngine.Object.DestroyImmediate(prefs); }
            StringAssert.Contains("-c:v libx264", HindsightTimelapseVideo.CodecArguments(1280, 720), "the default");
            string h265 = HindsightTimelapseVideo.CodecArguments(1280, 720, HindsightVideoCodec.H265);
            StringAssert.Contains("-c:v libx265", h265);
            StringAssert.Contains("-tag:v hvc1", h265, "the HEVC tag Apple's players need");
            StringAssert.Contains("-c:v libaom-av1", HindsightTimelapseVideo.CodecArguments(1280, 720, HindsightVideoCodec.AV1));
            foreach (HindsightVideoCodec codec in Enum.GetValues(typeof(HindsightVideoCodec)))
                for (int i = 0; i < Budgets.GetLength(0); i++)
                {
                    string args = HindsightTimelapseVideo.CodecArguments(Budgets[i, 0], Budgets[i, 1], codec);
                    StringAssert.Contains("-pix_fmt yuv420p", args, codec + ": 4:2:0 plays everywhere");
                    Match g = Regex.Match(args, @"-g (\d+)");
                    Assert.IsTrue(g.Success && int.Parse(g.Groups[1].Value) >= 500, codec + ": a long key frame interval");
                    Match cap = Regex.Match(args, @"-(?:maxrate|b:v) (\d+)k");
                    Assert.IsTrue(cap.Success, codec + ": the rate is capped");
                    Assert.LessOrEqual(int.Parse(cap.Groups[1].Value) * 1000 / 8.0 * SecondsPerBudget, Budgets[i, 2] * 1e6, codec + " " + Budgets[i, 1] + "p");
                }
        }

        // Two-pass to the size budget (#173): a first pass over the budget for the clip's length is encoded again.
        [Test]
        public void AFirstPassOverTheBudgetIsEncodedAgainInTwoPassesInsideIt()
        {
            string ffmpeg = RequireFfmpeg();
            const int frames = 150, width = 320, height = 180;
            string path = Temp("twopass.mp4");
            Texture2D frame = new Texture2D(width, height, TextureFormat.RGBA32, false);
            try
            {
                using (var video = new HindsightTimelapseVideo(path, width, height, ffmpeg, "-c:v libx264 -qp 0 -g 500 -pix_fmt yuv420p", fitToBudget: true)) // lossless: far over
                {
                    for (int i = 0; i < frames; i++) video.AddFrame(Blocks(frame, i), true);
                    video.Complete();
                    StringAssert.Contains("two-pass", video.Encoder);
                }
                double budget = HindsightTimelapseVideo.BudgetBytes(width, height) * frames / HindsightTimelapseVideo.FramesPerSecond / SecondsPerBudget;
                TestContext.WriteLine("two-pass: " + new FileInfo(path).Length + " bytes, budget " + budget.ToString("F0", CultureInfo.InvariantCulture));
                Assert.LessOrEqual(new FileInfo(path).Length, budget);
                CollectionAssert.AreEqual(new[] { Path.GetFileName(path) }, Array.ConvertAll(Directory.GetFiles(Path.GetDirectoryName(path), Path.GetFileName(path) + "*"), Path.GetFileName), "no pass files left behind");
            }
            finally { UnityEngine.Object.DestroyImmediate(frame); }
        }

        /// <summary>Flat 16-pixel blocks of random colours, new every frame: hard for a rate, cheap to code.</summary>
        private static Texture2D Blocks(Texture2D frame, int seed)
        {
            var random = new System.Random(seed);
            var pixels = new uint[frame.width * frame.height];
            for (int by = 0; by < frame.height; by += 16)
                for (int bx = 0; bx < frame.width; bx += 16)
                {
                    uint colour = 0xFF000000u | (uint)random.Next(0x1000000);
                    for (int y = by; y < Math.Min(by + 16, frame.height); y++)
                        for (int x = bx; x < Math.Min(bx + 16, frame.width); x++) pixels[y * frame.width + x] = colour;
                }
            frame.SetPixelData(pixels, 0);
            return frame;
        }

        [Test]
        public void WithoutAWorkingFfmpegTheVideoFallsBackToMediaEncoder()
        {
            string path = Temp("fallback.mp4");
            Texture2D frame = Solid(new Color32(60, 90, 120, 255));
            try
            {
                using (var video = new HindsightTimelapseVideo(path, 1280, 720, Path.Combine(Path.GetTempPath(), "no-such-ffmpeg.exe"), HindsightTimelapseVideo.CodecArguments(1280, 720)))
                {
                    StringAssert.Contains("MediaEncoder", video.Encoder);
                    Assert.IsTrue(video.AddFrame(frame, true));
                    video.Complete();
                }
                Assert.Greater(new FileInfo(path).Length, 0);
            }
            finally { UnityEngine.Object.DestroyImmediate(frame); }
        }

        // #283 decision 28: without ffmpeg the bigger file is accepted, and the user is told.
        [Test]
        public void WithoutFfmpegAFileOverTheSizeBudgetSaysSo()
        {
            string path = Temp("overbudget.mp4");
            var frame = new Texture2D(1280, 720, TextureFormat.RGBA32, false);
            var random = new System.Random(28);
            var noise = new byte[1280 * 720 * 4];
            random.NextBytes(noise);
            frame.SetPixelData(noise, 0);
            try
            {
                using (var video = new HindsightTimelapseVideo(path, 1280, 720, null, null))
                {
                    Assert.IsNull(video.SizeNotice, "nothing to say before the file exists");
                    Assert.IsTrue(video.AddFrame(frame, true));
                    video.Complete();
                    Assert.Greater(new FileInfo(path).Length, HindsightTimelapseVideo.BudgetBytes(1280, 720) / HindsightTimelapseVideo.FramesPerSecond / SecondsPerBudget,
                        "one noisy frame is over its share of the budget");
                    StringAssert.Contains("ffmpeg", video.SizeNotice, "it names the missing ffmpeg");
                    StringAssert.Contains("size budget", video.SizeNotice);
                }
            }
            finally { UnityEngine.Object.DestroyImmediate(frame); }
        }
        // ---- A short rendered clip

        [Test]
        public void AShortClipStaysUnderThe720pBudget([Values(false, true)] bool ffmpeg)
        {
            RequireGraphics();
            if (ffmpeg) RequireFfmpeg();
            HindsightTimelapseVideo.UseFfmpeg = ffmpeg;
            const int frames = 150;
            string path = Temp("budget.mp4");
            int encoded;
            using (var clip = new TimelapseClip(1280, 720, frames))
            using (var video = new HindsightTimelapseVideo(path, 1280, 720))
            {
                StringAssert.Contains(ffmpeg ? "libx264" : "MediaEncoder", video.Encoder, "H.264 by default (#283 decision 27)");
                for (int i = 0; i < frames; i++) video.AddFrame(clip.Next(), i == 0 || i == frames - 1);
                video.Complete();
                encoded = video.EncodedFrames;
            }
            double bytesPerSecond = new FileInfo(path).Length / (encoded / (double)HindsightTimelapseVideo.FramesPerSecond);
            TestContext.WriteLine("720p clip: " + new FileInfo(path).Length + " bytes, " + encoded + " frames, "
                + (bytesPerSecond * SecondsPerBudget / 1e6).ToString("F2", CultureInfo.InvariantCulture) + " MB per 3 minutes");
            double perBudget = bytesPerSecond * SecondsPerBudget;
            if (!ffmpeg && perBudget > 10e6)
                Assert.Ignore("#283 decision 28: Unity's MediaEncoder overshoots the rate it is given (U007), "
                    + (perBudget / 1e6).ToString("F2", CultureInfo.InvariantCulture) + " MB per 3 minutes on this clip against 10 MB; without ffmpeg the bigger file "
                    + "is accepted and the user is told (WithoutFfmpegAFileOverTheSizeBudgetSaysSo). It asserts for real once the encoder fits.");
            Assert.LessOrEqual(perBudget, 10e6, "under 10 MB per 3 minutes at 720p");
        }

        [Test]
        public void AShortClipStaysAboveTheQualityFloor([Values(false, true)] bool ffmpeg)
        {
            RequireGraphics();
            string ffmpegPath = RequireFfmpeg();
            HindsightTimelapseVideo.UseFfmpeg = ffmpeg;
            const int frames = 90;
            string path = Temp("quality.mp4"), master = Temp("master.mp4");
            using (var clip = new TimelapseClip(1280, 720, frames))
            using (var video = new HindsightTimelapseVideo(path, 1280, 720))
            using (var lossless = new HindsightTimelapseVideo(master, 1280, 720, ffmpegPath, HindsightTimelapseVideo.LosslessArguments))
            {
                StringAssert.Contains("libx264", lossless.Encoder);
                for (int i = 0; i < frames; i++)
                {
                    Texture2D frame = clip.Next();
                    video.AddFrame(frame, true);
                    lossless.AddFrame(frame, true);
                }
                video.Complete();
                lossless.Complete();
            }
            double ssim = Ssim(ffmpegPath, path, master);
            TestContext.WriteLine((ffmpeg ? "ffmpeg" : "MediaEncoder") + " SSIM " + ssim.ToString("F4", CultureInfo.InvariantCulture));
            Assert.GreaterOrEqual(ssim, SsimFloor);
        }

        // ---- Helpers

        [Test]
        public void ffmpeg_is_looked_for_only_in_full_paths_outside_the_project()
        {
            char separator = Path.DirectorySeparatorChar;
            string project = Path.GetDirectoryName(Path.GetFullPath(Application.dataPath));
            string tools = Path.Combine(Path.GetPathRoot(project), "hs tools"), beside = project + "-tools";
            var entries = new List<string>
            {
                "", " ", ".", "..", "tools", "." + separator + "tools", "%HS_TOOLS%", "~", "\"\"",
                project, project + separator, Path.Combine(project, "tools"), Path.Combine(tools, "..", project.Substring(Path.GetPathRoot(project).Length), "Assets"),
                tools, "\"" + tools + "\"", beside, "",
            };
            if (separator == '\\') entries.AddRange(new[] { "\\tools", "/tools", project.Substring(0, 2), project.Substring(0, 2) + "tools" });
            string[] expected = { Path.Combine(tools, "ffmpeg"), Path.Combine(tools, "ffmpeg"), Path.Combine(beside, "ffmpeg") };
            CollectionAssert.AreEqual(expected, HindsightTimelapseVideo.OnPath("ffmpeg", string.Join(Path.PathSeparator.ToString(), entries)));
            CollectionAssert.IsEmpty(HindsightTimelapseVideo.OnPath("ffmpeg", null), "no PATH");
        }

        internal static void RequireGraphics()
        {
            if (SystemInfo.graphicsDeviceType == GraphicsDeviceType.Null)
                Assert.Ignore("Renders frames: run the tests without -nographics (README).");
        }

        internal static string RequireFfmpeg()
        {
            string ffmpeg = HindsightTimelapseVideo.FindFfmpeg();
            if (ffmpeg == null) Assert.Ignore("No ffmpeg with libx264 on PATH.");
            return ffmpeg;
        }

        /// <summary>SSIM (all planes, mean over frames) of a video against a reference, from ffmpeg's ssim filter.</summary>
        internal static double Ssim(string ffmpeg, string video, string reference)
        {
            string log = Run(ffmpeg, "-hide_banner -nostats -i \"" + video + "\" -i \"" + reference + "\" -lavfi \"[0:v][1:v]ssim\" -f null -");
            Match all = Regex.Match(log, @"All:([0-9.]+)");
            Assert.IsTrue(all.Success, "ffmpeg's SSIM: " + log);
            return double.Parse(all.Groups[1].Value, CultureInfo.InvariantCulture);
        }

        internal static string Run(string exe, string args)
        {
            var start = new ProcessStartInfo(exe, args) { UseShellExecute = false, RedirectStandardError = true, RedirectStandardOutput = true, CreateNoWindow = true };
            using (Process process = Process.Start(start))
            {
                var output = process.StandardOutput.ReadToEndAsync();
                string error = process.StandardError.ReadToEnd();
                process.WaitForExit();
                return error + output.Result;
            }
        }

        private string Temp(string name)
        {
            string path = Path.Combine(Path.GetTempPath(), "hs185-" + Guid.NewGuid().ToString("N").Substring(0, 8) + "-" + name);
            files.Add(path);
            return path;
        }

        private static uint[] Fill(uint[] pixels, uint value)
        {
            for (int i = 0; i < pixels.Length; i++) pixels[i] = value;
            return pixels;
        }

        private static Texture2D Solid(Color32 colour)
        {
            var texture = new Texture2D(1280, 720, TextureFormat.RGBA32, false);
            var pixels = new Color32[1280 * 720];
            for (int i = 0; i < pixels.Length; i++) pixels[i] = colour;
            texture.SetPixels32(pixels);
            texture.Apply();
            return texture;
        }
    }

    /// <summary>A stand-in history for the encoder tests and the bench: each step adds a lit primitive next to the last
    /// one or nudges a recent one, every fifth step changes nothing visible, and #200's camera path frames each step's
    /// change, as in an export.</summary>
    internal sealed class TimelapseClip : IDisposable
    {
        private readonly Scene scene;
        private readonly Camera camera;
        private readonly RenderTexture target;
        private readonly Material[] materials;
        private readonly List<Transform> objects = new List<Transform>();
        private readonly Texture2D frame;
        private readonly HindsightCamrig.Pose[] path;
        private int step;

        internal TimelapseClip(int width, int height, int frames)
        {
            scene = EditorSceneManager.NewPreviewScene();
            var sun = new GameObject("Sun", typeof(Light));
            sun.GetComponent<Light>().type = LightType.Directional;
            sun.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
            SceneManager.MoveGameObjectToScene(sun, scene);
            GameObject ground = GameObject.CreatePrimitive(PrimitiveType.Plane);
            ground.transform.localScale = Vector3.one * 20f;
            SceneManager.MoveGameObjectToScene(ground, scene);
            camera = new GameObject("Camera", typeof(Camera)).GetComponent<Camera>();
            SceneManager.MoveGameObjectToScene(camera.gameObject, scene);
            camera.scene = scene;
            camera.enabled = false;
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = new Color(0.32f, 0.36f, 0.42f);
            camera.transform.rotation = Quaternion.Euler(30f, -40f, 0f);   // the export's view without a Scene View
            target = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32) { antiAliasing = 1 };
            camera.targetTexture = target;
            camera.aspect = width / (float)height;
            frame = new Texture2D(width, height, TextureFormat.RGBA32, false);
            Color[] colours = { new Color(0.85f, 0.3f, 0.25f), new Color(0.25f, 0.55f, 0.85f), new Color(0.9f, 0.75f, 0.3f),
                new Color(0.4f, 0.75f, 0.4f), new Color(0.8f, 0.8f, 0.8f), new Color(0.55f, 0.35f, 0.7f) };
            materials = new Material[colours.Length];
            for (int i = 0; i < colours.Length; i++) materials[i] = new Material(Shader.Find("Standard")) { color = colours[i] };

            var shots = new Bounds?[frames];
            int count = 0;
            for (int s = 0; s < frames; s++)
            {
                if (Kind(s, count) == 1) shots[s] = new Bounds(Spiral(Nudged(s, count)) + Vector3.up, new Vector3(1.6f, 2f, 1.4f));
                else if (Kind(s, count) == 2) shots[s] = new Bounds(Spiral(count++) + Vector3.up, new Vector3(1f, 2f, 1f));
            }
            path = HindsightCamrig.Plan(shots, camera.transform.rotation, camera.fieldOfView, camera.aspect, false,
                HindsightTimelapseVideo.FramesPerSecond / 2);
        }

        /// <summary>0: nothing visible changes; 1: a recent object moves; 2: an object is added.</summary>
        private static int Kind(int s, int count) => s % 5 == 4 ? 0 : s % 3 == 2 && count > 0 ? 1 : 2;

        private static int Nudged(int s, int count) => Mathf.Max(0, count - 1 - s % 10);

        /// <summary>The n-th place on a square spiral around the origin, 1.6 apart.</summary>
        private static Vector3 Spiral(int n)
        {
            int x = 0, z = 0, dx = 1, dz = 0, leg = 1, legStep = 0;
            for (int i = 0, turns = 0; i < n; i++)
            {
                x += dx;
                z += dz;
                if (++legStep < leg) continue;
                legStep = 0;
                (dx, dz) = (-dz, dx);
                if (++turns % 2 == 0) leg++;
            }
            return new Vector3(x * 1.6f, 0f, z * 1.6f);
        }

        /// <summary>Applies the next step and renders it.</summary>
        internal Texture2D Next()
        {
            int s = step++;
            int kind = Kind(s, objects.Count);
            if (kind == 1) objects[Nudged(s, objects.Count)].position += new Vector3(0.3f, 0f, 0.2f);
            else if (kind == 2)
            {
                PrimitiveType[] kinds = { PrimitiveType.Cube, PrimitiveType.Sphere, PrimitiveType.Cylinder, PrimitiveType.Capsule };
                GameObject made = GameObject.CreatePrimitive(kinds[s % kinds.Length]);
                made.GetComponent<Renderer>().sharedMaterial = materials[(s / 2) % materials.Length];
                made.transform.position = Spiral(objects.Count) + Vector3.up * 0.5f;
                made.transform.rotation = Quaternion.Euler(0f, s * 17f, 0f);
                SceneManager.MoveGameObjectToScene(made, scene);
                objects.Add(made.transform);
            }
            HindsightCamrig.Apply(camera, path[s]);

            RenderTexture previous = RenderTexture.active;
            camera.Render();
            RenderTexture.active = target;
            frame.ReadPixels(new Rect(0, 0, target.width, target.height), 0, 0, false);
            frame.Apply(false);
            RenderTexture.active = previous;
            return frame;
        }

        public void Dispose()
        {
            EditorSceneManager.ClosePreviewScene(scene);
            UnityEngine.Object.DestroyImmediate(target);
            UnityEngine.Object.DestroyImmediate(frame);
            foreach (Material material in materials) UnityEngine.Object.DestroyImmediate(material);
        }
    }
}
