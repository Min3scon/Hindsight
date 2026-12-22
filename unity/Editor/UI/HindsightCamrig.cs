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
    /// (hindsight/core/framing.py: extents, fit, MARGIN, light_rig) in Unity's axes. The cameras that hold a shot form a
    /// convex set, so an average of them holds it too: that is how Plan moves smoothly while the steps play.</summary>
    internal static class HindsightCamrig
    {
        internal const string NamePrefix = "Hindsight Timelapse ";
        internal const float Margin = 0.10f;        // framing.py MARGIN: share of the frame left free around the shot
        internal const float MinHalfSize = 0.02f;   // the camera's near plane can't come closer than 1 cm
        private const float Huge = 10f;             // a floor or backdrop is at least this many times the size of the rest
        private const float MinDistance = 1e-3f;
        private const float Still = 3f;             // the camera moves only when the model's size changes by more than this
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

        private static PreviewRenderUtility surroundings;

        internal struct Pose
        {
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
        /// frame. It stands perfectly still while the model's size changes less than Still times: such a run of frames has one
        /// view. Each frame's camera is an average of cameras that hold every view within <c>reach</c> frames, so it holds
        /// its own, starts moving before a big change and never jumps. A frame without a shot holds the one before it. With a
        /// Center Point, <paramref name="aims"/> are the user's camera positions, one per frame: the camera keeps looking along
        /// them and only moves back (or widens from <paramref name="viewSize"/>) until the shot fits. Null when no frame has a
        /// shot.</summary>
        internal static Pose[] Plan(Bounds?[] shots, Vector3[] aims, Quaternion rotation, float fieldOfView, float aspect,
            bool orthographic, float viewSize, int framesPerSecond)
        {
            int n = shots.Length;
            int first = Array.FindIndex(shots, s => s.HasValue);
            if (first < 0) return null;

            Vector3 right = rotation * Vector3.right, up = rotation * Vector3.up, back = rotation * Vector3.back;
            double ty = orthographic ? 0 : Math.Tan(fieldOfView * 0.5 * Mathf.Deg2Rad) * (1 - Margin);
            double tx = ty * aspect;
            var boxes = new Bounds[n];
            Bounds held = shots[first].Value;
            for (int i = 0; i < n; i++)
            {
                held = shots[i] ?? held;
                boxes[i] = new Bounds(held.center, Vector3.Max(held.size, Vector3.one * (2f * MinHalfSize)));
            }
            // A run of frames whose boxes all fit in one at most Still times the smallest of them shares that box's view.
            var own = new double[n][];
            for (int from = 0, to; from < n; from = to)
            {
                Bounds all = boxes[from];
                float smallest = all.size.magnitude;
                for (to = from + 1; to < n; to++)
                {
                    Bounds wider = all;
                    wider.Encapsulate(boxes[to]);
                    float least = Mathf.Min(smallest, boxes[to].size.magnitude);
                    if (wider.size.magnitude > Still * least) break;
                    (all, smallest) = (wider, least);
                }
                double[] view = Extents(all, right, up, back, tx, ty);
                for (int i = from; i < to; i++) own[i] = view;
            }

            int reach = Mathf.Clamp(n / 6, 1, framesPerSecond);
            var fits = new double[n][];
            var sizes = new double[n];
            for (int i = 0; i < n; i++)
            {
                var e = (double[])own[i].Clone();
                for (int k = Math.Max(0, i - reach); k <= Math.Min(n - 1, i + reach); k++) Merge(e, own[k]);
                double[] aim = aims == null ? null : new double[]
                    { Vector3.Dot(aims[i], right), Vector3.Dot(aims[i], up), Vector3.Dot(aims[i], back), viewSize };
                fits[i] = Fit(e, tx, ty, aspect, orthographic, aim);
                sizes[i] = orthographic ? fits[i][3] : fits[i][2] - (e[4] + e[5]) * 0.5;
            }

            var path = new Pose[n];
            for (int i = 0; i < n; i++)
            {
                var c = new double[6];
                double total = 0;
                for (int k = -reach; k <= reach; k++)
                {
                    int j = Math.Min(n - 1, Math.Max(0, i + k));
                    double t = k / (reach + 1.0), weight = (1 - t * t) * (1 - t * t) / Math.Sqrt(sizes[j]);   // the root makes the zoom even
                    for (int m = 0; m < 6; m++) c[m] += weight * fits[j][m];
                    total += weight;
                }
                for (int m = 0; m < 6; m++) c[m] /= total;
                path[i] = new Pose
                {
                    position = right * (float)c[0] + up * (float)c[1] + back * (float)c[2],
                    orthographicSize = (float)c[3],
                    near = Mathf.Max(0.01f, (float)c[4]),
                    far = Mathf.Max((float)c[5], (float)c[4] * 10000f),
                };
            }
            return path;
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
        /// orthographic camera stands one view height in front of them. With an aim (right, up, back, orthographic size) the
        /// camera stays on its line and no closer than it.</summary>
        private static double[] Fit(double[] e, double tx, double ty, float aspect, bool orthographic, double[] aim)
        {
            double x = aim != null ? aim[0] : (e[0] - e[1]) * 0.5, y = aim != null ? aim[1] : (e[2] - e[3]) * 0.5;
            double halfWidth = Math.Max(e[0] - x, e[1] + x), halfHeight = Math.Max(e[2] - y, e[3] + y);
            double size = orthographic ? Math.Max(halfHeight, halfWidth / aspect) / (1 - Margin) : 0;
            if (orthographic && aim != null) size = Math.Max(size, aim[3]);
            double back = orthographic ? e[5] + Math.Max(size, MinDistance)
                : Math.Max(Math.Max(halfWidth / tx, halfHeight / ty), e[5] + MinDistance);
            if (aim != null) back = Math.Max(back, aim[2]);
            return new[] { x, y, back, size, (back - e[5]) * 0.1, (back - e[4]) * 2 };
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

        /// <summary>Renders the preview lit by the rig alone: the preview's copies of the user's lights are off for this one
        /// render, and PreviewRenderUtility puts its own scene's ambient light and fog (none) in place of the user's. The
        /// user's scene is never set.</summary>
        internal static void Render(Camera camera, Scene scene)
        {
            var off = new List<Light>();
            surroundings ??= new PreviewRenderUtility { ambientColor = Ambient };
            surroundings.BeginPreview(new Rect(0, 0, 1, 1), GUIStyle.none);
            try
            {
                foreach (GameObject root in scene.GetRootGameObjects())
                    if (!root.name.StartsWith(NamePrefix, StringComparison.Ordinal))
                        foreach (Light light in root.GetComponentsInChildren<Light>())
                            if (light.enabled) { off.Add(light); light.enabled = false; }
                camera.Render();
            }
            finally
            {
                surroundings.EndPreview();   // the pair of BeginPreview (6000.7 reports any other), and it reads no pixels back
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
            surroundings?.Cleanup();
            surroundings = null;
        }
    }
}
