using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Hindsight.Editor
{
    /// <summary>#200: the time-lapse camera path and lights. They are made in the export's preview scene when an export
    /// starts and removed when it ends (RemoveAll, also after a domain reload), so the user's scene, lighting and Undo
    /// never see them.
    ///
    /// Every frame holds the whole model as it is at that step (Shots), with the Blender add-on's framing math
    /// (hindsight/core/framing.py: extents, fit, MARGIN, light_rig) in Unity's axes. The camera stands still while one
    /// view fits the steps at no more than <c>Still</c> times the size any of them needs. To reach the next view it eases
    /// while the video holds a step, so it never moves and changes the model at once. The cameras that cover a shot form
    /// a convex set, so every pose between two that cover the held step covers it too.</summary>
    internal static class HindsightCamrig
    {
        internal const string NamePrefix = "Hindsight Timelapse ";
        internal const float Margin = 0.10f;        // framing.py MARGIN: share of the frame left free around the shot
        internal const float MinHalfSize = 0.02f;   // the camera's near plane can't come closer than 1 cm
        private const double Still = 3;             // the camera stands still while the model's size changes by less than this
        private const float Huge = 10f;             // a floor or backdrop is at least this many times the size of the rest
        private const float MinDistance = 1e-3f;
        private const string RigKey = "Hindsight.TimelapseRig";

        // framing.py _LIGHTS: role, azimuth and elevation from the view axis (degrees), intensity (Blender's sun W/m2
        // over 3.2), colour.
        private static readonly (string role, float azimuth, float elevation, float intensity, Color color)[] Lights =
        {
            ("Key", -40f, 35f, 1.0f, new Color(1f, 0.96f, 0.9f)),
            ("Fill", 50f, 5f, 0.28f, new Color(0.86f, 0.92f, 1f)),
            ("Rim", 140f, 30f, 0.75f, Color.white),
        };

        private static readonly Color Ambient = new Color(0.21f, 0.23f, 0.26f);    // Unity's default ambient, near enough

        internal struct Pose
        {
            public int frame;       // the shot it shows: an ease shows the same one for several poses
            public Vector3 position;
            public float orthographicSize;
            public float near;
            public float far;
        }

        /// <summary>Notes what the preview shows at this frame, called from the last frame back to the first. A track holds
        /// an object's bounds from a frame up to the entry before it (null: not visible).</summary>
        internal static void Measure(Dictionary<string, List<(int from, Bounds? bounds)>> tracks, int frame, int frames,
            Dictionary<string, Bounds> visible)
        {
            foreach (string id in visible.Keys)
                if (!tracks.ContainsKey(id))
                {
                    tracks[id] = new List<(int from, Bounds? bounds)>();
                    if (frame < frames - 1) tracks[id].Add((frame + 1, null));
                }
            foreach (KeyValuePair<string, List<(int from, Bounds? bounds)>> pair in tracks)
            {
                Bounds? now = visible.TryGetValue(pair.Key, out Bounds bounds) ? bounds : (Bounds?)null;
                List<(int from, Bounds? bounds)> track = pair.Value;
                if (track.Count > 0 && Same(track[track.Count - 1].bounds, now)) track[track.Count - 1] = (frame, now);
                else track.Add((frame, now));
            }
        }

        private static bool Same(Bounds? a, Bounds? b)
        {
            if (a == null || b == null) return a == null && b == null;
            float slack = 1e-4f * a.Value.size.magnitude;
            return (a.Value.min - b.Value.min).magnitude <= slack && (a.Value.max - b.Value.max).magnitude <= slack;
        }

        /// <summary>Each frame's shot: everything visible in it. A huge floor or backdrop counts only in the frames that add,
        /// move, reshape or delete it, or while there is nothing else; one that never changes doesn't count at all
        /// (camrig.py leaves it out too).
        /// shortcut: a huge object that changes counts as a floor only when its world bounds are flat, so a dome or a
        /// tilted wall stays in frame; compare its mesh instead if that comes up.</summary>
        internal static Bounds?[] Shots(Dictionary<string, List<(int from, Bounds? bounds)>> tracks, int frames)
        {
            var shots = new Bounds?[frames];
            var optional = new List<(float size, List<(int from, Bounds? bounds)> track)>();
            foreach (List<(int from, Bounds? bounds)> track in tracks.Values)
            {
                Bounds largest = default;
                foreach ((int _, Bounds? bounds) in track)
                    if (bounds != null && bounds.Value.size.magnitude >= largest.size.magnitude) largest = bounds.Value;
                float[] sides = { largest.size.x, largest.size.y, largest.size.z };
                Array.Sort(sides);
                if (track.Count == 1 || sides[0] <= 0.1f * sides[1]) optional.Add((largest.size.magnitude, track));
                else Include(shots, track);
            }
            optional.Sort((a, b) => a.size.CompareTo(b.size));
            int next = 0;
            for (; next < optional.Count; next++)
            {
                float rest = 0f;
                foreach (Bounds? shot in shots) if (shot != null) rest = Mathf.Max(rest, shot.Value.size.magnitude);
                if (rest > 0f && optional[next].size >= Huge * rest) break;
                Include(shots, optional[next].track);
            }

            var floors = new Bounds?[frames];
            for (; next < optional.Count; next++)
            {
                List<(int from, Bounds? bounds)> track = optional[next].track;
                if (track.Count == 1) continue;
                Include(floors, track);
                for (int k = 0; k + 1 < track.Count; k++)       // the frame that changes it shows it before and after
                    foreach (Bounds? bounds in new[] { track[k].bounds, track[k + 1].bounds })
                        if (bounds != null) Encapsulate(ref shots[track[k].from], bounds.Value);
            }
            for (int i = 0; i < frames; i++) shots[i] ??= floors[i];
            return shots;
        }

        private static void Include(Bounds?[] shots, List<(int from, Bounds? bounds)> track)
        {
            int end = shots.Length;
            foreach ((int from, Bounds? bounds) in track)
            {
                if (bounds != null) for (int i = from; i < end; i++) Encapsulate(ref shots[i], bounds.Value);
                end = from;
            }
        }

        /// <summary>The camera path for a camera with this rotation, vertical field of view (degrees) and aspect: one pose per
        /// shot, plus the eases, which take <paramref name="easeFrames"/> poses for each time the view grows or shrinks
        /// <c>Still</c> times. A frame without a shot holds the one before it. Null when no frame has a shot.</summary>
        internal static Pose[] Plan(Bounds?[] shots, Quaternion rotation, float fieldOfView, float aspect, bool orthographic, int easeFrames)
        {
            int n = shots.Length;
            int first = Array.FindIndex(shots, s => s.HasValue);
            if (first < 0) return null;

            Vector3 right = rotation * Vector3.right, up = rotation * Vector3.up, back = rotation * Vector3.back;
            double ty = orthographic ? 0 : Math.Tan(fieldOfView * 0.5 * Mathf.Deg2Rad) * (1 - Margin);
            double tx = ty * aspect;
            double[] FitOf(double[] e) => Fit(e, tx, ty, aspect, orthographic);
            double Size(double[] e) { double[] fit = FitOf(e); return orthographic ? fit[3] : fit[2] - (e[4] + e[5]) * 0.5; }
            double[] Union(double[] a, double[] b) { var union = (double[])a.Clone(); Merge(union, b); return union; }

            var own = new double[n][];
            Bounds held = shots[first].Value;
            for (int i = 0; i < n; i++)
            {
                held = shots[i] ?? held;
                own[i] = Extents(new Bounds(held.center, Vector3.Max(held.size, Vector3.one * (2f * MinHalfSize))), right, up, back, tx, ty);
            }

            // The views: the first frame each is for, and the extents of its frames.
            var views = new List<(int start, double[] e)> { (0, own[0]) };
            double smallest = Size(own[0]);
            for (int i = 1; i < n; i++)
            {
                double[] union = Union(views[views.Count - 1].e, own[i]);
                double size = Size(own[i]);
                smallest = Math.Min(smallest, size);
                if (Size(union) <= Still * smallest) views[views.Count - 1] = (views[views.Count - 1].start, union);
                else { views.Add((i, own[i])); smallest = size; }
            }
            // No closer view for less than one ease between two wider ones: the camera stays back.
            for (int v = 1; v + 1 < views.Count;)
            {
                double size = Size(views[v].e);
                if (views[v + 1].start - views[v].start >= easeFrames || size >= Size(views[v - 1].e) || size >= Size(views[v + 1].e)) { v++; continue; }
                views[v - 1] = (views[v - 1].start, Union(Union(views[v - 1].e, views[v].e), views[v + 1].e));
                views.RemoveRange(v, 2);
                v = Math.Max(1, v - 1);
            }

            var path = new List<Pose>();
            void Add(int frame, double[] c) => path.Add(new Pose
            {
                frame = frame,
                position = right * (float)c[0] + up * (float)c[1] + back * (float)c[2],
                orthographicSize = (float)c[3],
                near = Mathf.Max(0.01f, (float)c[4]),
                far = Mathf.Max((float)c[5], (float)c[4] * 10000f),
            });
            void Ease(int frame, double[] from, double[] to)
            {
                double[] a = FitOf(from), b = FitOf(to);
                double ratio = Size(to) / Size(from);
                int count = (int)Math.Ceiling(easeFrames * Math.Max(1, Math.Log(Size(Union(from, to)) / Math.Min(Size(from), Size(to)), Still)));
                for (int k = 1; k <= count; k++)
                {
                    double t = k / (count + 1.0), w = t * t * (3 - 2 * t);
                    if (Math.Abs(ratio - 1) > 1e-3) w = (Math.Pow(ratio, w) - 1) / (ratio - 1);     // an even zoom, not an even speed
                    var c = new double[6];
                    for (int j = 0; j < 6; j++) c[j] = a[j] + w * (b[j] - a[j]);
                    Add(frame, c);
                }
            }
            for (int v = 0; v < views.Count; v++)
            {
                (int start, double[] e) = views[v];
                if (v > 0)
                {
                    double[] before = views[v - 1].e;
                    if (Covers(e, own[start - 1])) Ease(start - 1, before, e);
                    else if (Covers(before, own[start])) Ease(start, before, e);
                    else
                    {
                        double[] both = Union(own[start - 1], own[start]);
                        Ease(start - 1, before, both);
                        Ease(start, both, e);
                    }
                }
                double[] still = FitOf(e);
                for (int i = start; i < (v + 1 < views.Count ? views[v + 1].start : n); i++) Add(i, still);
            }
            return path.ToArray();
        }

        /// <summary>Whether a camera fitted to these extents has the others in frame too.</summary>
        private static bool Covers(double[] e, double[] other)
        {
            for (int k = 0; k < 6; k++) if (k != 4 && other[k] > e[k]) return false;
            return true;
        }

        /// <summary>framing.py extents: [max(x+z*tx), max(-x+z*tx), max(y+z*ty), max(-y+z*ty), min z, max z] of the
        /// box's corners, x, y, z along the camera's right, up and back.</summary>
        private static double[] Extents(Bounds box, Vector3 right, Vector3 up, Vector3 back, double tx, double ty)
        {
            var e = new[] { double.MinValue, double.MinValue, double.MinValue, double.MinValue, double.MaxValue, double.MinValue };
            for (int corner = 0; corner < 8; corner++)
            {
                Vector3 p = box.center + Vector3.Scale(box.extents,
                    new Vector3((corner & 1) == 0 ? -1 : 1, (corner & 2) == 0 ? -1 : 1, (corner & 4) == 0 ? -1 : 1));
                double x = Vector3.Dot(p, right), y = Vector3.Dot(p, up), z = Vector3.Dot(p, back);
                Merge(e, new[] { x + z * tx, -x + z * tx, y + z * ty, -y + z * ty, z, z });
            }
            return e;
        }

        private static void Merge(double[] into, double[] e)
        {
            for (int k = 0; k < 6; k++) into[k] = k == 4 ? Math.Min(into[k], e[k]) : Math.Max(into[k], e[k]);
        }

        /// <summary>framing.py fit: the closest camera along the view with the whole of the extents in frame, as
        /// (right, up, back, orthographic size, near, far), near well in front of the extents and far well behind them. An
        /// orthographic camera stands one view height in front of them.</summary>
        private static double[] Fit(double[] e, double tx, double ty, float aspect, bool orthographic)
        {
            double size = orthographic ? Math.Max((e[2] + e[3]) * 0.5, (e[0] + e[1]) * 0.5 / aspect) / (1 - Margin) : 0;
            double back = orthographic ? e[5] + Math.Max(size, MinDistance)
                : Math.Max(Math.Max((e[0] + e[1]) / (2 * tx), (e[2] + e[3]) / (2 * ty)), e[5] + MinDistance);
            return new[] { (e[0] - e[1]) * 0.5, (e[2] - e[3]) * 0.5, back, size, (back - e[5]) * 0.1, (back - e[4]) * 2 };
        }

        /// <summary>Adds an object's bounds to a shot. A non-finite value (a broken transform) is left out, so it
        /// never throws the shot away to infinity.</summary>
        internal static void Encapsulate(ref Bounds? all, Bounds bounds)
        {
            if (!Finite(bounds.center) || !Finite(bounds.extents)) return;
            if (all == null) all = bounds;
            else { Bounds union = all.Value; union.Encapsulate(bounds); all = union; }
        }

        private static bool Finite(Vector3 v) => float.IsFinite(v.x) && float.IsFinite(v.y) && float.IsFinite(v.z);

        internal static void Apply(Camera camera, Pose pose)
        {
            camera.transform.position = pose.position;
            if (camera.orthographic) camera.orthographicSize = pose.orthographicSize;
            camera.nearClipPlane = pose.near;
            camera.farClipPlane = pose.far;
        }

        /// <summary>A hidden, never saved object of the rig in this scene (the export's preview scene), made without Undo
        /// and remembered for the session so RemoveAll finds it after a domain reload.</summary>
        internal static GameObject Create(string role, Scene scene, params Type[] components)
        {
            GameObject gameObject = EditorUtility.CreateGameObjectWithHideFlags(NamePrefix + role, HideFlags.HideAndDontSave, components);
            EditorSceneManager.MoveGameObjectToScene(gameObject, scene);
            var ids = new List<int>(SessionState.GetIntArray(RigKey, Array.Empty<int>())) { gameObject.GetInstanceID() };
            SessionState.SetIntArray(RigKey, ids.ToArray());
            return gameObject;
        }

        /// <summary>framing.py light_rig: key, fill and rim directional lights placed from the camera's view, in the
        /// preview scene, so they light only the preview.</summary>
        internal static Light[] CreateLights(Scene scene, Quaternion view)
        {
            var lights = new Light[Lights.Length];
            for (int i = 0; i < Lights.Length; i++)
            {
                var (role, azimuth, elevation, intensity, color) = Lights[i];
                Light light = Create(role, scene, typeof(Light)).GetComponent<Light>();
                light.type = LightType.Directional;
                light.intensity = intensity;
                light.color = color;
                light.shadows = i == 0 ? LightShadows.Soft : LightShadows.None;
                float az = azimuth * Mathf.Deg2Rad, el = elevation * Mathf.Deg2Rad;
                Vector3 toward = view * (Mathf.Cos(el) * (Mathf.Cos(az) * Vector3.back + Mathf.Sin(az) * Vector3.right)
                    + Mathf.Sin(el) * Vector3.up);
                light.transform.rotation = Quaternion.LookRotation(-toward, view * Vector3.up);
                lights[i] = light;
            }
            return lights;
        }

        /// <summary>Renders the preview lit by the rig alone: the preview's copies of the user's lights are off, and the
        /// ambient light and fog are the preview scene's own, for this one render. The user's scene is never read or set.</summary>
        internal static void Render(Camera camera, Scene scene)
        {
            var off = new List<Light>();
            Material sky = RenderSettings.skybox;
            bool overridden = false;
            try
            {
                foreach (GameObject root in scene.GetRootGameObjects())
                    if (!root.name.StartsWith(NamePrefix, StringComparison.Ordinal))
                        foreach (Light light in root.GetComponentsInChildren<Light>())
                            if (light.enabled) { off.Add(light); light.enabled = false; }
                overridden = Unsupported.SetOverrideLightingSettings(scene);
                if (overridden)
                {
                    RenderSettings.skybox = sky;
                    RenderSettings.fog = false;
                    RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
                    RenderSettings.ambientLight = Ambient;
                }
                camera.Render();
            }
            finally
            {
                if (overridden) Unsupported.RestoreOverrideLightingSettings();
                foreach (Light light in off) if (light != null) light.enabled = true;
            }
        }

        /// <summary>Removes every rig object this session made. After a domain reload (an export cut short) it runs on
        /// load.</summary>
        [InitializeOnLoadMethod]
        internal static void RemoveAll()
        {
            foreach (int id in SessionState.GetIntArray(RigKey, Array.Empty<int>()))
                if (EditorUtility.InstanceIDToObject(id) is GameObject gameObject && gameObject.hideFlags == HideFlags.HideAndDontSave
                    && gameObject.name.StartsWith(NamePrefix, StringComparison.Ordinal))
                    UnityEngine.Object.DestroyImmediate(gameObject);
            SessionState.EraseIntArray(RigKey);
        }
    }
}
