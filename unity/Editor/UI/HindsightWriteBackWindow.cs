using System;
using UnityEditor;
using UnityEngine;

namespace Hindsight.Editor
{
    /// <summary>The jump's question when it is about more files than a dialog can show: every name can be read, scrolling.</summary>
    internal sealed class HindsightWriteBackWindow : EditorWindow
    {
        private string[] names = Array.Empty<string>();
        private string about = "", yes = "";
        private int answer = 1; // closed without an answer: canceled
        private float width;
        private Vector2 scroll;

        /// <summary>0 leaves the files (Enter), 1 cancels (Esc), 2 writes them back.</summary>
        internal static int Ask(string[] names, string about, string title, string yes)
        {
            var window = CreateInstance<HindsightWriteBackWindow>();
            window.titleContent = new GUIContent(title);
            window.names = names;
            window.about = about;
            window.yes = yes;
            window.minSize = new Vector2(620, 460);
            Rect unity = EditorGUIUtility.GetMainWindowPosition();
            window.position = new Rect(unity.center - window.minSize / 2, window.minSize);
            window.ShowModalUtility();
            return window.answer;
        }

        private void OnGUI()
        {
            if (Event.current.type == EventType.KeyDown)
            {
                if (Event.current.keyCode == KeyCode.Escape) Answer(1);
                if (Event.current.keyCode == KeyCode.Return || Event.current.keyCode == KeyCode.KeypadEnter) Answer(0);
            }
            GUILayout.Label("This computer didn't record these " + names.Length + " changes:", EditorStyles.wordWrappedLabel);
            var plain = new GUIStyle(EditorStyles.label) { richText = false };
            if (width == 0) foreach (string name in names) width = Mathf.Max(width, plain.CalcSize(new GUIContent(name)).x);
            float row = EditorGUIUtility.singleLineHeight;
            Rect list = GUILayoutUtility.GetRect(0, 0, GUILayout.ExpandWidth(true), GUILayout.ExpandHeight(true));
            scroll = GUI.BeginScrollView(list, scroll, new Rect(0, 0, width, row * names.Length));
            for (int i = Mathf.Max(0, (int)(scroll.y / row)); i < names.Length && i * row < scroll.y + list.height; i++) GUI.Label(new Rect(0, i * row, width, row), names[i], plain);
            GUI.EndScrollView();
            GUILayout.Label(about, EditorStyles.wordWrappedLabel);
            using (new GUILayout.HorizontalScope())
            {
                GUILayout.FlexibleSpace();
                if (GUILayout.Button(yes)) Answer(2);
                if (GUILayout.Button("Cancel")) Answer(1);
                if (GUILayout.Button("Leave them")) Answer(0);
            }
        }

        private void Answer(int given)
        {
            answer = given;
            Close();
            GUIUtility.ExitGUI();
        }
    }
}
