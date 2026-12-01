using UnityEngine;
using UnityEngine.UIElements;

namespace Hindsight.Editor
{
    /// <summary>The small notice shared by the timeline window and the preferences page (Blender's notice.py).</summary>
    public static class HindsightNotice
    {
        public const string IssuesUrl = "https://github.com/Min3scon/Hindsight/issues/new/choose";
        public const string Note = "Back up your files, and tell me what breaks.";
        public const string ReportButton = "Report a bug";

        /// <summary>One line of text plus a "Report a bug" button that opens the issue page.</summary>
        public static VisualElement Create()
        {
            var row = new VisualElement { name = "hindsight-notice" };
            row.style.flexDirection = FlexDirection.Row;
            row.style.alignItems = Align.Center;
            row.style.flexShrink = 0;
            var label = new Label(Note);
            label.style.flexGrow = 1;
            label.style.flexShrink = 1;
            label.style.whiteSpace = WhiteSpace.Normal;
            label.style.unityFontStyleAndWeight = FontStyle.Italic;
            row.Add(label);
            var button = new Button(() => Application.OpenURL(IssuesUrl)) { text = ReportButton, tooltip = IssuesUrl };
            button.style.flexShrink = 0;
            row.Add(button);
            return row;
        }
    }
}
