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
    /// The framing is the Blender add-on's (hindsight/core/framing.py: extents, fit, MARGIN, light_rig) in Unity's axes,
    /// per frame instead of once: each frame's shot is the bounds of what its steps changed, the camera fits the union of
    /// the shots within <c>radius</c> frames of it, and a Hann-weighted average of those fits over the same window eases
    /// the path. Each fit in a frame's window covers that frame's shot, and the cameras that cover a shot form a convex
    /// set (the conditions are linear in the camera's position and size), so the average covers it too.</summary>
    internal static class HindsightCamrig
    {
        internal const string NamePrefix = "Hindsight Timelapse ";
        internal const float Margin = 0.10f;        // framing.py MARGIN: share of the frame left free around the shot
        internal const float MinHalfSize = 0.5f;    // a shot is never smaller than a 1 m box...
        private const float UsualShare = 0.25f;     // ...nor than a quarter of the usual (median) shot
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

        internal struct Pose
        {
            public Vector3 position;
            public float orthographicSize;
            public float near;
            public float far;
        }

        /// <summary>One pose per frame for a camera with this rotation, vertical field of view (degrees) and aspect.
        /// shots[i] is the world bounds of what frame i's steps changed; a frame without one holds the shot before it.
        /// Null when no frame has a shot.</summary>
        internal static Pose[] Plan(Bounds?[] shots, Quaternion rotation, float fieldOfView, float aspect, bool orthographic, int radius)
        {
            int n = shots.Length;
            var held = new Bounds[n];
            int first = Array.FindIndex(shots, s => s.HasValue);
            if (first < 0) return null;
            for (int i = 0; i < n; i++) held[i] = shots[i] ?? (i < first ? shots[first].Value : held[i - 1]);

            var sizes = new float[n];
            for (int i = 0; i < n; i++) sizes[i] = held[i].extents.magnitude;
            Array.Sort(sizes);
            float minHalf = Mathf.Max(MinHalfSize, UsualShare * sizes[n / 2]);

            Vector3 right = rotation * Vector3.right, up = rotation * Vector3.up, back = rotation * Vector3.back;
            double ty = orthographic ? 0 : Math.Tan(fieldOfView * 0.5 * Mathf.Deg2Rad) * (1 - Margin);
            double tx = ty * aspect;
            var own = new double[n][];
            for (int i = 0; i < n; i++)
            {
                held[i].extents = Vector3.Max(held[i].extents, Vector3.one * minHalf);
                own[i] = Extents(held[i], right, up, back, tx, ty);
            }

            var fits = new double[n][];
            for (int i = 0; i < n; i++)
            {
                double[] window = (double[])own[i].Clone();
                for (int j = Math.Max(0, i - radius); j <= Math.Min(n - 1, i + radius); j++) Merge(window, own[j]);
                fits[i] = Fit(window, tx, ty, aspect, orthographic);
            }

            var path = new Pose[n];
            for (int i = 0; i < n; i++)
            {
                var c = new double[4];
                double total = 0;
                for (int j = Math.Max(0, i - radius); j <= Math.Min(n - 1, i + radius); j++)
                {
                    double w = 0.5 + 0.5 * Math.Cos(Math.PI * (j - i) / (radius + 1));
                    for (int k = 0; k < 4; k++) c[k] += w * fits[j][k];
                    total += w;
                }
                for (int k = 0; k < 4; k++) c[k] /= total;
                // framing.py's _camera_data: near well in front of the shot, far well behind it (and the background)
                float near = (float)Math.Max(0.01, (c[2] - own[i][5]) * 0.1);
                path[i] = new Pose
                {
                    position = right * (float)c[0] + up * (float)c[1] + back * (float)c[2],
                    orthographicSize = (float)c[3],
                    near = near,
                    far = Mathf.Max((float)(c[2] - own[i][4]) * 2f, near * 10000f),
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
        /// (right, up, back, orthographic size). An orthographic camera stands one view height in front of it.</summary>
        private static double[] Fit(double[] e, double tx, double ty, float aspect, bool orthographic)
        {
            double cx = (e[0] - e[1]) * 0.5, cy = (e[2] - e[3]) * 0.5;
            if (orthographic)
            {
                double size = Math.Max((e[2] + e[3]) * 0.5, (e[0] + e[1]) * 0.5 / aspect) / (1 - Margin);
                return new[] { cx, cy, e[5] + Math.Max(size, MinDistance), size };
            }
            return new[] { cx, cy, Math.Max(Math.Max((e[0] + e[1]) / (2 * tx), (e[2] + e[3]) / (2 * ty)), e[5] + MinDistance), 0 };
        }

        /// <summary>Adds a changed object's bounds to a shot. A non-finite value (a broken transform) is left out, so it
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

        /// <summary>The camrig's lights shine only while the preview has no light of its own (camrig.py's wanted()).</summary>
        internal static void UseLights(Light[] lights, Scene scene)
        {
            bool own = false;
            foreach (GameObject root in scene.GetRootGameObjects())
                if (!root.name.StartsWith(NamePrefix, StringComparison.Ordinal))
                    foreach (Light light in root.GetComponentsInChildren<Light>())
                        own |= light.enabled;
            foreach (Light light in lights) light.gameObject.SetActive(!own);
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
