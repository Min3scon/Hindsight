using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.Media;

namespace Hindsight.Editor.Tests
{
    /// <summary>#174's A/B rounds for the Unity time-lapse video (OPTIMISATION_LOG U007 on). Renders the stand-in history
    /// once and feeds every variant the same frames, with a lossless master for SSIM and VMAF. Explicit: run it alone,
    /// without -nographics, with -testFilter TimelapseVideoBench; results go to the test output and
    /// %TEMP%/hindsight-video-bench.txt.</summary>
    [Explicit, Category("Bench"), Timeout(7200000)]
    public class TimelapseVideoBench
    {
        private sealed class Variant
        {
            public string name;
            public bool dedup;
            public Func<string, HindsightTimelapseVideo> open;
        }

        [TestCase(1280, 720, 180, "media")]
        [TestCase(1280, 720, 180, "ffmpeg")]
        [TestCase(1280, 720, 180, "cap")]
        [TestCase(1280, 720, 180, "final")]
        [TestCase(1920, 1080, 60, "final")]
        [TestCase(3840, 2160, 30, "final")]
        public void Bench(int width, int height, int seconds, string set)
        {
            TimelapseVideoTests.RequireGraphics();
            string ffmpeg = TimelapseVideoTests.RequireFfmpeg();
            var variants = new List<Variant>();
            Variant Media(string name, uint bitRate, uint gop, uint bFrames, VideoEncodingProfile profile, bool dedup = false)
            {
                VideoTrackEncoderAttributes settings = HindsightTimelapseVideo.MediaSettings(width, height);
                var h264 = new H264EncoderAttributes { gopSize = gop, numConsecutiveBFrames = bFrames, profile = profile };
                var track = new VideoTrackEncoderAttributes(h264)
                { frameRate = settings.frameRate, width = settings.width, height = settings.height, includeAlpha = false, targetBitRate = bitRate };
                return new Variant { name = name, dedup = dedup, open = path => new HindsightTimelapseVideo(path, width, height, null, null, track) };
            }
            Variant Ffmpeg(string name, string codec, bool dedup = false)
                => new Variant { name = name, dedup = dedup, open = path => new HindsightTimelapseVideo(path, width, height, ffmpeg, codec) };
            uint scaled(uint at720) => (uint)(at720 * (width * (double)height) / (1280 * 720));

            if (set == "media")
            {
                variants.Add(Media("baseline: Baseline, GOP 30, 0 B, 5 Mbit/s", scaled(5000000), 30, 0, VideoEncodingProfile.H264Baseline));
                variants.Add(Media("High, GOP 500, 2 B, 5 Mbit/s", scaled(5000000), 500, 2, VideoEncodingProfile.H264High));
                variants.Add(Media("High, GOP 500, 2 B, 1 Mbit/s", scaled(1000000), 500, 2, VideoEncodingProfile.H264High));
                variants.Add(Media("High, GOP 500, 2 B, 400 kbit/s", scaled(400000), 500, 2, VideoEncodingProfile.H264High));
                variants.Add(Media("High, GOP 500, 2 B, 2 Mbit/s", scaled(2000000), 500, 2, VideoEncodingProfile.H264High));
                variants.Add(Media("High, GOP 500, 0 B, 400 kbit/s", scaled(400000), 500, 0, VideoEncodingProfile.H264High));
                variants.Add(Media("High, GOP 30, 0 B, 400 kbit/s", scaled(400000), 30, 0, VideoEncodingProfile.H264High));
            }
            else if (set == "ffmpeg")
            {
                variants.Add(Ffmpeg("x264 CRF 26, GOP 500, slow", "-c:v libx264 -preset slow -crf 26 -g 500 -pix_fmt yuv420p"));
                variants.Add(Ffmpeg("x264 CRF 26, GOP 500, medium", "-c:v libx264 -preset medium -crf 26 -g 500 -pix_fmt yuv420p"));
                variants.Add(Ffmpeg("x264 CRF 26, GOP 6000, slow", "-c:v libx264 -preset slow -crf 26 -g 6000 -pix_fmt yuv420p"));
                variants.Add(Ffmpeg("x264 CRF 26, GOP 500, slow, tune animation", "-c:v libx264 -preset slow -tune animation -crf 26 -g 500 -pix_fmt yuv420p"));
                variants.Add(Ffmpeg("x264 CRF 28, GOP 500, slow", "-c:v libx264 -preset slow -crf 28 -g 500 -pix_fmt yuv420p"));
                variants.Add(Ffmpeg("x264 CRF 26, GOP 500, slow, dedup", "-c:v libx264 -preset slow -crf 26 -g 500 -pix_fmt yuv420p", true));
            }
            else if (set == "cap")
            {
                variants.Add(Media("High, GOP 500, 2 B, 400 kbit/s", 400000, 500, 2, VideoEncodingProfile.H264High));
                variants.Add(Media("High, GOP 500, 0 B, 2 Mbit/s", 2000000, 500, 0, VideoEncodingProfile.H264High));
                variants.Add(Ffmpeg("x264 CRF 26 capped at 400 kbit/s", "-c:v libx264 -preset slow -crf 26 -maxrate 400k -bufsize 800k -g 500 -pix_fmt yuv420p"));
                variants.Add(Ffmpeg("x264 CRF 26 capped at 400 kbit/s, tune animation", "-c:v libx264 -preset slow -tune animation -crf 26 -maxrate 400k -bufsize 800k -g 500 -pix_fmt yuv420p"));
            }
            else
            {
                variants.Add(new Variant { name = "final MediaEncoder", open = path => { HindsightTimelapseVideo.UseFfmpeg = false; return new HindsightTimelapseVideo(path, width, height); } });
                variants.Add(new Variant { name = "final MediaEncoder, dedup", dedup = true, open = path => { HindsightTimelapseVideo.UseFfmpeg = false; return new HindsightTimelapseVideo(path, width, height); } });
                variants.Add(new Variant { name = "final ffmpeg", open = path => { HindsightTimelapseVideo.UseFfmpeg = true; return new HindsightTimelapseVideo(path, width, height); } });
                variants.Add(new Variant { name = "final ffmpeg, dedup", dedup = true, open = path => { HindsightTimelapseVideo.UseFfmpeg = true; return new HindsightTimelapseVideo(path, width, height); } });
            }

            string folder = Path.Combine(Path.GetTempPath(), "hs-video-bench");
            Directory.CreateDirectory(folder);
            string master = Path.Combine(folder, "master.mp4");
            var paths = new string[variants.Count];
            var videos = new HindsightTimelapseVideo[variants.Count];
            int frames = seconds * HindsightTimelapseVideo.FramesPerSecond;
            bool savedUseFfmpeg = HindsightTimelapseVideo.UseFfmpeg;
            var clock = Stopwatch.StartNew();
            try
            {
                using (var clip = new TimelapseClip(width, height, frames))
                using (var lossless = new HindsightTimelapseVideo(master, width, height, ffmpeg, HindsightTimelapseVideo.LosslessArguments))
                {
                    for (int v = 0; v < variants.Count; v++)
                        videos[v] = variants[v].open(paths[v] = Path.Combine(folder, "v" + v + ".mp4"));
                    for (int i = 0; i < frames; i++)
                    {
                        var frame = clip.Next();
                        lossless.AddFrame(frame, true);
                        for (int v = 0; v < variants.Count; v++)
                            videos[v].AddFrame(frame, !variants[v].dedup || i == 0 || i == frames - 1);
                    }
                    lossless.Complete();
                    foreach (HindsightTimelapseVideo video in videos) video.Complete();
                }
            }
            finally
            {
                foreach (HindsightTimelapseVideo video in videos) video?.Dispose();
                HindsightTimelapseVideo.UseFfmpeg = savedUseFfmpeg;
            }

            var report = new StringBuilder().AppendLine("## " + width + "x" + height + ", " + frames + " frames (" + seconds
                + " s), set " + set + ", rendered and encoded in " + clock.Elapsed.TotalSeconds.ToString("F0") + " s; master "
                + Mb(new FileInfo(master).Length) + " MB");
            for (int v = 0; v < variants.Count; v++)
            {
                long bytes = new FileInfo(paths[v]).Length;
                double perThreeMinutes = bytes / (videos[v].EncodedFrames / (double)HindsightTimelapseVideo.FramesPerSecond) * 180;
                string quality = "n/a (frames dropped)";
                if (!variants[v].dedup)
                    quality = "SSIM " + TimelapseVideoTests.Ssim(ffmpeg, paths[v], master).ToString("F4", CultureInfo.InvariantCulture)
                        + ", VMAF " + Vmaf(ffmpeg, paths[v], master);
                report.AppendLine("| " + variants[v].name + " | " + videos[v].EncodedFrames + " frames | " + Mb(bytes) + " MB | "
                    + Mb((long)perThreeMinutes) + " MB per 3 min | " + quality + " |");
            }
            TestContext.WriteLine(report);
            File.AppendAllText(Path.Combine(Path.GetTempPath(), "hindsight-video-bench.txt"), report.ToString());
            if (set == "cap") return;   // kept for ffprobe
            foreach (string path in paths) File.Delete(path);
            File.Delete(master);
        }

        private static string Mb(long bytes) => (bytes / 1e6).ToString("F2", CultureInfo.InvariantCulture);

        private static string Vmaf(string ffmpeg, string video, string reference)
        {
            string log = TimelapseVideoTests.Run(ffmpeg, "-hide_banner -nostats -i \"" + video + "\" -i \"" + reference
                + "\" -lavfi \"[0:v][1:v]libvmaf=n_threads=8\" -f null -");
            Match score = Regex.Match(log, @"VMAF score: ([0-9.]+)");
            return score.Success ? score.Groups[1].Value : "n/a";
        }
    }
}
