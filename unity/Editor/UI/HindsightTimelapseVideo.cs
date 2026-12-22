using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEditor.Media;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor
{
    /// <summary>#185, #173 and #174: writes the time-lapse MP4 as small as it can. Through an ffmpeg already on PATH:
    /// H.264 by default (#283 decision 27), H.265 or AV1 as chosen (constant quality capped at the budget's rate, long key frame interval),
    /// and a first pass over the size budget is encoded again in two passes inside it. Else Unity's MediaEncoder (H.264)
    /// at a bit rate inside the budget, which it overshoots (U007). A frame that barely differs from the last one written
    /// is dropped.</summary>
    internal sealed class HindsightTimelapseVideo : IDisposable
    {
        internal const int FramesPerSecond = 30;
        internal const uint KeyFrameInterval = 500;
        internal const string LosslessArguments = "-c:v libx264 -preset ultrafast -qp 0 -pix_fmt yuv444p";
        private const int Tolerance = 2;                    // levels per channel that are noise, not change
        private const int PixelsPerAllowedChange = 10000;   // a near-duplicate may change 1 pixel in 10,000
        private const double BudgetSeconds = 180, BudgetShare = 0.9;

        /// <summary>False makes every video use MediaEncoder (tests).</summary>
        internal static bool UseFfmpeg = true;
        private static bool ffmpegSearched;
        private static string ffmpegFound;

        private MediaEncoder media;
        private Process ffmpeg;
        private Stream input;
        private readonly StringBuilder errors = new StringBuilder();
        private uint[] current, kept;
        private readonly string path, ffmpegPath, codecArguments;
        private readonly int width, height;
        private readonly bool fitToBudget;

        internal int EncodedFrames { get; private set; }
        internal string Encoder { get; private set; }
        internal string SizeNotice { get; private set; }

        internal HindsightTimelapseVideo(string path, int width, int height, HindsightVideoCodec codec = HindsightVideoCodec.H264)
            : this(path, width, height, UseFfmpeg ? FindFfmpeg() : null, null, null, codec, true) { }

        /// <summary>With <paramref name="ffmpegPath"/> null, or an ffmpeg that does not start, Unity's MediaEncoder writes
        /// the video with <paramref name="mediaSettings"/>, or <see cref="MediaSettings"/>. Null
        /// <paramref name="codecArguments"/>: <paramref name="codec"/>'s, or H.264's when that ffmpeg lacks its encoder.
        /// <paramref name="fitToBudget"/>: an ffmpeg video over the size budget is encoded again (not a lossless master).</summary>
        internal HindsightTimelapseVideo(string path, int width, int height, string ffmpegPath, string codecArguments,
            VideoTrackEncoderAttributes? mediaSettings = null, HindsightVideoCodec codec = HindsightVideoCodec.H264, bool fitToBudget = false)
        {
            this.fitToBudget = fitToBudget;
            this.path = path;
            this.width = width;
            this.height = height;
            this.ffmpegPath = ffmpegPath;
            if (ffmpegPath != null)
            {
                try
                {
                    codecArguments = codecArguments ?? CodecArguments(width, height, HasEncoder(ffmpegPath, EncoderOf(codec)) ? codec : HindsightVideoCodec.H264);
                    this.codecArguments = codecArguments;
                    ffmpeg = Process.Start(new ProcessStartInfo(ffmpegPath, FfmpegArguments(width, height, path, codecArguments))
                    { UseShellExecute = false, RedirectStandardInput = true, RedirectStandardError = true, CreateNoWindow = true });
                    ffmpeg.ErrorDataReceived += (_, line) => { if (line.Data != null) lock (errors) errors.AppendLine(line.Data); };
                    ffmpeg.BeginErrorReadLine();
                    input = ffmpeg.StandardInput.BaseStream;
                    Encoder = "ffmpeg " + codecArguments;
                    return;
                }
                catch (Exception exception)
                {
                    Debug.LogWarning("Hindsight: ffmpeg did not start, so Unity's MediaEncoder writes the time-lapse. " + exception.Message);
                    ffmpeg?.Dispose();
                    ffmpeg = null;
                }
            }
            VideoTrackEncoderAttributes settings = mediaSettings ?? MediaSettings(width, height);
            media = new MediaEncoder(path, settings);
            Encoder = "Unity MediaEncoder H.264, " + settings.targetBitRate + " bit/s";
        }

        /// <summary>Adds an RGBA32 frame unless it is a near-duplicate of the last frame written and need not be kept;
        /// says whether it went into the video.</summary>
        internal bool AddFrame(Texture2D frame, bool mustKeep)
        {
            if (frame.format != TextureFormat.RGBA32) throw new ArgumentException("Time-lapse frames are RGBA32.");
            Unity.Collections.NativeArray<uint> pixels = frame.GetRawTextureData<uint>();
            if (current == null || current.Length != pixels.Length) current = new uint[pixels.Length];
            pixels.CopyTo(current);
            if (!mustKeep && IsNearDuplicate(current, kept)) return false;
            if (ffmpeg != null)
            {
                try { input.Write(MemoryMarshal.AsBytes(current.AsSpan())); }
                catch (IOException exception) { throw new IOException("ffmpeg stopped: " + Errors(exception.Message)); }
            }
            else if (media == null || !media.AddFrame(frame))
                throw new IOException("Unity's MP4 encoder rejected frame " + (EncodedFrames + 1) + ".");
            (current, kept) = (kept, current);
            EncodedFrames++;
            return true;
        }

        /// <summary>Finishes the file; throws when the encoder did not write a complete video.</summary>
        internal void Complete()
        {
            if (ffmpeg != null)
            {
                input.Dispose();
                input = null;
                if (!ffmpeg.WaitForExit(300000)) throw new IOException("ffmpeg did not finish the video in 5 minutes.");
                ffmpeg.WaitForExit();   // drains its error output
                if (ffmpeg.ExitCode != 0) throw new IOException("ffmpeg failed with code " + ffmpeg.ExitCode + ": " + Errors(""));
                Dispose();
                FitBudget();
                return;
            }
            Dispose();
            // #283 decision 28: MediaEncoder overshoots the budget (U007); the bigger file is kept and the user is told.
            if (EncodedFrames > 0 && new FileInfo(path).Length > Budget(EncodedFrames))
            {
                SizeNotice = "Without ffmpeg on PATH the video is " + EditorUtility.FormatBytes(new FileInfo(path).Length) + ", over its size budget of "
                    + EditorUtility.FormatBytes((long)Budget(EncodedFrames)) + "; install ffmpeg for a smaller file.";
                Debug.LogWarning("Hindsight: " + SizeNotice);
            }
        }

        /// <summary>The size budget for this clip's length (#174's rate).</summary>
        private double Budget(int frames) => BudgetBytes(width, height) * frames / FramesPerSecond / BudgetSeconds;

        /// <summary>Two-pass to the size budget (#173): a first pass over the budget for the clip's length is encoded
        /// again from it in two passes at <see cref="TargetBitRate"/>. When that fails, the first pass is the video.</summary>
        private void FitBudget()
        {
            if (!fitToBudget || EncodedFrames == 0 || new FileInfo(path).Length <= Budget(EncodedFrames)) return;
            string full = Path.GetFullPath(path), folder = Path.GetDirectoryName(full), first = full + ".pass1.mp4", log = Path.GetFileName(full) + ".pass";
            uint rate = TargetBitRate(width, height) / 1000;
            string encoder = Regex.Match(codecArguments, @"-c:v (\S+)").Groups[1].Value;
            string common = "-hide_banner -nostdin -loglevel error -y -i \"" + first + "\" -an "
                + Regex.Replace(codecArguments, @"-(crf|qp|maxrate|bufsize|b:v) \S+\s*", "") + " -b:v " + rate + "k ";
            // x265 takes its passes in its own parameters; a relative stats file keeps a drive's colon out of them.
            string Pass(int n) => encoder == "libx265" ? "-x265-params pass=" + n + ":stats=" + log + " " : "-pass " + n + " -passlogfile " + log + " ";
            File.Move(full, first);
            try
            {
                RunFfmpeg(folder, common + Pass(1) + "-f null -");
                RunFfmpeg(folder, common + Pass(2) + "-movflags +faststart \"" + full + "\"");
                File.Delete(first);
                Encoder += ", then two-pass at " + rate + " kbit/s (the first pass was over the size budget)";
            }
            catch (Exception exception) when (exception is IOException || exception is InvalidOperationException || exception is System.ComponentModel.Win32Exception)
            {
                if (File.Exists(full)) File.Delete(full);
                File.Move(first, full);
                Debug.LogWarning("Hindsight: the two-pass encode to the size budget failed, so the video is the first pass: " + exception.Message);
            }
            finally { foreach (string file in Directory.GetFiles(folder, log + "*")) File.Delete(file); }
        }

        private void RunFfmpeg(string folder, string arguments)
        {
            using (Process run = Process.Start(new ProcessStartInfo(ffmpegPath, arguments)
                { UseShellExecute = false, RedirectStandardError = true, CreateNoWindow = true, WorkingDirectory = folder }))
            {
                string output = run.StandardError.ReadToEnd();
                run.WaitForExit();
                if (run.ExitCode != 0) throw new IOException("ffmpeg failed with code " + run.ExitCode + ": " + output.Trim());
            }
        }

        /// <summary>Stops the encoder so its partial file can be deleted. ffmpeg is ended by closing its input: a launcher
        /// on PATH (Chocolatey's shim) would survive a Kill as an orphan that holds the pipes and the file.</summary>
        public void Dispose()
        {
            if (ffmpeg != null)
            {
                try { input?.Dispose(); } catch (IOException) { }   // the pipe is already broken
                try { if (!ffmpeg.WaitForExit(30000)) ffmpeg.Kill(); }
                catch (Exception exception) { Debug.LogWarning("Hindsight could not stop ffmpeg: " + exception.Message); }
                ffmpeg.Dispose();
                ffmpeg = null;
                input = null;
            }
            MediaEncoder encoder = media;
            media = null;
            encoder?.Dispose();
        }

        private string Errors(string fallback)
        {
            lock (errors) return errors.Length > 0 ? errors.ToString().Trim() : fallback;
        }

        /// <summary>True when no more than 1 pixel in 10,000 differs from <paramref name="kept"/> by more than 2 levels in a
        /// colour channel: an unchanged step, or a change too small to see that a later kept frame will show.</summary>
        internal static bool IsNearDuplicate(uint[] frame, uint[] kept)
        {
            if (kept == null || frame.Length != kept.Length) return false;
            int allowed = frame.Length / PixelsPerAllowedChange;
            for (int i = 0; i < frame.Length; i++)
            {
                uint a = frame[i], b = kept[i];
                if (a != b && (Differs(a, b, 0) || Differs(a, b, 8) || Differs(a, b, 16)) && --allowed < 0) return false;
            }
            return true;
        }

        private static bool Differs(uint a, uint b, int shift)
            => Math.Abs((int)((a >> shift) & 0xFF) - (int)((b >> shift) & 0xFF)) > Tolerance;

        /// <summary>An ffmpeg on PATH that has libx264, looked up once per domain; null when there is none. Hindsight never
        /// downloads one.</summary>
        internal static string FindFfmpeg()
        {
            if (ffmpegSearched) return ffmpegFound;
            ffmpegSearched = true;
            string name = Application.platform == RuntimePlatform.WindowsEditor ? "ffmpeg.exe" : "ffmpeg";
            foreach (string candidate in OnPath(name, Environment.GetEnvironmentVariable("PATH")))
                if (File.Exists(candidate) && HasEncoder(candidate, "libx264")) return ffmpegFound = candidate;
            return null;
        }

        /// <summary>Where <paramref name="path"/> (PATH's text) can hold the program: in folders with a full path, outside
        /// the project. An empty or relative entry means the current folder, which is the project's.</summary>
        internal static IEnumerable<string> OnPath(string name, string path)
        {
            char separator = Path.DirectorySeparatorChar;
            string project = Path.GetDirectoryName(Path.GetFullPath(Application.dataPath)) + separator;
            foreach (string entry in (path ?? string.Empty).Split(Path.PathSeparator))
            {
                string folder = entry.Trim().Trim('"');
                try
                {
                    // On Windows a path without a drive, or a drive without a slash, has a shorter root: it follows the current folder.
                    if ((Path.GetPathRoot(folder) ?? string.Empty).Length < (separator == '\\' ? 3 : 1)) continue;
                    folder = Path.GetFullPath(folder);
                }
                catch (Exception e) when (e is ArgumentException || e is NotSupportedException || e is IOException) { continue; }
                if (!(folder + separator).StartsWith(project, StringComparison.OrdinalIgnoreCase)) yield return Path.Combine(folder, name);
            }
        }

        internal static string EncoderOf(HindsightVideoCodec codec)
            => codec == HindsightVideoCodec.H265 ? "libx265" : codec == HindsightVideoCodec.AV1 ? "libaom-av1" : "libx264";

        private static bool HasEncoder(string candidate, string encoder)
        {
            try
            {
                using (Process probe = Process.Start(new ProcessStartInfo(candidate, "-hide_banner -h encoder=" + encoder)
                    { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true }))
                {
                    var discarded = probe.StandardError.ReadToEndAsync();
                    string help = probe.StandardOutput.ReadToEnd();
                    if (!probe.WaitForExit(10000)) { probe.Kill(); return false; }
                    return probe.ExitCode == 0 && help.Contains("Encoder " + encoder);
                }
            }
            catch (Exception) { return false; }
        }

        /// <summary>Raw RGBA frames on stdin, flipped (Unity's rows run bottom-up), BT.709, no audio.</summary>
        internal static string FfmpegArguments(int width, int height, string path, string codecArguments)
            => "-hide_banner -loglevel error -y -f rawvideo -pix_fmt rgba -s " + width + "x" + height + " -r " + FramesPerSecond
               + " -i - -an -vf vflip,scale=out_color_matrix=bt709 -colorspace bt709 -color_primaries bt709 -color_trc bt709 "
               + codecArguments + " -movflags +faststart \"" + path + "\"";

        /// <summary>#174's budget for 3 minutes: 10 MB at 720p, 50 MB at 1080p, 100 MB above.</summary>
        internal static double BudgetBytes(int width, int height)
            => width * height <= 1280 * 720 ? 10e6 : width * height <= 1920 * 1080 ? 50e6 : 100e6;

        /// <summary>90% of the budget's rate: 400 kbit/s at 720p, 2 Mbit/s at 1080p, 4 Mbit/s above.</summary>
        internal static uint TargetBitRate(int width, int height)
            => (uint)Math.Round(BudgetBytes(width, height) * BudgetShare * 8 / BudgetSeconds);

        /// <summary>Constant quality with the rate capped at <see cref="TargetBitRate"/>: easy footage comes out far below
        /// the budget, and hard footage (a camera that never stops) still stays inside it. H.264 at CRF 26 (Blender's),
        /// H.265 at CRF 28 (x265's default) tagged hvc1 for Apple's players, AV1 at CRF 40 (Blender's R100) with the rate
        /// as its constrained-quality ceiling.</summary>
        internal static string CodecArguments(int width, int height, HindsightVideoCodec codec = HindsightVideoCodec.H264)
        {
            uint rate = TargetBitRate(width, height) / 1000;
            string cap = "-maxrate " + rate + "k -bufsize " + rate * 2 + "k -g " + KeyFrameInterval + " -pix_fmt yuv420p";
            switch (codec)
            {
                case HindsightVideoCodec.H265: return "-c:v libx265 -preset medium -crf 28 " + cap + " -tag:v hvc1";
                case HindsightVideoCodec.AV1: return "-c:v libaom-av1 -cpu-used 6 -row-mt 1 -crf 40 -b:v " + rate + "k -g " + KeyFrameInterval + " -pix_fmt yuv420p";
                default: return "-c:v libx264 -preset slow -crf 26 " + cap;
            }
        }

        internal static H264EncoderAttributes H264Settings() => new H264EncoderAttributes
        {
            gopSize = KeyFrameInterval,
            numConsecutiveBFrames = 2,
            profile = VideoEncodingProfile.H264High
        };

        internal static VideoTrackEncoderAttributes MediaSettings(int width, int height)
        {
            return new VideoTrackEncoderAttributes(H264Settings())
            {
                frameRate = new MediaRational(FramesPerSecond),
                width = (uint)width,
                height = (uint)height,
                includeAlpha = false,
                targetBitRate = TargetBitRate(width, height)
            };
        }
    }
}
