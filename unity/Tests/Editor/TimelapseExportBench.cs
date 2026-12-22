using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using Unity.Collections;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.SceneManagement;
using Debug = UnityEngine.Debug;

namespace Hindsight.Editor.Tests
{
    /// <summary>The frozen 4K time-lapse export benchmark. tools/unity_video_bench.py starts each entry point with
    /// -executeMethod in its own editor, with graphics, and HSVB_* environment variables; every result is one JSON line in
    /// HSVB_OUT/results.jsonl. Build records a real history through the recorder, Export runs the shipped export on it,
    /// Floors times each stage alone.</summary>
    public static class TimelapseExportBench
    {
        private const string Folder = "Assets/HSBench", Exports = Folder + "/Out";
        private const int Width = 3840, Height = 2160, Places = 361;   // a 19 x 19 field that both cameras can see
        private const float Spacing = 0.8f;

        private static string Env(string name, string fallback = "") => Environment.GetEnvironmentVariable("HSVB_" + name) ?? fallback;
        private static int Frames => int.Parse(Env("FRAMES", "300"));
        private static string Out => Env("OUT");
        private static string ScenePath(int frames) => Folder + "/bench" + frames + ".unity";
        private static double Ms(long ticks) => ticks * 1000.0 / Stopwatch.Frequency;
        private static string F(double value) => value.ToString("0.###", CultureInfo.InvariantCulture);

        public static void Build() => Run(BuildSteps());
        public static void Export() => Run(ExportRuns());
        public static void Floors() => Run(FloorRuns());

        // ---- Driver

        /// <summary>Runs nested enumerators on the editor's updates, then quits: 0, or 1 after an error or 2 hours.</summary>
        private static void Run(IEnumerator work)
        {
            var stack = new Stack<IEnumerator>();
            stack.Push(work);
            var clock = Stopwatch.StartNew();
            void Pump()
            {
                try
                {
                    if (clock.Elapsed.TotalHours > 2) throw new TimeoutException("The bench ran for 2 hours.");
                    if (!stack.Peek().MoveNext())
                    {
                        stack.Pop();
                        if (stack.Count > 0) return;
                        EditorApplication.update -= Pump;
                        EditorApplication.Exit(0);
                    }
                    else if (stack.Peek().Current is IEnumerator inner) stack.Push(inner);
                }
                catch (Exception exception)
                {
                    EditorApplication.update -= Pump;
                    Debug.LogError("HSVB failed: " + exception);
                    EditorApplication.Exit(1);
                }
            }
            EditorApplication.update += Pump;
        }

        private static IEnumerator Until(Func<bool> done, string what, double seconds = 60)
        {
            var clock = Stopwatch.StartNew();
            while (!done())
            {
                if (clock.Elapsed.TotalSeconds > seconds) throw new TimeoutException("Waited too long for " + what + ".");
                yield return null;
            }
        }

        private static IEnumerator Pause(double seconds)
        {
            var clock = Stopwatch.StartNew();
            while (clock.Elapsed.TotalSeconds < seconds) yield return null;
        }

        private static void Write(string json)
        {
            json = "{" + json + ",\"device\":\"" + SystemInfo.graphicsDeviceName + "\",\"api\":\"" + SystemInfo.graphicsDeviceType
                + "\",\"pipeline\":\"" + (GraphicsSettings.currentRenderPipeline == null ? "Built-in" : GraphicsSettings.currentRenderPipeline.GetType().Name)
                + "\",\"batchmode\":" + (Application.isBatchMode ? "true" : "false") + "}";
            File.AppendAllText(Path.Combine(Out, "results.jsonl"), json + "\n");
            Debug.Log("HSVB " + json);
        }

        // ---- The history

        private static Material[] Materials()
        {
            Shader shader = GraphicsSettings.currentRenderPipeline != null
                ? GraphicsSettings.currentRenderPipeline.defaultMaterial.shader : Shader.Find("Standard");
            Color[] colours = { new Color(0.85f, 0.3f, 0.25f), new Color(0.25f, 0.55f, 0.85f), new Color(0.9f, 0.75f, 0.3f),
                new Color(0.4f, 0.75f, 0.4f), new Color(0.8f, 0.8f, 0.8f), new Color(0.55f, 0.35f, 0.7f) };
            var materials = new Material[colours.Length];
            for (int i = 0; i < colours.Length; i++)
            {
                string path = Folder + "/m" + i + ".mat";
                materials[i] = AssetDatabase.LoadAssetAtPath<Material>(path);
                if (materials[i] != null) continue;
                AssetDatabase.CreateAsset(materials[i] = new Material(shader) { color = colours[i] }, path);
            }
            return materials;
        }

        /// <summary>Place n on a square spiral around the origin.</summary>
        private static Vector3 Place(int n)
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
            return new Vector3(x * Spacing, 0.25f, z * Spacing);
        }

        /// <summary>One user action per step, one step per frame after the first. Every 5th changes nothing visible (a
        /// rename), a third of the rest move a recent object, the others put a primitive on the next place, replacing
        /// what stands there once the field is full.</summary>
        private static IEnumerator BuildSteps()
        {
            if (!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets", "HSBench");
            Material[] materials = Materials();
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var sun = new GameObject("Sun", typeof(Light));
            sun.GetComponent<Light>().type = LightType.Directional;
            sun.GetComponent<Light>().shadows = LightShadows.Soft;
            sun.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
            GameObject ground = GameObject.CreatePrimitive(PrimitiveType.Plane);
            ground.transform.localScale = Vector3.one * 10f;
            new GameObject("Center");
            EditorSceneManager.SaveScene(scene, ScenePath(Frames));
            yield return Until(() => HindsightSceneCapture.IsRecording, "recording to start");
            string sceneId = HindsightSceneCapture.GetSceneIdForHistory(scene);
            HindsightSceneCapture.ClearSceneHistory(sceneId);
            yield return Pause(2);
            int setUp = Steps(sceneId), steps = Frames - 1 - setUp;   // the recorder may add a step for the scene it starts from

            var objects = new Dictionary<int, GameObject>();
            PrimitiveType[] kinds = { PrimitiveType.Cube, PrimitiveType.Sphere, PrimitiveType.Cylinder, PrimitiveType.Capsule };
            int captured = 0, placed = 0;
            HindsightSceneCapture.RecordCaptured += _ => captured++;
            var clock = Stopwatch.StartNew();
            for (int s = 0; s < steps; s++)
            {
                Undo.IncrementCurrentGroup();
                if (s % 5 == 4)
                {
                    GameObject renamed = objects[(placed - 1) % Places];
                    Undo.RecordObject(renamed, "Rename");
                    renamed.name = "Renamed " + s;
                }
                else if (s % 3 == 2)
                {
                    Transform moved = objects[(placed - 1 - s % Math.Min(placed, 10)) % Places].transform;
                    Undo.RecordObject(moved, "Move");
                    moved.position += new Vector3(0.15f, 0f, 0.1f);
                }
                else
                {
                    int place = placed++ % Places;
                    if (objects.TryGetValue(place, out GameObject old)) Undo.DestroyObjectImmediate(old);
                    GameObject made = GameObject.CreatePrimitive(kinds[s % kinds.Length]);
                    made.name = "Object " + s;
                    made.GetComponent<Renderer>().sharedMaterial = materials[(s / 2) % materials.Length];
                    made.transform.position = Place(place);
                    made.transform.rotation = Quaternion.Euler(0f, s * 17f, 0f);
                    made.transform.localScale = Vector3.one * 0.5f;
                    Undo.RegisterCreatedObjectUndo(made, "Add");
                    objects[place] = made;
                }
                int want = s + 1;
                yield return Until(() => { HindsightSceneCapture.CommitNow(); return captured >= want; }, "step " + want);
                if (captured != want) throw new InvalidOperationException("Step " + want + " was recorded as " + captured + " steps.");
            }
            EditorSceneManager.SaveScene(scene);
            AssetDatabase.SaveAssets();
            yield return Pause(3);
            int count = Steps(sceneId);
            CheckSteps(count, Frames);
            Write("\"kind\":\"build\",\"frames\":" + Frames + ",\"steps\":" + count + ",\"set_up_steps\":" + setUp + ",\"after_loop\":" + (count - setUp - captured) + ",\"seconds\":" + F(clock.Elapsed.TotalSeconds));
        }

        private static int Steps(string sceneId)
        {
            using (HindsightSceneHistory history = HindsightSceneCapture.GetSceneHistory(sceneId)) return history.Count;
        }

        /// <summary>One frame per step and one before them; saving the scene may record one step more.</summary>
        private static void CheckSteps(int count, int frames)
        {
            if (count != frames - 1 && count != frames) throw new InvalidOperationException("The history holds " + count + " steps, not " + (frames - 1) + ".");
        }

        // ---- The shipped export

        private static IEnumerator Open(int frames)
        {
            Scene scene = EditorSceneManager.OpenScene(ScenePath(frames));
            yield return Until(() => HindsightSceneCapture.IsRecording, "recording to start");
            yield return Pause(3);
            CheckSteps(Steps(HindsightSceneCapture.GetSceneIdForHistory(scene)), frames);
        }

        /// <summary>HSVB_RUNS exports in this editor: the first is cold. HSVB_ANALYSE=1: one untimed export that also
        /// counts repeats and changed blocks and writes a lossless master of every HSVB_EVERY-th kept frame.</summary>
        private static IEnumerator ExportRuns()
        {
            yield return Open(Frames);
            bool still = Env("CAMERA") == "still", ffmpeg = Env("ENCODER") == "ffmpeg", analyse = Env("ANALYSE") == "1";
            int runs = int.Parse(Env("RUNS", "1")), every = int.Parse(Env("EVERY", "1"));
            HindsightPreferences prefs = HindsightSettings.Preferences;
            prefs.timelapseOutputFolder = Exports;
            prefs.timelapseFrameCount = HindsightPreferences.MaxTimelapseFrames;
            prefs.timelapseFormat = HindsightTimelapseFormat.MP4;
            prefs.timelapseCodec = HindsightVideoCodec.H264;
            prefs.timelapseResolution = HindsightTimelapseResolution.UHD4K;
            prefs.captureCamera = HindsightCaptureCamera.SceneView;
            // A Center Point that never moves holds the camera still; without one the camera follows the changes (#200).
            if (!HindsightTimelapseExport.TrySetCenterPoint(prefs, still ? GameObject.Find("Center") : null, out string error))
                throw new InvalidOperationException(error);
            HindsightTimelapseVideo.UseFfmpeg = ffmpeg;
            string name = Env("PIPELINE", "builtin") + "-" + Frames + "-" + Env("CAMERA") + "-" + (analyse ? "master" : Env("ENCODER"));

            for (int run = 0; run < runs; run++)
            {
                long first = 0, last = Stopwatch.GetTimestamp(), longest = 0;
                int drawn = 0, written = 0, repeats = 0, updates = 0;
                double changedAll = 0, changedKept = 0;
                NativeArray<uint> before = default, lastKept = default;
                HindsightTimelapseVideo master = analyse
                    ? new HindsightTimelapseVideo(Path.Combine(Out, name + ".mp4"), Width, Height, HindsightTimelapseVideo.FindFfmpeg(), HindsightTimelapseVideo.LosslessArguments) : null;
                void Added(Texture2D frame, bool kept)
                {
                    if (first == 0) first = Stopwatch.GetTimestamp();
                    drawn++;
                    if (kept) written++;
                    if (!analyse) return;
                    NativeArray<uint> pixels = frame.GetRawTextureData<uint>();
                    File.AppendAllText(Path.Combine(Out, name + "-" + run + ".frames.txt"), Hash128.Compute(pixels) + (kept ? " kept\n" : " dropped\n"));
                    if (drawn > 1)
                    {
                        double changed = ChangedBlocks(pixels, before);
                        changedAll += changed;
                        if (changed == 0) repeats++;
                        if (kept) changedKept += ChangedBlocks(pixels, lastKept);
                    }
                    if (!before.IsCreated) before = new NativeArray<uint>(pixels, Allocator.Persistent);
                    else before.CopyFrom(pixels);
                    if (!kept) return;
                    if (!lastKept.IsCreated) lastKept = new NativeArray<uint>(pixels, Allocator.Persistent);
                    else lastKept.CopyFrom(pixels);
                    if ((written - 1) % every == 0) master.AddFrame(frame, true);
                }
                void Tick()
                {
                    long now = Stopwatch.GetTimestamp();
                    longest = Math.Max(longest, now - last);
                    last = now;
                    updates++;
                }
                HindsightTimelapseExport.FrameAdded += Added;
                EditorApplication.update += Tick;
                double started = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;
                HindsightTimelapseExport.Start();
                if (!HindsightTimelapseExport.IsRunning) throw new InvalidOperationException(HindsightTimelapseExport.Status);
                yield return Until(() => !HindsightTimelapseExport.IsRunning, "the export", 7000);
                HindsightTimelapseExport.FrameAdded -= Added;
                EditorApplication.update -= Tick;
                if (!HindsightTimelapseExport.Status.StartsWith("Timelapse saved")) throw new InvalidOperationException(HindsightTimelapseExport.Status);

                long[] ticks = HindsightExportClock.Ticks;
                double total = Ms(HindsightExportClock.Last - HindsightExportClock.Started);
                string stages = string.Join(",", Enum.GetNames(typeof(ExportStage)).Select((stage, i) => "\"" + stage + "\":" + F(Ms(ticks[i]))));
                if (Math.Abs(Ms(ticks.Sum()) - total) > 1) throw new InvalidOperationException("The stages do not add up to the export.");
                string file = Path.Combine(Directory.GetParent(Application.dataPath).FullName, HindsightTimelapseExport.LastOutputPath), kept4 = Path.Combine(Out, name + "-" + run + ".mp4");
                long bytes = new FileInfo(file).Length;
                if (analyse)
                {
                    master.Complete();
                    before.Dispose();
                    lastKept.Dispose();
                }
                else File.Copy(file, kept4, true);
                Write("\"kind\":\"" + (analyse ? "analysis" : "export") + "\",\"name\":\"" + name + "\",\"frames\":" + Frames + ",\"camera\":\"" + Env("CAMERA")
                    + "\",\"encoder\":\"" + Env("ENCODER") + "\",\"run\":" + run + ",\"cold\":" + (run == 0 ? "true" : "false") + ",\"started\":" + F(started) + ",\"total_ms\":" + F(total)
                    + ",\"first_frame_ms\":" + F(Ms(first - HindsightExportClock.Started)) + ",\"longest_block_ms\":" + F(Ms(longest)) + ",\"updates\":" + updates
                    + ",\"drawn\":" + drawn + ",\"written\":" + written + ",\"bytes\":" + bytes + ",\"stages\":{" + stages + "}"
                    + (analyse ? ",\"every\":" + every + ",\"repeats\":" + repeats + ",\"changed_blocks\":" + F(changedAll / (drawn - 1)) + ",\"changed_blocks_kept\":" + F(changedKept / (written - 1)) : ""));
                yield return Until(() => !HindsightTimelineReplay.IsPreviewing, "the preview to close");
                AssetDatabase.DeleteAsset(Exports);
                yield return Pause(2);
            }
        }

        /// <summary>The share of 16x16 blocks with any pixel that differs.</summary>
        private static double ChangedBlocks(NativeArray<uint> a, NativeArray<uint> b)
        {
            int columns = (Width + 15) / 16, rows = (Height + 15) / 16, changed = 0;
            ReadOnlySpan<uint> x = a.AsReadOnlySpan(), y = b.AsReadOnlySpan();
            for (int row = 0; row < rows; row++)
                for (int column = 0; column < columns; column++)
                    for (int line = row * 16; line < Math.Min(Height, row * 16 + 16); line++)
                    {
                        int at = line * Width + column * 16, length = Math.Min(16, Width - column * 16);
                        if (x.Slice(at, length).SequenceEqual(y.Slice(at, length))) continue;
                        changed++;
                        break;
                    }
            return changed / (double)(columns * rows);
        }

        // ---- Each stage alone

        // The engine's plugin, handed the texture's own memory: no copy.
        [DllImport("hindsight", CallingConvention = CallingConvention.Cdecl)] private static extern uint hs_crc32(ref uint data, UIntPtr bytes);
        [DllImport("msvcrt", CallingConvention = CallingConvention.Cdecl)] private static extern int memcmp(ref uint a, ref uint b, UIntPtr bytes);

        /// <summary>The median, least and most milliseconds of an action, after 3 warm-up calls.</summary>
        private static void Time(string stage, int times, Action action, Action before = null, int per = 1)
        {
            var samples = new List<double>();
            for (int i = -3; i < times; i++)
            {
                before?.Invoke();
                long start = Stopwatch.GetTimestamp();
                action();
                if (i >= 0) samples.Add(Ms(Stopwatch.GetTimestamp() - start) / per);
            }
            samples.Sort();
            Write("\"kind\":\"floor\",\"stage\":\"" + stage + "\",\"ms\":" + F(samples[samples.Count / 2]) + ",\"min\":" + F(samples[0])
                + ",\"max\":" + F(samples[samples.Count - 1]) + ",\"samples\":" + samples.Count);
        }

        private static void Check(AsyncGPUReadbackRequest request) { if (request.hasError) throw new InvalidOperationException("The GPU readback failed."); }

        private static IEnumerator FloorRuns()
        {
            yield return Open(Frames);
            var camera = new GameObject("Floor camera", typeof(Camera)).GetComponent<Camera>();
            camera.transform.rotation = Quaternion.Euler(30f, -40f, 0f);
            camera.transform.position = -camera.transform.forward * 20f;
            camera.enabled = false;
            RenderTexture Target(int width, int height, RenderTextureFormat format, int depth)
            {
                var made = new RenderTexture(width, height, depth, format) { antiAliasing = 1 };
                made.Create();
                return made;
            }
            RenderTexture target = Target(Width, Height, RenderTextureFormat.ARGB32, 24), small = Target(240, 135, RenderTextureFormat.ARGB32, 24),
                nv12 = Target(Width, Height * 3 / 2, RenderTextureFormat.R8, 0);
            var frame = new Texture2D(Width, Height, TextureFormat.RGBA32, false);
            void Fence(RenderTexture of) { var request = AsyncGPUReadback.Request(of, 0, 0, 1, 0, 1, 0, 1); request.WaitForCompletion(); Check(request); }
            void Draw(RenderTexture into) { camera.targetTexture = into; camera.Render(); }
            void ReadPixels()
            {
                RenderTexture.active = target;
                frame.ReadPixels(new Rect(0, 0, Width, Height), 0, 0, false);
                RenderTexture.active = null;
            }
            void Region(RenderTexture of, int width, int height)
            {
                var request = AsyncGPUReadback.Request(of, 0, 0, width, 0, height, 0, 1);
                request.WaitForCompletion();
                Check(request);
                request.GetData<byte>();
            }

            for (int i = 0; i < 30; i++) { Draw(target); Draw(small); }   // shaders compile here
            Fence(target);
            Time("fence alone", 60, () => Fence(target));
            Time("draw 4K, waiting for the GPU", 60, () => { Draw(target); Fence(target); });
            Time("draw 4K, 60 frames queued", 5, () => { for (int i = 0; i < 60; i++) Draw(target); Fence(target); }, null, 60);
            Time("draw 4K, main thread only", 60, () => Draw(target), () => Fence(target));
            Time("draw 240x135, 60 frames queued (the CPU's share)", 5, () => { for (int i = 0; i < 60; i++) Draw(small); Fence(small); }, null, 60);
            yield return null;

            void Drawn() { Draw(target); Fence(target); }
            Time("blocking ReadPixels", 40, ReadPixels, Drawn);
            Time("Texture2D.Apply after it (an upload)", 40, () => frame.Apply(false, false), ReadPixels);
            Time("AsyncGPUReadback, one frame, waiting", 40, () => Region(target, Width, Height), Drawn);
            Time("AsyncGPUReadback, a quarter of the frame", 40, () => Region(target, Width / 2, Height / 2), Drawn);
            Time("AsyncGPUReadback, a 16th of the frame", 40, () => Region(target, Width / 4, Height / 4), Drawn);
            Time("AsyncGPUReadback, NV12-sized (12 bits a pixel)", 40, () => Region(nv12, Width, Height * 3 / 2));
            yield return null;

            const int ring = 4;
            var targets = new RenderTexture[ring];
            var buffers = new NativeArray<byte>[ring];
            for (int i = 0; i < ring; i++)
            {
                targets[i] = Target(Width, Height, RenderTextureFormat.ARGB32, 24);
                buffers[i] = new NativeArray<byte>(Width * Height * 4, Allocator.Persistent);
            }
            Time("draw and AsyncGPUReadback, 4 in flight", 5, () =>
            {
                var requests = new AsyncGPUReadbackRequest[ring];
                for (int i = 0; i < 120; i++)
                {
                    int slot = i % ring;
                    if (i >= ring) { requests[slot].WaitForCompletion(); Check(requests[slot]); }
                    Draw(targets[slot]);
                    requests[slot] = AsyncGPUReadback.RequestIntoNativeArray(ref buffers[slot], targets[slot]);
                }
                foreach (AsyncGPUReadbackRequest request in requests) { request.WaitForCompletion(); Check(request); }
            }, null, 120);
            Time("AsyncGPUReadback alone, 4 in flight", 5, () =>
            {
                var requests = new AsyncGPUReadbackRequest[ring];
                for (int i = 0; i < 120; i++)
                {
                    int slot = i % ring;
                    if (i >= ring) requests[slot].WaitForCompletion();
                    requests[slot] = AsyncGPUReadback.RequestIntoNativeArray(ref buffers[slot], targets[slot]);
                }
                foreach (AsyncGPUReadbackRequest request in requests) { request.WaitForCompletion(); Check(request); }
            }, null, 120);
            yield return null;

            var diff = AssetDatabase.LoadAssetAtPath<ComputeShader>("Packages/com.hindsight/Tests/Editor/TimelapseBlockDiff.compute");
            using (var mask = new ComputeBuffer(Width / 16 * (Height / 16), 4))
            {
                diff.SetTexture(0, "Now", targets[0]);
                diff.SetTexture(0, "Before", targets[1]);
                diff.SetBuffer(0, "Changed", mask);
                void Blocks()
                {
                    diff.Dispatch(0, Width / 16, Height / 16, 1);
                    var request = AsyncGPUReadback.Request(mask);
                    request.WaitForCompletion();
                    Check(request);
                }
                Time("changed blocks on the GPU, mask read back", 40, Blocks, () => Fence(target));
                Time("changed blocks on the GPU, 60 queued", 5, () =>
                {
                    for (int i = 0; i < 59; i++) diff.Dispatch(0, Width / 16, Height / 16, 1);
                    Blocks();
                }, null, 60);
            }

            uint[] managed = new uint[Width * Height], same = new uint[Width * Height];
            NativeArray<uint> raw = frame.GetRawTextureData<uint>();
            raw.CopyTo(managed);
            raw.CopyTo(same);
            using (var other = new NativeArray<uint>(raw, Allocator.Persistent))
            {
                uint Crc(int bytes) => hs_crc32(ref MemoryMarshal.GetReference(raw.AsReadOnlySpan()), (UIntPtr)bytes);
                Time("frame passed to the engine plugin, no copy, 1000 calls", 20, () => { for (int i = 0; i < 1000; i++) Crc(0); }, null, 1000);
                Time("the engine plugin reads every byte of a frame (CRC-32)", 20, () => { if (Crc(Width * Height * 4) == 0) throw new InvalidOperationException("No pixels."); });
                Time("native compare of two equal frames (memcmp)", 40, () =>
                {
                    if (memcmp(ref MemoryMarshal.GetReference(raw.AsReadOnlySpan()), ref MemoryMarshal.GetReference(other.AsReadOnlySpan()), (UIntPtr)(Width * Height * 4)) != 0)
                        throw new InvalidOperationException("Equal frames compared as different.");
                });
            }
            Time("export's copy to a managed array", 40, () => raw.CopyTo(managed));
            Time("export's near-duplicate scan, equal frames", 40, () => HindsightTimelapseVideo.IsNearDuplicate(managed, same));
            Time("GetNativeTexturePtr of the render target", 40, () => { if (target.GetNativeTexturePtr() == IntPtr.Zero) throw new InvalidOperationException("No native texture."); }, Drawn);
            yield return null;

            var textures = new Texture2D[2];
            for (int i = 0; i < 2; i++)
            {
                camera.transform.position += camera.transform.right * 0.05f;
                Draw(target);
                RenderTexture.active = target;
                textures[i] = new Texture2D(Width, Height, TextureFormat.RGBA32, false);
                textures[i].ReadPixels(new Rect(0, 0, Width, Height), 0, 0, false);
                textures[i].Apply(false, false);
                RenderTexture.active = null;
            }
            string video = Path.Combine(Out, "floor.mp4"), exe = HindsightTimelapseVideo.FindFfmpeg();
            void Encode(string ffmpeg, string codec, int frames)
            {
                using (var made = new HindsightTimelapseVideo(video, Width, Height, ffmpeg, codec))
                {
                    for (int i = 0; i < frames; i++) made.AddFrame(textures[i % 2], true);
                    made.Complete();
                }
            }
            Time("MediaEncoder alone, 120 frames", 3, () => Encode(null, null, 120), null, 120);
            Time("the pipe to ffmpeg alone, 120 frames, no encoding", 3, () => Pipe(exe, textures, 120), null, 120);
            Time("ffmpeg started and stopped, 1 frame of 16x16", 5, () =>
            {
                using (var made = new HindsightTimelapseVideo(video, 16, 16, exe, "-c:v libx264 -preset ultrafast"))
                {
                    var tiny = new Texture2D(16, 16, TextureFormat.RGBA32, false);
                    made.AddFrame(tiny, true);
                    made.Complete();
                }
            });
            File.Delete(video);
            foreach (NativeArray<byte> buffer in buffers) buffer.Dispose();
        }

        private static void Pipe(string ffmpeg, Texture2D[] textures, int frames)
        {
            using (Process process = Process.Start(new ProcessStartInfo(ffmpeg, "-hide_banner -loglevel error -y -f rawvideo -pix_fmt rgba -s "
                + Width + "x" + Height + " -r 30 -i - -c copy -f null -") { UseShellExecute = false, RedirectStandardInput = true, CreateNoWindow = true }))
            {
                using (Stream input = process.StandardInput.BaseStream)
                    for (int i = 0; i < frames; i++) input.Write(MemoryMarshal.AsBytes(textures[i % 2].GetRawTextureData<uint>().AsReadOnlySpan()));
                process.WaitForExit();
                if (process.ExitCode != 0) throw new IOException("ffmpeg failed.");
            }
        }
    }
}
