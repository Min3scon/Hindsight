using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;
using UnityEngine.UIElements;

namespace Hindsight.Editor.Tests
{
    /// <summary>A person's hands and eyes on a real editor window: find a control by name or text, press it with real
    /// events, photograph the window. Everything throws when the control is missing, hidden, covered or greyed out.</summary>
    internal static class Hands
    {
        private const BindingFlags Any = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static | BindingFlags.Instance;
        private static readonly Type Debugger = typeof(EditorWindow).Assembly.GetType("UnityEditor.GUIViewDebuggerHelper", true);
        public static readonly string Out = Environment.GetEnvironmentVariable("HS_HANDS_OUT") ?? "Temp/Hands";
        private static bool? upsideDown;

        internal struct Drawn { public string Text; public Rect Rect, Visible; }

        private static object View(EditorWindow w) => typeof(EditorWindow).GetField("m_Parent", Any).GetValue(w)
            ?? throw new AssertionException(w.GetType().Name + " is not on screen");

        private static object Call(object on, Type type, string name, params object[] args)
        {
            MethodInfo m = null;
            for (Type t = type; t != null && m == null; t = t.BaseType)
                m = t.GetMethods(Any | BindingFlags.DeclaredOnly).FirstOrDefault(x => x.Name == name && x.GetParameters().Length == args.Length);
            return (m ?? throw new MissingMethodException(type.Name, name)).Invoke(on, args);
        }

        private static void Repaint(EditorWindow w) { object v = View(w); Call(v, v.GetType(), "RepaintImmediately"); }

        /// <summary>What IMGUI drew in the window, in the view's coordinates, as the IMGUI Debugger sees it.</summary>
        public static List<Drawn> Drawing(EditorWindow w)
        {
            object view = View(w);
            MethodInfo get = Debugger.GetMethod("GetDrawInstructions", Any);
            var list = (IList)Activator.CreateInstance(get.GetParameters()[0].ParameterType);
            Call(null, Debugger, "DebugWindow", view);
            try { Repaint(w); get.Invoke(null, get.GetParameters().Length == 1 ? new object[] { list } : new object[] { list, false }); }
            finally { Call(null, Debugger, "StopDebugging"); }
            return list.Cast<object>().Select(i => new Drawn
            {
                Text = ((GUIContent)i.GetType().GetField("usedGUIContent", Any).GetValue(i))?.text ?? "",
                Rect = (Rect)i.GetType().GetField("rect", Any).GetValue(i),
                Visible = (Rect)i.GetType().GetField("visibleRect", Any).GetValue(i)
            }).ToList();
        }

        public static VisualElement Above(VisualElement e, Func<VisualElement, bool> where)
        {
            for (e = e.hierarchy.parent; e != null && !where(e); e = e.hierarchy.parent) { }
            return e;
        }

        public static string Texts(EditorWindow w) => string.Join("|", w.rootVisualElement.Query<TextElement>().ToList()
            .Where(t => t.worldBound.height > 0).Select(t => t.text).Concat(Drawing(w).Select(d => d.Text)));

        /// <summary>The point to press. UI Toolkit first (name or text), then IMGUI; for a labelled field, its input.</summary>
        public static Vector2 Find(EditorWindow w, string key, bool field)
        {
            VisualElement e = w.rootVisualElement.Query<VisualElement>().Where(x => x.name == key || x is TextElement t && t.text == key)
                .ToList().OrderByDescending(x => x.worldBound.height > 0).FirstOrDefault();
            if (e != null)
            {
                VisualElement row = Above(e, x => x.ClassListContains("unity-base-field"));
                if (field && row != null) e = row.Q(className: "unity-base-field__input") ?? row;
                for (VisualElement x = e; x != null; x = x.hierarchy.parent)
                    if (x.resolvedStyle.display == DisplayStyle.None || x.resolvedStyle.visibility == Visibility.Hidden) throw new AssertionException($"'{key}' is hidden");
                if (e.worldBound.width < 2 || e.worldBound.height < 2) throw new AssertionException($"'{key}' has no size: {e.worldBound}");
                if (!e.enabledInHierarchy) throw new AssertionException($"'{key}' is greyed out");
                VisualElement top = e.panel.Pick(e.worldBound.center);
                if (top != e && !e.Contains(top)) throw new AssertionException($"'{key}' is covered by {(top == null ? "the window's edge" : top.ToString())}");
                return e.worldBound.center;
            }
            List<Drawn> all = Drawing(w);
            int at = all.FindIndex(d => d.Text == key);
            if (at < 0) throw new AssertionException($"no control '{key}' in {w.titleContent.text}; it shows: {string.Join(" | ", all.Select(d => d.Text).Where(t => t != "").Take(60))}");
            Drawn hit = all[at];
            if (field)
            {
                at = all.FindIndex(at + 1, d => Mathf.Abs(d.Rect.center.y - hit.Rect.center.y) < 6 && d.Rect.xMax > hit.Rect.x + 20);
                if (at < 0) throw new AssertionException($"'{key}' has a label but no field beside it");
                hit = all[at];
            }
            if (hit.Visible.width * hit.Visible.height < hit.Rect.width * hit.Rect.height * 0.6f) throw new AssertionException($"'{key}' is cut off: {hit.Visible} of {hit.Rect}");
            return hit.Visible.center;
        }

        /// <summary>Scrolls like a person until the control can be pressed, then says where it is.</summary>
        public static IEnumerator Reach(EditorWindow w, string key, bool field, Action<Vector2> found)
        {
            for (int turn = 0; ; turn++)
            {
                AssertionException no;
                try { found(Find(w, key, field)); yield break; } catch (AssertionException e) { no = e; }
                if (turn == 40 || no.Message.Contains("greyed")) throw new AssertionException(no.Message);
                Send(w, EventType.ScrollWheel, w.rootVisualElement.worldBound.center, delta: new Vector2(0, 3));
                yield return null;
            }
        }

        public static void Send(EditorWindow w, EventType type, Vector2 at, int clicks = 1, Vector2 delta = default)
            => w.SendEvent(new Event { type = type, mousePosition = at, button = 0, clickCount = clicks, delta = delta });

        /// <summary>One press. cancel: the pointer leaves the control before the button comes up.</summary>
        public static IEnumerator Click(EditorWindow w, string key, bool field = false, bool cancel = false, int times = 1)
        {
            Vector2 p = default;
            yield return Reach(w, key, field, x => p = x);
            for (int i = 1; i <= times; i++)
            {
                Send(w, EventType.MouseMove, p);
                Send(w, EventType.MouseDown, p, i);
                Vector2 up = cancel ? new Vector2(p.x, -200) : p;
                if (cancel) Send(w, EventType.MouseDrag, up, i, up - p);
                Send(w, EventType.MouseUp, up, i);
            }
            yield return Settle();
        }

        public static IEnumerator Drag(EditorWindow w, string key, bool field, float from, float to, bool escape = false)
        {
            Vector2 p = default;
            yield return Reach(w, key, field, x => p = x);
            float width = w.rootVisualElement.worldBound.width;
            Vector2 last = new Vector2(width * from, p.y);
            Send(w, EventType.MouseDown, last);
            for (int i = 1; i <= 8; i++)
            {
                var next = new Vector2(width * Mathf.Lerp(from, to, i / 8f), p.y);
                Send(w, EventType.MouseDrag, next, 1, next - last);
                last = next;
                yield return null;
            }
            if (escape) Key(w, KeyCode.Escape);
            Send(w, EventType.MouseUp, last);
            yield return Settle();
        }

        public static void Key(EditorWindow w, KeyCode code, char c = '\0', EventModifiers m = 0)
        {
            w.SendEvent(new Event { type = EventType.KeyDown, keyCode = code, modifiers = m });
            if (c != 0) w.SendEvent(new Event { type = EventType.KeyDown, character = c });
            w.SendEvent(new Event { type = EventType.KeyUp, keyCode = code, modifiers = m });
        }

        public static void Type(EditorWindow w, string text)
        {
            w.SendEvent(new Event { type = EventType.ExecuteCommand, commandName = "SelectAll" });
            foreach (char c in text) Key(w, KeyCode.None, c);
        }

        public static IEnumerator Settle(int frames = 6) { for (int i = 0; i < frames; i++) yield return null; }

        /// <summary>Saves what the window shows. A blank picture fails.</summary>
        public static void Picture(EditorWindow w, string name)
        {
            Color32[] px = Grab(w, out int width, out int height);
            Directory.CreateDirectory(Out);
            var png = new Texture2D(width, height, TextureFormat.RGBA32, false);
            png.SetPixels32(px);
            File.WriteAllBytes(Path.Combine(Out, string.Concat(name.Split(Path.GetInvalidFileNameChars())) + ".png"), png.EncodeToPNG());
            UnityEngine.Object.DestroyImmediate(png);
            Assert.That(px.Any(c => c.r != px[0].r || c.g != px[0].g || c.b != px[0].b), "the picture of " + name + " is one flat colour");
        }

        private static Color32[] Grab(EditorWindow w, out int width, out int height)
        {
            object view = View(w);
            var at = (Rect)view.GetType().GetProperty("position", Any).GetValue(view);
            width = Mathf.RoundToInt(at.width * EditorGUIUtility.pixelsPerPoint); height = Mathf.RoundToInt(at.height * EditorGUIUtility.pixelsPerPoint);
            var rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32);
            var tex = new Texture2D(width, height, TextureFormat.RGBA32, false);
            RenderTexture was = RenderTexture.active;
            try
            {
                Repaint(w);
                Call(view, view.GetType(), "GrabPixels", rt, new Rect(0, 0, width, height));
                RenderTexture.active = rt;
                tex.ReadPixels(new Rect(0, 0, width, height), 0, 0);
                Color32[] px = tex.GetPixels32();
                for (int i = 0; i < px.Length; i++) px[i].a = 255;
                if (upsideDown != true) return px;
                Array.Reverse(px);
                for (int y = 0; y < height; y++) Array.Reverse(px, y * width, width);
                return px;
            }
            finally { RenderTexture.active = was; UnityEngine.Object.DestroyImmediate(rt); UnityEngine.Object.DestroyImmediate(tex); }
        }

        private sealed class TwoColours : EditorWindow { }

        /// <summary>Proves the camera before anything relies on it: a window red above and blue below must come out so.</summary>
        public static IEnumerator CheckCamera()
        {
            if (upsideDown != null) yield break;
            var w = EditorWindow.GetWindow<TwoColours>();
            foreach (Color c in new[] { Color.red, Color.blue })
                w.rootVisualElement.Add(new VisualElement { style = { flexGrow = 1, backgroundColor = c } });
            yield return Settle(10);
            Color32[] px = Grab(w, out int width, out int height);
            w.Close();
            Color32 low = px[width * (height / 4) + width / 2], high = px[width * (height * 3 / 4) + width / 2];
            Assert.That(low.r > 200 != high.r > 200 && low.b > 200 != high.b > 200, $"the window camera doesn't work: {high} above, {low} below");
            upsideDown = low.r > 200;
        }
    }

    /// <summary>Answers Windows' own dialogs and pop-up menus from a second thread, as they block the editor's.
    /// Whatever nobody announced is cancelled and reported.</summary>
    internal static class NativeHands
    {
        private delegate bool Each(IntPtr h, IntPtr l);
        [DllImport("kernel32")] private static extern uint GetCurrentThreadId();
        [DllImport("user32")] private static extern bool EnumThreadWindows(uint thread, Each e, IntPtr l);
        [DllImport("user32")] private static extern bool EnumChildWindows(IntPtr h, Each e, IntPtr l);
        [DllImport("user32")] private static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr h, StringBuilder s, int n);
        [DllImport("user32", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
        [DllImport("user32", CharSet = CharSet.Unicode)] private static extern int GetMenuString(IntPtr m, uint i, StringBuilder s, int n, uint f);
        [DllImport("user32")] private static extern int GetMenuItemCount(IntPtr m);
        [DllImport("user32")] private static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
        [DllImport("user32")] private static extern IntPtr SendMessageTimeout(IntPtr h, uint m, IntPtr w, IntPtr l, uint f, uint ms, out IntPtr r);
        private const uint BmClick = 0xF5, WmClose = 0x10, WmKeyDown = 0x100, MnGetHMenu = 0x1E1, MnDoubleClick = 0x1F1;

        private static readonly Queue<string> answers = new Queue<string>();
        private static readonly List<string> seen = new List<string>();
        private static Thread thread;

        /// <summary>The button or menu entry to press next; "*last" takes the last entry of a menu.</summary>
        public static void Expect(params string[] a) { lock (seen) foreach (string s in a) answers.Enqueue(s); }

        public static void Start()
        {
            lock (seen) { answers.Clear(); seen.Clear(); }
            if (thread != null && thread.IsAlive) return;
            uint main = GetCurrentThreadId();
            thread = new Thread(() =>
            {
                var done = new Dictionary<IntPtr, DateTime>();
                while (true)
                {
                    Thread.Sleep(150);
                    EnumThreadWindows(main, (h, _) =>
                    {
                        string cls = Text(h, GetClassName);
                        if (cls != "#32770" && cls != "#32768" || !IsWindowVisible(h)) return true;
                        if (done.TryGetValue(h, out DateTime t) && (DateTime.UtcNow - t).TotalSeconds < 3) return true;
                        done[h] = DateTime.UtcNow;
                        Answer(h, cls == "#32768");
                        return true;
                    }, IntPtr.Zero);
                }
            }) { IsBackground = true };
            thread.Start();
        }

        private static string Text(IntPtr h, Func<IntPtr, StringBuilder, int, int> f) { var s = new StringBuilder(256); f(h, s, 256); return s.ToString(); }

        private static void Answer(IntPtr h, bool menu)
        {
            string want; lock (seen) want = answers.Count > 0 ? answers.Dequeue() : null;
            var names = new List<string>(); var buttons = new List<IntPtr>();
            if (menu)
            {
                SendMessageTimeout(h, MnGetHMenu, IntPtr.Zero, IntPtr.Zero, 2, 1000, out IntPtr m);
                for (uint i = 0; i < GetMenuItemCount(m); i++) { var s = new StringBuilder(256); GetMenuString(m, i, s, 256, 0x400); names.Add(s.ToString()); }
            }
            else EnumChildWindows(h, (c, _) => { if (Text(c, GetClassName) == "Button") { buttons.Add(c); names.Add(Text(c, GetWindowText).Replace("&", "")); } return true; }, IntPtr.Zero);
            int at = want == "*last" ? names.Count - 1 : names.IndexOf(want);
            lock (seen) seen.Add($"{(at < 0 ? "! " : "")}{(menu ? "menu" : "dialog '" + Text(h, GetWindowText) + "'")} [{string.Join(", ", names)}] wanted {want ?? "nothing"}");
            if (at >= 0 && menu) PostMessage(h, MnDoubleClick, (IntPtr)at, IntPtr.Zero);
            else if (at >= 0) PostMessage(buttons[at], BmClick, IntPtr.Zero, IntPtr.Zero);
            else if (menu) PostMessage(h, WmKeyDown, (IntPtr)0x1B, IntPtr.Zero);
            else PostMessage(h, WmClose, IntPtr.Zero, IntPtr.Zero);
        }

        /// <summary>Fails on a dialog nobody expected, and on an expected one that never came.</summary>
        public static void Check()
        {
            lock (seen)
            {
                string all = string.Join("\n", seen); int left = answers.Count;
                answers.Clear();
                Assert.That(seen.All(s => !s.StartsWith("!")), "dialogs and menus:\n" + all);
                Assert.AreEqual(0, left, "a dialog or menu that should have opened didn't; seen:\n" + all);
            }
        }
    }
}
